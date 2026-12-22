"""根据 workspace 中的工件判定研发阶段，并生成当前阶段的提示词。

设计意图：
1. 以 workspace 为流程状态的唯一来源，不额外维护阶段变量，避免文件与内存状态不一致。
2. 用“第一个缺失的工件”确定当前阶段，让前置产物自然形成流程门控；删除上游
   工件后，下一轮也会自动回退到相应阶段。
3. 每轮只向模型下发当前阶段指令，避免后续阶段的细节长期占用上下文并干扰当前任务。
4. 长期记忆同样以 workspace 文件（memory.md）为唯一来源：启动时读入并拼进系统
   提示词，让跨会话的关键决策、当前状态和待办不依赖进程内存。

每次调用 detect_stage 都重新扫描文件，因此创建、删除或修改工件后，下一轮对话
会自然反映最新进度。扫描只判断工件是否存在，内容质量由阶段内的交互与确认负责。
"""

from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
WORKSPACE_DIR = BASE_DIR / "workspace"
# 长期记忆固定放在 workspace 根目录，与阶段工件同级，便于模型用 read_file/write_file 维护。
MEMORY_FILE_NAME = "memory.md"


@dataclass(frozen=True)
class Stage:
    # 名称供终端展示，指令供系统提示词使用；冻结定义以防运行中被意外改写。
    name: str
    instruction: str


# 阶段定义与 detect_stage 使用相同的依赖顺序。团队规范不复制到这里，而是在
# 相应阶段按需加载 skill，让这里只保留阶段目标和最少必要约束。
# 先澄清再创建 PRD，避免模型在信息不足时自行补全需求。
REQUIREMENTS = Stage(
    name="需求",
    instruction=(
        "当前处于需求阶段。与用户澄清需求背景、目标用户、核心场景和约束条件；"
        "信息明确后，先加载需求规范 skill，再在 workspace 中创建 {需求名}.prd.md。"
        "完成后向用户汇报并请求确认。"
    ),
)
# 先用可视化原型对齐交互，再投入技术设计，降低后续返工成本。
PROTOTYPE = Stage(
    name="原型",
    instruction=(
        "当前处于原型阶段。读取已有的 PRD，先加载原型规范 skill，再依据 PRD "
        "在 workspace 中创建同名 {需求名}.design.html。完成后向用户汇报并请求确认。"
    ),
)
# 架构同时读取 PRD 和原型，使技术方案共同受业务目标与交互设计约束。
ARCHITECTURE = Stage(
    name="架构",
    instruction=(
        "当前处于架构阶段。读取已有的 PRD 和 HTML 原型，先加载架构规范 skill，"
        "再在 workspace 中创建同名 {需求名}.arch.md。完成后向用户汇报并请求确认。"
    ),
)
# 编码前先把方案拆成可验证步骤，让实现过程和验收依据都有据可查。
PLANNING = Stage(
    name="实现规划",
    instruction=(
        "当前处于实现规划阶段。读取已有的 PRD、HTML 原型和架构方案，"
        "在 workspace 中创建同名 {需求名}.plan.md，把实现工作拆成可验证的步骤。"
        "完成后向用户汇报并请求确认。"
    ),
)
# 前四份工件齐备后才进入编码，实现时以 plan 为步骤、以架构方案为边界。
CODING = Stage(
    name="编码",
    instruction=(
        "当前处于编码阶段。读取已有实现 plan，按照 plan 和架构方案在 workspace/src/ "
        "中编写代码，并验证实现结果。"
    ),
)
# src 出现实际文件后转入维护态；后续修改仍需同步相关文档，避免工件彼此失真。
COMPLETED = Stage(
    name="全链路完成",
    instruction=(
        "当前研发流程已完成，workspace/src/ 中已有代码。根据用户要求解释、检查或修改"
        "现有工件与代码，并保持各工件之间一致。"
    ),
)


def has_artifact(workspace: Path, pattern: str) -> bool:
    """只把 workspace 根目录中的实际文件视为阶段工件。"""
    return any(path.is_file() for path in workspace.glob(pattern))


def has_source_code(workspace: Path) -> bool:
    """src 不存在、为空或只含空目录时，都视为尚无代码。"""
    source_dir = workspace / "src"
    return source_dir.is_dir() and any(
        path.is_file() for path in source_dir.rglob("*")
    )


def detect_stage(workspace: Path = WORKSPACE_DIR) -> Stage:
    """【感知】按工件依赖顺序扫描目录，返回第一个尚未完成工件的对应阶段。"""
    if not has_artifact(workspace, "*.prd.md"):
        return REQUIREMENTS
    if not has_artifact(workspace, "*.design.html"):
        return PROTOTYPE
    if not has_artifact(workspace, "*.arch.md"):
        return ARCHITECTURE
    if not has_artifact(workspace, "*.plan.md"):
        return PLANNING
    if not has_source_code(workspace):
        return CODING
    return COMPLETED


def load_memory(workspace: Path = WORKSPACE_DIR) -> str:
    """读取 workspace/memory.md 作为长期记忆；文件不存在、为空或读取失败时返回空字符串。"""
    memory_file = workspace / MEMORY_FILE_NAME
    if not memory_file.is_file():
        return ""
    try:
        return memory_file.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        # 记忆文件损坏不应阻止 Agent 启动：跳过记忆比让整个会话无法开始更合理。
        return ""


def build_system_prompt(
    base_prompt: str,
    stage: Stage,
    skill_index: str = "",
    memory: str = "",
) -> str:
    """向基础系统提示词追加长期记忆、当前阶段和 skill 索引，避免提前下发后续阶段指令。"""
    # 基础角色和行为准则保持稳定，只有记忆、阶段和 skill 索引随 workspace 变化。
    # 调用方每轮覆盖旧 system 消息，因此历史中会保留最新指令，而不会累积各阶段指令。
    prompt = base_prompt.rstrip()
    if memory.strip():
        # 长期记忆放在阶段指令之前：它是跨会话的稳定背景，阶段指令才是本轮的行动焦点。
        prompt = (
            f"{prompt}\n\n## 长期记忆（{MEMORY_FILE_NAME}）\n\n"
            f"{memory.strip()}"
        )
    prompt = f"{prompt}\n\n## 当前阶段指令\n\n{stage.instruction}"
    if skill_index.strip():
        # skill 索引只含名称和简介，正文由 load_skill 工具按需加载，不常驻上下文。
        prompt = f"{prompt}\n\n{skill_index.strip()}"
    return prompt
