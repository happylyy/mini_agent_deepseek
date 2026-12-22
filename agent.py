"""命令行对话 Agent 的入口与模型适配层。

本文件负责读取配置和系统提示词、初始化 OpenAI 兼容客户端，以及运行 REPL。
具体的一次对话更新放在 loop.py，让输入输出外壳与单轮对话逻辑保持分离。
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from compaction import DEFAULT_COMPACT_THRESHOLD
from loop import MAX_TOOL_ROUNDS, MaxRoundsExceeded, run_turn
from skills_loader import build_skill_index, scan_skills
from stages import WORKSPACE_DIR, build_system_prompt, detect_stage, load_memory
from tools import TOOLS_SCHEMA


BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.yaml"
SYSTEM_PROMPT_PATH = BASE_DIR / "prompts" / "system.md"

Message = dict[str, Any]
Config = dict[str, str | int]


def load_config() -> Config:
    """读取并校验配置，把常见启动错误转换成用户能理解的提示。"""
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("缺少 PyYAML，请运行：python -m pip install pyyaml") from exc

    if not CONFIG_PATH.exists():
        raise RuntimeError(
            "未找到 config.yaml。请复制 config.example.yaml 为 config.yaml，"
            "并填入自己的 api_key。"
        )

    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise RuntimeError(f"读取 config.yaml 失败，请检查文件内容和 YAML 格式：{exc}") from exc

    if not isinstance(config, dict):
        raise RuntimeError("config.yaml 必须包含 base_url、api_key 和 model。")

    result: Config = {}
    for key in ("base_url", "api_key", "model"):
        value = config.get(key)
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError(f"config.yaml 中的 {key} 不能为空，且必须是字符串。")
        result[key] = value.strip()

    compact_threshold = config.get("compact_threshold", DEFAULT_COMPACT_THRESHOLD)
    if (
        isinstance(compact_threshold, bool)
        or not isinstance(compact_threshold, int)
        or compact_threshold <= 0
    ):
        # 阈值必须是正整数；布尔值虽是 int 的子类，但在这里显然不是有效配置。
        raise RuntimeError("config.yaml 中的 compact_threshold 必须是正整数。")
    # 未配置时使用默认值，旧 config.yaml 无需修改也能继续启动。
    result["compact_threshold"] = compact_threshold

    max_rounds = config.get("max_rounds", MAX_TOOL_ROUNDS)
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or max_rounds <= 0:
        raise RuntimeError("config.yaml 中的 max_rounds 必须是正整数。")
    result["max_rounds"] = max_rounds

    return result


def load_system_prompt() -> str:
    """从独立文件读取提示词，便于调整角色设定而不修改代码。"""
    try:
        prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(f"读取 prompts/system.md 失败：{exc}") from exc

    if not prompt:
        raise RuntimeError("prompts/system.md 不能为空，请填写系统提示词。")
    return prompt


def create_client(config: Config):
    """延迟导入 openai，使未安装依赖时仍能阅读和运行非模型部分代码。"""
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("缺少 openai，请运行：python -m pip install openai") from exc

    return OpenAI(base_url=config["base_url"], api_key=config["api_key"])


def _message_to_dict(message: Any) -> dict[str, Any]:
    """把 SDK 返回的消息对象转成普通字典，便于直接追加到历史并再次发送。"""
    result: dict[str, Any] = {
        "role": message.role,
        "content": message.content or "",
    }
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        # 只保留协议需要的字段，避免把 SDK 对象或厂商私有字段写进历史。
        result["tool_calls"] = [
            {
                "id": tool_call.id,
                "type": "function",
                "function": {
                    "name": tool_call.function.name,
                    "arguments": tool_call.function.arguments,
                },
            }
            for tool_call in tool_calls
        ]
    return result


def request_completion(client, model: str, messages: list[Message]) -> dict[str, Any]:
    """通过 OpenAI 兼容协议发送完整历史，返回 assistant 消息字典（可能含工具调用）。"""
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        tools=TOOLS_SCHEMA,
        # 用不用工具由模型自己决定：需要时调用，不需要时直接给出文本回答。
        tool_choice="auto",
    )
    return _message_to_dict(response.choices[0].message)


def request_text_completion(client, model: str, messages: list[Message]) -> str:
    """只请求文本回答，供历史压缩使用；不携带工具，避免摘要模型返回工具调用。"""
    response = client.chat.completions.create(model=model, messages=messages)
    return response.choices[0].message.content or ""


def main() -> int:
    try:
        config = load_config()
        system_prompt = load_system_prompt()
        # 第一层：启动时只扫描 frontmatter，把 skill 索引拼进系统提示词；
        # 正文不进入上下文，等模型调用 load_skill 时再加载。
        skill_index = build_skill_index(scan_skills())
        # 启动时读取长期记忆：memory.md 存在且非空时，后续每轮都会拼进系统提示词。
        memory = load_memory(WORKSPACE_DIR)
        client = create_client(config)
    except RuntimeError as error:
        print(f"启动失败：{error}")
        return 1
    except Exception:
        print("启动失败：请检查 config.yaml 中的 base_url、api_key 和 model。")
        return 1

    # 历史只包含普通字典，切换厂商时不需要转换消息格式。
    messages: list[Message] = [{"role": "system", "content": system_prompt}]
    call_model: Callable[[list[Message]], dict[str, Any]] = lambda history: request_completion(
        client, config["model"], history
    )
    compact_model: Callable[[list[Message]], str] = lambda history: request_text_completion(
        client, config["model"], history
    )

    print("命令行对话 Agent（输入 exit 或 quit 退出）")
    if memory:
        # 只在启动时提示一次，让用户知道跨会话记忆已经进入上下文。
        print("上次的记忆已载入")
    while True:
        # 【感知】每轮重新扫描工件，获取当前研发阶段。
        # 覆盖唯一的 system 消息，旧阶段指令不会留在历史中。
        stage = detect_stage(WORKSPACE_DIR)
        # 每轮重新读取 memory.md：模型可能在本轮追加了记忆，下一轮系统提示词应反映最新内容。
        memory = load_memory(WORKSPACE_DIR)
        # 【规划】注入长期记忆和当前阶段指令，由模型结合完整历史决定本轮回答。
        messages[0]["content"] = build_system_prompt(
            system_prompt, stage, skill_index, memory
        )
        try:
            # 【感知】接收用户输入。
            user_input = input(f"\n[当前阶段：{stage.name}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if user_input.lower() in {"exit", "quit"}:
            print("再见！")
            break
        if not user_input:
            continue

        try:
            # 【执行】调用模型生成回答，并在 run_turn 中保存对话历史。
            answer = run_turn(
                user_input,
                messages,
                call_model,
                compact_threshold=int(config["compact_threshold"]),
                compact_model=compact_model,
                max_rounds=int(config["max_rounds"]),
            )
        except MaxRoundsExceeded as error:
            # 内层工具循环撞线熔断：本轮历史已回滚，向用户说明原因后继续接受输入。
            print(f"本轮已熔断：{error}")
            continue
        except Exception:
            # API 异常类型因厂商和网络环境而异，统一给出可执行的排查方向。
            print("调用模型失败：请检查 config.yaml 中的配置、网络连接和账户额度后重试。")
            continue

        # 【观察】向用户展示模型生成的结果。
        print(f"\nAgent> {answer}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
