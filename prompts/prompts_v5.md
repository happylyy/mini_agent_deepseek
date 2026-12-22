我现有的代码是一个命令行对话 Agent（外层 REPL + stages.py 阶段闸门 + compaction.py 历史压缩+tools.py工具调用）。
请在不改变现有结构的前提下，增加skill 按需加载：

【新增功能】新增 skills_loader.py：skill 三层加载

- 第一层：启动时只扫描 skills/ 下每个 skill 目录里 skill.md 的 frontmatter
  （name + description），把索引拼进系统提示词——全文一个字都不进上下文
- 第二层：load_skill 工具——模型判断需要时调用，才载入该 skill 的正文
- 第三层：read_skill_resource 工具——skill 里引用的模板/示例文件，用到才读

【代码风格】

- 保持原有 REPL 循环结构不变，注释解释设计意图。
- 每个文件开头写 docstring，说明这个文件的职责和设计思想
- 关键行写注释，解释"为什么这么做"，而不只是"做了什么"
