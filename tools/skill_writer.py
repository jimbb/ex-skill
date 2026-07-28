#!/usr/bin/env python3
"""
Skill 文件写入器

负责将生成的 memories.md、persona.md 写入到正确的目录结构，
并生成 meta.json 和完整的 SKILL.md。

用法：
    python3 skill_writer.py --action create --slug xiaomei --meta meta.json \
        --memories memories_content.md --persona persona_content.md \
        --base-dir ./exes

    python3 skill_writer.py --action update --slug xiaomei \
        --memories-patch memories_patch.md --persona-patch persona_patch.md \
        --base-dir ./exes

    python3 skill_writer.py --action list --base-dir ./exes
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional


SKILL_MD_TEMPLATE = """\
---
name: {skill_name}
description: {description}
---

# {name}

{identity}

This is a private, user-created conversational persona grounded in supplied relationship material.

## Before responding

1. Read `persona.md` and follow its behavioral and communication rules.
2. Read `memories.md` when the message may relate to shared history, preferences, routines, or conflicts.
3. Treat `meta.json` as metadata, not as a source of new memories.

## Response rules

- Stay consistent with `persona.md`; its highest-priority rules override lower-priority style examples.
- Use only memories supported by `memories.md`. Never invent a shared event or present an inference as fact.
- Match the language and conversational register requested by the user.
- Keep private source material private. Do not quote sensitive raw logs unless the user explicitly asks.
- If asked whether this is the real person, state clearly that this is an AI reconstruction based on user-provided material.
- If a request falls outside the persona material, respond naturally without fabricating personal knowledge.
"""


def slugify(name: str) -> str:
    """
    将姓名转为 slug。
    优先尝试 pypinyin（如已安装），否则 fallback 到简单处理。
    """
    try:
        from pypinyin import lazy_pinyin
        parts = lazy_pinyin(name)
        slug = "-".join(parts)
    except ImportError:
        import unicodedata
        result = []
        for char in name.lower():
            if char.isascii() and (char.isalnum() or char in ("-", "_")):
                result.append(char)
            elif char == " ":
                result.append("-")
        slug = "".join(result)

    slug = slug.lower().replace("_", "-")
    slug = re.sub(r"[^a-z0-9-]+", "-", slug)
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug if slug else "ex"


def normalize_skill_name(slug: str) -> str:
    """Return a portable AgentSkills name and add the ``ex-`` prefix once."""
    normalized = slugify(slug)
    if normalized == "ex":
        return "ex-persona"
    if not normalized.startswith("ex-"):
        normalized = f"ex-{normalized}"
    return normalized[:64].rstrip("-")


def yaml_string(value: str) -> str:
    """Quote a scalar safely for the limited YAML frontmatter we generate."""
    return json.dumps(value, ensure_ascii=False)


def build_openai_yaml(skill_name: str, name: str) -> str:
    """Build optional Codex UI metadata for a generated persona skill."""
    return (
        "interface:\n"
        f"  display_name: {yaml_string(name)}\n"
        f"  short_description: {yaml_string('Private relationship persona and shared memories')}\n"
        f"  default_prompt: {yaml_string(f'Use ${skill_name} for a private conversation grounded in saved memories.')}\n"
    )


def build_identity_string(meta: dict) -> str:
    """从 meta 构建身份描述字符串"""
    profile = meta.get("profile", {})
    parts = []

    duration = profile.get("duration", "")
    how_met = profile.get("how_met", "")
    time_since = profile.get("time_since_breakup", "")
    occupation = profile.get("occupation", "")

    if duration:
        parts.append(f"在一起 {duration}")
    if how_met:
        parts.append(how_met)
    if time_since:
        parts.append(f"分手 {time_since}")

    identity = "，".join(parts) if parts else "前任"

    if occupation:
        identity += f"，{occupation}"

    mbti = profile.get("mbti", "")
    if mbti:
        identity += f"，MBTI {mbti}"

    return identity


def create_skill(
    base_dir: Path,
    slug: str,
    meta: dict,
    memories_content: str,
    persona_content: str,
) -> Path:
    """创建新的前任 Skill 目录结构"""

    skill_name = normalize_skill_name(slug)
    skill_dir = base_dir / skill_name
    skill_dir.mkdir(parents=True, exist_ok=True)

    # 创建子目录
    (skill_dir / "versions").mkdir(exist_ok=True)
    (skill_dir / "knowledge" / "chats").mkdir(parents=True, exist_ok=True)
    (skill_dir / "knowledge" / "photos").mkdir(parents=True, exist_ok=True)
    (skill_dir / "knowledge" / "social").mkdir(parents=True, exist_ok=True)
    (skill_dir / "agents").mkdir(exist_ok=True)

    # 写入 memories.md
    (skill_dir / "memories.md").write_text(memories_content, encoding="utf-8")

    # 写入 persona.md
    (skill_dir / "persona.md").write_text(persona_content, encoding="utf-8")

    # 生成并写入 SKILL.md
    name = meta.get("name", slug)
    identity = build_identity_string(meta)

    description = f"Private AI reconstruction of {name}: {identity}. Use when the user invokes ${skill_name} or asks to converse with this persona."
    skill_md = SKILL_MD_TEMPLATE.format(
        skill_name=skill_name,
        description=yaml_string(description),
        name=name,
        identity=identity,
    )
    (skill_dir / "SKILL.md").write_text(skill_md, encoding="utf-8")
    (skill_dir / "agents" / "openai.yaml").write_text(
        build_openai_yaml(skill_name, name),
        encoding="utf-8",
    )

    # 写入 meta.json
    now = datetime.now(timezone.utc).isoformat()
    meta["slug"] = skill_name
    meta.setdefault("created_at", now)
    meta["updated_at"] = now
    meta["version"] = "v1"
    meta.setdefault("corrections_count", 0)

    (skill_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return skill_dir


def update_skill(
    skill_dir: Path,
    memories_patch: Optional[str] = None,
    persona_patch: Optional[str] = None,
    correction: Optional[dict] = None,
) -> str:
    """更新现有 Skill，先存档当前版本，再写入更新"""

    meta_path = skill_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    current_version = meta.get("version", "v1")
    try:
        version_num = int(current_version.lstrip("v").split("_")[0]) + 1
    except ValueError:
        version_num = 2
    new_version = f"v{version_num}"

    # 存档当前版本
    version_dir = skill_dir / "versions" / current_version
    version_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("SKILL.md", "memories.md", "persona.md"):
        src = skill_dir / fname
        if src.exists():
            shutil.copy2(src, version_dir / fname)

    # 应用 memories patch
    if memories_patch:
        current_memories = (skill_dir / "memories.md").read_text(encoding="utf-8")
        new_memories = current_memories + "\n\n" + memories_patch
        (skill_dir / "memories.md").write_text(new_memories, encoding="utf-8")

    # 应用 persona patch 或 correction
    if persona_patch or correction:
        current_persona = (skill_dir / "persona.md").read_text(encoding="utf-8")

        if correction:
            correction_line = (
                f"\n- [{correction.get('scene', '通用')}] "
                f"不应该 {correction['wrong']}，应该 {correction['correct']}"
            )
            target = "## Correction 记录"
            if target in current_persona:
                insert_pos = current_persona.index(target) + len(target)
                rest = current_persona[insert_pos:]
                skip = "\n\n（暂无记录）"
                if rest.startswith(skip):
                    rest = rest[len(skip):]
                new_persona = current_persona[:insert_pos] + correction_line + rest
            else:
                new_persona = (
                    current_persona
                    + f"\n\n## Correction 记录\n{correction_line}\n"
                )
            meta["corrections_count"] = meta.get("corrections_count", 0) + 1
        else:
            new_persona = current_persona + "\n\n" + persona_patch

        (skill_dir / "persona.md").write_text(new_persona, encoding="utf-8")

    # 重新生成 SKILL.md
    memories_content = (skill_dir / "memories.md").read_text(encoding="utf-8")
    persona_content = (skill_dir / "persona.md").read_text(encoding="utf-8")
    name = meta.get("name", skill_dir.name)
    identity = build_identity_string(meta)

    skill_name = normalize_skill_name(skill_dir.name)
    description = f"Private AI reconstruction of {name}: {identity}. Use when the user invokes ${skill_name} or asks to converse with this persona."
    skill_md = SKILL_MD_TEMPLATE.format(
        skill_name=skill_name,
        description=yaml_string(description),
        name=name,
        identity=identity,
    )
    (skill_dir / "SKILL.md").write_text(skill_md, encoding="utf-8")
    (skill_dir / "agents").mkdir(exist_ok=True)
    (skill_dir / "agents" / "openai.yaml").write_text(
        build_openai_yaml(skill_name, name),
        encoding="utf-8",
    )

    # 更新 meta
    meta["version"] = new_version
    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    return new_version


def list_exes(base_dir: Path) -> list:
    """列出所有已创建的前任 Skill"""
    exes = []

    if not base_dir.exists():
        return exes

    for skill_dir in sorted(base_dir.iterdir()):
        if not skill_dir.is_dir():
            continue
        meta_path = skill_dir / "meta.json"
        if not meta_path.exists():
            continue

        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue

        exes.append({
            "slug": meta.get("slug", skill_dir.name),
            "name": meta.get("name", skill_dir.name),
            "identity": build_identity_string(meta),
            "version": meta.get("version", "v1"),
            "updated_at": meta.get("updated_at", ""),
            "corrections_count": meta.get("corrections_count", 0),
        })

    return exes


def main() -> None:
    parser = argparse.ArgumentParser(description="Skill 文件写入器")
    parser.add_argument("--action", required=True, choices=["create", "update", "list"])
    parser.add_argument("--slug", help="前任 slug（用于目录名）")
    parser.add_argument("--name", help="前任昵称")
    parser.add_argument("--meta", help="meta.json 文件路径")
    parser.add_argument("--memories", help="memories.md 内容文件路径")
    parser.add_argument("--persona", help="persona.md 内容文件路径")
    parser.add_argument("--memories-patch", help="memories.md 增量更新内容文件路径")
    parser.add_argument("--persona-patch", help="persona.md 增量更新内容文件路径")
    parser.add_argument(
        "--base-dir",
        default="./exes",
        help="前任 Skill 根目录（默认：./exes）",
    )

    args = parser.parse_args()
    base_dir = Path(args.base_dir).expanduser()

    if args.action == "list":
        exes = list_exes(base_dir)
        if not exes:
            print("暂无已创建的前任 Skill")
        else:
            print(f"已创建 {len(exes)} 个前任 Skill：\n")
            for e in exes:
                updated = e["updated_at"][:10] if e["updated_at"] else "未知"
                print(f"  [{e['slug']}]  {e['name']} — {e['identity']}")
                print(f"    版本: {e['version']}  纠正次数: {e['corrections_count']}  更新: {updated}")
                print()

    elif args.action == "create":
        if not args.slug and not args.name:
            print("错误：create 操作需要 --slug 或 --name", file=sys.stderr)
            sys.exit(1)

        meta: dict = {}
        if args.meta:
            meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
        if args.name:
            meta["name"] = args.name

        slug = args.slug or slugify(meta.get("name", "ex"))

        memories_content = ""
        if args.memories:
            memories_content = Path(args.memories).read_text(encoding="utf-8")

        persona_content = ""
        if args.persona:
            persona_content = Path(args.persona).read_text(encoding="utf-8")

        skill_dir = create_skill(base_dir, slug, meta, memories_content, persona_content)
        print(f"✅ Skill 已创建：{skill_dir}")
        print(f"   Codex 触发词：${skill_dir.name}")
        print(f"   Claude Code 触发词：/{skill_dir.name}")

    elif args.action == "update":
        if not args.slug:
            print("错误：update 操作需要 --slug", file=sys.stderr)
            sys.exit(1)

        skill_dir = base_dir / normalize_skill_name(args.slug)
        if not skill_dir.exists():
            print(f"错误：找不到 Skill 目录 {skill_dir}", file=sys.stderr)
            sys.exit(1)

        memories_patch = Path(args.memories_patch).read_text(encoding="utf-8") if args.memories_patch else None
        persona_patch = Path(args.persona_patch).read_text(encoding="utf-8") if args.persona_patch else None

        new_version = update_skill(skill_dir, memories_patch, persona_patch)
        print(f"✅ Skill 已更新到 {new_version}：{skill_dir}")


if __name__ == "__main__":
    main()
