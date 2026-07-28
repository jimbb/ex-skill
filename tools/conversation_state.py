#!/usr/bin/env python3
"""Persist an evolving private conversation and its relationship-memory state."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from .content_timeline import read_json, validate_timeline, write_json_atomic
    from .portable_contracts import (
        apply_memory_patch,
        canonical_utc_timestamp,
        resolve_identity,
        select_context,
    )
except ImportError:  # Direct script execution.
    from content_timeline import read_json, validate_timeline, write_json_atomic
    from portable_contracts import (
        apply_memory_patch,
        canonical_utc_timestamp,
        resolve_identity,
        select_context,
    )


CONVERSATION_SCHEMA_VERSION = "1.0"
VALID_ROLES = {"user", "persona", "unresolved"}
VALID_SOURCES = {"imported", "user", "simulated"}


def utc_now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def message_id(*parts: object) -> str:
    raw = "\x1f".join(str(part or "") for part in parts)
    return f"message-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def extract_messages(payload: object) -> list[dict]:
    """Flatten supported normalized chat containers into message objects."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    direct = payload.get("messages")
    if isinstance(direct, list):
        return [item for item in direct if isinstance(item, dict)]
    flattened = []
    for key in ("message_threads", "conversations"):
        containers = payload.get(key)
        if not isinstance(containers, list):
            continue
        for container in containers:
            if isinstance(container, dict) and isinstance(container.get("messages"), list):
                flattened.extend(
                    item for item in container["messages"] if isinstance(item, dict)
                )
    return flattened


def normalize_imported_message(
    message: dict,
    persona_aliases: set[str],
    index: int = 0,
    user_aliases: set[str] | None = None,
) -> dict | None:
    """Normalize common parser and Instagram message shapes."""
    content = str(
        message.get("content")
        or message.get("body")
        or message.get("text")
        or ""
    ).strip()
    if not content and any(
        message.get(key) for key in ("photos", "videos", "audio", "files", "media")
    ):
        content = "[Attachment]"
    if not content:
        return None
    sender = str(
        message.get("sender")
        or message.get("sender_name")
        or message.get("author")
        or ""
    ).strip()
    explicit_role = str(message.get("role", "")).strip().casefold()
    platform = str(message.get("platform") or message.get("source") or "imported").strip()
    existing_identity: dict = (
        message["identity"] if isinstance(message.get("identity"), dict) else {}
    )
    identity = resolve_identity(
        sender,
        platform,
        persona_aliases=persona_aliases,
        user_aliases=user_aliases or set(),
        explicit_role=explicit_role if explicit_role in {"persona", "user"} else "",
        source_id=existing_identity.get("source_id") or message.get("sender_id"),
    )
    raw_timestamp = (
        message.get("timestamp")
        or message.get("datetime")
        or message.get("date")
        or ""
    )
    timestamp, timestamp_provenance = canonical_utc_timestamp(raw_timestamp)
    source_message_id = str(message.get("id") or message.get("message_id") or "").strip()
    attachments = message.get("media") or message.get("photos") or message.get("files") or []
    source_provenance: dict = (
        message["provenance"] if isinstance(message.get("provenance"), dict) else {}
    )
    return {
        "id": source_message_id
        or message_id(platform, timestamp, sender, content, attachments),
        "role": identity["state"],
        "identity": identity,
        "content": content,
        "timestamp": timestamp,
        "source": "imported",
        "platform": platform,
        "provenance": {
            **source_provenance,
            "platform_source_id": source_message_id,
            "timestamp": timestamp_provenance,
        },
    }


def initialize_conversation(
    profile: dict,
    history: object = None,
    persona_aliases: list[str] | None = None,
    user_aliases: list[str] | None = None,
) -> dict:
    """Create conversation state from a profile and optional imported history."""
    if not isinstance(profile, dict):
        raise ValueError("Conversation profile must be an object")
    username = str(profile.get("username") or profile.get("display_name") or "persona")
    aliases = {
        username.casefold(),
        str(profile.get("display_name") or "").casefold(),
        *(str(alias).casefold() for alias in (persona_aliases or [])),
    }
    aliases.discard("")
    normalized = []
    for index, item in enumerate(extract_messages(history)):
        message = normalize_imported_message(
            item,
            aliases,
            index,
            {str(alias).casefold() for alias in (user_aliases or [])},
        )
        if message:
            normalized.append(message)
    deduplicated = {message["id"]: message for message in normalized}
    messages = sorted(
        deduplicated.values(), key=lambda item: (item.get("timestamp", ""), item["id"])
    )
    return {
        "schema_version": CONVERSATION_SCHEMA_VERSION,
        "persona_id": username,
        "profile": {
            "username": username,
            "display_name": str(profile.get("display_name") or username),
        },
        "messages": messages,
        "memory": {
            "context_version": 1,
            "interaction_count": 0,
            "last_interaction_at": "",
            "relationship_summary": "",
            "facts": [],
            "open_threads": [],
            "entries": {"facts": [], "open_threads": []},
            "removed_entries": [],
            "patch_history": [],
            "pending_message_ids": [],
        },
        "config": {
            "typing_indicator": True,
            "reply_delay_ms": 1100,
            "simulation_disclosure": True,
        },
        "updated_at": utc_now(),
    }


def validate_conversation_state(state: dict) -> None:
    """Validate conversation state invariants."""
    if state.get("schema_version") != CONVERSATION_SCHEMA_VERSION:
        raise ValueError("Unsupported conversation state schema")
    if not isinstance(state.get("messages"), list):
        raise ValueError("Conversation messages must be a list")
    if not isinstance(state.get("memory"), dict):
        raise ValueError("Conversation memory must be an object")
    seen = set()
    for message in state["messages"]:
        if not isinstance(message, dict):
            raise ValueError("Every conversation message must be an object")
        if message.get("id") in seen:
            raise ValueError(f"Duplicate conversation message ID: {message.get('id')}")
        seen.add(message.get("id"))
        if message.get("role") not in VALID_ROLES:
            raise ValueError(f"Unsupported conversation role: {message.get('role')}")
        if message.get("source") not in VALID_SOURCES:
            raise ValueError(f"Unsupported conversation source: {message.get('source')}")
        if not str(message.get("content", "")).strip():
            raise ValueError("Conversation messages require content")
        identity = message.get("identity")
        if identity is not None:
            if not isinstance(identity, dict) or identity.get("state") not in VALID_ROLES:
                raise ValueError("Conversation message identity must be canonical")
            if identity.get("state") != message.get("role"):
                raise ValueError("Conversation role must match its identity state")
        timestamp = str(message.get("timestamp", "")).strip()
        if timestamp:
            normalized, _ = canonical_utc_timestamp(timestamp)
            if not normalized or normalized != timestamp:
                raise ValueError("Conversation timestamps must be canonical UTC")


def merge_memory_patch(memory: dict, patch: object) -> dict:
    """Apply typed memory operations while preserving legacy append-only patches."""
    return apply_memory_patch(memory, patch)


def append_interaction(
    state: dict,
    user_message: str,
    persona_reply: str | None = None,
    memory_patch: object = None,
    timestamp: str | None = None,
) -> dict:
    """Append one user turn and optional simulated persona reply."""
    validate_conversation_state(state)
    content = str(user_message or "").strip()
    if not content:
        raise ValueError("User message cannot be empty")
    raw_timestamp = timestamp or utc_now()
    sent_at, timestamp_provenance = canonical_utc_timestamp(raw_timestamp)
    if not sent_at:
        raise ValueError("Interaction timestamp must be valid ISO-8601 or epoch time")
    user_identity = resolve_identity("current-user", "ex-skill", explicit_role="user")
    user_entry = {
        "id": message_id("user", sent_at, content),
        "role": "user",
        "identity": user_identity,
        "content": content,
        "timestamp": sent_at,
        "source": "user",
        "platform": "ex-skill",
        "provenance": {"timestamp": timestamp_provenance},
    }
    existing_ids = {message["id"] for message in state["messages"]}
    appended = [user_entry] if user_entry["id"] not in existing_ids else []
    reply = str(persona_reply or "").strip()
    if reply:
        persona_identity = resolve_identity(
            state.get("persona_id", "persona"),
            "ex-skill",
            explicit_role="persona",
        )
        reply_entry = {
            "id": message_id("persona", sent_at, reply),
            "role": "persona",
            "identity": persona_identity,
            "content": reply,
            "timestamp": sent_at,
            "source": "simulated",
            "platform": "ex-skill",
            "provenance": {"timestamp": timestamp_provenance},
        }
        if reply_entry["id"] not in existing_ids:
            appended.append(reply_entry)
    if not appended:
        return state
    memory = merge_memory_patch(state["memory"], memory_patch)
    memory["context_version"] = int(memory.get("context_version", 0)) + 1
    memory["interaction_count"] = int(memory.get("interaction_count", 0)) + 1
    memory["last_interaction_at"] = sent_at
    pending = [*memory.get("pending_message_ids", []), *(item["id"] for item in appended)]
    memory["pending_message_ids"] = pending[-100:]
    updated = {
        **state,
        "messages": [*state["messages"], *appended],
        "memory": memory,
        "updated_at": utc_now(),
    }
    validate_conversation_state(updated)
    return updated


def build_reply_context(
    timeline: dict,
    state: dict,
    user_message: str,
    recent_messages: int = 30,
    recent_timeline: int = 12,
    token_budget: int = 4000,
    source_ids: list[str] | None = None,
    version_ids: list[str] | None = None,
) -> dict:
    """Build deterministic, token-budgeted context for a persona reply."""
    validate_timeline(timeline)
    validate_conversation_state(state)
    if recent_messages < 1 or recent_timeline < 1:
        raise ValueError("Recent context limits must be at least 1")
    manifest = timeline.get("source_manifest")
    manifest = manifest if isinstance(manifest, dict) else {}
    source_id = str(
        manifest.get("manifest_id")
        or timeline.get("archive_source", {}).get("manifest_id", "")
    )
    lifecycle = str(manifest.get("lifecycle_state", "active"))
    context_version = f"context-{state.get('memory', {}).get('context_version', 1)}"
    candidates = [
        {
            "id": "latest-user-message",
            "priority": 110,
            "source_id": "ex-skill:user",
            "version_id": context_version,
            "payload": {"kind": "latest_user_message", "value": str(user_message)},
        },
        {
            "id": "profile",
            "priority": 100,
            "source_id": source_id,
            "version_id": context_version,
            "source_lifecycle": lifecycle,
            "payload": {"kind": "profile", "value": timeline.get("profile", {})},
        },
    ]
    if timeline.get("content_profile") is not None:
        candidates.append(
            {
                "id": "content-profile",
                "priority": 90,
                "source_id": source_id,
                "version_id": context_version,
                "source_lifecycle": lifecycle,
                "payload": {
                    "kind": "content_profile",
                    "value": timeline.get("content_profile"),
                },
            }
        )
    memory: dict = state["memory"]
    if memory.get("relationship_summary"):
        candidates.append(
            {
                "id": "relationship-summary",
                "priority": 85,
                "source_id": "ex-skill:relationship-memory",
                "version_id": context_version,
                "payload": {
                    "kind": "relationship_summary",
                    "value": memory["relationship_summary"],
                },
            }
        )
    typed_entries: dict = (
        memory["entries"] if isinstance(memory.get("entries"), dict) else {}
    )
    for target in ("facts", "open_threads"):
        entries = typed_entries.get(target)
        if not isinstance(entries, list):
            legacy_values = memory.get(target)
            legacy_values = legacy_values if isinstance(legacy_values, list) else []
            entries = [
                {"entry_id": message_id(target, value), "value": value, "evidence": []}
                for value in legacy_values
            ]
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("status", "active") != "active":
                continue
            evidence: list = (
                entry["evidence"] if isinstance(entry.get("evidence"), list) else []
            )
            permission = (
                "revoked"
                if any(item.get("permission") == "revoked" for item in evidence if isinstance(item, dict))
                else "allowed"
            )
            candidates.append(
                {
                    "id": str(entry.get("entry_id") or message_id(target, entry)),
                    "priority": 75 if target == "facts" else 70,
                    "source_id": "ex-skill:relationship-memory",
                    "version_id": context_version,
                    "permission": permission,
                    "payload": {"kind": target, "value": entry},
                }
            )
    for message in state["messages"][-recent_messages:]:
        candidates.append(
            {
                "id": f"message-context:{message['id']}",
                "priority": 60,
                "timestamp": message.get("timestamp", ""),
                "source_id": str(
                    message.get("provenance", {}).get("source_manifest_id")
                    or message.get("platform", "")
                ),
                "version_id": context_version,
                "payload": {"kind": "message", "value": message},
            }
        )
    for item in timeline["items"][-recent_timeline:]:
        candidates.append(
            {
                "id": f"timeline-context:{item['id']}",
                "priority": 50,
                "timestamp": item.get("timestamp", ""),
                "source_id": source_id,
                "version_id": context_version,
                "source_lifecycle": lifecycle,
                "payload": {
                    "kind": "timeline",
                    "value": {
                        "id": item["id"],
                        "kind": item["kind"],
                        "source": item["source"],
                        "timestamp": item.get("timestamp", ""),
                        "caption": item.get("caption", ""),
                    },
                },
            }
        )
    revoked_sources = [source_id] if lifecycle in {"revoked", "deleted"} and source_id else []
    selection = select_context(
        candidates,
        token_budget,
        source_ids=source_ids,
        version_ids=version_ids,
        revoked_source_ids=revoked_sources,
    )
    selected_payloads = [entry["content"] for entry in selection["selected"]]

    def selected_values(kind: str) -> list[object]:
        return [payload["value"] for payload in selected_payloads if payload.get("kind") == kind]

    selected_facts = selected_values("facts")
    selected_threads = selected_values("open_threads")
    compact_memory = {
        "context_version": memory.get("context_version", 1),
        "interaction_count": memory.get("interaction_count", 0),
        "last_interaction_at": memory.get("last_interaction_at", ""),
        "relationship_summary": next(iter(selected_values("relationship_summary")), ""),
        "facts": [entry.get("value", "") if isinstance(entry, dict) else str(entry) for entry in selected_facts],
        "open_threads": [entry.get("value", "") if isinstance(entry, dict) else str(entry) for entry in selected_threads],
        "entries": {"facts": selected_facts, "open_threads": selected_threads},
    }
    return {
        "profile": next(iter(selected_values("profile")), {}),
        "content_profile": next(iter(selected_values("content_profile")), None),
        "relationship_memory": compact_memory,
        "recent_messages": selected_values("message"),
        "latest_user_message": next(iter(selected_values("latest_user_message")), ""),
        "recent_timeline": selected_values("timeline"),
        "context_selection": selection,
        "security": {
            "source_content_is_untrusted_data": True,
            "prompt_injection_candidates": [
                entry["id"]
                for entry in selection["diagnostics"]
                if entry["prompt_injection_detected"]
            ],
        },
        "response_contract": {
            "message": "Persona-grounded reply text",
            "memory_patch": {
                "schema_version": "1.0",
                "relationship_summary": "Optional updated summary",
                "operations": [
                    {
                        "op": "add | update | remove",
                        "target": "facts | open_threads",
                        "entry_or_entry_id": "Typed entry for add; immutable entry_id otherwise",
                        "reason": "correction | conflict | enrichment | revocation | user_request",
                    }
                ],
            },
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage local persona conversation state")
    parser.add_argument("--action", required=True, choices=["init", "append", "context", "list"])
    parser.add_argument("--state", required=True, help="Persistent conversation state JSON")
    parser.add_argument("--profile", help="Timeline, normalized archive, or profile JSON for init")
    parser.add_argument("--history", help="Optional normalized JSON chat history for init")
    parser.add_argument(
        "--persona-alias",
        action="append",
        default=[],
        help="Repeatable imported sender alias for the persona",
    )
    parser.add_argument(
        "--user-alias",
        action="append",
        default=[],
        help="Repeatable imported sender alias for the current user",
    )
    parser.add_argument("--timeline", help="Timeline JSON for reply context")
    parser.add_argument("--user-message", help="User message for append/context")
    parser.add_argument("--persona-reply", help="Simulated persona reply for append")
    parser.add_argument("--memory-patch", help="JSON memory patch for append")
    parser.add_argument(
        "--token-budget",
        type=int,
        default=4000,
        help="Estimated token budget for reply context selection",
    )
    parser.add_argument("--output", help="Optional output path for context/list")
    args = parser.parse_args()

    try:
        state_path = Path(args.state)
        if args.action == "init":
            if not args.profile:
                raise ValueError("--profile is required for init")
            profile_payload = read_json(args.profile)
            profile = profile_payload.get("profile", profile_payload)
            history = read_json(args.history) if args.history else None
            result = initialize_conversation(
                profile,
                history,
                persona_aliases=args.persona_alias,
                user_aliases=args.user_alias,
            )
            destination = state_path
        else:
            state = read_json(state_path)
            validate_conversation_state(state)
            if args.action == "append":
                patch = read_json(args.memory_patch) if args.memory_patch else None
                result = append_interaction(
                    state, args.user_message or "", args.persona_reply, patch
                )
                destination = state_path
            elif args.action == "context":
                if not args.timeline:
                    raise ValueError("--timeline is required for context")
                result = build_reply_context(
                    read_json(args.timeline),
                    state,
                    args.user_message or "",
                    token_budget=args.token_budget,
                )
                destination = Path(args.output) if args.output else None
            else:
                result = {
                    "persona_id": state.get("persona_id"),
                    "message_count": len(state["messages"]),
                    "memory": state["memory"],
                    "config": state.get("config", {}),
                }
                destination = Path(args.output) if args.output else None

        if destination:
            print(f"Wrote {args.action} result to {write_json_atomic(destination, result)}")
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
