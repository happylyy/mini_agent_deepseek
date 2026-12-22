# mini_agent_kimi

**当前版本：v2.0**

一个使用 Python 编写的命令行对话 Agent 教学项目。项目通过 OpenAI 兼容接口调用模型，并根据 `workspace` 中的研发工件动态切换提示词，演示“完整对话历史 + 工件驱动阶段”的最小实现。

## 主要特性

- 命令行 REPL，输入 `exit` 或 `quit` 退出。
- 每轮向模型发送当前完整消息历史；超过阈值时，将较早的中间段压缩为摘要。
- 系统提示词外置在 `prompts/system.md`，便于独立调整。
- 每轮输入前重新扫描 `workspace`，按工件判断当前研发阶段。
- 仅将当前阶段指令追加到系统提示词，后续阶段指令按需下发。
- 模型调用失败时给出排查提示，并回滚本轮未得到回答的用户消息。
- 支持 OpenAI tool calling：`read_file`、`write_file`、`run_command`（白名单只读命令）、`load_skill`、`read_skill_resource`。
- 工具权限在代码中卡死：路径经 `_safe_path` 校验，越出 `workspace` 直接拒绝；`run_command` 仅允许 `ls`、`python-version`，且用纯 Python 实现。
- skill 三层按需加载：启动时只把 `skills/*/skill.md` 的 frontmatter 索引拼进系统提示词，正文和资源文件由模型按需通过工具读取。
- 长期记忆：`workspace/memory.md` 存在时，启动时读入并提示“上次的记忆已载入”，每轮拼进系统提示词；模型按行为准则追加式维护该文件。
- 仅依赖 `openai` 和 `pyyaml`，不使用 Agent 框架。

## 环境要求

- Python 3.10+
- 一个支持 OpenAI `chat.completions` 接口的模型服务及 API Key

## 快速开始

### 1. 安装依赖

```bash
python -m pip install openai pyyaml
```

### 2. 创建配置文件

```bash
cp config.example.yaml config.yaml
```

编辑 `config.yaml`：

```yaml
base_url: "https://api.deepseek.com"
api_key: "sk-请替换为你的密钥"
model: "deepseek-chat"
compact_threshold: 30000
```

| 配置项 | 说明 |
| --- | --- |
| `base_url` | 厂商提供的 OpenAI 兼容 API 地址，不要在末尾拼接 `/chat/completions` |
| `api_key` | 模型服务的 API Key |
| `model` | 要调用的模型名称 |
| `compact_threshold` | 历史压缩阈值，按字符数 / 1.5 粗略估算 token，默认 `30000` |
| `max_rounds` | 单轮用户输入内最多允许的工具调用轮数，超过后熔断，默认 `10` |

也可以直接使用其他兼容 OpenAI 协议的厂商，替换以上三项即可。

### 3. 启动 Agent

```bash
python agent.py
```

启动后会显示当前阶段：

```text
命令行对话 Agent（输入 exit 或 quit 退出）

[当前阶段：需求] >
```

空输入会被忽略；输入 `exit`、`quit`，或发送 `Ctrl+C` / `Ctrl+D` 可退出。

## 工件驱动的研发流程

Agent 不保存独立的流程状态变量，而是在每轮用户输入前调用 `detect_stage()` 扫描 `workspace`。判断规则如下：

| 当前阶段 | 判定条件 |
| --- | --- |
| 需求 | 根目录中没有 `*.prd.md` |
| 原型 | 已有 `*.prd.md`，但没有 `*.design.html` |
| 架构 | 已有 HTML 原型，但没有 `*.arch.md` |
| 实现规划 | 已有架构方案，但没有 `*.plan.md` |
| 编码 | 已有实现计划，且 `workspace/src/` 中没有文件 |
| 全链路完成 | `workspace/src/` 中至少有一个文件 |

同一需求的工件应使用相同名称，例如：

```text
workspace/
├── 用户登录.prd.md
├── 用户登录.design.html
├── 用户登录.arch.md
├── 用户登录.plan.md
└── src/
```

阶段检测只检查工件是否存在，不校验文档内容或确认状态。新增、删除工件后，变化会在下一轮对话前生效。`workspace` 不存在时会被视为空目录，可提前手动创建：

```bash
mkdir -p workspace/src
```

每轮实际发送的系统提示词由以下部分组成：

1. `prompts/system.md` 中的基础提示词。
2. `workspace/memory.md` 中的长期记忆（文件存在且非空时）。
3. `stages.py` 中当前阶段对应的指令。
4. `skills/` 下各 skill 的索引（仅 `name` 和 `description`）。

## Skill 按需加载

skill 放在 `skills/<目录>/skill.md`，文件开头用 YAML frontmatter 声明 `name` 和 `description`：

```markdown
---
name: 需求规范
description: 编写需求文档（PRD）的团队规范
---

# 需求规范正文
...
```

加载分三层：

1. **索引**：启动时 `skills_loader.scan_skills()` 只解析 frontmatter，`build_skill_index()` 把名称和简介拼进系统提示词，正文不进入上下文。
2. **正文**：模型判断需要时调用 `load_skill(name)`，才读取该 skill 的正文。
3. **资源**：skill 正文引用的模板、示例等文件，通过 `read_skill_resource(skill_name, resource_path)` 按需读取；路径被限制在对应 skill 目录内，越界会被拒绝。

格式错误的 skill 会被跳过，不影响其他 skill 和 Agent 启动；`skills/` 不存在时索引为空。

## 项目结构

```text
mini_agent_kimi/
├── agent.py               # 配置加载、模型客户端、REPL 入口
├── loop.py                # 单轮对话与消息历史更新
├── compaction.py          # token 估算与中间段历史压缩
├── stages.py              # 阶段定义、工件扫描、动态提示词组装
├── skills_loader.py       # skill 扫描、frontmatter 解析、正文与资源读取
├── tools.py               # 工具 schema、实现与权限边界
├── config.example.yaml    # 配置模板
├── config.yaml            # 本地配置
└── prompts/
    ├── system.md          # 基础系统提示词
    ├── prompts_v1.md      # 第一版实现需求
    └── prompts_v2.md      # 第二版工作流需求
```

各模块职责：

- `agent.py`：读取配置和系统提示词，初始化 OpenAI 兼容客户端，处理终端输入输出。
- `loop.py`：将用户输入和模型回答依次加入历史；发送前触发历史压缩，模型调用失败时移除本轮用户输入，便于重试。
- `compaction.py`：估算历史 token 数，调用模型生成中间段摘要，并保留 system 消息和最近 6 条消息原文。
- `stages.py`：按工件依赖顺序检测阶段，读取 `workspace/memory.md` 长期记忆，并生成当前阶段的系统提示词。
- `skills_loader.py`：扫描 `skills/` 下的 `skill.md`，生成 skill 索引，按需加载正文和 skill 目录内的资源文件。
- `tools.py`：定义 OpenAI tool calling schema，实现 `read_file`、`write_file`、`run_command`、`load_skill`、`read_skill_resource`，并强制 workspace 路径边界、skill 目录边界与命令白名单。

## 对话历史与错误处理

对话历史只保存在当前进程的内存中，退出程序后不会保留；需要跨会话保留的关键决策、当前状态和待办由模型追加写入 `workspace/memory.md`，下次启动时自动载入。每轮请求都会发送当前完整历史；发送前按字符数 / 1.5 粗略估算 token 数，超过 `compact_threshold` 时，将最近 6 条消息之前的中间段压缩为摘要。system 消息和最近 6 条非 system 消息始终保留原文，摘要放在它们中间，压缩前后各打印一行 token 数。没有足够的中间段时不会强行压缩。

配置缺失、配置格式错误或依赖未安装时，程序会输出启动失败原因。模型请求失败时，程序会提示检查配置、网络和账户额度，然后继续接受输入。

## 当前实现边界

当前代码实现了文本对话、按需历史压缩、阶段提示词注入、基础工具调用（`read_file`、`write_file`、`run_command`）、skill 三层按需加载（`load_skill`、`read_skill_resource`）以及 `workspace/memory.md` 长期记忆的启动载入与每轮注入。记忆的追加式维护由模型按 `prompts/system.md` 中的行为准则通过 `read_file` / `write_file` 完成，代码层不强制写入格式。

单轮用户输入对应一个内层工具循环：模型带工具清单（`tool_choice="auto"`）自行决定是否调用工具；没有工具调用即视为任务完成并返回回答。每次工具调用会打印 `[第 N 轮] 工具名(参数)` 轨迹，结果写回历史后继续循环。单轮最多循环 `max_rounds` 轮（默认 10），撞线时熔断、回滚本轮历史并向用户说明原因；工具失败会以错误文本返回给模型，不会打断 REPL。历史压缩时会把最近窗口边界前移，避免把 `tool` 消息与其前置 `assistant(tool_calls)` 拆开。

## 自定义

- 修改 `prompts/system.md`：调整基础角色和行为准则。
- 修改 `stages.py` 中的 `Stage` 定义：调整各阶段名称和指令。
- 修改 `detect_stage()`：调整工件命名规则或阶段推进条件。
- 修改 `config.yaml`：切换模型厂商或模型版本，或通过 `compact_threshold` 调整历史压缩阈值。
