"""Skill 三层按需加载。

设计思想：
1. 启动时只读取每个 skill 的 frontmatter（name + description），把索引拼进系统
   提示词；skill 正文不进入上下文，避免常驻 token 被大量规范文档占满。
2. 模型判断当前任务需要某个 skill 时，再通过 load_skill 工具加载正文。
3. skill 正文里引用的模板、示例等资源，通过 read_skill_resource 工具按需读取，
   并且路径被限制在对应 skill 目录内，防止越界访问项目其他文件。

本模块只负责 skill 的发现、解析和读取，不依赖 tools.py，避免循环导入；
工具层负责把 SkillError 转成模型可读的错误文本。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


BASE_DIR = Path(__file__).resolve().parent
SKILLS_DIR = BASE_DIR / "skills"
SKILL_FILE_NAME = "skill.md"


class SkillError(Exception):
    """skill 解析或读取失败时抛出的可预期错误。"""


@dataclass(frozen=True)
class Skill:
    """一个 skill 的元数据；正文只在 load_skill 时读取。"""

    name: str
    description: str
    directory: Path
    skill_file: Path


def _split_frontmatter(text: str) -> tuple[str, str]:
    """把 skill.md 拆成 frontmatter 文本和正文，正文不参与启动扫描。"""
    # 兼容带 BOM 的 UTF-8 文件，避免第一行 --- 因 BOM 无法识别。
    if text.startswith("\ufeff"):
        text = text[1:]

    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise SkillError("skill.md 缺少 frontmatter（文件必须以 --- 开头）。")

    end_index: int | None = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end_index = index
            break
    if end_index is None:
        raise SkillError("skill.md 的 frontmatter 缺少结束标记 ---。")

    frontmatter = "".join(lines[1:end_index])
    body = "".join(lines[end_index + 1 :])
    return frontmatter, body


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """解析 skill.md 的 YAML frontmatter，返回元数据字典和正文。"""
    frontmatter_text, body = _split_frontmatter(text)
    try:
        data = yaml.safe_load(frontmatter_text) or {}
    except yaml.YAMLError as exc:
        raise SkillError(f"frontmatter 不是合法 YAML：{exc}") from exc

    if not isinstance(data, dict):
        raise SkillError("frontmatter 必须是键值映射。")
    return data, body


def scan_skills(skills_dir: Path | None = None) -> list[Skill]:
    """扫描 skills/ 下每个子目录的 skill.md，只保留 name 和 description。

    单个 skill 格式错误时跳过它，而不是让整个 Agent 启动失败；这样新增一个
    写坏的 skill 不会影响其他 skill 和主流程。
    """
    # 默认目录在调用时解析，便于测试时替换 SKILLS_DIR 而不必改函数签名。
    skills_dir = skills_dir or SKILLS_DIR
    if not skills_dir.is_dir():
        return []

    try:
        directories = sorted(skills_dir.iterdir(), key=lambda path: path.name)
    except OSError:
        return []

    skills: list[Skill] = []
    for directory in directories:
        if not directory.is_dir():
            continue

        skill_file = directory / SKILL_FILE_NAME
        if not skill_file.is_file():
            continue

        try:
            text = skill_file.read_text(encoding="utf-8")
            data, _ = parse_frontmatter(text)
        except (OSError, UnicodeError, SkillError):
            continue

        name = data.get("name")
        description = data.get("description")
        if not isinstance(name, str) or not name.strip():
            continue
        if not isinstance(description, str) or not description.strip():
            continue

        skills.append(
            Skill(
                name=name.strip(),
                description=description.strip(),
                directory=directory,
                skill_file=skill_file,
            )
        )
    return skills


def build_skill_index(skills: list[Skill]) -> str:
    """把 skill 索引拼成系统提示词片段；没有 skill 时返回空字符串。"""
    if not skills:
        return ""

    lines = [
        "## 可用 Skill 索引",
        "",
        "以下只列出 skill 的名称和简介，正文尚未加载。需要某个 skill 时，"
        "调用 `load_skill` 工具按名称加载正文；skill 中引用的模板或示例文件，"
        "调用 `read_skill_resource` 工具按需读取。",
        "",
    ]
    for skill in skills:
        # 索引要尽量短，把多行 description 压成一行，避免占用过多常驻上下文。
        description = " ".join(skill.description.split())
        lines.append(f"- `{skill.name}`：{description}")
    return "\n".join(lines)


def find_skill(name: str, skills_dir: Path | None = None) -> Skill:
    """按 frontmatter 中的 name 查找 skill，找不到时给出可用名称。"""
    if not isinstance(name, str) or not name.strip():
        raise SkillError("skill 名称不能为空。")

    target = name.strip()
    skills = scan_skills(skills_dir)
    for skill in skills:
        if skill.name == target:
            return skill

    available = ", ".join(skill.name for skill in skills) or "（无）"
    raise SkillError(f"未找到 skill：{target}。可用 skill：{available}。")


def load_skill(name: str, skills_dir: Path | None = None) -> str:
    """第二层加载：按名称读取 skill 正文，frontmatter 不重复返回给模型。"""
    skill = find_skill(name, skills_dir)
    try:
        text = skill.skill_file.read_text(encoding="utf-8")
        _, body = parse_frontmatter(text)
    except (OSError, UnicodeError, SkillError) as exc:
        raise SkillError(f"读取 skill {skill.name} 失败：{exc}") from exc

    body = body.strip()
    if not body:
        raise SkillError(f"skill {skill.name} 的正文为空。")
    return body


def read_skill_resource(
    skill_name: str,
    resource_path: str,
    skills_dir: Path | None = None,
) -> str:
    """第三层加载：读取 skill 目录内的模板、示例等资源文件。

    路径校验与 tools._safe_path 思路一致：先拼接再 resolve，最后判断是否仍在
    skill 目录内，从而同时挡住 ../、绝对路径和指向外部的符号链接。
    """
    skill = find_skill(skill_name, skills_dir)
    if not isinstance(resource_path, str) or not resource_path.strip():
        raise SkillError("资源路径不能为空。")

    skill_root = skill.directory.resolve()
    candidate = (skill_root / resource_path).resolve()
    if candidate != skill_root and skill_root not in candidate.parents:
        raise SkillError(f"资源路径越出 skill 目录，已拒绝：{resource_path}")
    if candidate == skill_root:
        raise SkillError("资源路径必须指向 skill 目录内的文件。")
    if not candidate.exists():
        raise SkillError(f"资源不存在：{resource_path}")
    if not candidate.is_file():
        raise SkillError(f"不是文件：{resource_path}")

    try:
        return candidate.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise SkillError(f"资源不是 UTF-8 文本：{resource_path}") from exc
    except OSError as exc:
        raise SkillError(f"读取资源失败：{exc}") from exc
