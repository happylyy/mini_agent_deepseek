用 Python 帮我写一个命令行对话 Agent 的最小骨架，要求如下：

【技术栈与依赖】

- 语言：Python 3.10+
- 只允许两个第三方库：openai（调模型）、pyyaml（读配置）
- 不使用任何 Agent 框架（LangChain 等一律不用），模型调用走 OpenAI 兼容协议的
  chat.completions 接口，方便切换 DeepSeek/通义/Kimi 等不同厂商
- openai 库用 lazy import（在函数内部 import），让没装依赖的人也能读代码

【文件结构】

- agent.py：外层 REPL 循环外壳 + 调模型的函数
- loop.py：单轮对话处理（把消息发给模型，把回答收进历史）
- prompts/system.md：系统提示词单独存成文件，启动时读取，不硬编码在代码里
- config.example.yaml：配置样例（base_url / api_key / model），
  代码启动时读 config.yaml，不存在就提示用户"复制 example 并填入自己的 key"

【核心行为】

1. 启动：读 config.yaml + prompts/system.md，初始化 messages = [system 消息]
2. 外层循环：打印提示符读用户输入；输入 exit 或 quit 退出
3. 每轮：用户输入 append 到 messages，然后把【完整 messages 历史】发给模型
   ——每轮全量重发，不要滑动窗口、不要截断；
   模型的回复也 append 进历史，然后打印出来
4. 调模型失败时，给用户可操作的提示（检查配置和网络），不要甩 traceback

【代码风格】

- 每个文件开头写 docstring，说明这个文件的职责和设计思想
- 关键行写注释，解释"为什么这么做"，而不只是"做了什么"
