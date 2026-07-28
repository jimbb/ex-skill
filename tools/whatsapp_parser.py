#!/usr/bin/env python3
"""Parse WhatsApp exported chats from TXT files or ZIP bundles."""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path


MAX_ARCHIVE_TEXT_BYTES = 50 * 1024 * 1024

DATE_TOKEN = r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4}"
TIME_TOKEN = r"\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp]\.?[Mm]\.?)?"

MESSAGE_PATTERNS = (
    re.compile(
        rf"^(?P<date>{DATE_TOKEN}),?\s+(?P<time>{TIME_TOKEN})\s+-\s+"
        r"(?P<sender>[^:]+?):\s?(?P<content>.*)$"
    ),
    re.compile(
        rf"^\[(?P<date>{DATE_TOKEN}),?\s+(?P<time>{TIME_TOKEN})\]\s+"
        r"(?P<sender>[^:]+?):\s?(?P<content>.*)$"
    ),
)

HEADER_PATTERNS = (
    re.compile(rf"^{DATE_TOKEN},?\s+{TIME_TOKEN}\s+-\s+"),
    re.compile(rf"^\[{DATE_TOKEN},?\s+{TIME_TOKEN}\]\s+"),
)

MEDIA_PLACEHOLDERS = (
    "<media omitted>",
    "image omitted",
    "video omitted",
    "audio omitted",
    "document omitted",
    "sticker omitted",
    "gif omitted",
    "<媒體已省略>",
    "<媒体文件已忽略>",
    "附件：",
)

EMOTIONAL_KEYWORDS = (
    "miss", "love", "sorry", "happy", "sad", "angry", "upset",
    "想你", "愛你", "爱你", "喜歡", "喜欢", "生氣", "生气",
    "難過", "难过", "對不起", "对不起", "分手", "想見你", "想见你",
)


def decode_export(data: bytes) -> str:
    """Decode a WhatsApp export using common encodings without replacement loss."""
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def target_matches(sender: str, target: str) -> bool:
    """Return whether a sender matches the requested name or number."""
    return not target or target.casefold() in sender.casefold()


def is_media_placeholder(content: str) -> bool:
    """Return whether content is a WhatsApp media or attachment placeholder."""
    normalized = content.replace("\u200e", "").replace("\ufeff", "").strip().casefold()
    return any(placeholder.casefold() in normalized for placeholder in MEDIA_PLACEHOLDERS)


def parse_whatsapp_lines(lines: list[str], target: str) -> list[dict]:
    """Parse Android and iOS WhatsApp export lines, including multiline messages."""
    messages: list[dict] = []
    current: dict | None = None

    def finish_current() -> None:
        nonlocal current
        if current and target_matches(current["sender"], target):
            content = current["content"].strip()
            if content and not is_media_placeholder(content):
                current["content"] = content
                messages.append(current)
        current = None

    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        match = next((pattern.match(line) for pattern in MESSAGE_PATTERNS if pattern.match(line)), None)

        if match:
            finish_current()
            current = {
                "sender": match.group("sender").strip(),
                "content": match.group("content").strip(),
                "timestamp": f"{match.group('date')} {match.group('time')}".strip(),
            }
            continue

        if any(pattern.match(line) for pattern in HEADER_PATTERNS):
            finish_current()
            continue

        if current and line:
            current["content"] += "\n" + line

    finish_current()
    return messages


def parse_whatsapp_txt(file_path: str, target: str) -> list[dict]:
    """Parse a WhatsApp TXT export."""
    data = Path(file_path).read_bytes()
    return parse_whatsapp_lines(decode_export(data).splitlines(), target)


def parse_whatsapp_zip(file_path: str, target: str) -> list[dict]:
    """Parse the chat TXT contained in a WhatsApp ZIP export without extracting it."""
    with zipfile.ZipFile(file_path) as archive:
        candidates = [entry for entry in archive.infolist() if entry.filename.lower().endswith(".txt")]
        if not candidates:
            raise ValueError("WhatsApp ZIP does not contain a TXT chat export")

        candidates.sort(
            key=lambda entry: (
                "_chat" not in Path(entry.filename).name.casefold(),
                "whatsapp chat" not in Path(entry.filename).name.casefold(),
                entry.filename.casefold(),
            )
        )
        chat_entry = candidates[0]
        if chat_entry.file_size > MAX_ARCHIVE_TEXT_BYTES:
            raise ValueError("WhatsApp TXT export is larger than the 50 MB safety limit")
        data = archive.read(chat_entry)

    return parse_whatsapp_lines(decode_export(data).splitlines(), target)


def extract_key_content(messages: list[dict]) -> dict:
    """Classify messages into long, emotional, and daily groups."""
    long_messages = []
    emotional_messages = []
    daily_messages = []

    for message in messages:
        content = message["content"]
        if len(content) > 50:
            long_messages.append(message)
        elif any(keyword.casefold() in content.casefold() for keyword in EMOTIONAL_KEYWORDS):
            emotional_messages.append(message)
        else:
            daily_messages.append(message)

    return {
        "long_messages": long_messages,
        "emotional_messages": emotional_messages,
        "daily_messages": daily_messages,
        "total_count": len(messages),
    }


def format_output(target: str, extracted: dict) -> str:
    """Format parsed WhatsApp content for persona analysis."""
    lines = [
        "# WhatsApp chat extraction",
        f"Target: {target}",
        f"Total messages: {extracted['total_count']}",
        "",
        "---",
        "",
        "## Long messages",
        "",
    ]

    for message in extracted["long_messages"]:
        timestamp = f"[{message['timestamp']}] " if message["timestamp"] else ""
        lines.extend((f"{timestamp}{message['content']}", ""))

    lines.extend(("---", "", "## Emotional messages", ""))
    for message in extracted["emotional_messages"]:
        timestamp = f"[{message['timestamp']}] " if message["timestamp"] else ""
        lines.extend((f"{timestamp}{message['content']}", ""))

    lines.extend(("---", "", "## Daily messages", ""))
    for message in extracted["daily_messages"][:200]:
        timestamp = f"[{message['timestamp']}] " if message["timestamp"] else ""
        lines.append(f"{timestamp}{message['content']}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse a WhatsApp TXT or ZIP chat export")
    parser.add_argument("--file", required=True, help="WhatsApp export path (.txt or .zip)")
    parser.add_argument("--target", required=True, help="Target sender name or phone number")
    parser.add_argument("--output", help="Output file path; defaults to stdout")
    args = parser.parse_args()

    file_path = Path(args.file)
    if not file_path.exists():
        print(f"Error: file does not exist: {file_path}", file=sys.stderr)
        raise SystemExit(1)

    try:
        if file_path.suffix.casefold() == ".zip":
            messages = parse_whatsapp_zip(str(file_path), args.target)
        else:
            messages = parse_whatsapp_txt(str(file_path), args.target)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"Error: unable to parse WhatsApp export: {error}", file=sys.stderr)
        raise SystemExit(1) from error

    if not messages:
        print(f"Warning: no messages found for '{args.target}'", file=sys.stderr)

    output = format_output(args.target, extract_key_content(messages))
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"Wrote {len(messages)} WhatsApp messages to {args.output}")
    else:
        print(output)


if __name__ == "__main__":
    main()
