from __future__ import annotations

import json
import io
import os
import sqlite3
import struct
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from tools import imessage_parser
from tools import photo_analyzer
from tools import signal_parser
from tools import sms_parser
from tools import social_media_parser
from tools import whatsapp_parser
from tools import wechat_parser


class WechatParserTests(unittest.TestCase):
    def test_txt_csv_and_html_parsers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            txt_path = root / "chat.txt"
            txt_path.write_text(
                "2026-01-01 10:00 Xiao Mei: I miss you\n"
                "continued line\n"
                "2026-01-01 10:01 Other: ignored\n"
                "2026-01-01 10:02 Xiao Mei: [图片]\n",
                encoding="utf-8",
            )
            csv_path = root / "chat.csv"
            csv_path.write_text(
                "sender,content,timestamp\nXiao Mei,hello,2026-01-01\nOther,no,2026-01-02\n",
                encoding="utf-8",
            )
            html_path = root / "chat.html"
            html_path.write_text(
                '<div class="sender">Xiao Mei</div>'
                '<div class="time">2026-01-01</div>'
                '<div class="content">hello html</div>',
                encoding="utf-8",
            )

            txt_messages = wechat_parser.parse_wechat_txt(str(txt_path), "Xiao Mei")
            csv_messages = wechat_parser.parse_wechat_csv(str(csv_path), "Xiao Mei")
            html_messages = wechat_parser.parse_wechat_html(str(html_path), "Xiao Mei")

        self.assertEqual(len(txt_messages), 1)
        self.assertIn("continued line", txt_messages[0]["content"])
        self.assertEqual(csv_messages[0]["content"], "hello")
        self.assertEqual(html_messages[0]["content"], "hello html")

    def test_extract_and_format_output(self) -> None:
        messages = [
            {"content": "x" * 51, "timestamp": "1", "sender": "A"},
            {"content": "I miss you", "timestamp": "2", "sender": "A"},
            {"content": "lunch?", "timestamp": "", "sender": "A"},
        ]
        extracted = wechat_parser.extract_key_content(messages)
        output = wechat_parser.format_output("A", extracted)
        self.assertEqual(extracted["total_count"], 3)
        self.assertEqual(len(extracted["long_messages"]), 1)
        self.assertEqual(len(extracted["emotional_messages"]), 1)
        self.assertIn("总消息数：3", output)


class SmsParserTests(unittest.TestCase):
    def test_xml_csv_and_txt_parsers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            xml_path = root / "sms.xml"
            xml_path.write_text(
                '<smses><sms address="123" body="hello" date="1000" type="1" '
                'contact_name="Xiao Mei"/><sms address="123" body="sent" type="2"/></smses>',
                encoding="utf-8",
            )
            csv_path = root / "sms.csv"
            csv_path.write_text(
                "sender,body,date\nXiao Mei,hello csv,2026-01-01\nOther,no,2026-01-02\n",
                encoding="utf-8",
            )
            txt_path = root / "sms.txt"
            txt_path.write_text(
                "2026-01-01 10:00 Xiao Mei: hello txt\n2026-01-01 10:01 Other: no\n",
                encoding="utf-8",
            )

            xml_messages = sms_parser.parse_sms_xml(str(xml_path), "Xiao Mei")
            csv_messages = sms_parser.parse_sms_csv(str(csv_path), "Xiao Mei")
            txt_messages = sms_parser.parse_sms_txt(str(txt_path), "Xiao Mei")

        self.assertEqual(xml_messages[0]["content"], "hello")
        self.assertEqual(csv_messages[0]["content"], "hello csv")
        self.assertEqual(txt_messages[0]["content"], "hello txt")

    def test_invalid_xml_extract_and_format(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "bad.xml"
            path.write_text("<broken", encoding="utf-8")
            self.assertEqual(sms_parser.parse_sms_xml(str(path), "A"), [])

        messages = [
            {"content": "x" * 51, "timestamp": "1", "sender": "A"},
            {"content": "想你", "timestamp": "2", "sender": "A"},
            {"content": "ok", "timestamp": "", "sender": "A"},
        ]
        extracted = sms_parser.extract_key_content(messages)
        self.assertIn("总消息数：3", sms_parser.format_output("A", extracted))


class IMessageParserTests(unittest.TestCase):
    def test_chat_db_parser(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "chat.db"
            connection = sqlite3.connect(db_path)
            connection.executescript(
                "CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);"
                "CREATE TABLE message (text TEXT, date INTEGER, is_from_me INTEGER, handle_id INTEGER);"
                "INSERT INTO handle (ROWID, id) VALUES (1, 'xiaomei@example.com');"
                "INSERT INTO message VALUES ('hello', 0, 0, 1);"
                "INSERT INTO message VALUES ('mine', 0, 1, 1);"
            )
            connection.commit()
            connection.close()

            with patch.object(imessage_parser, "CHAT_DB_PATH", db_path):
                messages = imessage_parser.parse_chat_db("xiaomei", limit=10)

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["content"], "hello")

    def test_missing_chat_db_and_file_parsers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with patch.object(imessage_parser, "CHAT_DB_PATH", root / "missing.db"):
                self.assertEqual(imessage_parser.parse_chat_db("nobody"), [])

            txt_path = root / "messages.txt"
            txt_path.write_text("2026-01-01 10:00 Xiao Mei: hello\n", encoding="utf-8")
            csv_path = root / "messages.csv"
            csv_path.write_text("From,Text,Date\nXiao Mei,hello csv,2026-01-01\n", encoding="utf-8")
            self.assertEqual(imessage_parser.parse_txt(str(txt_path), "Xiao Mei")[0]["content"], "hello")
            self.assertEqual(imessage_parser.parse_csv(str(csv_path), "Xiao Mei")[0]["content"], "hello csv")

        messages = [
            {"content": "x" * 51, "timestamp": "1", "sender": "A"},
            {"content": "love", "timestamp": "2", "sender": "A"},
            {"content": "ok", "timestamp": "", "sender": "A"},
        ]
        extracted = imessage_parser.extract_key_content(messages)
        self.assertIn("总消息数：3", imessage_parser.format_output("A", extracted))


class PhotoAnalyzerTests(unittest.TestCase):
    def test_exif_fallback_scan_group_and_format(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            jpeg_path = root / "dated.jpg"
            exif_data = b"Exif\x00\x002026:07:22 12:34:56"
            jpeg_path.write_bytes(b"\xff\xd8\xff\xe1" + struct.pack(">H", len(exif_data) + 2) + exif_data)
            png_path = root / "fallback.png"
            png_path.write_bytes(b"not-a-real-png")
            fixed_time = 1_700_000_000
            os.utime(png_path, (fixed_time, fixed_time))

            self.assertEqual(photo_analyzer.extract_exif_date(str(jpeg_path)), "2026:07:22 12:34:56")
            self.assertIsNone(photo_analyzer.extract_exif_date(str(png_path)))
            self.assertEqual(photo_analyzer.get_photo_date(jpeg_path), "2026-07-22")
            self.assertEqual(
                photo_analyzer.get_photo_date(png_path),
                datetime.fromtimestamp(fixed_time).strftime("%Y-%m-%d"),
            )

            photos = photo_analyzer.scan_photos(str(root))
            groups = photo_analyzer.group_by_date(photos)
            output = photo_analyzer.format_output(str(root), groups, len(photos))

        self.assertEqual(len(photos), 2)
        self.assertEqual(len(groups), 2)
        self.assertIn("总照片数：2", output)

    def test_missing_directory(self) -> None:
        self.assertEqual(photo_analyzer.scan_photos("definitely-missing-photo-directory"), [])


class SocialMediaParserTests(unittest.TestCase):
    def test_all_platform_parsers_and_format(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            weibo = root / "weibo.json"
            weibo.write_text(
                json.dumps([{"user": {"name": "Xiao Mei"}, "text": "<b>hello</b>", "created_at": "today"}]),
                encoding="utf-8",
            )
            douban = root / "douban.json"
            douban.write_text(json.dumps([{"author": "Xiao Mei", "content": "book note"}]), encoding="utf-8")
            xhs = root / "xhs.json"
            xhs.write_text(
                json.dumps([{"user": {"nickname": "Xiao Mei"}, "title": "Title", "desc": "Body"}]),
                encoding="utf-8",
            )
            instagram = root / "instagram.json"
            instagram.write_text(
                json.dumps([{"media": [{"caption": "caption"}], "creation_timestamp": 1_700_000_000}]),
                encoding="utf-8",
            )
            text_file = root / "posts.txt"
            text_file.write_text("2026-01-01 first post\n\n\nsecond post", encoding="utf-8")

            posts = []
            posts.extend(social_media_parser.parse_weibo(str(weibo), "Xiao Mei"))
            posts.extend(social_media_parser.parse_douban(str(douban), "Xiao Mei"))
            posts.extend(social_media_parser.parse_xiaohongshu(str(xhs), "Xiao Mei"))
            posts.extend(social_media_parser.parse_instagram(str(instagram), ""))
            text_posts = social_media_parser.parse_text(str(text_file), "")
            posts.extend(text_posts)
            output = social_media_parser.format_output("Xiao Mei", posts)

        self.assertEqual(posts[0]["text"], "hello")
        self.assertEqual(len(text_posts), 2)
        self.assertIn("总帖子数：6", output)

    def test_douban_text_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "douban.html"
            path.write_text("2026-01-01 fallback text", encoding="utf-8")
            posts = social_media_parser.parse_douban(str(path), "")
        self.assertEqual(len(posts), 1)


class WhatsAppParserTests(unittest.TestCase):
    def test_helpers_and_android_ios_multiline_parsing(self) -> None:
        self.assertEqual(whatsapp_parser.decode_export(b"hello"), "hello")
        self.assertTrue(whatsapp_parser.target_matches("Xiao Mei", "xiao"))
        self.assertFalse(whatsapp_parser.target_matches("Other", "xiao"))
        self.assertTrue(whatsapp_parser.is_media_placeholder("\u200e<Media omitted>"))

        lines = [
            "7/22/26, 10:30 PM - Xiao Mei: first line",
            "second line",
            "7/22/26, 10:31 PM - Messages are end-to-end encrypted.",
            "[22/07/2026, 22:32:01] Xiao Mei: I miss you",
            "[22/07/2026, 22:33:01] Xiao Mei: <Media omitted>",
            "[22/07/2026, 22:34:01] Other: ignored",
        ]
        messages = whatsapp_parser.parse_whatsapp_lines(lines, "xiao mei")
        self.assertEqual(len(messages), 2)
        self.assertIn("second line", messages[0]["content"])
        self.assertEqual(messages[1]["content"], "I miss you")

        extracted = whatsapp_parser.extract_key_content(messages)
        output = whatsapp_parser.format_output("Xiao Mei", extracted)
        self.assertEqual(extracted["total_count"], 2)
        self.assertIn("WhatsApp chat extraction", output)

    def test_txt_and_zip_parsers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            text = "7/22/26, 10:30 PM - Xiao Mei: hello\n"
            txt_path = root / "WhatsApp Chat.txt"
            txt_path.write_text(text, encoding="utf-8")
            self.assertEqual(whatsapp_parser.parse_whatsapp_txt(str(txt_path), "Xiao Mei")[0]["content"], "hello")

            zip_path = root / "export.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("notes.txt", "not a chat")
                archive.writestr("_chat.txt", text)
            messages = whatsapp_parser.parse_whatsapp_zip(str(zip_path), "Xiao Mei")
            self.assertEqual(messages[0]["content"], "hello")

            bad_zip = root / "no-chat.zip"
            with zipfile.ZipFile(bad_zip, "w") as archive:
                archive.writestr("photo.jpg", b"image")
            with self.assertRaisesRegex(ValueError, "does not contain"):
                whatsapp_parser.parse_whatsapp_zip(str(bad_zip), "Xiao Mei")

    def test_cli_txt_zip_and_error_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            txt_path = root / "chat.txt"
            txt_path.write_text("7/22/26, 10:30 PM - Xiao Mei: hello\n", encoding="utf-8")
            output_path = root / "output.md"

            with patch(
                "sys.argv",
                [
                    "whatsapp_parser.py", "--file", str(txt_path), "--target", "Xiao Mei",
                    "--output", str(output_path),
                ],
            ), redirect_stdout(io.StringIO()):
                whatsapp_parser.main()
            self.assertIn("WhatsApp chat extraction", output_path.read_text(encoding="utf-8"))

            zip_path = root / "chat.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("_chat.txt", txt_path.read_text(encoding="utf-8"))
            stdout = io.StringIO()
            with patch(
                "sys.argv",
                ["whatsapp_parser.py", "--file", str(zip_path), "--target", "Xiao Mei"],
            ), redirect_stdout(stdout):
                whatsapp_parser.main()
            self.assertIn("Total messages: 1", stdout.getvalue())

            with patch(
                "sys.argv",
                ["whatsapp_parser.py", "--file", str(root / "missing.txt"), "--target", "Xiao Mei"],
            ), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                whatsapp_parser.main()


class SignalParserTests(unittest.TestCase):
    def test_helpers_and_message_layouts(self) -> None:
        self.assertTrue(signal_parser.target_matches("Xiao Mei", "xiao"))
        self.assertEqual(signal_parser.format_timestamp(1_700_000_000_000), "2023-11-14 22:13")
        self.assertEqual(signal_parser.format_timestamp("today"), "today")
        self.assertEqual(signal_parser.get_text({"body": "hello"}), "hello")
        self.assertEqual(signal_parser.get_sender({"profileName": "Xiao Mei"}), "Xiao Mei")
        self.assertTrue(signal_parser.is_outgoing({"isOutgoing": True}))
        self.assertTrue(signal_parser.is_outgoing({"direction": "sent"}))
        self.assertFalse(signal_parser.is_outgoing({"isOutgoing": "false"}))

        items = signal_parser.message_items(
            {"conversations": [{"messages": [{"sender": "Xiao Mei", "body": "hello"}]}]}
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(signal_parser.message_items("invalid"), [])

        normalized = signal_parser.normalize_signal_item(
            {"sender": {"name": "Xiao Mei"}, "message": {"text": "hello"}, "timestamp": 0},
            "Xiao Mei",
        )
        self.assertEqual(normalized["content"], "hello")
        self.assertIsNone(
            signal_parser.normalize_signal_item(
                {"sender": "Xiao Mei", "body": "sent", "isOutgoing": True},
                "Xiao Mei",
            )
        )

    def test_json_csv_and_txt_parsers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            json_path = root / "signal.json"
            json_path.write_text(
                json.dumps(
                    {
                        "messages": [
                            {"sender": "Xiao Mei", "body": "hello json", "timestamp": 1_700_000_000_000},
                            {"sender": "Xiao Mei", "body": "outgoing", "isOutgoing": True},
                            {"sender": "Other", "body": "ignored"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            csv_path = root / "signal.csv"
            csv_path.write_text(
                "sender,body,timestamp,isOutgoing\nXiao Mei,hello csv,today,false\nOther,no,today,false\n",
                encoding="utf-8",
            )
            txt_path = root / "signal.txt"
            txt_path.write_text(
                "[2026-07-22 10:00] Xiao Mei: hello txt\ncontinued\n"
                "2026-07-22 10:01 - Other: ignored\n",
                encoding="utf-8",
            )

            self.assertEqual(signal_parser.parse_signal_json(str(json_path), "Xiao Mei")[0]["content"], "hello json")
            self.assertEqual(signal_parser.parse_signal_csv(str(csv_path), "Xiao Mei")[0]["content"], "hello csv")
            txt_messages = signal_parser.parse_signal_txt(str(txt_path), "Xiao Mei")
            self.assertIn("continued", txt_messages[0]["content"])

        extracted = signal_parser.extract_key_content(
            [
                {"sender": "A", "content": "x" * 51, "timestamp": "1"},
                {"sender": "A", "content": "I love you", "timestamp": "2"},
                {"sender": "A", "content": "ok", "timestamp": ""},
            ]
        )
        self.assertIn("Signal chat extraction", signal_parser.format_output("A", extracted))

    def test_cli_json_output_and_backup_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            json_path = root / "signal.json"
            json_path.write_text(
                json.dumps([{"sender": "Xiao Mei", "body": "hello"}]),
                encoding="utf-8",
            )
            output_path = root / "output.md"
            with patch(
                "sys.argv",
                [
                    "signal_parser.py", "--file", str(json_path), "--target", "Xiao Mei",
                    "--output", str(output_path),
                ],
            ), redirect_stdout(io.StringIO()):
                signal_parser.main()
            self.assertIn("Signal chat extraction", output_path.read_text(encoding="utf-8"))

            backup_path = root / "signal.backup"
            backup_path.write_bytes(b"encrypted")
            stderr = io.StringIO()
            with patch(
                "sys.argv",
                ["signal_parser.py", "--file", str(backup_path), "--target", "Xiao Mei"],
            ), redirect_stderr(stderr), self.assertRaisesRegex(SystemExit, "2"):
                signal_parser.main()
            self.assertIn("not supported directly", stderr.getvalue())


class ParserCliTests(unittest.TestCase):
    def test_file_based_cli_entry_points(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            chat_path = root / "chat.txt"
            chat_path.write_text("2026-01-01 10:00 Xiao Mei: hello\n", encoding="utf-8")
            social_path = root / "social.txt"
            social_path.write_text("2026-01-01 a post", encoding="utf-8")
            photo_path = root / "photo.png"
            photo_path.write_bytes(b"photo")

            cases = [
                (
                    wechat_parser.main,
                    ["wechat_parser.py", "--file", str(chat_path), "--target", "Xiao Mei"],
                    "微信聊天记录提取结果",
                ),
                (
                    imessage_parser.main,
                    ["imessage_parser.py", "--file", str(chat_path), "--target", "Xiao Mei"],
                    "iMessage 聊天记录提取结果",
                ),
                (
                    sms_parser.main,
                    ["sms_parser.py", "--file", str(chat_path), "--target", "Xiao Mei"],
                    "短信记录提取结果",
                ),
                (
                    photo_analyzer.main,
                    ["photo_analyzer.py", "--dir", str(root)],
                    "照片时间线",
                ),
                (
                    social_media_parser.main,
                    [
                        "social_media_parser.py", "--file", str(social_path),
                        "--platform", "text", "--target", "Xiao Mei",
                    ],
                    "社交媒体内容提取结果",
                ),
            ]

            for main_function, argv, expected in cases:
                stdout = io.StringIO()
                with self.subTest(main=main_function.__module__), patch("sys.argv", argv), redirect_stdout(stdout):
                    main_function()
                self.assertIn(expected, stdout.getvalue())

    def test_output_file_branches_and_imessage_argument_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            chat_path = root / "chat.txt"
            chat_path.write_text("2026-01-01 10:00 Xiao Mei: hello\n", encoding="utf-8")

            output_cases = [
                (
                    wechat_parser.main,
                    ["wechat_parser.py", "--file", str(chat_path), "--target", "Xiao Mei"],
                    root / "wechat.md",
                ),
                (
                    imessage_parser.main,
                    ["imessage_parser.py", "--file", str(chat_path), "--target", "Xiao Mei"],
                    root / "imessage.md",
                ),
                (
                    sms_parser.main,
                    ["sms_parser.py", "--file", str(chat_path), "--target", "Xiao Mei"],
                    root / "sms.md",
                ),
                (
                    photo_analyzer.main,
                    ["photo_analyzer.py", "--dir", str(root)],
                    root / "photos.md",
                ),
                (
                    social_media_parser.main,
                    ["social_media_parser.py", "--file", str(chat_path), "--platform", "text"],
                    root / "social.md",
                ),
            ]

            for main_function, argv, output_path in output_cases:
                full_argv = [*argv, "--output", str(output_path)]
                with self.subTest(main=main_function.__module__), patch("sys.argv", full_argv), redirect_stdout(io.StringIO()):
                    main_function()
                self.assertTrue(output_path.exists())

            stderr = io.StringIO()
            with patch("sys.argv", ["imessage_parser.py", "--target", "Xiao Mei"]), redirect_stderr(stderr):
                with self.assertRaises(SystemExit):
                    imessage_parser.main()
            self.assertIn("需要 --file 或 --direct", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
