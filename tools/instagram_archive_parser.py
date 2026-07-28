#!/usr/bin/env python3
"""Normalize an official Instagram archive from a directory or ZIP file."""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Iterator

try:
    from .portable_contracts import (
        build_source_manifest,
        canonical_identity,
        canonical_utc_timestamp,
        checksum_path,
        resolve_identity,
        validate_ordered_media,
        write_source_manifest,
    )
except ImportError:  # Direct script execution.
    from portable_contracts import (
        build_source_manifest,
        canonical_identity,
        canonical_utc_timestamp,
        checksum_path,
        resolve_identity,
        validate_ordered_media,
        write_source_manifest,
    )


SCHEMA_VERSION = "1.0"
MAX_JSON_BYTES = 100 * 1024 * 1024
HASHTAG_PATTERN = re.compile(r"(?<!\w)#([^\s#]+)", re.UNICODE)


def safe_archive_path(value: object) -> str | None:
    """Return a normalized relative archive path, or None for unsafe values."""
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = value.replace("\\", "/").lstrip("/")
    path = PurePosixPath(candidate)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        return None
    if path.parts and ":" in path.parts[0]:
        return None
    return path.as_posix()


def decode_meta_text(value: object) -> str:
    """Repair the common Meta-export UTF-8-as-Latin-1 encoding when possible."""
    if value is None:
        return ""
    text = str(value)
    try:
        repaired = text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    return repaired


def iso_timestamp(value: object) -> str:
    """Normalize supported values to UTC; unresolved source text stays in provenance."""
    normalized, _ = canonical_utc_timestamp(value)
    return normalized


def stable_id(prefix: str, *parts: object) -> str:
    """Build a deterministic identifier from archive content."""
    material = "\x1f".join(str(part) for part in parts)
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


def media_type(path: str, metadata: object = None) -> str:
    """Infer a portable media type label from a path or metadata."""
    suffix = Path(path).suffix.casefold()
    mime, _ = mimetypes.guess_type(path)
    if mime:
        return mime.split("/", 1)[0]
    metadata_text = json.dumps(metadata, ensure_ascii=False).casefold() if metadata else ""
    if suffix in {".mp4", ".mov", ".avi", ".webm"} or "video" in metadata_text:
        return "video"
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic"}:
        return "image"
    if suffix in {".mp3", ".m4a", ".wav", ".ogg"}:
        return "audio"
    return "file"


class ArchiveReader:
    """Read a directory or ZIP archive without bulk extraction."""

    def __init__(self, source: str | Path):
        self.source = Path(source).expanduser().resolve()
        if not self.source.exists():
            raise FileNotFoundError(f"Instagram archive does not exist: {self.source}")
        self._zip: zipfile.ZipFile | None = None
        self._names_cache: list[str] | None = None
        if self.source.is_file():
            if self.source.suffix.casefold() != ".zip":
                raise ValueError("Instagram archive must be a directory or ZIP file")
            self._zip = zipfile.ZipFile(self.source)
        elif not self.source.is_dir():
            raise ValueError("Instagram archive must be a directory or ZIP file")

    def __enter__(self) -> "ArchiveReader":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        if self._zip:
            self._zip.close()
            self._zip = None

    @property
    def kind(self) -> str:
        return "zip" if self._zip else "directory"

    def names(self) -> list[str]:
        if self._names_cache is not None:
            return list(self._names_cache)
        if self._zip:
            self._names_cache = sorted(
                normalized
                for info in self._zip.infolist()
                if not info.is_dir() and (normalized := safe_archive_path(info.filename))
            )
        else:
            self._names_cache = sorted(
                path.relative_to(self.source).as_posix()
                for path in self.source.rglob("*")
                if path.is_file()
            )
        return list(self._names_cache)

    def resolve_name(self, name: str) -> str:
        """Resolve media paths when an export is wrapped in one outer folder."""
        normalized = safe_archive_path(name)
        if not normalized:
            raise ValueError(f"Unsafe archive path: {name!r}")
        names = self.names()
        if normalized in names:
            return normalized
        candidates = [candidate for candidate in names if candidate.endswith(f"/{normalized}")]
        if len(candidates) == 1:
            return candidates[0]
        raise FileNotFoundError(normalized)

    def has(self, name: str) -> bool:
        try:
            self.resolve_name(name)
            return True
        except (FileNotFoundError, ValueError):
            return False

    def local_path(self, name: str) -> Path | None:
        """Return a verified local member path for directory-backed archives."""
        if self._zip:
            return None
        normalized = self.resolve_name(name)
        path = (self.source / Path(*PurePosixPath(normalized).parts)).resolve()
        try:
            path.relative_to(self.source)
        except ValueError as error:
            raise ValueError(f"Unsafe archive path: {name!r}") from error
        return path if path.is_file() else None

    def read_bytes(self, name: str, max_bytes: int | None = None) -> bytes:
        normalized = self.resolve_name(name)
        if self._zip:
            try:
                info = self._zip.getinfo(normalized)
            except KeyError as error:
                raise FileNotFoundError(normalized) from error
            if max_bytes is not None and info.file_size > max_bytes:
                raise ValueError(f"Archive member exceeds safety limit: {normalized}")
            return self._zip.read(info)

        path = self.local_path(normalized)
        if path is None:
            raise FileNotFoundError(normalized)
        if max_bytes is not None and path.stat().st_size > max_bytes:
            raise ValueError(f"Archive member exceeds safety limit: {normalized}")
        return path.read_bytes()

    def read_json(self, name: str) -> object:
        data = self.read_bytes(name, MAX_JSON_BYTES)
        return json.loads(data.decode("utf-8-sig"))


def iter_dicts(value: object) -> Iterator[dict]:
    """Yield dictionaries recursively from nested export data."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from iter_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_dicts(child)


def list_payload(data: object, *keys: str) -> list[dict]:
    """Find the first common list payload and keep dictionary entries."""
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if not isinstance(data, dict):
        return []
    for key in keys:
        value = data.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def normalize_media(entry: object, source_file: str) -> dict | None:
    """Normalize one media reference from an Instagram export record."""
    if not isinstance(entry, dict):
        return None
    path = safe_archive_path(entry.get("uri") or entry.get("path"))
    if not path:
        return None
    metadata = entry.get("media_metadata") or entry.get("metadata") or {}
    if not isinstance(metadata, (dict, list)):
        metadata = {}
    timestamp, timestamp_provenance = canonical_utc_timestamp(
        entry.get("creation_timestamp") or entry.get("timestamp")
    )
    return {
        "path": path,
        "type": media_type(path, metadata),
        "timestamp": timestamp,
        "title": decode_meta_text(entry.get("title") or entry.get("caption")),
        "metadata": metadata,
        "source_file": source_file,
        "provenance": {"timestamp": timestamp_provenance},
    }


def normalize_post(item: dict, source_file: str, index: int) -> dict | None:
    media_entries = item.get("media") if isinstance(item.get("media"), list) else []
    media = [normalized for entry in media_entries if (normalized := normalize_media(entry, source_file))]
    caption = decode_meta_text(item.get("title") or item.get("caption"))
    if not caption and media:
        caption = next((entry["title"] for entry in media if entry["title"]), "")
    raw_timestamp = item.get("creation_timestamp") or item.get("timestamp")
    timestamp, timestamp_provenance = canonical_utc_timestamp(raw_timestamp)
    if not timestamp and media:
        timestamp = next((entry["timestamp"] for entry in media if entry["timestamp"]), "")
    if not media and not caption:
        return None
    source_id = str(item.get("id") or item.get("media_id") or "").strip()
    identity = source_id or (media[0]["path"] if media else index)
    return {
        "id": f"instagram:{source_id}" if source_id else stable_id("ig-post", source_file, identity, timestamp, caption),
        "timestamp": timestamp,
        "caption": caption,
        "media": list(validate_ordered_media(media) or []),
        "source_file": source_file,
        "provenance": {
            "platform_source_id": source_id,
            "timestamp": timestamp_provenance,
        },
    }


def normalize_story(item: dict, source_file: str, index: int) -> dict | None:
    media = normalize_media(item, source_file)
    nested_media = item.get("media") if isinstance(item.get("media"), list) else []
    media_items = ([media] if media else []) + [
        normalized for entry in nested_media if (normalized := normalize_media(entry, source_file))
    ]
    caption = decode_meta_text(item.get("title") or item.get("caption"))
    raw_timestamp = item.get("creation_timestamp") or item.get("timestamp")
    timestamp, timestamp_provenance = canonical_utc_timestamp(raw_timestamp)
    if not timestamp and media_items:
        timestamp = next((entry["timestamp"] for entry in media_items if entry["timestamp"]), "")
    if not media_items and not caption:
        return None
    source_id = str(item.get("id") or item.get("media_id") or "").strip()
    identity = source_id or (media_items[0]["path"] if media_items else index)
    return {
        "id": f"instagram:{source_id}" if source_id else stable_id("ig-story", source_file, identity, timestamp, caption),
        "timestamp": timestamp,
        "caption": caption,
        "media": list(validate_ordered_media(media_items) or []),
        "source_file": source_file,
        "provenance": {
            "platform_source_id": source_id,
            "timestamp": timestamp_provenance,
        },
    }


def parse_profile(files: list[tuple[str, object]]) -> dict:
    """Extract current-profile fields from common Meta string-map layouts."""
    profile = {"username": "", "display_name": "", "biography": "", "website": "", "avatar": None}
    aliases = {
        "username": "username",
        "user name": "username",
        "name": "display_name",
        "full name": "display_name",
        "bio": "biography",
        "biography": "biography",
        "website": "website",
    }
    for source_file, data in files:
        for item in iter_dicts(data):
            mapping = item.get("string_map_data")
            if not isinstance(mapping, dict):
                continue
            for label, payload in mapping.items():
                if not isinstance(payload, dict):
                    continue
                normalized_label = decode_meta_text(label).strip().casefold()
                field = aliases.get(normalized_label)
                value = decode_meta_text(payload.get("value"))
                if field and value and not profile[field]:
                    profile[field] = value
                if "profile photo" in normalized_label or "profile picture" in normalized_label:
                    avatar_path = safe_archive_path(payload.get("uri"))
                    if avatar_path and not profile["avatar"]:
                        timestamp, timestamp_provenance = canonical_utc_timestamp(
                            payload.get("timestamp")
                        )
                        profile["avatar"] = {
                            "path": avatar_path,
                            "type": media_type(avatar_path),
                            "timestamp": timestamp,
                            "title": "",
                            "source_file": source_file,
                            "order": 0,
                            "provenance": {"timestamp": timestamp_provenance},
                        }
    return profile


def normalize_message_media(message: dict, source_file: str) -> list[dict]:
    media: list[dict] = []
    for key in ("photos", "videos", "audio_files", "gifs", "files"):
        entries = message.get(key)
        if not isinstance(entries, list):
            continue
        media.extend(
            normalized for entry in entries if (normalized := normalize_media(entry, source_file))
        )
    return media


def parse_message_thread(data: object, source_file: str) -> dict | None:
    if not isinstance(data, dict):
        return None
    participants = [
        decode_meta_text(item.get("name"))
        for item in data.get("participants", [])
        if isinstance(item, dict) and item.get("name")
    ]
    title = decode_meta_text(data.get("title")) or ", ".join(participants)
    participant_identities = [
        resolve_identity(participant, "instagram") for participant in participants
    ]
    messages = []
    for item in data.get("messages", []):
        if not isinstance(item, dict):
            continue
        sender = decode_meta_text(item.get("sender_name") or item.get("sender"))
        text = decode_meta_text(item.get("content") or item.get("text"))
        raw_timestamp = item.get("timestamp_ms") or item.get("timestamp")
        timestamp, timestamp_provenance = canonical_utc_timestamp(raw_timestamp)
        media = validate_ordered_media(normalize_message_media(item, source_file))
        if not sender and not text and not media:
            continue
        source_id = str(item.get("id") or item.get("message_id") or "").strip()
        identity = resolve_identity(
            sender,
            "instagram",
            explicit_role=item.get("role"),
            source_id=item.get("sender_id"),
        )
        messages.append({
            "id": f"instagram:{source_id}" if source_id else stable_id(
                "ig-dm", sender, timestamp, text, *(entry["path"] for entry in media)
            ),
            "sender": sender,
            "role": identity["state"],
            "identity": identity,
            "timestamp": timestamp,
            "text": text,
            "media": media,
            "provenance": {
                "platform_source_id": source_id,
                "timestamp": timestamp_provenance,
            },
        })
    if not messages and not participants:
        return None
    return {
        "id": stable_id("ig-thread", source_file.rsplit("/", 1)[0], title),
        "title": title,
        "participants": participants,
        "participant_identities": participant_identities,
        "messages": messages,
        "source_file": source_file,
    }


def merge_message_threads(threads: list[dict]) -> list[dict]:
    """Merge the message_1/message_2 chunks used by large Instagram threads."""
    merged: dict[str, dict] = {}
    for thread in threads:
        thread_id = thread["id"]
        if thread_id not in merged:
            merged[thread_id] = {**thread, "source_files": [thread["source_file"]]}
            continue
        target = merged[thread_id]
        target["participants"] = list(dict.fromkeys([*target["participants"], *thread["participants"]]))
        identities = [*target.get("participant_identities", []), *thread.get("participant_identities", [])]
        target["participant_identities"] = list(
            {identity["identity_id"]: identity for identity in identities}.values()
        )
        existing_ids = {message["id"] for message in target["messages"]}
        target["messages"].extend(
            message for message in thread["messages"] if message["id"] not in existing_ids
        )
        target["source_files"].append(thread["source_file"])
    for thread in merged.values():
        thread["messages"].sort(key=lambda message: (message["timestamp"], message["id"]))
    return list(merged.values())


def content_profile_evidence(profile: dict, posts: list[dict], stories: list[dict], threads: list[dict]) -> dict:
    """Build bounded, structured evidence for agent-based content-profile analysis."""
    captions = [item["caption"] for item in posts if item["caption"]]
    story_captions = [item["caption"] for item in stories if item["caption"]]
    hashtags = Counter(
        match.group(1).casefold()
        for caption in captions + story_captions
        for match in HASHTAG_PATTERN.finditer(caption)
    )
    posting_hours: Counter[str] = Counter()
    for item in posts + stories:
        timestamp = item.get("timestamp", "")
        try:
            posting_hours[f"{datetime.fromisoformat(timestamp).hour:02d}:00"] += 1
        except (TypeError, ValueError):
            continue
    media_types = Counter(
        media["type"] for item in posts + stories for media in item.get("media", [])
    )
    media_references = [
        {
            "path": media["path"],
            "type": media["type"],
            "timestamp": media["timestamp"],
            "title": media["title"],
            "metadata": media.get("metadata", {}),
        }
        for item in posts + stories
        for media in item.get("media", [])
    ]
    dm_message_count = sum(
        bool(message.get("text"))
        for thread in threads
        for message in thread["messages"]
    )
    dm_samples = [
        {
            "thread": thread["title"],
            "sender": message["sender"],
            "timestamp": message["timestamp"],
            "text": message["text"],
        }
        for thread in threads
        for message in thread["messages"]
        if message["text"] and message.get("role") == "persona"
    ]
    return {
        "profile": profile,
        "counts": {
            "posts": len(posts),
            "stories": len(stories),
            "dm_messages": dm_message_count,
            "persona_dm_samples": len(dm_samples),
        },
        "caption_samples": captions[-200:],
        "story_caption_samples": story_captions[-100:],
        "dm_samples": dm_samples[-300:],
        "top_hashtags": [{"tag": tag, "count": count} for tag, count in hashtags.most_common(50)],
        "posting_hours": dict(sorted(posting_hours.items())),
        "media_types": dict(media_types),
        "media_references": media_references[-300:],
    }


def select_files(names: list[str], category: str) -> list[str]:
    """Select common Instagram export JSON paths for one category."""
    selected = []
    for name in names:
        lower = name.casefold()
        base = PurePosixPath(lower).name
        if not lower.endswith(".json"):
            continue
        if category == "posts" and "/content/" in f"/{lower}" and base.startswith("posts_"):
            selected.append(name)
        elif category == "stories" and "/content/" in f"/{lower}" and base.startswith("stories"):
            selected.append(name)
        elif category == "messages" and "/messages/inbox/" in f"/{lower}" and base.startswith("message_"):
            selected.append(name)
        elif category == "profile" and (
            "/personal_information/" in f"/{lower}"
            or base in {"profile.json", "personal_information.json", "profile_photos.json"}
        ):
            selected.append(name)
    return selected


def parse_instagram_archive(
    source: str | Path,
    persona_aliases: list[str] | None = None,
    user_aliases: list[str] | None = None,
) -> dict:
    """Parse a folder or ZIP into the normalized Instagram archive schema."""
    with ArchiveReader(source) as archive:
        names = archive.names()
        posts: list[dict] = []
        stories: list[dict] = []
        threads: list[dict] = []
        profile_files: list[tuple[str, object]] = []

        post_files = select_files(names, "posts")
        story_files = select_files(names, "stories")
        message_files = select_files(names, "messages")
        selected_profile_files = select_files(names, "profile")

        for name in post_files:
            data = archive.read_json(name)
            for index, item in enumerate(list_payload(data, "posts", "ig_posts")):
                if normalized := normalize_post(item, name, index):
                    posts.append(normalized)

        for name in story_files:
            data = archive.read_json(name)
            for index, item in enumerate(list_payload(data, "ig_stories", "stories")):
                if normalized := normalize_story(item, name, index):
                    stories.append(normalized)

        for name in message_files:
            if thread := parse_message_thread(archive.read_json(name), name):
                threads.append(thread)
        threads = merge_message_threads(threads)

        for name in selected_profile_files:
            profile_files.append((name, archive.read_json(name)))

        profile = parse_profile(profile_files)
        resolved_persona_aliases = {
            str(profile.get("username", "")).casefold(),
            str(profile.get("display_name", "")).casefold(),
            *(str(alias).casefold() for alias in (persona_aliases or [])),
        } - {""}
        resolved_user_aliases = {
            str(alias).casefold() for alias in (user_aliases or []) if str(alias).strip()
        }
        profile_identity = canonical_identity(
            "instagram",
            profile.get("username", ""),
            profile.get("display_name") or profile.get("username", ""),
            "persona",
        )
        profile["identity"] = profile_identity
        for thread in threads:
            thread["participant_identities"] = [
                resolve_identity(
                    participant,
                    "instagram",
                    persona_aliases=resolved_persona_aliases,
                    user_aliases=resolved_user_aliases,
                )
                for participant in thread["participants"]
            ]
            for message in thread["messages"]:
                source_identity = message.get("identity", {})
                identity = resolve_identity(
                    message.get("sender", ""),
                    "instagram",
                    persona_aliases=resolved_persona_aliases,
                    user_aliases=resolved_user_aliases,
                    source_id=source_identity.get("source_id", ""),
                )
                message["identity"] = identity
                message["role"] = identity["state"]
        referenced_media = {
            media["path"]: media
            for item in [*posts, *stories]
            for media in item["media"]
        }
        for thread in threads:
            for message in thread["messages"]:
                for media in message["media"]:
                    referenced_media.setdefault(media["path"], media)
        if profile.get("avatar"):
            referenced_media.setdefault(profile["avatar"]["path"], profile["avatar"])

        inventory = []
        for path, item in sorted(referenced_media.items()):
            inventory.append({**item, "available": archive.has(path)})

        warnings = []
        for label, values in (("posts", posts), ("stories", stories), ("direct messages", threads)):
            if not values:
                warnings.append(f"No {label} were found in recognized Instagram archive paths")
        if not any(profile.get(key) for key in ("username", "display_name", "biography", "website", "avatar")):
            warnings.append("No current profile metadata was found in recognized Instagram archive paths")

        result = {
            "schema_version": SCHEMA_VERSION,
            "source": {"path": str(archive.source), "kind": archive.kind},
            "profile": profile,
            "posts": sorted(posts, key=lambda item: (item["timestamp"], item["id"])),
            "stories": sorted(stories, key=lambda item: (item["timestamp"], item["id"])),
            "message_threads": threads,
            "media_inventory": inventory,
            "warnings": warnings,
        }
        result["content_profile_evidence"] = content_profile_evidence(profile, posts, stories, threads)
        all_messages = [message for thread in threads for message in thread["messages"]]
        source_manifest = build_source_manifest(
            platform="instagram",
            source_kind=archive.kind,
            acquisition_mode="official_archive",
            source_identity=profile_identity,
            coverage={
                "profile": {
                    "state": "complete" if profile.get("username") else (
                        "partial" if selected_profile_files else "unavailable"
                    ),
                    "records": 1 if selected_profile_files else 0,
                },
                "posts": {
                    "state": "complete" if post_files and posts else (
                        "partial" if post_files else "unavailable"
                    ),
                    "records": len(posts),
                },
                "stories": {
                    "state": "complete" if story_files and stories else (
                        "partial" if story_files else "unavailable"
                    ),
                    "records": len(stories),
                },
                "direct_messages": {
                    "state": "complete" if message_files and threads else (
                        "partial" if message_files else "unavailable"
                    ),
                    "records": len(all_messages),
                },
                "media": {
                    "state": "complete" if inventory and all(item["available"] for item in inventory) else (
                        "partial" if inventory else "unavailable"
                    ),
                    "records": len(inventory),
                },
            },
            lifecycle_state="active",
            source_checksum=checksum_path(archive.source),
            derived_records={
                "profile": profile,
                "posts": posts,
                "stories": stories,
                "message_threads": threads,
                "messages": all_messages,
                "media": inventory,
            },
        )
        result["source_manifest"] = source_manifest
        result["source"]["manifest_id"] = source_manifest["manifest_id"]
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize an official Instagram archive folder or ZIP")
    parser.add_argument("--archive", required=True, help="Instagram archive directory or ZIP path")
    parser.add_argument("--output", required=True, help="Normalized JSON output path")
    parser.add_argument(
        "--persona-alias",
        action="append",
        default=[],
        help="Repeatable Instagram sender alias for the target persona",
    )
    parser.add_argument(
        "--user-alias",
        action="append",
        default=[],
        help="Repeatable Instagram sender alias for the current user",
    )
    parser.add_argument(
        "--manifest-output",
        help="Optional literal source-manifest.json output path",
    )
    args = parser.parse_args()

    try:
        normalized = parse_instagram_archive(
            args.archive,
            persona_aliases=args.persona_alias,
            user_aliases=args.user_alias,
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError, UnicodeDecodeError, zipfile.BadZipFile) as error:
        print(f"Error: unable to parse Instagram archive: {error}", file=sys.stderr)
        raise SystemExit(1) from error

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.manifest_output:
        write_source_manifest(args.manifest_output, normalized["source_manifest"])
    print(
        f"Wrote {len(normalized['posts'])} posts, {len(normalized['stories'])} stories, "
        f"and {len(normalized['message_threads'])} message threads to {output}"
    )


if __name__ == "__main__":
    main()
