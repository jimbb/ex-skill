from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools import content_timeline, conversation_state


class ConversationStateTests(unittest.TestCase):
    def test_initialize_normalizes_and_deduplicates_history(self) -> None:
        profile = {"username": "alex", "display_name": "Alex"}
        history = {
            "message_threads": [{
                "messages": [
                    {"id": "one", "sender_name": "alex", "content": "hello", "timestamp": "2025-01-01"},
                    {"id": "two", "sender_name": "Taylor", "content": "hi", "timestamp": "2025-01-02"},
                    {"id": "one", "sender_name": "alex", "content": "hello", "timestamp": "2025-01-01"},
                ]
            }]
        }
        state = conversation_state.initialize_conversation(
            profile, history, user_aliases=["Taylor"]
        )
        self.assertEqual([message["role"] for message in state["messages"]], ["persona", "user"])
        self.assertEqual(len(state["messages"]), 2)
        conversation_state.validate_conversation_state(state)

    def test_append_interaction_updates_memory_and_context_version(self) -> None:
        state = conversation_state.initialize_conversation({"username": "alex"})
        updated = conversation_state.append_interaction(
            state,
            "Do you remember that café?",
            "I remember the window seat.",
            {"facts": ["They often sat by the café window"], "open_threads": ["Visit the café again"]},
            "2026-07-23T00:00:00+00:00",
        )
        self.assertEqual(len(updated["messages"]), 2)
        self.assertEqual(updated["memory"]["interaction_count"], 1)
        self.assertEqual(updated["memory"]["context_version"], 2)
        self.assertIn("They often sat by the café window", updated["memory"]["facts"])
        self.assertEqual(len(updated["memory"]["pending_message_ids"]), 2)

    def test_build_reply_context_unifies_timeline_chat_and_memory(self) -> None:
        archive = {
            "schema_version": content_timeline.SCHEMA_VERSION,
            "source": {},
            "profile": {"username": "alex"},
            "posts": [{"id": "post", "timestamp": "2025-01-01", "caption": "day", "media": [], "metadata": {}, "source_file": "x"}],
            "stories": [],
        }
        timeline = content_timeline.initialize_timeline(archive)
        state = conversation_state.initialize_conversation({"username": "alex"})
        state = conversation_state.append_interaction(state, "hello")
        context = conversation_state.build_reply_context(timeline, state, "what now?", 1, 1)
        self.assertEqual(context["latest_user_message"], "what now?")
        self.assertEqual(context["recent_messages"][0]["content"], "hello")
        self.assertEqual(context["recent_timeline"][0]["id"], "post")
        self.assertIn("memory_patch", context["response_contract"])

    def test_rejects_invalid_messages_and_memory_patches(self) -> None:
        state = conversation_state.initialize_conversation({"username": "alex"})
        with self.assertRaisesRegex(ValueError, "cannot be empty"):
            conversation_state.append_interaction(state, " ")
        with self.assertRaisesRegex(ValueError, "must be a list"):
            conversation_state.append_interaction(state, "hello", memory_patch={"facts": "wrong"})

    def test_extract_normalize_validate_and_merge_edge_cases(self) -> None:
        self.assertEqual(conversation_state.extract_messages("wrong"), [])
        self.assertEqual(
            conversation_state.extract_messages({"messages": [{"content": "one"}, "skip"]}),
            [{"content": "one"}],
        )
        self.assertEqual(
            conversation_state.extract_messages({"conversations": [{"messages": [{"body": "two"}]}]}),
            [{"body": "two"}],
        )
        attachment = conversation_state.normalize_imported_message(
            {"sender": "alex", "photos": ["x"], "date": "2025", "source": "instagram"},
            {"alex"},
            0,
        )
        self.assertEqual(attachment["content"], "[Attachment]")
        self.assertEqual(attachment["role"], "persona")
        self.assertEqual(attachment["platform"], "instagram")
        self.assertIsNone(conversation_state.normalize_imported_message({}, set(), 0))
        with self.assertRaisesRegex(ValueError, "profile must be an object"):
            conversation_state.initialize_conversation([])

        state = conversation_state.initialize_conversation({"username": "alex"})
        self.assertEqual(conversation_state.merge_memory_patch(state["memory"], None), state["memory"])
        with self.assertRaisesRegex(ValueError, "must be an object"):
            conversation_state.merge_memory_patch(state["memory"], "wrong")
        merged = conversation_state.merge_memory_patch(
            {**state["memory"], "facts": ["existing"]},
            {"relationship_summary": "A new path", "facts": ["existing", "new"], "open_threads": ["later"]},
        )
        self.assertEqual(merged["relationship_summary"], "A new path")
        self.assertEqual(merged["facts"], ["existing", "new"])
        self.assertEqual(merged["open_threads"], ["later"])

        invalid_states = [
            {**state, "schema_version": "wrong"},
            {**state, "messages": {}},
            {**state, "memory": []},
            {**state, "messages": ["wrong"]},
            {**state, "messages": [{"id": "x", "role": "system", "source": "user", "content": "x"}]},
            {**state, "messages": [{"id": "x", "role": "user", "source": "wrong", "content": "x"}]},
            {**state, "messages": [{"id": "x", "role": "user", "source": "user", "content": " "}]},
            {**state, "messages": [
                {"id": "x", "role": "user", "source": "user", "content": "one"},
                {"id": "x", "role": "user", "source": "user", "content": "two"},
            ]},
        ]
        for invalid in invalid_states:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                conversation_state.validate_conversation_state(invalid)

    def test_context_limits_and_cli_workflow(self) -> None:
        archive = {
            "schema_version": content_timeline.SCHEMA_VERSION,
            "source": {},
            "profile": {"username": "alex"},
            "posts": [{"id": "post", "timestamp": "2025-01-01", "caption": "day", "media": [], "metadata": {}, "source_file": "x"}],
            "stories": [],
        }
        timeline = content_timeline.initialize_timeline(archive)
        state = conversation_state.initialize_conversation(timeline["profile"])
        with self.assertRaisesRegex(ValueError, "at least 1"):
            conversation_state.build_reply_context(timeline, state, "hello", 0, 1)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            profile_path = root / "timeline.json"
            state_path = root / "conversation.json"
            history_path = root / "history.json"
            context_path = root / "context.json"
            patch_path = root / "patch.json"
            content_timeline.write_json_atomic(profile_path, timeline)
            content_timeline.write_json_atomic(history_path, {"messages": [{"role": "persona", "content": "hello"}]})
            content_timeline.write_json_atomic(patch_path, {"facts": ["likes tea"]})

            stdout = io.StringIO()
            with patch("sys.argv", [
                "conversation_state.py", "--action", "init", "--state", str(state_path),
                "--profile", str(profile_path), "--history", str(history_path),
            ]), redirect_stdout(stdout):
                conversation_state.main()
            self.assertIn("Wrote init result", stdout.getvalue())

            with patch("sys.argv", [
                "conversation_state.py", "--action", "append", "--state", str(state_path),
                "--user-message", "tea?", "--persona-reply", "yes", "--memory-patch", str(patch_path),
            ]):
                conversation_state.main()

            stdout = io.StringIO()
            with patch("sys.argv", [
                "conversation_state.py", "--action", "list", "--state", str(state_path),
            ]), redirect_stdout(stdout):
                conversation_state.main()
            listed = json.loads(stdout.getvalue())
            self.assertEqual(listed["message_count"], 3)
            self.assertIn("likes tea", listed["memory"]["facts"])

            with patch("sys.argv", [
                "conversation_state.py", "--action", "context", "--state", str(state_path),
                "--timeline", str(profile_path), "--user-message", "next", "--output", str(context_path),
            ]):
                conversation_state.main()
            self.assertEqual(content_timeline.read_json(context_path)["latest_user_message"], "next")

            stderr = io.StringIO()
            with patch("sys.argv", [
                "conversation_state.py", "--action", "init", "--state", str(state_path),
            ]), redirect_stderr(stderr), self.assertRaises(SystemExit):
                conversation_state.main()
            self.assertIn("--profile is required", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
