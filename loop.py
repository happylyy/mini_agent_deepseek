"""单轮对话的内层工具循环。

本文件不处理终端输入输出，也不依赖具体 SDK；模型调用由外层以函数形式注入，
因此可以独立验证消息历史。每轮发送前按需压缩较早历史，再把当前完整消息列表交给模型。

设计思想：
1. 一次用户输入对应一个内层循环：模型可以连续多轮调用工具，直到它不再点工具，
   此时它的文本回答就是本轮任务的最终结果。
2. 工具执行失败不终止会话：异常被转成可读文本写回历史，让模型有机会修正参数
   重试或换一种做法。
3. 内层循环有 max_rounds 上限，防止模型失控空转；撞线时熔断并回滚本轮历史，
   由外层向用户说明原因。
"""

from collections.abc import Callable
from typing import Any

from compaction import DEFAULT_COMPACT_THRESHOLD, compact_history
from tools import execute_tool_call


Message = dict[str, Any]
ModelResponse = str | dict[str, Any]
ModelCaller = Callable[[list[Message]], ModelResponse]
TextModelCaller = Callable[[list[Message]], str]

# 限制单轮对话内的工具调用轮数，避免模型反复调用工具导致死循环。
MAX_TOOL_ROUNDS = 10
# 终端展示工具结果时截断过长内容，避免大段文件内容刷屏；完整结果仍写入历史。
TRACE_RESULT_MAX_CHARS = 200


class MaxRoundsExceeded(RuntimeError):
    """单轮对话内工具调用轮数达到上限时抛出，由外层熔断并提示用户。"""


def _format_tool_trace(round_index: int, tool_call: dict[str, Any], result: str) -> str:
    """把一次工具调用格式化成可读轨迹，便于在终端确认模型调用了什么、得到什么。"""
    function = tool_call.get("function") or {}
    name = function.get("name", "?")
    arguments = function.get("arguments", "{}")
    if len(result) > TRACE_RESULT_MAX_CHARS:
        preview = f"{result[:TRACE_RESULT_MAX_CHARS]}...（共 {len(result)} 字符）"
    else:
        preview = result
    # 轮次编号让用户能直观看到模型在内层循环里转了几圈。
    return f"[第 {round_index} 轮] {name}({arguments})\n[工具结果] {preview}"


def _run_tool_safely(tool_call: dict[str, Any]) -> str:
    """执行单个工具调用；任何异常都转成文本，保证会话不会因工具失败而中断。"""
    try:
        return execute_tool_call(tool_call)
    except Exception as exc:
        # execute_tool_call 内部已处理常见错误，这里兜底防止意外异常逃出内层循环。
        return f"错误：工具执行失败：{exc}"


def _text_only(call_model: ModelCaller) -> TextModelCaller:
    """把可能返回工具调用的模型函数包装成只取文本的版本，供历史压缩使用。"""
    def wrapper(history: list[Message]) -> str:
        result = call_model(history)
        if isinstance(result, str):
            return result
        return result.get("content") or ""

    return wrapper


def run_turn(
    user_input: str,
    messages: list[Message],
    call_model: ModelCaller,
    compact_threshold: int = DEFAULT_COMPACT_THRESHOLD,
    compact_model: TextModelCaller | None = None,
    max_rounds: int = MAX_TOOL_ROUNDS,
) -> str:
    """处理一轮对话，成功时按 user、assistant（及工具消息）的顺序扩展历史。"""
    if max_rounds <= 0:
        raise ValueError("max_rounds 必须是正整数。")

    # 记录本轮开始前的位置，失败或熔断时整体回滚，避免留下半截工具调用历史。
    history_start = len(messages)
    # 【感知】将用户输入纳入完整对话历史。
    messages.append({"role": "user", "content": user_input})
    try:
        # 【规划】发送前只压缩较早的中间段，system 和最近 6 条消息仍保留原文。
        # 压缩请求不携带工具，避免摘要模型返回工具调用而不是摘要文本。
        compact_history(messages, compact_model or _text_only(call_model), compact_threshold)
        # 打印压缩后的实际提示词，便于确认模型本轮看到的上下文。
        print(f'本轮对话的提示词：\n {messages}')

        # 内层工具循环：每圈把完整历史发给模型，由模型决定是否继续调用工具。
        for round_index in range(1, max_rounds + 1):
            # 【规划 + 执行】仍传入同一个完整列表，压缩结果会随历史保存到下一轮。
            response = call_model(messages)
            if isinstance(response, str):
                # 兼容只返回文本的模型函数，保持原有调用方式可用。
                messages.append({"role": "assistant", "content": response})
                return response

            assistant_message = dict(response)
            assistant_message.setdefault("role", "assistant")
            tool_calls = assistant_message.get("tool_calls") or []
            messages.append(assistant_message)

            if not tool_calls:
                # 模型没有点工具，说明它认为任务已完成，文本回答就是最终结果。
                return assistant_message.get("content") or ""

            # 【执行】逐个执行工具，并把结果作为 tool 消息写回历史。
            # 每个 tool_call 都必须有对应的 tool 消息，否则下一次请求会被协议拒绝。
            for tool_call in tool_calls:
                result = _run_tool_safely(tool_call)
                # 在终端标识出工具调用轨迹：轮次、调用名、参数和结果摘要。
                print(_format_tool_trace(round_index, tool_call, result))
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.get("id", ""),
                        "content": result,
                    }
                )

        # 撞线熔断：说明原因并回滚本轮历史，避免把半截工具调用留在上下文里。
        raise MaxRoundsExceeded(
            f"工具调用达到上限 {max_rounds} 轮，已熔断本轮对话。"
            "可能是模型在重复调用工具或任务过于复杂，请拆分问题后重试。"
        )
    except Exception:
        # 未得到回答的输入不留在历史中，避免用户重试时重复发送同一条消息；
        # 同时清掉本轮已写入的 assistant/tool 消息，保持历史处于一致状态。
        del messages[history_start:]
        raise
