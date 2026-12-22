我现有的代码是一个命令行对话 Agent（外层 REPL + stages.py 阶段闸门 + compaction.py 历史压缩）。
请在不改变现有结构的前提下，增加工具系统：

【新增功能】新增 tools.py：三个工具（OpenAI tool calling 的 schema + 实现）

- read_file：读 workspace 里的文件
- write_file：写文件到 workspace
- run_command：运行白名单内的只读命令（ls 列目录、python-version）
- 权限边界必须在代码里卡死：
  所有路径经过 \_safe_path 校验，越出 workspace 的（如 ../）直接拒绝；
  run_command 只允许白名单命令，不许执行任意命令
- 白名单命令用纯 Python 实现（如 os.listdir），不要调操作系统命令
  （不同平台行为不一致）

【代码风格】

- 保持原有 REPL 循环结构不变，注释解释设计意图。
- 每个文件开头写 docstring，说明这个文件的职责和设计思想
- 关键行写注释，解释"为什么这么做"，而不只是"做了什么"
