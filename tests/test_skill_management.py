from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from tools import skill_writer
from tools import version_manager


def read_frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    _, frontmatter, _ = text.split("---", 2)
    return yaml.safe_load(frontmatter)


class SkillWriterTests(unittest.TestCase):
    def test_slug_helpers_identity_and_ui_metadata(self) -> None:
        self.assertEqual(skill_writer.slugify("Xiao_Mei 2"), "xiao-mei-2")
        self.assertEqual(skill_writer.normalize_skill_name("Xiao_Mei"), "ex-xiao-mei")
        self.assertEqual(skill_writer.normalize_skill_name("ex-xiao-mei"), "ex-xiao-mei")
        self.assertEqual(skill_writer.normalize_skill_name("***"), "ex-persona")
        self.assertEqual(skill_writer.yaml_string('A "quote"'), '"A \\"quote\\""')

        identity = skill_writer.build_identity_string(
            {
                "profile": {
                    "duration": "two years",
                    "how_met": "college friends",
                    "time_since_breakup": "one year",
                    "occupation": "designer",
                    "mbti": "ENFP",
                }
            }
        )
        self.assertIn("two years", identity)
        self.assertIn("designer", identity)
        ui_yaml = yaml.safe_load(skill_writer.build_openai_yaml("ex-xiao-mei", "Xiao Mei"))
        self.assertEqual(ui_yaml["interface"]["display_name"], "Xiao Mei")
        self.assertIn("$ex-xiao-mei", ui_yaml["interface"]["default_prompt"])

    def test_create_update_and_list_skill(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            meta = {
                "name": "Xiao Mei",
                "profile": {"duration": "two years", "occupation": "designer"},
            }
            skill_dir = skill_writer.create_skill(root, "Xiao_Mei", meta, "memory v1", "persona v1")

            self.assertEqual(skill_dir.name, "ex-xiao-mei")
            self.assertEqual(read_frontmatter(skill_dir / "SKILL.md")["name"], skill_dir.name)
            self.assertEqual(set(read_frontmatter(skill_dir / "SKILL.md")), {"name", "description"})
            self.assertTrue((skill_dir / "agents" / "openai.yaml").exists())
            self.assertTrue((skill_dir / "knowledge" / "chats").is_dir())

            version = skill_writer.update_skill(
                skill_dir,
                memories_patch="memory v2",
                persona_patch="persona v2",
            )
            self.assertEqual(version, "v2")
            self.assertIn("memory v2", (skill_dir / "memories.md").read_text(encoding="utf-8"))
            self.assertIn("persona v2", (skill_dir / "persona.md").read_text(encoding="utf-8"))
            self.assertTrue((skill_dir / "versions" / "v1" / "SKILL.md").exists())

            correction_version = skill_writer.update_skill(
                skill_dir,
                correction={"scene": "late reply", "wrong": "ignore", "correct": "ask once"},
            )
            self.assertEqual(correction_version, "v3")
            self.assertIn("应该 ask once", (skill_dir / "persona.md").read_text(encoding="utf-8"))

            listed = skill_writer.list_exes(root)
            self.assertEqual(listed[0]["slug"], "ex-xiao-mei")
            self.assertEqual(listed[0]["corrections_count"], 1)

    def test_cli_create_list_and_update(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            meta_path = root / "meta.json"
            memories_path = root / "memories.md"
            persona_path = root / "persona.md"
            patch_path = root / "patch.md"
            meta_path.write_text(json.dumps({"name": "CLI Person"}), encoding="utf-8")
            memories_path.write_text("memory", encoding="utf-8")
            persona_path.write_text("persona", encoding="utf-8")
            patch_path.write_text("new memory", encoding="utf-8")

            create_args = [
                "skill_writer.py", "--action", "create", "--slug", "CLI Person",
                "--meta", str(meta_path), "--memories", str(memories_path),
                "--persona", str(persona_path), "--base-dir", str(root / "skills"),
            ]
            with patch("sys.argv", create_args), redirect_stdout(io.StringIO()):
                skill_writer.main()

            update_args = [
                "skill_writer.py", "--action", "update", "--slug", "cli-person",
                "--memories-patch", str(patch_path), "--base-dir", str(root / "skills"),
            ]
            with patch("sys.argv", update_args), redirect_stdout(io.StringIO()):
                skill_writer.main()

            list_args = ["skill_writer.py", "--action", "list", "--base-dir", str(root / "skills")]
            output = io.StringIO()
            with patch("sys.argv", list_args), redirect_stdout(output):
                skill_writer.main()
            self.assertIn("CLI Person", output.getvalue())


class VersionManagerTests(unittest.TestCase):
    def make_skill(self, root: Path) -> Path:
        return skill_writer.create_skill(
            root,
            "Version Test",
            {"name": "Version Test"},
            "current memory",
            "current persona",
        )

    def test_backup_list_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            skill_dir = self.make_skill(root)
            backup_dir = version_manager.backup(skill_dir)
            self.assertEqual(backup_dir.name, "v1")
            self.assertTrue((backup_dir / "meta.json").exists())
            self.assertEqual(version_manager.list_versions(skill_dir)[0]["version"], "v1")

            (skill_dir / "memories.md").write_text("changed", encoding="utf-8")
            meta = json.loads((skill_dir / "meta.json").read_text(encoding="utf-8"))
            meta["version"] = "v2"
            (skill_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

            self.assertTrue(version_manager.rollback(skill_dir, "v1"))
            self.assertEqual((skill_dir / "memories.md").read_text(encoding="utf-8"), "current memory")
            restored_meta = json.loads((skill_dir / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(restored_meta["version"], "v1_restored")
            self.assertTrue((skill_dir / "versions" / "v2-before-rollback").exists())
            self.assertFalse(version_manager.rollback(skill_dir, "missing"))

    def test_cleanup_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            skill_dir = self.make_skill(root)
            versions_dir = skill_dir / "versions"
            for index in range(3):
                version_dir = versions_dir / f"v{index}"
                version_dir.mkdir()
                os.utime(version_dir, (index + 1, index + 1))

            removed = version_manager.cleanup_old_versions(skill_dir, max_versions=2)
            self.assertEqual([path.name for path in removed], ["v0"])

            base_args = ["version_manager.py", "--slug", skill_dir.name, "--base-dir", str(root)]
            with patch("sys.argv", [base_args[0], "--action", "backup", *base_args[1:]]), redirect_stdout(io.StringIO()):
                version_manager.main()
            output = io.StringIO()
            with patch("sys.argv", [base_args[0], "--action", "list", *base_args[1:]]), redirect_stdout(output):
                version_manager.main()
            self.assertIn(skill_dir.name, output.getvalue())


if __name__ == "__main__":
    unittest.main()
