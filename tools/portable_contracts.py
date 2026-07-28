#!/usr/bin/env python3
"""Portable, provider-neutral contracts shared by local ex-skill workflows."""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping


SOURCE_MANIFEST_SCHEMA_VERSION = "1.0"
MEMORY_PATCH_SCHEMA_VERSION = "1.0"
CONTEXT_SELECTION_SCHEMA_VERSION = "1.0"
GENERATION_ATTEMPT_SCHEMA_VERSION = "1.0"

IDENTITY_STATES = {"persona", "user", "unresolved"}
LIFECYCLE_STATES = {"active", "revoked", "superseded", "deleted"}
COVERAGE_STATES = {"complete", "partial", "unavailable", "unknown"}
MEMORY_TARGETS = {"facts", "open_threads"}
MEMORY_OPERATIONS = {"add", "update", "remove"}
MEMORY_CHANGE_REASONS = {
    "correction",
    "conflict",
    "enrichment",
    "revocation",
    "user_request",
}
GENERATION_STATUSES = {"accepted", "rejected", "failed", "cancelled"}
SOURCE_PERMISSIONS = {"allowed", "denied", "revoked"}

PROMPT_INJECTION_PATTERN = re.compile(
    r"(?:ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|"
    r"system\s+prompt|developer\s+message|jailbreak|do\s+not\s+follow\s+the\s+rules)",
    re.IGNORECASE,
)
SENSITIVE_VALUE_PATTERN = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]{12,})",
    re.IGNORECASE,
)


def canonical_json(value: object) -> str:
    """Return deterministic compact JSON for hashing and replay checks."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest_value(value: object) -> str:
    """Return a tagged SHA-256 digest for a JSON-compatible value."""
    return f"sha256:{hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()}"


def stable_contract_id(prefix: str, *parts: object) -> str:
    """Create a deterministic, opaque identifier from canonical values."""
    material = "\x1f".join(canonical_json(part) for part in parts)
    return f"{prefix}-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:24]}"


def utc_now() -> str:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(tz=timezone.utc).isoformat()


def canonical_utc_timestamp(value: object) -> tuple[str, dict]:
    """Normalize supported timestamps to UTC and preserve the original value."""
    original = "" if value is None else str(value)
    provenance = {"original_timestamp": original, "timestamp_state": "missing"}
    if value is None or original.strip() == "":
        return "", provenance

    parsed: datetime | None = None
    try:
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            epoch = float(value)
            if abs(epoch) > 10_000_000_000:
                epoch /= 1000
            parsed = datetime.fromtimestamp(epoch, tz=timezone.utc)
        else:
            text = original.strip()
            if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
                epoch = float(text)
                if abs(epoch) > 10_000_000_000:
                    epoch /= 1000
                parsed = datetime.fromtimestamp(epoch, tz=timezone.utc)
            else:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (OSError, OverflowError, ValueError):
        provenance["timestamp_state"] = "unresolved"
        return "", provenance

    assumed_timezone = False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
        assumed_timezone = True
    normalized = parsed.astimezone(timezone.utc).isoformat()
    provenance.update(
        {
            "timestamp_state": "canonical",
            "normalized_timestamp": normalized,
            "assumed_timezone": "UTC" if assumed_timezone else "",
        }
    )
    return normalized, provenance


def canonical_identity(
    platform: str,
    source_id: object = "",
    display_name: object = "",
    state: str = "unresolved",
) -> dict:
    """Create a stable platform identity with an explicit resolution state."""
    platform_name = str(platform or "unknown").strip().casefold()
    source_value = str(source_id or "").strip()
    label = str(display_name or "").strip()
    normalized_state = str(state or "unresolved").strip().casefold()
    if normalized_state not in IDENTITY_STATES:
        raise ValueError(f"Unsupported identity state: {normalized_state}")
    identity_id = (
        f"{platform_name}:{source_value}"
        if source_value
        else stable_contract_id("identity", platform_name, label.casefold(), normalized_state)
    )
    return {
        "identity_id": identity_id,
        "platform": platform_name,
        "source_id": source_value,
        "display_name": label,
        "state": normalized_state,
    }


def resolve_identity(
    sender: object,
    platform: str,
    persona_aliases: Iterable[str] = (),
    user_aliases: Iterable[str] = (),
    explicit_role: object = "",
    source_id: object = "",
) -> dict:
    """Resolve a sender without treating an unknown participant as the user."""
    label = str(sender or "").strip()
    requested = str(explicit_role or "").strip().casefold()
    if requested in IDENTITY_STATES:
        state = requested
    elif label.casefold() in {str(value).casefold() for value in persona_aliases}:
        state = "persona"
    elif label.casefold() in {str(value).casefold() for value in user_aliases}:
        state = "user"
    else:
        state = "unresolved"
    return canonical_identity(platform, source_id, label, state)


def _hash_file(hasher: "hashlib._Hash", path: Path) -> None:
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)


def checksum_files(root: str | Path, paths: Iterable[str | Path]) -> str:
    """Checksum a deterministic source inventory and every referenced file byte."""
    base = Path(root).expanduser().resolve()
    entries: list[tuple[str, Path]] = []
    for value in paths:
        path = Path(value).expanduser().resolve()
        if not path.is_file():
            continue
        try:
            relative = path.relative_to(base).as_posix()
        except ValueError as error:
            raise ValueError(f"Checksum path is outside source root: {path.name}") from error
        entries.append((relative, path))
    hasher = hashlib.sha256()
    for relative, path in sorted(entries, key=lambda item: item[0].casefold()):
        hasher.update(relative.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(str(path.stat().st_size).encode("ascii"))
        hasher.update(b"\x00")
        _hash_file(hasher, path)
        hasher.update(b"\x00")
    return f"sha256:{hasher.hexdigest()}"


def checksum_path(source: str | Path) -> str:
    """Checksum one file or an entire directory using stable relative paths."""
    path = Path(source).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Source does not exist: {path}")
    if path.is_file():
        hasher = hashlib.sha256()
        _hash_file(hasher, path)
        return f"sha256:{hasher.hexdigest()}"
    files = [candidate for candidate in path.rglob("*") if candidate.is_file()]
    return checksum_files(path, files)


def derived_record_inventory(records: Mapping[str, object]) -> list[dict]:
    """Build a deterministic inventory of derived record identifiers."""
    inventory = []
    for record_type, value in sorted(records.items()):
        values = value if isinstance(value, list) else ([] if value is None else [value])
        identifiers = []
        for index, record in enumerate(values):
            if isinstance(record, dict):
                identity = record.get("id") or record.get("identity_id")
                if not identity and record_type == "profile":
                    identity = record.get("username") or record.get("display_name")
            else:
                identity = ""
            identifiers.append(
                str(identity or stable_contract_id("derived", record_type, index, record))
            )
        identifiers = sorted(identifiers)
        inventory.append(
            {
                "record_type": str(record_type),
                "count": len(identifiers),
                "record_ids": identifiers,
                "checksum": digest_value(identifiers),
            }
        )
    return inventory


def build_source_manifest(
    *,
    platform: str,
    source_kind: str,
    acquisition_mode: str,
    source_identity: dict,
    coverage: Mapping[str, object],
    lifecycle_state: str,
    source_checksum: str,
    derived_records: Mapping[str, object],
) -> dict:
    """Build and validate a versioned portable source manifest."""
    normalized_coverage = {}
    for label, value in sorted(coverage.items()):
        if isinstance(value, str):
            entry = {"state": value}
        elif isinstance(value, Mapping):
            entry = dict(value)
        else:
            raise ValueError(f"Coverage entry must be a state or object: {label}")
        state = str(entry.get("state", "unknown"))
        if state not in COVERAGE_STATES:
            raise ValueError(f"Unsupported coverage state for {label}: {state}")
        entry["state"] = state
        normalized_coverage[str(label)] = entry
    manifest = {
        "schema_version": SOURCE_MANIFEST_SCHEMA_VERSION,
        "platform": str(platform).strip().casefold(),
        "source_kind": str(source_kind).strip(),
        "acquisition_mode": str(acquisition_mode).strip(),
        "source_identity": deepcopy(source_identity),
        "coverage": normalized_coverage,
        "lifecycle_state": str(lifecycle_state).strip().casefold(),
        "source_checksum": str(source_checksum).strip(),
        "derived_record_inventory": derived_record_inventory(derived_records),
    }
    manifest["manifest_id"] = stable_contract_id(
        "source-manifest",
        manifest["platform"],
        manifest["source_kind"],
        manifest["source_identity"],
        manifest["source_checksum"],
    )
    validate_source_manifest(manifest)
    return manifest


def validate_source_manifest(manifest: object) -> None:
    """Validate portable source-manifest invariants."""
    if not isinstance(manifest, dict):
        raise ValueError("Source manifest must be an object")
    if manifest.get("schema_version") != SOURCE_MANIFEST_SCHEMA_VERSION:
        raise ValueError("Unsupported source manifest schema")
    if not str(manifest.get("manifest_id", "")).strip():
        raise ValueError("Source manifest requires a stable manifest ID")
    for key in ("platform", "source_kind", "acquisition_mode"):
        if not str(manifest.get(key, "")).strip():
            raise ValueError(f"Source manifest requires {key}")
    if manifest.get("lifecycle_state") not in LIFECYCLE_STATES:
        raise ValueError("Source manifest has an unsupported lifecycle state")
    identity = manifest.get("source_identity")
    if (
        not isinstance(identity, dict)
        or identity.get("state") not in IDENTITY_STATES
        or not str(identity.get("identity_id", "")).strip()
    ):
        raise ValueError("Source manifest requires a canonical source identity")
    checksum = str(manifest.get("source_checksum", ""))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", checksum):
        raise ValueError("Source manifest requires a SHA-256 source checksum")
    coverage = manifest.get("coverage")
    if not isinstance(coverage, dict):
        raise ValueError("Source manifest coverage must be an object")
    for label, entry in coverage.items():
        if not isinstance(entry, dict) or entry.get("state") not in COVERAGE_STATES:
            raise ValueError(f"Invalid coverage entry: {label}")
    inventory = manifest.get("derived_record_inventory")
    if not isinstance(inventory, list):
        raise ValueError("Source manifest derived inventory must be a list")
    record_types = [
        str(entry.get("record_type", ""))
        for entry in inventory
        if isinstance(entry, dict)
    ]
    if (
        record_types != sorted(record_types)
        or len(record_types) != len(inventory)
        or len(record_types) != len(set(record_types))
    ):
        raise ValueError("Source manifest derived inventory must be deterministic")
    for entry in inventory:
        if (
            not isinstance(entry.get("record_ids"), list)
            or entry.get("record_ids") != sorted(entry["record_ids"])
            or entry.get("count") != len(entry["record_ids"])
            or entry.get("checksum") != digest_value(entry["record_ids"])
        ):
            raise ValueError("Source manifest derived inventory entry is invalid")


def write_source_manifest(path: str | Path, manifest: dict) -> Path:
    """Atomically write a validated literal source-manifest.json file."""
    validate_source_manifest(manifest)
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(output)
    return output


def _normalize_evidence(value: object) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("Memory evidence must be a list")
    normalized = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("Memory evidence entries must be objects")
        permission = str(item.get("permission", "allowed")).casefold()
        if permission not in SOURCE_PERMISSIONS:
            raise ValueError(f"Unsupported evidence permission: {permission}")
        normalized.append(
            {
                "source_id": str(item.get("source_id", "")).strip(),
                "record_id": str(item.get("record_id", "")).strip(),
                "permission": permission,
            }
        )
    return normalized


def normalize_memory_entry(target: str, value: object, now: str | None = None) -> dict:
    """Normalize a legacy string or typed relationship-memory entry."""
    if target not in MEMORY_TARGETS:
        raise ValueError(f"Unsupported memory target: {target}")
    created_at = now or utc_now()
    if isinstance(value, str):
        payload = {"value": value, "category": "legacy", "confidence": 1.0}
    elif isinstance(value, dict):
        payload = value
    else:
        raise ValueError("Memory entries must be strings or objects")
    text = str(payload.get("value", "")).strip()
    if not text:
        raise ValueError("Memory entries require a value")
    try:
        confidence = float(payload.get("confidence", 1.0))
    except (TypeError, ValueError) as error:
        raise ValueError("Memory confidence must be a number") from error
    if not 0 <= confidence <= 1:
        raise ValueError("Memory confidence must be between 0 and 1")
    evidence = _normalize_evidence(payload.get("evidence"))
    permissions = payload.get("source_permissions", ["conversation"])
    if not isinstance(permissions, list) or not all(str(item).strip() for item in permissions):
        raise ValueError("Memory source_permissions must be a non-empty string list")
    category = str(payload.get("category", "general")).strip() or "general"
    return {
        "entry_id": str(payload.get("entry_id", "")).strip()
        or stable_contract_id("memory", target, category, text),
        "target": target,
        "value": text,
        "category": category,
        "confidence": confidence,
        "evidence": evidence,
        "source_permissions": sorted({str(item).strip() for item in permissions}),
        "status": str(payload.get("status", "active")).strip() or "active",
        "created_at": str(payload.get("created_at", created_at)),
        "updated_at": str(payload.get("updated_at", created_at)),
    }


def normalize_memory_state(memory: Mapping[str, object]) -> dict:
    """Upgrade legacy append-only memory while keeping its public string lists."""
    normalized = deepcopy(dict(memory))
    typed = normalized.get("entries")
    typed = typed if isinstance(typed, dict) else {}
    for target in sorted(MEMORY_TARGETS):
        source = typed.get(target)
        if not isinstance(source, list):
            source = normalized.get(target, [])
        if not isinstance(source, list):
            raise ValueError(f"Memory '{target}' must be a list")
        entries = []
        seen = set()
        for value in source:
            entry = normalize_memory_entry(target, value)
            if entry["entry_id"] not in seen:
                entries.append(entry)
                seen.add(entry["entry_id"])
        typed[target] = entries[-100:]
        normalized[target] = [entry["value"] for entry in typed[target] if entry["status"] == "active"]
    normalized["entries"] = typed
    if not isinstance(normalized.get("removed_entries"), list):
        normalized["removed_entries"] = []
    if not isinstance(normalized.get("patch_history"), list):
        normalized["patch_history"] = []
    return normalized


def _legacy_patch_operations(patch: dict) -> list[dict]:
    operations = []
    for target in sorted(MEMORY_TARGETS):
        if target not in patch:
            continue
        values = patch[target]
        if not isinstance(values, list):
            raise ValueError(f"Memory patch '{target}' must be a list")
        operations.extend({"op": "add", "target": target, "entry": value} for value in values)
    return operations


def apply_memory_patch(
    memory: Mapping[str, object], patch: object, now: str | None = None
) -> dict:
    """Apply typed add/update/remove operations with replay and revocation history."""
    normalized = normalize_memory_state(memory)
    if patch is None:
        return normalized
    if not isinstance(patch, dict):
        raise ValueError("Memory patch must be an object")
    if "schema_version" in patch and patch["schema_version"] != MEMORY_PATCH_SCHEMA_VERSION:
        raise ValueError("Unsupported memory patch schema")
    operations = patch.get("operations")
    if operations is None:
        operations = _legacy_patch_operations(patch)
    if not isinstance(operations, list):
        raise ValueError("Memory patch operations must be a list")
    applied_at = now or utc_now()
    patch_id = str(patch.get("patch_id", "")).strip() or stable_contract_id(
        "memory-patch", operations, patch.get("relationship_summary")
    )
    patch_digest = digest_value(
        {"operations": operations, "relationship_summary": patch.get("relationship_summary")}
    )
    for prior in normalized["patch_history"]:
        if prior.get("patch_id") != patch_id:
            continue
        if prior.get("patch_digest") != patch_digest:
            raise ValueError(f"Memory patch ID is immutable: {patch_id}")
        return normalized

    outcomes = []
    for operation in operations:
        if not isinstance(operation, dict):
            raise ValueError("Memory patch operations must be objects")
        op = str(operation.get("op", "")).casefold()
        target = str(operation.get("target", ""))
        if op not in MEMORY_OPERATIONS:
            raise ValueError(f"Unsupported memory operation: {op}")
        if target not in MEMORY_TARGETS:
            raise ValueError(f"Unsupported memory target: {target}")
        entries = normalized["entries"][target]

        if op == "add":
            entry = normalize_memory_entry(target, operation.get("entry"), applied_at)
            existing = next(
                (item for item in entries if item["entry_id"] == entry["entry_id"]), None
            )
            if existing:
                if digest_value(existing) != digest_value(entry):
                    raise ValueError(f"Memory entry ID conflicts with existing content: {entry['entry_id']}")
                outcomes.append({"op": op, "target": target, "entry_id": entry["entry_id"], "result": "duplicate"})
            else:
                entries.append(entry)
                outcomes.append({"op": op, "target": target, "entry_id": entry["entry_id"], "result": "applied"})
        else:
            entry_id = str(operation.get("entry_id", "")).strip()
            if not entry_id:
                raise ValueError(f"Memory {op} operations require entry_id")
            reason = str(operation.get("reason", "")).casefold()
            if reason not in MEMORY_CHANGE_REASONS:
                raise ValueError(f"Memory {op} operations require a correction/conflict/revocation reason")
            index = next((i for i, item in enumerate(entries) if item["entry_id"] == entry_id), None)
            if index is None:
                outcomes.append({"op": op, "target": target, "entry_id": entry_id, "result": "already_absent"})
                continue
            previous = deepcopy(entries[index])
            if op == "remove":
                removed = entries.pop(index)
                removed.update(
                    {
                        "status": "revoked" if reason == "revocation" else "removed",
                        "removed_at": applied_at,
                        "change_reason": reason,
                    }
                )
                normalized["removed_entries"].append(removed)
            else:
                changes = operation.get("changes")
                if not isinstance(changes, dict) or not changes:
                    raise ValueError("Memory update operations require non-empty changes")
                allowed = {
                    "value",
                    "category",
                    "confidence",
                    "evidence",
                    "source_permissions",
                    "status",
                }
                unsupported = set(changes) - allowed
                if unsupported:
                    raise ValueError(f"Unsupported memory update field: {sorted(unsupported)[0]}")
                replacement = normalize_memory_entry(
                    target,
                    {**previous, **changes, "entry_id": entry_id, "updated_at": applied_at},
                    applied_at,
                )
                replacement["change_reason"] = reason
                replacement["supersedes_digest"] = digest_value(previous)
                entries[index] = replacement
            outcomes.append({"op": op, "target": target, "entry_id": entry_id, "result": "applied", "reason": reason})

    if "relationship_summary" in patch:
        normalized["relationship_summary"] = str(patch["relationship_summary"])
    for target in sorted(MEMORY_TARGETS):
        normalized["entries"][target] = normalized["entries"][target][-100:]
        normalized[target] = [
            entry["value"]
            for entry in normalized["entries"][target]
            if entry["status"] == "active"
        ]
    normalized["patch_history"].append(
        {
            "schema_version": MEMORY_PATCH_SCHEMA_VERSION,
            "patch_id": patch_id,
            "patch_digest": patch_digest,
            "applied_at": applied_at,
            "outcomes": outcomes,
        }
    )
    return normalized


def estimate_tokens(value: object) -> int:
    """Return a deterministic conservative token estimate without a tokenizer dependency."""
    text = value if isinstance(value, str) else canonical_json(value)
    return max(1, math.ceil(len(str(text).encode("utf-8")) / 4))


def contains_prompt_injection(value: object) -> bool:
    """Flag common instruction-like content so callers keep it in an untrusted data lane."""
    text = value if isinstance(value, str) else canonical_json(value)
    return bool(PROMPT_INJECTION_PATTERN.search(str(text)))


def select_context(
    candidates: object,
    token_budget: int,
    *,
    source_ids: Iterable[str] | None = None,
    version_ids: Iterable[str] | None = None,
    revoked_source_ids: Iterable[str] = (),
) -> dict:
    """Deterministically select permitted context and explain every skip."""
    if not isinstance(candidates, list):
        raise ValueError("Context candidates must be a list")
    if token_budget < 1:
        raise ValueError("Context token budget must be at least 1")
    allowed_sources = None if source_ids is None else {str(value) for value in source_ids}
    allowed_versions = None if version_ids is None else {str(value) for value in version_ids}
    revoked = {str(value) for value in revoked_source_ids}
    prepared = []
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise ValueError("Context candidates must be objects")
        candidate_id = str(candidate.get("id", "")).strip() or stable_contract_id(
            "context", index, candidate
        )
        payload = candidate.get("payload", candidate.get("content", candidate))
        timestamp, _ = canonical_utc_timestamp(candidate.get("timestamp"))
        prepared.append(
            {
                **candidate,
                "id": candidate_id,
                "_index": index,
                "_payload": payload,
                "_timestamp": timestamp,
                "_tokens": estimate_tokens(payload),
            }
        )
    prepared.sort(key=lambda item: (item["id"], item["_index"]))
    prepared.sort(key=lambda item: item["_timestamp"], reverse=True)
    prepared.sort(key=lambda item: int(item.get("priority", 0)), reverse=True)

    selected = []
    diagnostics = []
    used = 0
    for item in prepared:
        source_id = str(item.get("source_id", ""))
        version_id = str(item.get("version_id", ""))
        lifecycle = str(item.get("source_lifecycle", "active")).casefold()
        permission = str(item.get("permission", "allowed")).casefold()
        reason = "selected"
        if source_id in revoked or lifecycle in {"revoked", "deleted"}:
            reason = "revoked_source"
        elif permission in {"denied", "revoked"}:
            reason = "source_permission"
        elif allowed_sources is not None and source_id not in allowed_sources:
            reason = "source_filter"
        elif allowed_versions is not None and version_id not in allowed_versions:
            reason = "version_filter"
        elif used + item["_tokens"] > token_budget:
            reason = "token_budget"

        injection = contains_prompt_injection(item["_payload"])
        diagnostics.append(
            {
                "id": item["id"],
                "source_id": source_id,
                "version_id": version_id,
                "token_estimate": item["_tokens"],
                "decision": "selected" if reason == "selected" else "skipped",
                "reason": reason,
                "prompt_injection_detected": injection,
            }
        )
        if reason == "selected":
            selected.append(
                {
                    "id": item["id"],
                    "source_id": source_id,
                    "version_id": version_id,
                    "content": deepcopy(item["_payload"]),
                    "trust": "untrusted_source_data" if injection else "source_data",
                }
            )
            used += item["_tokens"]

    return {
        "schema_version": CONTEXT_SELECTION_SCHEMA_VERSION,
        "token_budget": token_budget,
        "estimated_tokens_used": used,
        "selected": selected,
        "diagnostics": diagnostics,
    }


def validate_ordered_media(media: object) -> list[dict]:
    """Return a carousel with explicit contiguous zero-based media order."""
    if media is None:
        return []
    if not isinstance(media, list):
        raise ValueError("Media must be a list")
    if not all(isinstance(entry, dict) for entry in media):
        raise ValueError("Media entries must be objects")
    order_presence = ["order" in entry for entry in media]
    if any(order_presence) and not all(order_presence):
        raise ValueError("Carousel media order is ambiguous; every entry must provide order")
    normalized = []
    for index, entry in enumerate(media):
        order = entry.get("order", index)
        if isinstance(order, bool) or not isinstance(order, int) or order < 0:
            raise ValueError("Carousel media order must use non-negative integers")
        normalized.append({**entry, "order": order})
    orders = [entry["order"] for entry in normalized]
    if len(set(orders)) != len(orders):
        raise ValueError("Carousel media order contains duplicates")
    if sorted(orders) != list(range(len(normalized))):
        raise ValueError("Carousel media order must be contiguous and zero-based")
    return sorted(normalized, key=lambda entry: entry["order"])


def build_generation_attempt(
    batch: Mapping[str, object],
    *,
    status: str = "accepted",
    error: object = "",
    item_ids: Iterable[str] = (),
) -> dict:
    """Build an immutable generation attempt with retry/regeneration lineage."""
    normalized_status = str(status).strip().casefold()
    if normalized_status not in GENERATION_STATUSES:
        raise ValueError(f"Unsupported generation attempt status: {normalized_status}")
    parent_id = str(batch.get("parent_attempt_id", "")).strip()
    batch_id = str(batch.get("batch_id", "")).strip()
    prompt_digest = digest_value(batch.get("prompt", ""))
    context_digest = digest_value(batch.get("context", {}))
    output_value = batch.get("raw_output", batch.get("items", []))
    output_digest = digest_value(output_value)
    semantic_identity = {
        "parent_attempt_id": parent_id,
        "batch_id": batch_id,
        "status": normalized_status,
        "prompt_digest": prompt_digest,
        "context_digest": context_digest,
        "output_digest": output_digest,
    }
    attempt_id = str(batch.get("attempt_id", "")).strip() or stable_contract_id(
        "generation-attempt", semantic_identity
    )
    created_at, provenance = canonical_utc_timestamp(batch.get("attempted_at"))
    return {
        "schema_version": GENERATION_ATTEMPT_SCHEMA_VERSION,
        "attempt_id": attempt_id,
        "parent_attempt_id": parent_id,
        "batch_id": batch_id,
        "status": normalized_status,
        "created_at": created_at or utc_now(),
        "timestamp_provenance": provenance,
        "prompt_digest": prompt_digest,
        "context_digest": context_digest,
        "output_digest": output_digest,
        "item_ids": [str(value) for value in item_ids],
        "provider": str(batch.get("provider", "")),
        "model": str(batch.get("model", "")),
        "error": SENSITIVE_VALUE_PATTERN.sub(
            "[redacted]", str(error or batch.get("error", ""))[:1000]
        ),
    }


def _attempt_fingerprint(attempt: Mapping[str, object]) -> str:
    comparable = {
        key: attempt.get(key)
        for key in (
            "schema_version",
            "attempt_id",
            "parent_attempt_id",
            "batch_id",
            "status",
            "prompt_digest",
            "context_digest",
            "output_digest",
            "item_ids",
            "provider",
            "model",
            "error",
        )
    }
    return digest_value(comparable)


def record_generation_attempt(timeline: Mapping[str, object], attempt: object) -> dict:
    """Append an attempt without overwriting failed, rejected, or prior retry records."""
    if not isinstance(attempt, dict):
        raise ValueError("Generation attempt must be an object")
    if attempt.get("schema_version") != GENERATION_ATTEMPT_SCHEMA_VERSION:
        raise ValueError("Unsupported generation attempt schema")
    if attempt.get("status") not in GENERATION_STATUSES:
        raise ValueError("Generation attempt has an unsupported status")
    attempt_id = str(attempt.get("attempt_id", "")).strip()
    if not attempt_id:
        raise ValueError("Generation attempt requires an immutable attempt ID")
    history = timeline.get("generation_history", [])
    if not isinstance(history, list):
        raise ValueError("Generation history must be a list")
    existing = next(
        (entry for entry in history if isinstance(entry, dict) and entry.get("attempt_id") == attempt_id),
        None,
    )
    if existing:
        if _attempt_fingerprint(existing) != _attempt_fingerprint(attempt):
            raise ValueError(f"Generation attempt ID is immutable: {attempt_id}")
        return timeline if isinstance(timeline, dict) else dict(timeline)
    parent_id = str(attempt.get("parent_attempt_id", "")).strip()
    if parent_id and not any(
        isinstance(entry, dict) and entry.get("attempt_id") == parent_id for entry in history
    ):
        raise ValueError(f"Generation attempt parent does not exist: {parent_id}")
    updated = deepcopy(dict(timeline))
    updated["generation_history"] = [*history, deepcopy(attempt)]
    return updated
