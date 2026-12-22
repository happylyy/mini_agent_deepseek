"""工具系统：OpenAI tool calling 的 schema 与本地实现。

设计思想：
1. 模型只负责提出工具调用，真正的权限边界在代码里卡死：所有文件路径都经过
   _safe_path 校验，任何越出 workspace 的路径（包括 ../ 和指向外部的符号链接）
   都会被拒绝。
2. run_command 只接受白名单命令，且白名单命令全部用纯 Python 实现，不调用
   subprocess/os.system，避免不同操作系统命令行为不一致，也避免任意命令执行。
3. 工具执行失败时返回可读的错误文本，而不是让异常打断 REPL；模型可以根据错误
   信息修正参数或向用户说明原因。
4. skill 按需加载：load_skill 读取 skill 正文，read_skill_resource 读取 skill
   目录内的资源文件；资源路径同样限制在对应 skill 目录内。
"""

from __future__ import annotations

import json
import os
import platform
from collections.abc import Callable
from pathlib import Path
from typing import Any

from skills_loader import SkillError, load_skill, read_skill_resource
from stages import WORKSPACE_DIR


class ToolError(Exception):
    """工具执行失败时抛出的可预期错误，由 execute_tool 转成文本返回给模型。"""


ALLOWED_COMMANDS = ("ls", "python-version")


def _safe_path(path: str, workspace: Path | None = None) -> Path:
    """把模型提供的路径限制在 workspace 内，越界直接拒绝。

    使用 resolve() 而不是简单的字符串前缀判断，是为了同时处理 ../、绝对路径
    以及指向 workspace 外部的符号链接。
    """
    if not isinstance(path, str) or not path.strip():
        raise ToolError("路径不能为空。")

    workspace_root = (workspace or WORKSPACE_DIR).resolve()
    # 绝对路径会覆盖 workspace 前缀，因此统一拼接后再 resolve，最后做包含判断。
    candidate = (workspace_root / path).resolve()
    if candidate != workspace_root and workspace_root not in candidate.parents:
        raise ToolError(f"路径越出 workspace，已拒绝：{path}")
    return candidate


def read_file(path: str) -> str:
    """读取 workspace 内的 UTF-8 文本文件。"""
    target = _safe_path(path)
    if not target.exists():
        raise ToolError(f"文件不存在：{path}")
    if not target.is_file():
        raise ToolError(f"不是文件：{path}")
    try:
        return target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError(f"文件不是 UTF-8 文本：{path}") from exc
    except OSError as exc:
        raise ToolError(f"读取文件失败：{exc}") from exc


def write_file(path: str, content: str) -> str:
    """把文本写入 workspace 内的文件，必要时创建父目录。"""
    if not isinstance(content, str):
        raise ToolError("content 必须是字符串。")

    target = _safe_path(path)
    workspace_root = WORKSPACE_DIR.resolve()
    if target == workspace_root:
        raise ToolError("不能把 workspace 目录本身当作文件写入。")
    try:
        # 父目录也必须在 workspace 内；_safe_path 已经对完整路径做过校验。
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise ToolError(f"写入文件失败：{exc}") from exc
    return f"已写入 {path}（{len(content)} 个字符）。"


def _list_directory(path: str) -> str:
    """用 os.listdir 列出 workspace 内的目录，不依赖平台命令。"""
    target = _safe_path(path)
    if not target.exists():
        raise ToolError(f"目录不存在：{path}")
    if not target.is_dir():
        raise ToolError(f"不是目录：{path}")
    try:
        entries = sorted(os.listdir(target))
    except OSError as exc:
        raise ToolError(f"列目录失败：{exc}") from exc

    if not entries:
        return "（空目录）"

    lines: list[str] = []
    for entry in entries:
        full_path = target / entry
        # 目录加 / 后缀，方便模型区分文件和目录。
        suffix = "/" if full_path.is_dir() else ""
        lines.append(f"{entry}{suffix}")
    return "\n".join(lines)


def run_command(command: str, path: str = ".") -> str:
    """执行白名单内的只读命令；所有命令都用纯 Python 实现。"""
    if command == "ls":
        return _list_directory(path)
    if command == "python-version":
        return platform.python_version()
    raise ToolError(
        f"命令 {command!r} 不在白名单中。允许的命令：{', '.join(ALLOWED_COMMANDS)}。"
    )


def load_skill_tool(name: str) -> str:
    """第二层 skill 加载：模型判断需要时，才把 skill 正文载入上下文。"""
    try:
        return load_skill(name)
    except SkillError as exc:
        raise ToolError(str(exc)) from exc


def read_skill_resource_tool(skill_name: str, resource_path: str) -> str:
    """第三层 skill 加载：读取 skill 目录内的模板或示例文件。"""
    try:
        return read_skill_resource(skill_name, resource_path)
    except SkillError as exc:
        raise ToolError(str(exc)) from exc


TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取 workspace 内的 UTF-8 文本文件。路径必须位于 workspace 内，越界路径会被拒绝。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "相对 workspace 的文件路径，例如 '需求.prd.md' 或 'src/main.py'。",
                    }
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "把文本写入 workspace 内的文件，必要时自动创建父目录。路径必须位于 workspace 内。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "相对 workspace 的文件路径，例如 '需求.prd.md' 或 'src/main.py'。",
                    },
                    "content": {
                        "type": "string",
                        "description": "要写入的完整文本内容。",
                    },
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "运行白名单内的只读命令：ls 列出 workspace 内目录，python-version 返回当前 Python 版本。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "enum": list(ALLOWED_COMMANDS),
                        "description": "白名单命令名。",
                    },
                    "path": {
                        "type": "string",
                        "description": "仅 ls 使用：相对 workspace 的目录路径，默认 '.'。",
                    },
                },
                "required": ["command"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_skill",
            "description": (
                "按名称加载 skill 正文。系统提示词中只有 skill 索引（名称和简介），"
                "当当前任务需要某个 skill 的规范时调用本工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "skill 索引中的名称，例如 '需求规范'。",
                    }
                },
                "required": ["name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_skill_resource",
            "description": (
                "读取某个 skill 目录内的模板、示例等资源文件。"
                "路径必须位于该 skill 目录内，越界路径会被拒绝。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "skill_name": {
                        "type": "string",
                        "description": "skill 索引中的名称。",
                    },
                    "resource_path": {
                        "type": "string",
                        "description": "相对该 skill 目录的资源路径，例如 'templates/prd.md'。",
                    },
                },
                "required": ["skill_name", "resource_path"],
                "additionalProperties": False,
            },
        },
    },
]


TOOL_HANDLERS: dict[str, Callable[..., str]] = {
    "read_file": read_file,
    "write_file": write_file,
    "run_command": run_command,
    "load_skill": load_skill_tool,
    "read_skill_resource": read_skill_resource_tool,
}


def execute_tool(name: str, arguments: str | dict[str, Any] | None = None) -> str:
    """按名称执行工具，并把参数解析错误、权限拒绝等统一转成文本结果。"""
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return f"错误：未知工具 {name!r}。可用工具：{', '.join(TOOL_HANDLERS)}。"

    try:
        if arguments is None:
            parsed: Any = {}
        elif isinstance(arguments, str):
            parsed = json.loads(arguments) if arguments.strip() else {}
        elif isinstance(arguments, dict):
            parsed = arguments
        else:
            raise ToolError("工具参数必须是 JSON 对象。")

        if not isinstance(parsed, dict):
            raise ToolError("工具参数必须是 JSON 对象。")

        return handler(**parsed)
    except ToolError as exc:
        return f"错误：{exc}"
    except json.JSONDecodeError as exc:
        return f"错误：工具参数不是合法 JSON：{exc}"
    except TypeError as exc:
        return f"错误：工具参数不匹配：{exc}"
    except Exception as exc:
        # 兜底：工具异常不应打断 REPL，模型可以读取错误信息后决定下一步。
        return f"错误：工具执行失败：{exc}"


def execute_tool_call(tool_call: dict[str, Any]) -> str:
    """执行 OpenAI 返回的单个 tool_call 字典。"""
    if not isinstance(tool_call, dict):
        return "错误：tool_call 必须是字典。"
    function = tool_call.get("function")
    if not isinstance(function, dict):
        return "错误：tool_call 缺少 function 字段。"
    name = function.get("name")
    if not isinstance(name, str) or not name:
        return "错误：tool_call 缺少工具名称。"
    return execute_tool(name, function.get("arguments", "{}"))
