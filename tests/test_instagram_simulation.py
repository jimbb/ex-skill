from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tools import content_timeline
from tools import conversation_state
from tools import instagram_archive_parser
from tools import instagram_preview


def make_instagram_archive(root: Path) -> Path:
    archive = root / "instagram-export"
    files = {
        "your_instagram_activity/content/posts_1.json": [
            {
                "title": "summer #Travel",
                "creation_timestamp": 1_700_000_000,
                "media": [
                    {
                        "uri": "media/posts/photo.jpg",
                        "creation_timestamp": 1_700_000_000,
                        "title": "cafÃ© day #Travel",
                        "media_metadata": {"photo_metadata": {"exif_data": [{"camera_make": "TestCam"}]}},
                    }
                ],
            },
            {"title": "text-only post", "creation_timestamp": 1_700_000_100},
            {},
        ],
        "your_instagram_activity/content/stories.json": {
            "ig_stories": [
                {
                    "uri": "media/stories/story.mp4",
                    "creation_timestamp": 1_700_000_200,
                    "title": "night out",
                }
            ]
        },
        "your_instagram_activity/messages/inbox/alice/message_1.json": {
            "participants": [{"name": "Owner"}, {"name": "Alice"}],
            "title": "Alice",
            "messages": [
                {
                    "sender_name": "Owner",
                    "timestamp_ms": 1_700_000_300_000,
                    "content": "I love this place",
                    "photos": [{"uri": "media/messages/dm.jpg"}],
                },
                {"sender_name": "Alice", "timestamp_ms": 1_700_000_301_000, "content": "same"},
                {},
            ],
        },
        "your_instagram_activity/messages/inbox/alice/message_2.json": {
            "participants": [{"name": "Owner"}, {"name": "Alice"}],
            "title": "Alice",
            "messages": [
                {"sender_name": "Alice", "timestamp_ms": 1_700_000_301_000, "content": "same"},
                {"sender_name": "Owner", "timestamp_ms": 1_700_000_302_000, "content": "see you soon"},
            ],
        },
        "personal_information/personal_information/profile.json": [
            {
                "string_map_data": {
                    "Username": {"value": "owner"},
                    "Name": {"value": "Owner Name"},
                    "Bio": {"value": "coffee and travel"},
                    "Website": {"value": "https://example.test"},
                    "Profile Photo": {"uri": "media/profile/avatar.jpg", "timestamp": 1_700_000_000},
                }
            }
        ],
    }
    for relative, value in files.items():
        path = archive / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    for relative, data in {
        "media/posts/photo.jpg": b"photo",
        "media/stories/story.mp4": b"video",
        "media/profile/avatar.jpg": b"avatar",
    }.items():
        path = archive / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return archive


def zip_archive(directory: Path, output: Path) -> Path:
    with zipfile.ZipFile(output, "w") as archive:
        for path in directory.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(directory).as_posix())
    return output


def valid_content_profile() -> dict:
    return {
        "voice": {"tone": ["warm"]},
        "themes": [{"name": "travel"}],
        "visual_style": {"observed": ["photos"]},
        "posting_habits": {"cadence": "weekly"},
        "confidence": {"overall": "medium"},
        "evidence": [{"claim": "travel", "source": "post"}],
    }


class InstagramArchiveParserTests(unittest.TestCase):
    def test_helpers_and_archive_reader_safety(self) -> None:
        self.assertEqual(instagram_archive_parser.safe_archive_path("a\\b.jpg"), "a/b.jpg")
        self.assertIsNone(instagram_archive_parser.safe_archive_path("../secret"))
        self.assertIsNone(instagram_archive_parser.safe_archive_path("C:/secret"))
        self.assertIsNone(instagram_archive_parser.safe_archive_path(None))
        self.assertEqual(instagram_archive_parser.decode_meta_text("cafÃ©"), "café")
        self.assertEqual(instagram_archive_parser.decode_meta_text("你好"), "你好")
        self.assertTrue(instagram_archive_parser.iso_timestamp(1_700_000_000).startswith("2023-"))
        self.assertEqual(instagram_archive_parser.iso_timestamp("today"), "")
        self.assertEqual(instagram_archive_parser.media_type("clip.mp4"), "video")
        self.assertEqual(instagram_archive_parser.media_type("unknown", {"video": {}}), "video")
        self.assertEqual(instagram_archive_parser.media_type("unknown"), "file")
        self.assertEqual(instagram_archive_parser.list_payload({"posts": [{}, "bad"]}, "posts"), [{}])
        self.assertEqual(instagram_archive_parser.list_payload("bad", "posts"), [])

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive = make_instagram_archive(root)
            with instagram_archive_parser.ArchiveReader(archive) as reader:
                self.assertEqual(reader.kind, "directory")
                self.assertIn("media/posts/photo.jpg", reader.names())
                self.assertEqual(reader.read_bytes("media/posts/photo.jpg"), b"photo")
                with self.assertRaises(ValueError):
                    reader.read_bytes("../photo.jpg")
                with self.assertRaises(ValueError):
                    reader.read_bytes("media/posts/photo.jpg", 1)
                with self.assertRaises(FileNotFoundError):
                    reader.read_bytes("missing.jpg")

            bad = root / "archive.txt"
            bad.write_text("no", encoding="utf-8")
            with self.assertRaises(ValueError):
                instagram_archive_parser.ArchiveReader(bad)
            with self.assertRaises(FileNotFoundError):
                instagram_archive_parser.ArchiveReader(root / "missing")

    def test_parse_directory_and_zip(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            directory = make_instagram_archive(root)
            normalized = instagram_archive_parser.parse_instagram_archive(directory)
            self.assertEqual(normalized["profile"]["username"], "owner")
            self.assertEqual(len(normalized["posts"]), 2)
            self.assertEqual(normalized["posts"][0]["media"][0]["title"], "café day #Travel")
            self.assertEqual(len(normalized["stories"]), 1)
            self.assertEqual(len(normalized["message_threads"]), 1)
            self.assertEqual(len(normalized["message_threads"][0]["messages"]), 3)
            self.assertEqual(
                normalized["message_threads"][0]["messages"][1]["role"],
                "unresolved",
            )
            self.assertEqual(len(normalized["message_threads"][0]["source_files"]), 2)
            self.assertEqual(normalized["source_manifest"]["schema_version"], "1.0")
            self.assertEqual(normalized["source_manifest"]["lifecycle_state"], "active")
            self.assertRegex(
                normalized["source_manifest"]["source_checksum"],
                r"^sha256:[0-9a-f]{64}$",
            )
            inventory = {item["path"]: item["available"] for item in normalized["media_inventory"]}
            self.assertTrue(inventory["media/posts/photo.jpg"])
            self.assertFalse(inventory["media/messages/dm.jpg"])
            evidence = normalized["content_profile_evidence"]
            self.assertEqual(
                {sample["sender"] for sample in evidence["dm_samples"]},
                {"Owner"},
            )
            self.assertEqual(evidence["counts"]["persona_dm_samples"], 2)
            self.assertEqual(evidence["top_hashtags"][0], {"tag": "travel", "count": 1})
            self.assertEqual(evidence["media_types"]["video"], 1)
            self.assertEqual(
                evidence["media_references"][0]["metadata"]["photo_metadata"]["exif_data"][0]["camera_make"],
                "TestCam",
            )
            resolved = instagram_archive_parser.parse_instagram_archive(
                directory,
                persona_aliases=["Owner"],
                user_aliases=["Alice"],
            )
            roles = [
                message["role"]
                for message in resolved["message_threads"][0]["messages"]
            ]
            self.assertEqual(roles, ["persona", "user", "persona"])
            self.assertEqual(
                {sample["sender"] for sample in resolved["content_profile_evidence"]["dm_samples"]},
                {"Owner"},
            )

            zipped = zip_archive(directory, root / "instagram.zip")
            from_zip = instagram_archive_parser.parse_instagram_archive(zipped)
            self.assertEqual(from_zip["source"]["kind"], "zip")
            self.assertEqual([post["id"] for post in from_zip["posts"]], [post["id"] for post in normalized["posts"]])

            wrapped_zip = root / "instagram-wrapped.zip"
            with zipfile.ZipFile(wrapped_zip, "w") as wrapped:
                for path in directory.rglob("*"):
                    if path.is_file():
                        wrapped.write(path, f"outer-folder/{path.relative_to(directory).as_posix()}")
            wrapped_result = instagram_archive_parser.parse_instagram_archive(wrapped_zip)
            wrapped_inventory = {item["path"]: item["available"] for item in wrapped_result["media_inventory"]}
            self.assertTrue(wrapped_inventory["media/posts/photo.jpg"])

    def test_empty_archive_normalizers_and_cli(self) -> None:
        self.assertIsNone(instagram_archive_parser.normalize_media("bad", "source"))
        self.assertIsNone(instagram_archive_parser.normalize_media({"uri": "../bad"}, "source"))
        self.assertIsNone(instagram_archive_parser.normalize_post({}, "source", 0))
        self.assertIsNone(instagram_archive_parser.normalize_story({}, "source", 0))
        self.assertIsNone(instagram_archive_parser.parse_message_thread([], "source"))
        self.assertIsNone(instagram_archive_parser.parse_message_thread({}, "source"))

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            empty = root / "empty"
            empty.mkdir()
            normalized = instagram_archive_parser.parse_instagram_archive(empty)
            self.assertEqual(len(normalized["warnings"]), 4)

            archive = make_instagram_archive(root)
            output = root / "normalized.json"
            with patch("sys.argv", ["instagram_archive_parser.py", "--archive", str(archive), "--output", str(output)]), redirect_stdout(io.StringIO()):
                instagram_archive_parser.main()
            self.assertTrue(output.exists())

            stderr = io.StringIO()
            with patch("sys.argv", ["instagram_archive_parser.py", "--archive", str(root / "missing"), "--output", str(output)]), redirect_stderr(stderr), self.assertRaises(SystemExit):
                instagram_archive_parser.main()
            self.assertIn("unable to parse", stderr.getvalue())


class ContentTimelineTests(unittest.TestCase):
    def test_timeline_profile_generation_and_resync(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            archive = instagram_archive_parser.parse_instagram_archive(make_instagram_archive(Path(temp_dir)))
            timeline = content_timeline.initialize_timeline(archive)
            self.assertEqual(len(timeline["items"]), 3)
            timeline = content_timeline.set_content_profile(timeline, valid_content_profile())

            batch = {
                "context": {"summary": "one month later"},
                "items": [
                    {
                        "kind": "post",
                        "timestamp": "2026-08-01T12:00:00+08:00",
                        "caption": "new chapter",
                        "media": [{"type": "image", "prompt": "coffee by a window", "alt": "coffee"}],
                        "grounding": ["themes.travel"],
                    },
                    {
                        "kind": "story",
                        "timestamp": "2026-08-02T12:00:00+08:00",
                        "caption": "quick update",
                        "media": [],
                    },
                ],
            }
            updated, appended = content_timeline.append_generated_batch(timeline, batch)
            self.assertEqual(len(appended), 2)
            self.assertEqual(len(updated["generation_history"]), 1)
            unchanged, duplicate_ids = content_timeline.append_generated_batch(updated, batch)
            self.assertIs(unchanged, updated)
            self.assertEqual(duplicate_ids, [])

            resynced = content_timeline.initialize_timeline(archive, updated)
            self.assertEqual(sum(item["source"] == "generated" for item in resynced["items"]), 2)
            context = content_timeline.build_generation_context(resynced, {"event": "new job"}, recent=2)
            self.assertEqual(context["supplied_context"]["event"], "new job")
            self.assertEqual(len(context["recent_timeline"]), 2)

    def test_validation_and_error_paths(self) -> None:
        with self.assertRaises(ValueError):
            content_timeline.validate_archive({})
        with self.assertRaises(ValueError):
            content_timeline.validate_timeline({})
        invalid = {"schema_version": "1.0", "items": [{"id": "x", "kind": "reel", "source": "imported"}]}
        with self.assertRaises(ValueError):
            content_timeline.validate_timeline(invalid)
        duplicate = {
            "schema_version": "1.0",
            "items": [
                {"id": "x", "kind": "post", "source": "imported"},
                {"id": "x", "kind": "story", "source": "generated"},
            ],
        }
        with self.assertRaises(ValueError):
            content_timeline.validate_timeline(duplicate)

        base = {"schema_version": "1.0", "items": [], "generation_history": []}
        with self.assertRaises(ValueError):
            content_timeline.set_content_profile(base, {"voice": {}})
        with self.assertRaises(ValueError):
            content_timeline.append_generated_batch(base, {"items": []})
        for item in (
            "bad",
            {"kind": "reel", "timestamp": "2026-01-01", "caption": "x"},
            {"kind": "post", "caption": "x"},
            {"kind": "post", "timestamp": "not-a-date", "caption": "x"},
            {"kind": "post", "timestamp": "2026-01-01", "media": "bad"},
            {"kind": "post", "timestamp": "2026-01-01", "media": [{}]},
            {"kind": "post", "timestamp": "2026-01-01", "media": [{"type": "model", "prompt": "x"}]},
            {"kind": "post", "timestamp": "2026-01-01"},
        ):
            with self.subTest(item=item), self.assertRaises(ValueError):
                content_timeline.normalize_generated_item(item, {}, 0)
        with self.assertRaises(ValueError):
            content_timeline.build_generation_context(base, {}, recent=0)

    def test_cli_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            normalized_path = root / "archive.json"
            timeline_path = root / "timeline.json"
            profile_path = root / "profile.json"
            batch_path = root / "batch.json"
            evidence_path = root / "evidence.json"
            context_path = root / "context.json"
            normalized_path.write_text(json.dumps(instagram_archive_parser.parse_instagram_archive(make_instagram_archive(root))), encoding="utf-8")
            profile_path.write_text(json.dumps(valid_content_profile()), encoding="utf-8")
            batch_path.write_text(json.dumps({
                "items": [{"kind": "post", "timestamp": "2026-08-01T12:00:00+08:00", "caption": "hello"}]
            }), encoding="utf-8")

            commands = [
                ["content_timeline.py", "--action", "evidence", "--archive", str(normalized_path), "--output", str(evidence_path)],
                ["content_timeline.py", "--action", "init", "--archive", str(normalized_path), "--timeline", str(timeline_path)],
                ["content_timeline.py", "--action", "set-profile", "--timeline", str(timeline_path), "--content-profile", str(profile_path)],
                ["content_timeline.py", "--action", "context", "--timeline", str(timeline_path), "--context", "new city", "--output", str(context_path)],
                ["content_timeline.py", "--action", "append", "--timeline", str(timeline_path), "--batch", str(batch_path)],
                ["content_timeline.py", "--action", "list", "--timeline", str(timeline_path)],
            ]
            for argv in commands:
                with self.subTest(action=argv[2]), patch("sys.argv", argv), redirect_stdout(io.StringIO()):
                    content_timeline.main()
            self.assertTrue(evidence_path.exists())
            self.assertTrue(context_path.exists())
            self.assertEqual(len(content_timeline.read_json(timeline_path)["generation_history"]), 1)

            stderr = io.StringIO()
            with patch("sys.argv", ["content_timeline.py", "--action", "init"]), redirect_stderr(stderr), self.assertRaises(SystemExit):
                content_timeline.main()
            self.assertIn("--archive is required", stderr.getvalue())


class InstagramPreviewTests(unittest.TestCase):
    def test_preview_with_imported_generated_and_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive_dir = make_instagram_archive(root)
            normalized = instagram_archive_parser.parse_instagram_archive(archive_dir)
            timeline = content_timeline.initialize_timeline(normalized)
            generated_media = root / "generated.jpg"
            generated_media.write_bytes(b"generated")
            generated_media_two = root / "generated-two.jpg"
            generated_media_two.write_bytes(b"generated-two")
            timeline, _ = content_timeline.append_generated_batch(timeline, {
                "context": "future",
                "items": [
                    {"kind": "post", "timestamp": "2026-08-01T12:00:00+08:00", "caption": "with image", "media": [{"type": "image", "path": str(generated_media)}, {"type": "image", "path": str(generated_media_two)}]},
                    {"kind": "story", "timestamp": "2026-08-02T12:00:00+08:00", "caption": "prompt only", "media": [{"type": "image", "prompt": "sunset"}]},
                    {"kind": "story", "timestamp": "2026-08-03T12:00:00+08:00", "caption": "missing local image", "media": [{"type": "image", "path": str(root / "missing.jpg")}]},
                ],
            })
            timeline["items"].append({
                "id": "tagged-post",
                "kind": "post",
                "source": "imported",
                "timestamp": "2025-01-01T12:00:00+08:00",
                "caption": "written by a friend",
                "media": [],
                "metadata": {"category": "tagged", "owner_name": "friend"},
                "provenance": {"source_file": "tagged"},
            })
            output = root / "preview"
            conversation = conversation_state.initialize_conversation(
                timeline["profile"],
                [{"role": "persona", "content": "Imported hello", "timestamp": "2025-01-01"}],
            )
            index = instagram_preview.generate_preview(
                timeline, output, conversation_state=conversation
            )
            rendered = index.read_text(encoding="utf-8")
            self.assertIn("Ex.skill", rendered)
            self.assertIn("Generated", rendered)
            self.assertIn("café day", rendered)
            self.assertIn("Tagged (1)", rendered)
            self.assertIn("Tagged @owner", rendered)
            self.assertIn("data-carousel-next", rendered)
            self.assertIn("data-post-open", rendered)
            self.assertIn('id="post-viewer"', rendered)
            self.assertIn('tabindex="0" aria-label="Post media carousel"', rendered)
            self.assertIn("pointerdown", rendered)
            self.assertIn("data-hover-video", rendered)
            self.assertIn("mouseenter", rendered)
            self.assertIn("activeVideo.play()", rendered)
            self.assertIn("story-viewer", rendered)
            self.assertIn("data-story-index", rendered)
            self.assertIn("data-open-chat", rendered)
            self.assertIn('id="chat-viewer"', rendered)
            self.assertIn('id="admin-viewer"', rendered)
            self.assertIn("exSkillReplyAdapter", rendered)
            self.assertIn("Imported hello", rendered)
            self.assertNotIn('<section class="feed">', rendered)
            self.assertGreaterEqual(len(list((output / "assets").iterdir())), 3)
            state = content_timeline.read_json(output / "preview-state.json")
            self.assertTrue(any("missing.jpg" in warning for warning in state["warnings"]))
            self.assertEqual(state["conversation"]["message_count"], 1)

    def test_preview_helpers_zip_cli_and_errors(self) -> None:
        self.assertIn("placeholder", instagram_preview.media_markup([], "none"))
        self.assertIn("<video", instagram_preview.media_markup([{"type": "video", "preview_path": "a.mp4"}], "clip"))
        self.assertIn("video-thumbnail", instagram_preview.media_markup([{"type": "video", "preview_path": "a.mp4", "thumbnail_preview_path": "a.jpg"}], "clip"))
        story_markup = instagram_preview.render_story(
            {"source": "generated", "caption": "x", "timestamp": "2026-01-01T00:00:00+00:00"},
            [{"type": "image", "preview_path": "story.jpg"}],
        )
        self.assertIn("source-badge", story_markup)
        self.assertIn('loading="eager"', story_markup)
        self.assertIn("carousel-next", instagram_preview.carousel_markup([{"type": "image", "preview_path": "a.jpg"}, {"type": "image", "preview_path": "b.jpg"}], "two", "post"))
        grid_item = instagram_preview.render_grid_item(
            {"id": "video-post", "timestamp": "2025-01-01T00:00:00+00:00", "source": "imported"},
            [{"type": "video", "preview_path": "a.mp4", "thumbnail_preview_path": "a.jpg"}],
        )
        self.assertIn('data-post-open="video-post"', grid_item)
        self.assertIn("Open video post", grid_item)
        self.assertIn("hover-preview-video", grid_item)
        self.assertIn("muted loop playsinline", grid_item)
        self.assertIn('preload="metadata"', grid_item)
        post_viewer_item = instagram_preview.render_post_viewer_item(
            {"id": "video-post", "timestamp": "2025-01-01T00:00:00+00:00", "source": "imported", "caption": "clip", "metadata": {}},
            [{"type": "video", "preview_path": "a.mp4", "thumbnail_preview_path": "a.jpg"}],
            "owner",
        )
        self.assertIn("post-viewer-item", post_viewer_item)
        self.assertIn("<video controls", post_viewer_item)
        self.assertTrue(instagram_preview.is_tagged_post({"metadata": {"category": "tagged"}}))
        fixed_now = datetime(2026, 7, 22, tzinfo=timezone.utc)
        self.assertEqual(instagram_preview.humanize_timestamp("2025-07-22T00:00:00+00:00", fixed_now), "1 year ago")
        self.assertEqual(instagram_preview.humanize_timestamp("2026-07-22T00:00:30+00:00", fixed_now), "just now")

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            directory = make_instagram_archive(root)
            zipped = zip_archive(directory, root / "archive.zip")
            timeline = content_timeline.initialize_timeline(instagram_archive_parser.parse_instagram_archive(zipped))
            timeline_path = root / "timeline.json"
            content_timeline.write_json_atomic(timeline_path, timeline)
            output = root / "preview"
            stdout = io.StringIO()
            with patch("sys.argv", ["instagram_preview.py", "--timeline", str(timeline_path), "--output-dir", str(output)]), redirect_stdout(stdout):
                instagram_preview.main()
            self.assertIn("file:///", stdout.getvalue())
            self.assertTrue((output / "index.html").exists())

            tiny = root / "tiny.bin"
            tiny.write_bytes(b"12")
            self.assertFalse(instagram_preview.copy_local_media(root / "missing", root / "dest"))
            with patch.object(instagram_preview, "MAX_PREVIEW_MEDIA_BYTES", 1):
                self.assertFalse(instagram_preview.copy_local_media(tiny, root / "dest"))

            bad_timeline = root / "bad.json"
            bad_timeline.write_text("{}", encoding="utf-8")
            stderr = io.StringIO()
            with patch("sys.argv", ["instagram_preview.py", "--timeline", str(bad_timeline), "--output-dir", str(output)]), redirect_stderr(stderr), self.assertRaises(SystemExit):
                instagram_preview.main()
            self.assertIn("unable to generate", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
