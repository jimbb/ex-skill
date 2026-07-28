#!/usr/bin/env python3
"""Persist imported and generated Instagram content in one local timeline."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from .instagram_archive_parser import SCHEMA_VERSION, stable_id
    from .portable_contracts import (
        build_generation_attempt,
        canonical_utc_timestamp,
        record_generation_attempt,
        select_context,
        validate_ordered_media,
        validate_source_manifest,
    )
except ImportError:  # Direct script execution.
    from instagram_archive_parser import SCHEMA_VERSION, stable_id
    from portable_contracts import (
        build_generation_attempt,
        canonical_utc_timestamp,
        record_generation_attempt,
        select_context,
        validate_ordered_media,
        validate_source_manifest,
    )


TIMELINE_SCHEMA_VERSION = "1.0"
VALID_KINDS = {"post", "story"}
VALID_MEDIA_TYPES = {"image", "video", "audio", "file"}


def utc_now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def read_json(path: str | Path) -> dict:
    """Read a JSON object with a clear schema error."""
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def write_json_atomic(path: str | Path, value: dict) -> Path:
    """Write JSON through a sibling temporary file to avoid partial state."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(output)
    return output


def validate_archive(archive: dict) -> None:
    if archive.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported normalized Instagram archive schema")
    for key in ("profile", "posts", "stories"):
        if key not in archive:
            raise ValueError(f"Normalized archive is missing '{key}'")


def imported_item(item: dict, kind: str) -> dict:
    """Convert a normalized archive item into a timeline item."""
    source_provenance: dict = (
        item["provenance"] if isinstance(item.get("provenance"), dict) else {}
    )
    return {
        "id": item["id"],
        "kind": kind,
        "source": "imported",
        "timestamp": item.get("timestamp", ""),
        "caption": item.get("caption", ""),
        "media": validate_ordered_media(item.get("media", [])),
        "metadata": item.get("metadata", {}),
        "provenance": {
            **source_provenance,
            "source_file": item.get("source_file", ""),
        },
    }


def initialize_timeline(archive: dict, existing: dict | None = None) -> dict:
    """Initialize or safely resync a timeline while preserving generated items."""
    validate_archive(archive)
    imported = [
        *(imported_item(item, "post") for item in archive["posts"]),
        *(imported_item(item, "story") for item in archive["stories"]),
    ]
    generated = []
    content_profile = None
    history = []
    created_at = utc_now()
    if existing:
        validate_timeline(existing)
        generated = [item for item in existing["items"] if item["source"] == "generated"]
        content_profile = existing.get("content_profile")
        history = existing.get("generation_history", [])
        created_at = existing.get("created_at", created_at)

    by_id = {item["id"]: item for item in [*imported, *generated]}
    items = sorted(by_id.values(), key=lambda item: (item.get("timestamp", ""), item["id"]))
    return {
        "schema_version": TIMELINE_SCHEMA_VERSION,
        "created_at": created_at,
        "updated_at": utc_now(),
        "archive_source": archive.get("source", {}),
        "source_manifest": archive.get("source_manifest"),
        "profile": archive["profile"],
        "content_profile": content_profile,
        "content_profile_evidence": archive.get("content_profile_evidence", {}),
        "items": items,
        "generation_history": history,
    }


def validate_timeline(timeline: dict) -> None:
    """Validate persistent timeline invariants."""
    if timeline.get("schema_version") != TIMELINE_SCHEMA_VERSION:
        raise ValueError("Unsupported content timeline schema")
    if not isinstance(timeline.get("items"), list):
        raise ValueError("Timeline items must be a list")
    if timeline.get("source_manifest") is not None:
        validate_source_manifest(timeline["source_manifest"])
    seen = set()
    for item in timeline["items"]:
        if not isinstance(item, dict):
            raise ValueError("Every timeline item must be an object")
        if item.get("id") in seen:
            raise ValueError(f"Duplicate timeline item ID: {item.get('id')}")
        seen.add(item.get("id"))
        if item.get("kind") not in VALID_KINDS:
            raise ValueError(f"Unsupported timeline item kind: {item.get('kind')}")
        if item.get("source") not in {"imported", "generated"}:
            raise ValueError(f"Unsupported timeline source: {item.get('source')}")
        validate_ordered_media(item.get("media", []))


def set_content_profile(timeline: dict, content_profile: dict) -> dict:
    """Attach an agent-derived content profile to timeline state."""
    validate_timeline(timeline)
    required = {"voice", "themes", "visual_style", "posting_habits", "confidence", "evidence"}
    missing = sorted(required - content_profile.keys())
    if missing:
        raise ValueError(f"Content profile is missing required fields: {', '.join(missing)}")
    updated = {**timeline, "content_profile": content_profile, "updated_at": utc_now()}
    return updated


def validate_media(media: object) -> list[dict]:
    if media is None:
        return []
    if not isinstance(media, list):
        raise ValueError("Generated item media must be a list")
    ordered = validate_ordered_media(media)
    normalized = []
    for entry in ordered:
        if not isinstance(entry, dict):
            raise ValueError("Generated media entries must be objects")
        media_kind = entry.get("type", "image")
        if media_kind not in VALID_MEDIA_TYPES:
            raise ValueError(f"Unsupported generated media type: {media_kind}")
        path = entry.get("path", "")
        prompt = entry.get("prompt", "")
        if not path and not prompt:
            raise ValueError("Generated media needs a local path or a generation prompt")
        normalized.append({
            "order": entry["order"],
            "type": media_kind,
            "path": str(path),
            "prompt": str(prompt),
            "alt": str(entry.get("alt", "")),
        })
    return normalized


def normalize_generated_item(item: object, batch_context: object, index: int) -> dict:
    """Validate and normalize one generated post or story."""
    if not isinstance(item, dict):
        raise ValueError("Generated batch items must be objects")
    kind = item.get("kind")
    if kind not in VALID_KINDS:
        raise ValueError(f"Generated item kind must be one of: {', '.join(sorted(VALID_KINDS))}")
    raw_timestamp = item.get("timestamp", "")
    if not str(raw_timestamp).strip():
        raise ValueError("Generated items require a simulated timestamp")
    timestamp, timestamp_provenance = canonical_utc_timestamp(raw_timestamp)
    if not timestamp:
        raise ValueError(f"Generated item timestamp is not ISO-8601: {raw_timestamp}")
    caption = str(item.get("caption", "")).strip()
    media = validate_media(item.get("media"))
    if not caption and not media:
        raise ValueError("Generated items require a caption or media")
    item_id = str(item.get("id", "")).strip() or stable_id(
        f"generated-{kind}", timestamp, caption, json.dumps(media, sort_keys=True)
    )
    return {
        "id": item_id,
        "kind": kind,
        "source": "generated",
        "timestamp": timestamp,
        "caption": caption,
        "media": media,
        "provenance": {
            "generation_context": batch_context,
            "grounding": item.get("grounding", []),
            "timestamp": timestamp_provenance,
        },
    }


def append_generated_batch(timeline: dict, batch: dict) -> tuple[dict, list[str]]:
    """Append accepted output and preserve every immutable generation attempt."""
    validate_timeline(timeline)
    if not isinstance(batch, dict):
        raise ValueError("Generated batch must be an object")
    status = str(batch.get("status", "accepted")).strip().casefold()
    if status != "accepted":
        attempt = build_generation_attempt(
            batch,
            status=status,
            error=batch.get("error", ""),
        )
        updated = record_generation_attempt(timeline, attempt)
        updated["updated_at"] = utc_now()
        return updated, []
    items = batch.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("Generated batch must contain a non-empty 'items' list")
    context = batch.get("context", {})
    normalized = [normalize_generated_item(item, context, index) for index, item in enumerate(items)]
    existing_by_id = {item["id"]: item for item in timeline["items"]}
    for item in normalized:
        existing = existing_by_id.get(item["id"])
        if existing is not None and json.dumps(existing, sort_keys=True) != json.dumps(item, sort_keys=True):
            raise ValueError(f"Generated item ID conflicts with existing content: {item['id']}")
    existing_ids = set(existing_by_id)
    appended = [item for item in normalized if item["id"] not in existing_ids]
    batch_id = str(batch.get("batch_id", "")).strip() or stable_id(
        "generation-batch", json.dumps(context, sort_keys=True), *(item["id"] for item in normalized)
    )
    attempt = build_generation_attempt(
        {**batch, "batch_id": batch_id},
        status="accepted",
        item_ids=[item["id"] for item in normalized],
    )
    attempted_timeline = record_generation_attempt(timeline, attempt)
    if not appended:
        return attempted_timeline, []
    all_items = sorted(
        [*timeline["items"], *appended],
        key=lambda item: (item.get("timestamp", ""), item["id"]),
    )
    updated = {
        **attempted_timeline,
        "items": all_items,
        "updated_at": utc_now(),
    }
    return updated, [item["id"] for item in appended]


def build_generation_context(
    timeline: dict,
    supplied_context: object,
    recent: int = 20,
    token_budget: int = 6000,
    source_ids: list[str] | None = None,
    version_ids: list[str] | None = None,
) -> dict:
    """Build deterministic token-budgeted generation context with diagnostics."""
    validate_timeline(timeline)
    if recent < 1:
        raise ValueError("Recent item count must be at least 1")
    manifest = timeline.get("source_manifest")
    manifest = manifest if isinstance(manifest, dict) else {}
    source_id = str(
        manifest.get("manifest_id")
        or timeline.get("archive_source", {}).get("manifest_id", "")
    )
    lifecycle = str(manifest.get("lifecycle_state", "active"))
    version_id = str(timeline.get("updated_at", ""))
    candidates = [
        {
            "id": "supplied-context",
            "priority": 110,
            "source_id": "ex-skill:user-context",
            "version_id": version_id,
            "payload": {"kind": "supplied_context", "value": supplied_context},
        },
        {
            "id": "generation-profile",
            "priority": 100,
            "source_id": source_id,
            "version_id": version_id,
            "source_lifecycle": lifecycle,
            "payload": {"kind": "profile", "value": timeline.get("profile", {})},
        },
    ]
    if timeline.get("content_profile") is not None:
        candidates.append(
            {
                "id": "generation-content-profile",
                "priority": 95,
                "source_id": source_id,
                "version_id": version_id,
                "source_lifecycle": lifecycle,
                "payload": {
                    "kind": "content_profile",
                    "value": timeline.get("content_profile"),
                },
            }
        )
    for item in timeline["items"][-recent:]:
        compact = {
            "id": item["id"],
            "kind": item["kind"],
            "source": item["source"],
            "timestamp": item.get("timestamp", ""),
            "caption": item.get("caption", ""),
            "media": [
                {
                    key: media.get(key, "")
                    for key in ("order", "type", "path", "prompt", "alt")
                }
                for media in item.get("media", [])
            ],
        }
        candidates.append(
            {
                "id": f"generation-timeline:{item['id']}",
                "priority": 70 if item["source"] == "imported" else 60,
                "timestamp": item.get("timestamp", ""),
                "source_id": source_id if item["source"] == "imported" else "ex-skill:generated",
                "version_id": version_id,
                "source_lifecycle": lifecycle if item["source"] == "imported" else "active",
                "payload": {"kind": "timeline", "value": compact},
            }
        )
    for attempt in timeline.get("generation_history", [])[-10:]:
        if not isinstance(attempt, dict):
            continue
        candidates.append(
            {
                "id": f"prior-attempt:{attempt.get('attempt_id') or attempt.get('batch_id')}",
                "priority": 40,
                "timestamp": attempt.get("created_at", attempt.get("appended_at", "")),
                "source_id": "ex-skill:generation",
                "version_id": version_id,
                "payload": {"kind": "generation_attempt", "value": attempt},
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
    payloads = [entry["content"] for entry in selection["selected"]]

    def values(kind: str) -> list[object]:
        return [payload["value"] for payload in payloads if payload.get("kind") == kind]

    return {
        "profile": next(iter(values("profile")), {}),
        "content_profile": next(iter(values("content_profile")), None),
        "supplied_context": next(iter(values("supplied_context")), ""),
        "recent_timeline": values("timeline"),
        "prior_generation_batches": values("generation_attempt"),
        "context_selection": selection,
        "security": {
            "source_content_is_untrusted_data": True,
            "prompt_injection_candidates": [
                entry["id"]
                for entry in selection["diagnostics"]
                if entry["prompt_injection_detected"]
            ],
        },
    }


def parse_context(args: argparse.Namespace) -> object:
    if args.context_file:
        path = Path(args.context_file)
        text = path.read_text(encoding="utf-8")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text.strip()
    return args.context or ""


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage a mixed imported/generated Instagram timeline")
    parser.add_argument("--action", required=True, choices=["init", "evidence", "set-profile", "context", "append", "list"])
    parser.add_argument("--archive", help="Normalized Instagram archive JSON")
    parser.add_argument("--timeline", help="Persistent timeline JSON")
    parser.add_argument("--content-profile", help="Agent-derived content profile JSON")
    parser.add_argument("--batch", help="Generated content batch JSON")
    parser.add_argument("--context", help="Short supplied generation context")
    parser.add_argument("--context-file", help="Text or JSON supplied generation context")
    parser.add_argument("--recent", type=int, default=20, help="Recent timeline items included in generation context")
    parser.add_argument(
        "--token-budget",
        type=int,
        default=6000,
        help="Estimated token budget for generation context selection",
    )
    parser.add_argument("--output", help="Output JSON path for evidence or generation context")
    args = parser.parse_args()

    try:
        if args.action in {"init", "evidence"}:
            if not args.archive:
                raise ValueError(f"--archive is required for {args.action}")
            archive = read_json(args.archive)
            validate_archive(archive)
            if args.action == "evidence":
                result = archive.get("content_profile_evidence", {})
                destination = args.output
            else:
                if not args.timeline:
                    raise ValueError("--timeline is required for init")
                existing = read_json(args.timeline) if Path(args.timeline).exists() else None
                result = initialize_timeline(archive, existing)
                destination = args.timeline
        else:
            if not args.timeline:
                raise ValueError(f"--timeline is required for {args.action}")
            timeline = read_json(args.timeline)
            validate_timeline(timeline)
            if args.action == "set-profile":
                if not args.content_profile:
                    raise ValueError("--content-profile is required for set-profile")
                result = set_content_profile(timeline, read_json(args.content_profile))
                destination = args.timeline
            elif args.action == "context":
                result = build_generation_context(
                    timeline,
                    parse_context(args),
                    args.recent,
                    args.token_budget,
                )
                destination = args.output
            elif args.action == "append":
                if not args.batch:
                    raise ValueError("--batch is required for append")
                result, appended = append_generated_batch(timeline, read_json(args.batch))
                destination = args.timeline
                if not appended:
                    print("Generated batch was already present; timeline was unchanged")
                    return
            else:
                counts = {
                    f"{source}_{kind}": sum(
                        item["source"] == source and item["kind"] == kind for item in timeline["items"]
                    )
                    for source in ("imported", "generated")
                    for kind in sorted(VALID_KINDS)
                }
                result = {"profile": timeline.get("profile", {}), "counts": counts, "items": timeline["items"]}
                destination = args.output

        if destination:
            written = write_json_atomic(destination, result)
            print(f"Wrote {args.action} result to {written}")
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
