#!/usr/bin/env python3
"""Parse locally converted Signal chat exports from JSON, CSV, or TXT."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


EMOTIONAL_KEYWORDS = (
    "miss", "love", "sorry", "happy", "sad", "angry", "upset",
    "想你", "愛你", "爱你", "喜歡", "喜欢", "生氣", "生气",
    "難過", "难过", "對不起", "对不起", "分手", "想見你", "想见你",
)

TXT_PATTERNS = (
    re.compile(
        r"^\[(?P<time>\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(?::\d{2})?)\]\s+"
        r"(?P<sender>[^:]+?):\s?(?P<content>.*)$"
    ),
    re.compile(
        r"^(?P<time>\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(?::\d{2})?)"
        r"(?:\s+-)?\s+(?P<sender>[^:]+?):\s?(?P<content>.*)$"
    ),
)


def target_matches(sender: str, target: str) -> bool:
    """Return whether a sender matches the requested name or number."""
    return not target or target.casefold() in sender.casefold()


def format_timestamp(value: object) -> str:
    """Normalize epoch seconds, epoch milliseconds, or textual timestamps."""
    if isinstance(value, (int, float)):
        timestamp = float(value)
        if timestamp > 10_000_000_000:
            timestamp /= 1000
        try:
            return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        except (OSError, OverflowError, ValueError):
            return str(value)
    return "" if value is None else str(value)


def get_text(value: object) -> str:
    """Extract readable text from scalar or common nested message objects."""
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in ("body", "text", "message", "content", "value"):
            if key in value:
                return get_text(value[key])
        return ""
    return str(value).strip()


def get_sender(value: object) -> str:
    """Extract a sender label from scalar or common nested contact objects."""
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in ("name", "profileName", "displayName", "number", "phone", "id", "uuid"):
            if value.get(key):
                return str(value[key])
        return ""
    return str(value)


def is_outgoing(item: dict) -> bool:
    """Return whether a Signal export item is marked as sent by the user."""
    for key in ("isOutgoing", "outgoing", "is_from_me", "fromMe"):
        value = item.get(key)
        if value is True or (isinstance(value, str) and value.casefold() in {"true", "1", "yes"}):
            return True
    direction = str(item.get("direction") or item.get("type") or "").casefold()
    return direction in {"outgoing", "sent", "outbound"}


def message_items(data: object) -> list[dict]:
    """Locate message dictionaries in common Signal exporter JSON layouts."""
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if not isinstance(data, dict):
        return []

    for key in ("messages", "items", "data"):
        value = data.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]

    conversations = data.get("conversations")
    if isinstance(conversations, list):
        items = []
        for conversation in conversations:
            if isinstance(conversation, dict) and isinstance(conversation.get("messages"), list):
                items.extend(item for item in conversation["messages"] if isinstance(item, dict))
        return items
    return []


def normalize_signal_item(item: dict, target: str) -> dict | None:
    """Normalize one Signal exporter item into the shared chat-message shape."""
    if is_outgoing(item):
        return None

    sender = get_sender(
        item.get("sender") or item.get("from") or item.get("source")
        or item.get("author") or item.get("contact") or item.get("contact_name")
    )
    if not target_matches(sender, target):
        return None

    content = get_text(
        item.get("body") or item.get("text") or item.get("message") or item.get("content")
    )
    if not content:
        return None

    timestamp = (
        item.get("timestamp") or item.get("sent_at") or item.get("sentAt")
        or item.get("received_at") or item.get("date") or item.get("time")
    )
    return {
        "sender": sender or target,
        "content": content,
        "timestamp": format_timestamp(timestamp),
    }


def parse_signal_json(file_path: str, target: str) -> list[dict]:
    """Parse a JSON export produced by a local Signal export tool."""
    with open(file_path, "r", encoding="utf-8-sig") as file:
        data = json.load(file)
    messages = []
    for item in message_items(data):
        normalized = normalize_signal_item(item, target)
        if normalized:
            messages.append(normalized)
    return messages


def parse_signal_csv(file_path: str, target: str) -> list[dict]:
    """Parse a CSV export produced by a local Signal export tool."""
    messages = []
    with open(file_path, "r", encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            normalized = normalize_signal_item(row, target)
            if normalized:
                messages.append(normalized)
    return messages


def parse_signal_txt(file_path: str, target: str) -> list[dict]:
    """Parse a consistently formatted Signal TXT export with multiline messages."""
    messages: list[dict] = []
    current: dict | None = None

    def finish_current() -> None:
        nonlocal current
        if current and target_matches(current["sender"], target) and current["content"].strip():
            current["content"] = current["content"].strip()
            messages.append(current)
        current = None

    for raw_line in Path(file_path).read_text(encoding="utf-8-sig").splitlines():
        match = next((pattern.match(raw_line) for pattern in TXT_PATTERNS if pattern.match(raw_line)), None)
        if match:
            finish_current()
            current = {
                "sender": match.group("sender").strip(),
                "content": match.group("content").strip(),
                "timestamp": match.group("time").strip(),
            }
        elif current and raw_line:
            current["content"] += "\n" + raw_line

    finish_current()
    return messages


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
    """Format parsed Signal content for persona analysis."""
    lines = [
        "# Signal chat extraction",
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
    parser = argparse.ArgumentParser(description="Parse a locally converted Signal JSON, CSV, or TXT export")
    parser.add_argument("--file", required=True, help="Signal export path (.json, .csv, or .txt)")
    parser.add_argument("--target", required=True, help="Target sender name or phone number")
    parser.add_argument("--output", help="Output file path; defaults to stdout")
    args = parser.parse_args()

    file_path = Path(args.file)
    if not file_path.exists():
        print(f"Error: file does not exist: {file_path}", file=sys.stderr)
        raise SystemExit(1)
    if file_path.suffix.casefold() == ".backup":
        print(
            "Error: encrypted Signal .backup files are not supported directly. "
            "Convert the backup locally to JSON, CSV, or TXT first.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    try:
        if file_path.suffix.casefold() == ".json":
            messages = parse_signal_json(str(file_path), args.target)
        elif file_path.suffix.casefold() == ".csv":
            messages = parse_signal_csv(str(file_path), args.target)
        else:
            messages = parse_signal_txt(str(file_path), args.target)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Error: unable to parse Signal export: {error}", file=sys.stderr)
        raise SystemExit(1) from error

    if not messages:
        print(f"Warning: no messages found for '{args.target}'", file=sys.stderr)

    output = format_output(args.target, extract_key_content(messages))
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"Wrote {len(messages)} Signal messages to {args.output}")
    else:
        print(output)


if __name__ == "__main__":
    main()
