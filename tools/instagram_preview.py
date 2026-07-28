#!/usr/bin/env python3
"""Render a mixed Instagram timeline as a local static preview."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

try:
    from .content_timeline import read_json, validate_timeline, write_json_atomic
    from .conversation_state import initialize_conversation, validate_conversation_state
    from .instagram_archive_parser import ArchiveReader, safe_archive_path
except ImportError:  # Direct script execution.
    from content_timeline import read_json, validate_timeline, write_json_atomic
    from conversation_state import initialize_conversation, validate_conversation_state
    from instagram_archive_parser import ArchiveReader, safe_archive_path


MAX_PREVIEW_MEDIA_BYTES = 100 * 1024 * 1024


def is_tagged_post(item: dict) -> bool:
    """Return whether a post was authored by someone else and tagged the profile."""
    metadata = item.get("metadata", {})
    return (
        metadata.get("category") == "tagged"
        or metadata.get("ownership") == "tagged_by_others"
    )


def humanize_timestamp(value: object, now: datetime | None = None) -> str:
    """Convert an ISO timestamp into a compact relative label."""
    raw = str(value or "").strip()
    if not raw:
        return "Date unavailable"
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw
    current = now or datetime.now().astimezone()
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=current.tzinfo)
    elif current.tzinfo is None:
        current = current.replace(tzinfo=parsed.tzinfo)
    seconds = (current - parsed).total_seconds()
    future = seconds < 0
    distance = abs(seconds)
    units = (
        (365 * 24 * 60 * 60, "year"),
        (30 * 24 * 60 * 60, "month"),
        (7 * 24 * 60 * 60, "week"),
        (24 * 60 * 60, "day"),
        (60 * 60, "hour"),
        (60, "minute"),
    )
    for duration, label in units:
        if distance >= duration:
            amount = max(1, int(distance // duration))
            suffix = "s" if amount != 1 else ""
            return f"in {amount} {label}{suffix}" if future else f"{amount} {label}{suffix} ago"
    return "just now"


def time_markup(timestamp: object) -> str:
    """Render a humanized timestamp while preserving the exact value for inspection."""
    raw = str(timestamp or "").strip()
    escaped = html.escape(raw, quote=True)
    return f'<time datetime="{escaped}" title="{escaped}">{html.escape(humanize_timestamp(raw))}</time>'


def asset_name(item_id: str, index: int, source_name: str) -> str:
    """Create a collision-resistant local asset filename."""
    suffix = Path(source_name).suffix.casefold()
    if len(suffix) > 10 or not suffix:
        suffix = ".bin"
    digest = hashlib.sha256(f"{item_id}:{index}:{source_name}".encode("utf-8")).hexdigest()[:12]
    return f"{digest}{suffix}"


def copy_local_media(source: Path, destination: Path) -> bool:
    """Hard-link or copy a selected local media file under the safety limit."""
    if not source.is_file() or source.stat().st_size > MAX_PREVIEW_MEDIA_BYTES:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()
    try:
        destination.hardlink_to(source)
    except OSError:
        shutil.copy2(source, destination)
    return True


def materialize_media(
    timeline: dict,
    output_dir: Path,
    archive_path: str | Path | None = None,
) -> tuple[dict[str, list[dict]], str | None, list[str]]:
    """Copy only referenced media needed by the preview."""
    assets = output_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    resolved: dict[str, list[dict]] = {}
    warnings: list[str] = []
    archive_value = archive_path or timeline.get("archive_source", {}).get("path")
    archive = None
    if archive_value:
        try:
            archive = ArchiveReader(archive_value)
        except (FileNotFoundError, ValueError, OSError) as error:
            warnings.append(f"Archive media unavailable: {error}")

    try:
        post_ids = {item["id"] for item in timeline["items"] if item["kind"] == "post"}
        recent_story_ids = {
            item["id"] for item in [item for item in timeline["items"] if item["kind"] == "story"][-20:]
        }
        visible_ids = post_ids | recent_story_ids
        for item in timeline["items"]:
            if item["id"] not in visible_ids:
                continue
            item_media = []
            for index, media in enumerate(item.get("media", [])):
                entry = {**media, "preview_path": "", "thumbnail_preview_path": ""}
                source_name = str(media.get("path", ""))
                destination = assets / asset_name(item["id"], index, source_name or "placeholder.bin")
                copied = False
                if item["source"] == "imported" and archive and safe_archive_path(source_name):
                    try:
                        local_source = archive.local_path(source_name)
                        if local_source:
                            copied = copy_local_media(local_source, destination)
                        else:
                            data = archive.read_bytes(source_name, MAX_PREVIEW_MEDIA_BYTES)
                            destination.write_bytes(data)
                            copied = True
                    except (FileNotFoundError, ValueError, OSError, KeyError):
                        warnings.append(f"Referenced archive media was not available: {source_name}")
                elif item["source"] == "generated" and source_name:
                    copied = copy_local_media(Path(source_name).expanduser(), destination)
                    if not copied:
                        warnings.append(f"Generated media path was not available: {source_name}")
                if copied:
                    entry["preview_path"] = f"assets/{destination.name}"
                thumbnail_name = str(media.get("thumbnail_path", ""))
                if thumbnail_name:
                    thumbnail_destination = assets / asset_name(
                        f"{item['id']}-thumbnail", index, thumbnail_name
                    )
                    thumbnail_copied = False
                    if item["source"] == "imported" and archive and safe_archive_path(thumbnail_name):
                        try:
                            thumbnail_source = archive.local_path(thumbnail_name)
                            if thumbnail_source:
                                thumbnail_copied = copy_local_media(
                                    thumbnail_source, thumbnail_destination
                                )
                            else:
                                thumbnail_destination.write_bytes(
                                    archive.read_bytes(thumbnail_name, MAX_PREVIEW_MEDIA_BYTES)
                                )
                                thumbnail_copied = True
                        except (FileNotFoundError, ValueError, OSError, KeyError):
                            warnings.append(
                                f"Referenced video thumbnail was not available: {thumbnail_name}"
                            )
                    elif item["source"] == "generated":
                        thumbnail_copied = copy_local_media(
                            Path(thumbnail_name).expanduser(), thumbnail_destination
                        )
                        if not thumbnail_copied:
                            warnings.append(
                                f"Generated video thumbnail was not available: {thumbnail_name}"
                            )
                    if thumbnail_copied:
                        entry["thumbnail_preview_path"] = (
                            f"assets/{thumbnail_destination.name}"
                        )
                item_media.append(entry)
            resolved[item["id"]] = item_media

        avatar_path = None
        avatar = timeline.get("profile", {}).get("avatar")
        if isinstance(avatar, dict) and archive and safe_archive_path(avatar.get("path")):
            source_name = avatar["path"]
            destination = assets / asset_name("profile-avatar", 0, source_name)
            try:
                local_source = archive.local_path(source_name)
                if local_source:
                    copied = copy_local_media(local_source, destination)
                else:
                    destination.write_bytes(archive.read_bytes(source_name, MAX_PREVIEW_MEDIA_BYTES))
                    copied = True
                if copied:
                    avatar_path = f"assets/{destination.name}"
            except (FileNotFoundError, ValueError, OSError, KeyError):
                warnings.append(f"Profile avatar was not available: {source_name}")
        return resolved, avatar_path, warnings
    finally:
        if archive:
            archive.close()


def media_item_markup(
    media: dict,
    label: str,
    playback: bool = False,
    hover_preview: bool = False,
    loading: str = "lazy",
) -> str:
    """Render one image/video using a poster thumbnail when available."""
    preview_path = html.escape(media.get("preview_path", ""), quote=True)
    thumbnail_path = html.escape(media.get("thumbnail_preview_path", ""), quote=True)
    alt = html.escape(
        media.get("alt") or media.get("title") or label or "Timeline media", quote=True
    )
    if preview_path and media.get("type") == "video":
        if thumbnail_path and not playback:
            preview_video = ""
            if hover_preview:
                preview_video = (
                    f'<video class="hover-preview-video" muted loop playsinline preload="metadata" '
                    f'src="{preview_path}" poster="{thumbnail_path}" aria-hidden="true" tabindex="-1" '
                    'onerror="this.hidden=true"></video>'
                )
            return (
                f'<span class="video-thumbnail"{(" data-hover-video" if hover_preview else "")}>'
                f'<img loading="{html.escape(loading, quote=True)}" src="{thumbnail_path}" alt="{alt}" '
                "onerror=\"this.hidden=true;this.parentElement.classList.add('broken-media')\">"
                f'{preview_video}<span class="video-indicator" aria-hidden="true">▶</span></span>'
            )
        poster = f' poster="{thumbnail_path}"' if thumbnail_path else ""
        controls = " controls" if playback else ""
        return (
            f'<video{controls} muted playsinline preload="metadata" src="{preview_path}"{poster} '
            f'aria-label="{alt}" onerror="this.hidden=true;this.parentElement.classList.add(\'broken-media\')"></video>'
        )
    if preview_path:
        return (
            f'<img loading="{html.escape(loading, quote=True)}" src="{preview_path}" alt="{alt}" '
            "onerror=\"this.hidden=true;this.parentElement.classList.add('broken-media')\">"
        )
    prompt = media.get("prompt") or media.get("title") or label or "Media placeholder"
    return f'<div class="placeholder"><span>{html.escape(str(prompt))}</span></div>'


def media_markup(
    media: list[dict],
    label: str,
    playback: bool = False,
    hover_preview: bool = False,
    loading: str = "lazy",
) -> str:
    """Render the first media item or a styled generation placeholder."""
    if not media:
        return f'<div class="placeholder"><span>{html.escape(label or "No media")}</span></div>'
    return media_item_markup(media[0], label, playback, hover_preview, loading)


def carousel_markup(media: list[dict], label: str, item_id: str) -> str:
    """Render all media with touch, mouse, keyboard, and button navigation."""
    if not media:
        return media_markup(media, label)
    slides = "".join(
        f'<div class="carousel-slide">{media_item_markup(entry, label, playback=True)}</div>'
        for entry in media
    )
    controls = ""
    if len(media) > 1:
        controls = (
            '<button class="carousel-nav carousel-prev" type="button" data-carousel-prev '
            'aria-label="Previous media">‹</button>'
            '<button class="carousel-nav carousel-next" type="button" data-carousel-next '
            'aria-label="Next media">›</button>'
            f'<span class="carousel-count" data-carousel-count>1 / {len(media)}</span>'
        )
    return (
        f'<div class="carousel" data-carousel="{html.escape(item_id, quote=True)}" '
        'tabindex="0" aria-label="Post media carousel">'
        f'<div class="carousel-track" data-carousel-track>{slides}</div>{controls}</div>'
    )


def render_story(item: dict, media: list[dict], index: int = 0) -> str:
    media_html = media_markup(media, item.get("caption", "Story"), loading="eager")
    badge = "AI" if item.get("source") == "generated" else "ARCHIVE"
    category = item.get("metadata", {}).get("category", "story")
    label = "Highlight" if category == "highlight" else "Story"
    return (
        f'<button class="story-card" type="button" data-story-index="{index}" '
        f'aria-label="Open {label.lower()} from {html.escape(humanize_timestamp(item.get("timestamp")), quote=True)}">'
        f'<span class="story-media">{media_html}<span class="source-badge">{badge}</span></span>'
        f'<span class="story-label">{html.escape(label)}</span>'
        '</button>'
    )


def render_story_viewer_item(item: dict, media: list[dict], username: str, index: int) -> str:
    """Render one hidden full-screen story frame for the interactive viewer."""
    media_html = media_markup(
        media, item.get("caption", "Story"), playback=True, loading="eager"
    )
    caption = html.escape(item.get("caption", ""))
    hidden = "" if index == 0 else " hidden"
    return f"""
      <article class="story-viewer-item" data-story-item="{index}"{hidden}>
        <header><span class="mini-avatar">{html.escape((username[:1] or 'E').upper())}</span><strong>@{html.escape(username)}</strong>{time_markup(item.get('timestamp'))}</header>
        <div class="story-viewer-media">{media_html}</div>
        {f'<p class="story-caption">{caption}</p>' if caption else ''}
      </article>
    """


def render_grid_item(item: dict, media: list[dict]) -> str:
    """Render a clickable profile-grid tile with media indicators."""
    markers = []
    if len(media) > 1:
        markers.append('<span class="grid-marker" aria-label="Carousel">▣</span>')
    if is_tagged_post(item):
        markers.append('<span class="tagged-marker">Tagged</span>')
    has_video = any(entry.get("type") == "video" for entry in media)
    media_label = "video post" if has_video else "post"
    if len(media) > 1:
        media_label = f"{len(media)}-item carousel"
    item_id = html.escape(str(item.get("id", "post")), quote=True)
    return (
        f'<button class="grid-item" type="button" data-source="{item.get("source", "imported")}" '
        f'data-post-open="{item_id}" aria-label="Open {media_label} from '
        f'{html.escape(humanize_timestamp(item.get("timestamp")), quote=True)}">'
        f'{media_markup(media, item.get("caption", ""), hover_preview=True)}{"".join(markers)}</button>'
    )


def render_post_viewer_item(item: dict, media: list[dict], username: str) -> str:
    """Render one post inside the modal opened from a profile-grid tile."""
    item_id = html.escape(str(item.get("id", "post")), quote=True)
    return (
        f'<section class="post-viewer-item" data-post-item="{item_id}" hidden>'
        f'{render_post(item, media, username)}</section>'
    )


def render_post(item: dict, media: list[dict], username: str) -> str:
    tagged = is_tagged_post(item)
    owner = item.get("metadata", {}).get("owner_name") if tagged else username
    owner = str(owner or "Instagram user")
    badge = (
        f"Tagged @{username}"
        if tagged
        else ("Generated" if item.get("source") == "generated" else "Imported")
    )
    caption = html.escape(item.get("caption", ""))
    media_html = carousel_markup(media, item.get("caption", "Post"), item.get("id", "post"))
    return f"""
    <article class="post-card" data-source="{item.get('source', 'imported')}" data-tagged="{str(tagged).lower()}">
      <header><span class="mini-avatar">{html.escape((owner[:1] or 'E').upper())}</span><strong>@{html.escape(owner)}</strong><span class="post-source">{html.escape(badge)}</span></header>
      <div class="post-media">{media_html}</div>
      <div class="post-body"><div class="actions">♡　⌁　↗</div><p><strong>@{html.escape(owner)}</strong> {caption}</p>{time_markup(item.get('timestamp'))}</div>
    </article>
    """


def render_preview_html(
    timeline: dict,
    resolved_media: dict[str, list[dict]],
    avatar_path: str | None,
    conversation: dict | None = None,
) -> str:
    """Render a complete self-contained Instagram-like HTML document."""
    profile = timeline.get("profile", {})
    username = profile.get("username") or profile.get("display_name") or "ex_profile"
    display_name = profile.get("display_name") or username
    biography = profile.get("biography") or "Local simulated profile"
    conversation_state = conversation or initialize_conversation(profile)
    validate_conversation_state(conversation_state)
    conversation_json = json.dumps(conversation_state, ensure_ascii=False).replace("</", "<\\/")
    all_stories = [item for item in timeline["items"] if item["kind"] == "story"]
    stories = all_stories[-20:]
    all_posts = [item for item in timeline["items"] if item["kind"] == "post"]
    tagged_posts = [item for item in all_posts if is_tagged_post(item)]
    posts = [item for item in all_posts if not is_tagged_post(item)]
    generated_count = sum(item["source"] == "generated" for item in timeline["items"])
    avatar_initial = html.escape((display_name[:1] or "E").upper())
    avatar = f'<span class="avatar-fallback">{avatar_initial}</span>'
    if avatar_path:
        avatar += f'<img src="{html.escape(avatar_path, quote=True)}" alt="Profile avatar" onerror="this.hidden=true">'
    visible_stories = list(reversed(stories))
    story_html = "".join(
        render_story(item, resolved_media.get(item["id"], []), index)
        for index, item in enumerate(visible_stories)
    )
    story_viewer_html = "".join(
        render_story_viewer_item(item, resolved_media.get(item["id"], []), username, index)
        for index, item in enumerate(visible_stories)
    )
    visible_posts = list(reversed(posts))
    visible_tagged_posts = list(reversed(tagged_posts))
    grid_html = "".join(
        render_grid_item(item, resolved_media.get(item["id"], []))
        for item in visible_posts
    )
    tagged_grid_html = "".join(
        render_grid_item(item, resolved_media.get(item["id"], []))
        for item in visible_tagged_posts
    )
    post_viewer_html = "".join(
        render_post_viewer_item(item, resolved_media.get(item["id"], []), username)
        for item in [*visible_posts, *visible_tagged_posts]
    )
    story_dialog_html = ""
    if visible_stories:
        story_dialog_html = f"""
  <dialog class="story-viewer" id="story-viewer" aria-label="Story viewer">
    <div class="story-viewer-shell">
      <span class="story-counter" data-story-counter></span>
      <button class="story-close" type="button" data-story-close aria-label="Close story">×</button>
      <button class="story-arrow story-prev" type="button" data-story-prev aria-label="Previous story">‹</button>
      {story_viewer_html}
      <button class="story-arrow story-next" type="button" data-story-next aria-label="Next story">›</button>
    </div>
  </dialog>
        """
    post_dialog_html = ""
    if all_posts:
        post_dialog_html = f"""
  <dialog class="post-viewer" id="post-viewer" aria-label="Post viewer">
    <div class="post-viewer-shell">
      <button class="post-viewer-close" type="button" data-post-close aria-label="Close post">×</button>
      {post_viewer_html}
    </div>
  </dialog>
        """
    imported_count = sum(item["source"] == "imported" for item in timeline["items"])
    content_profile_status = "Ready" if timeline.get("content_profile") else "Not configured"
    chat_dialog_html = f"""
  <dialog class="chat-viewer" id="chat-viewer" aria-label="Conversation with @{html.escape(username)}">
    <div class="chat-shell">
      <header class="chat-header">
        <button class="chat-close" type="button" data-chat-close aria-label="Close conversation">‹</button>
        <span class="mini-avatar">{avatar_initial}</span>
        <span><strong>@{html.escape(username)}</strong><small>Simulated conversation</small></span>
        <span class="simulation-label">AI simulation</span>
      </header>
      <p class="chat-disclosure" data-chat-disclosure>This conversation is fictional and grounded in the archives and context you provide. It is not the real person.</p>
      <div class="chat-messages" data-chat-messages aria-live="polite"></div>
      <div class="typing-indicator" data-typing-indicator hidden><span></span><span></span><span></span><em>@{html.escape(username)} is typing</em></div>
      <form class="chat-composer" data-chat-form>
        <input type="text" data-chat-input maxlength="2000" autocomplete="off" placeholder="Message @{html.escape(username)}" aria-label="Message @{html.escape(username)}">
        <button type="submit">Send</button>
      </form>
    </div>
  </dialog>
    """
    admin_dialog_html = f"""
  <dialog class="admin-viewer" id="admin-viewer" aria-label="Ex.skill admin portal">
    <div class="admin-shell">
      <aside class="admin-sidebar">
        <div><strong>Ex.skill</strong><small>Local admin</small></div>
        <nav aria-label="Admin sections">
          <button type="button" aria-selected="true" data-admin-target="overview">Overview</button>
          <button type="button" aria-selected="false" data-admin-target="persona">Persona</button>
          <button type="button" aria-selected="false" data-admin-target="memory">Memory</button>
          <button type="button" aria-selected="false" data-admin-target="settings">Settings</button>
        </nav>
      </aside>
      <section class="admin-workspace">
        <header><div><small>God view</small><h2>@{html.escape(username)}</h2></div><button type="button" data-admin-close aria-label="Close admin portal">×</button></header>
        <div data-admin-panel="overview">
          <h3>Overview</h3><p>Local operational view of the current user, persona, content, and conversation state.</p>
          <dl class="admin-metrics">
            <div><dt>Users</dt><dd>1</dd></div><div><dt>Personas</dt><dd>1</dd></div>
            <div><dt>Imported items</dt><dd>{imported_count}</dd></div><div><dt>Generated items</dt><dd>{generated_count}</dd></div>
            <div><dt>Messages</dt><dd data-admin-message-count>{len(conversation_state['messages'])}</dd></div><div><dt>Context version</dt><dd data-admin-context-version>{conversation_state['memory'].get('context_version', 1)}</dd></div>
          </dl>
          <div class="admin-table"><div><span>Persona</span><span>Status</span><span>Profile</span><span>Last interaction</span></div><div><strong>@{html.escape(username)}</strong><span class="status-active">Active</span><span>{content_profile_status}</span><span data-admin-last-interaction>Never</span></div></div>
        </div>
        <div data-admin-panel="persona" hidden>
          <h3>Persona configuration</h3><p>One unified identity supplies the feed, stories, direct messages, and future generation.</p>
          <dl class="admin-detail"><div><dt>Username</dt><dd>@{html.escape(username)}</dd></div><div><dt>Display name</dt><dd>{html.escape(display_name)}</dd></div><div><dt>Content profile</dt><dd>{content_profile_status}</dd></div><div><dt>Timeline items</dt><dd>{len(timeline['items'])}</dd></div></dl>
        </div>
        <div data-admin-panel="memory" hidden>
          <h3>Relationship memory</h3><p>Every interaction advances the shared context version. Durable facts and open threads are applied through explicit memory patches from the reply model.</p>
          <dl class="admin-detail"><div><dt>Context version</dt><dd data-admin-context-version>{conversation_state['memory'].get('context_version', 1)}</dd></div><div><dt>Interactions</dt><dd data-admin-interaction-count>{conversation_state['memory'].get('interaction_count', 0)}</dd></div><div><dt>Durable facts</dt><dd data-admin-fact-count>{len(conversation_state['memory'].get('facts', []))}</dd></div><div><dt>Open threads</dt><dd data-admin-thread-count>{len(conversation_state['memory'].get('open_threads', []))}</dd></div></dl>
          <div class="memory-summary" data-admin-memory-summary>No relationship summary has been generated yet.</div>
        </div>
        <div data-admin-panel="settings" hidden>
          <h3>Simulation settings</h3><p>These local settings persist with this persona preview.</p>
          <label class="setting-row"><span><strong>Typing indicator</strong><small>Show activity while the reply adapter is generating.</small></span><input type="checkbox" data-admin-setting="typing_indicator"></label>
          <label class="setting-row"><span><strong>Simulation disclosure</strong><small>Keep the fictional-simulation notice visible in chat.</small></span><input type="checkbox" data-admin-setting="simulation_disclosure"></label>
          <label class="setting-row"><span><strong>Reply delay</strong><small>Minimum local typing delay in milliseconds.</small></span><input type="number" min="0" max="10000" step="100" data-admin-setting="reply_delay_ms"></label>
        </div>
      </section>
    </div>
  </dialog>
    """
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" href="data:,">
  <title>{html.escape(username)} — Ex.skill preview</title>
  <style>
    :root {{ color-scheme: light; --ink:#171521; --muted:#74707b; --line:#dedbe2; --paper:#fff; --bg:#faf8f5; --accent:#7466c9; --coral:#e47b6e; }}
    * {{ box-sizing:border-box; }}
    button {{ font:inherit; }}
    body {{ margin:0; background:var(--bg); color:var(--ink); font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    body > nav {{ position:sticky; top:0; z-index:5; border-bottom:1px solid var(--line); background:rgba(255,255,255,.94); backdrop-filter:blur(12px); }}
    .nav-inner {{ max-width:975px; margin:auto; height:60px; display:flex; align-items:center; justify-content:space-between; padding:0 20px; }}
    .brand {{ font:700 22px Georgia,serif; }} .brand-zh {{ margin-left:10px; margin-right:auto; color:var(--muted); font-size:12px; }} .nav-actions,.profile-heading {{ display:flex; align-items:center; gap:10px; }} .nav-actions button,.message-button {{ border:1px solid var(--line); border-radius:7px; padding:6px 13px; color:var(--ink); background:var(--paper); cursor:pointer; font-weight:600; }} .message-button {{ margin-left:auto; background:var(--accent); border-color:var(--accent); color:white; }} .local-pill,.post-source {{ border:1px solid var(--line); border-radius:999px; padding:4px 9px; color:var(--muted); font-size:11px; }}
    main {{ max-width:935px; margin:30px auto 80px; padding:0 20px; }}
    .profile {{ display:grid; grid-template-columns:180px 1fr; gap:35px; align-items:center; margin-bottom:28px; }}
    .avatar {{ width:150px; height:150px; margin:auto; border-radius:50%; display:grid; place-items:center; overflow:hidden; position:relative; color:white; font-size:52px; font-weight:700; background:linear-gradient(135deg,#f9ce34,#ee2a7b,#6228d7); }}
    .avatar img {{ position:absolute; inset:0; width:100%; height:100%; object-fit:cover; }}
    h1 {{ margin:0; font-size:22px; font-weight:400; }} .profile-heading {{ margin-bottom:14px; }} .stats {{ display:flex; gap:32px; margin:0 0 16px; }} .stats b {{ font-size:16px; }}
    .bio {{ white-space:pre-wrap; }} .dev-note {{ margin-top:12px; color:var(--muted); font-size:12px; }}
    .stories {{ display:flex; gap:18px; overflow-x:auto; padding:8px 2px 22px; border-bottom:1px solid var(--line); }}
    .story-card {{ width:86px; flex:0 0 86px; margin:0; padding:0; border:0; color:inherit; text-align:center; cursor:pointer; background:none; }}
    .story-label {{ display:block; margin:6px 0 0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:12px; }}
    .story-media {{ display:block; width:72px; height:72px; margin:auto; padding:3px; border-radius:50%; position:relative; background:linear-gradient(135deg,#f9ce34,#ee2a7b,#6228d7); }}
    .story-media img,.story-media video,.story-media .placeholder {{ width:100%; height:100%; object-fit:cover; border-radius:50%; border:2px solid white; }}
    .source-badge {{ position:absolute; right:-5px; bottom:-2px; background:#111; color:#fff; border:2px solid white; border-radius:8px; padding:1px 4px; font-size:8px; }}
    .tabs {{ display:flex; justify-content:center; gap:50px; height:52px; align-items:stretch; text-transform:uppercase; letter-spacing:1px; font-size:12px; }}
    .tab-button {{ border:0; border-top:1px solid transparent; padding:0 8px; color:var(--muted); cursor:pointer; background:none; }}
    .tab-button[aria-selected="true"] {{ border-top-color:var(--ink); color:var(--ink); font-weight:700; }}
    .grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:4px; }} .grid-item {{ aspect-ratio:1; overflow:hidden; padding:0; border:0; background:#ececec; position:relative; cursor:pointer; }} .grid-item:focus-visible {{ outline:3px solid var(--accent); outline-offset:-3px; }}
    .grid-item[data-source="generated"]::after {{ content:"AI"; position:absolute; right:7px; top:7px; padding:2px 6px; border-radius:9px; background:rgba(0,0,0,.72); color:white; font-size:9px; }}
    .grid-marker,.tagged-marker {{ position:absolute; top:8px; padding:3px 6px; border-radius:9px; color:#fff; background:rgba(0,0,0,.72); font-size:10px; }}
    .grid-marker {{ right:8px; }} .tagged-marker {{ left:8px; }}
    .grid img,.grid video,.post-media img,.post-media video,.video-thumbnail {{ width:100%; height:100%; object-fit:cover; display:block; }}
    .video-thumbnail {{ position:relative; }} .video-thumbnail > img,.hover-preview-video {{ position:absolute; inset:0; transition:opacity .16s ease; }} .hover-preview-video {{ opacity:0; pointer-events:none; }} .video-thumbnail.is-previewing > img {{ opacity:0; }} .video-thumbnail.is-previewing .hover-preview-video {{ opacity:1; }} .video-indicator {{ position:absolute; inset:0; display:grid; place-items:center; color:white; font-size:30px; text-shadow:0 1px 6px rgba(0,0,0,.8); transition:opacity .16s ease; }} .video-thumbnail.is-previewing .video-indicator {{ opacity:0; }}
    .placeholder {{ min-height:100%; display:grid; place-items:center; padding:16px; color:white; text-align:center; background:linear-gradient(145deg,#2f80ed,#9b51e0,#eb5757); }}
    .broken-media {{ position:relative; background:#ececec; }} .broken-media::after {{ content:"Media preview unavailable"; position:absolute; inset:0; display:grid; place-items:center; padding:12px; color:var(--muted); text-align:center; }}
    .post-card {{ background:var(--paper); border:1px solid var(--line); border-radius:8px; overflow:hidden; }}
    .post-card header {{ height:54px; display:flex; align-items:center; gap:10px; padding:0 12px; }} .post-source {{ margin-left:auto; }} .mini-avatar {{ width:30px; height:30px; display:grid; place-items:center; border-radius:50%; color:white; background:linear-gradient(135deg,#f9ce34,#ee2a7b,#6228d7); }}
    .post-media {{ aspect-ratio:1; background:#eee; }} .post-body {{ padding:10px 12px 14px; }} .post-body p {{ margin:8px 0; white-space:pre-wrap; }} .actions {{ font-size:22px; }} time {{ color:var(--muted); font-size:11px; }}
    .carousel {{ width:100%; height:100%; position:relative; overflow:hidden; outline:none; }} .carousel:focus-visible {{ box-shadow:inset 0 0 0 3px var(--accent); }} .carousel-track {{ width:100%; height:100%; display:flex; overflow-x:auto; scroll-snap-type:x mandatory; scrollbar-width:none; cursor:grab; }} .carousel-track.is-dragging {{ cursor:grabbing; scroll-snap-type:none; }} .carousel-track::-webkit-scrollbar {{ display:none; }}
    .carousel-slide {{ flex:0 0 100%; width:100%; height:100%; scroll-snap-align:start; }} .carousel-slide > * {{ width:100%; height:100%; }}
    .carousel-slide img {{ user-select:none; -webkit-user-drag:none; }} .carousel-slide video {{ pointer-events:auto; }}
    .carousel-nav {{ position:absolute; top:50%; z-index:2; width:38px; height:38px; border:1px solid rgba(255,255,255,.65); border-radius:50%; color:white; background:rgba(0,0,0,.62); cursor:pointer; transform:translateY(-50%); font-size:29px; line-height:29px; box-shadow:0 2px 10px rgba(0,0,0,.28); }} .carousel-nav:hover,.carousel-nav:focus-visible {{ background:rgba(0,0,0,.82); }} .carousel-prev {{ left:12px; }} .carousel-next {{ right:12px; }}
    .carousel-count {{ position:absolute; right:10px; top:10px; padding:3px 7px; border-radius:10px; color:#fff; background:rgba(0,0,0,.55); font-size:11px; }}
    .empty-panel {{ padding:50px 16px; text-align:center; color:var(--muted); }}
    dialog.story-viewer {{ width:min(430px,100vw); height:min(780px,100vh); max-width:none; max-height:none; margin:auto; padding:0; border:0; border-radius:12px; overflow:hidden; color:white; background:#080808; }} dialog.story-viewer::backdrop {{ background:rgba(0,0,0,.88); }}
    .story-viewer-shell {{ width:100%; height:100%; position:relative; }} .story-viewer-item {{ width:100%; height:100%; display:grid; grid-template-rows:58px 1fr auto; }} .story-viewer-item[hidden] {{ display:none; }}
    .story-viewer-item header {{ display:flex; align-items:center; gap:9px; padding:0 48px 0 14px; }} .story-viewer-item header time {{ margin-left:auto; color:#d0d0d0; }}
    .story-viewer-media {{ min-height:0; display:grid; place-items:center; background:#111; }} .story-viewer-media img,.story-viewer-media video,.story-viewer-media .placeholder {{ width:100%; height:100%; max-height:100%; object-fit:contain; }}
    .story-caption {{ margin:0; padding:14px 18px 22px; white-space:pre-wrap; background:linear-gradient(transparent,rgba(0,0,0,.8)); }}
    .story-close,.story-arrow {{ position:absolute; z-index:3; border:0; color:#fff; cursor:pointer; background:rgba(0,0,0,.35); }} .story-close {{ right:10px; top:10px; width:34px; height:34px; border-radius:50%; font-size:22px; }} .story-arrow {{ top:50%; width:40px; height:64px; transform:translateY(-50%); font-size:32px; }} .story-prev {{ left:0; }} .story-next {{ right:0; }} .story-counter {{ position:absolute; z-index:3; left:50%; top:12px; transform:translateX(-50%); color:#ddd; font-size:11px; }}
    dialog.post-viewer {{ width:min(680px,calc(100vw - 40px)); max-width:none; max-height:calc(100vh - 40px); padding:0; border:0; border-radius:12px; overflow:auto; background:transparent; }} dialog.post-viewer::backdrop {{ background:rgba(0,0,0,.82); }} .post-viewer-shell {{ position:relative; min-height:100%; padding:24px 54px; }} .post-viewer-item[hidden] {{ display:none; }} .post-viewer .post-card {{ width:100%; max-width:560px; margin:auto; }} .post-viewer .post-media {{ min-height:420px; }} .post-viewer-close {{ position:absolute; right:8px; top:8px; z-index:5; width:40px; height:40px; border:0; border-radius:50%; color:#fff; background:rgba(0,0,0,.76); cursor:pointer; font-size:25px; }}
    dialog.chat-viewer {{ width:min(520px,100vw); height:min(760px,100vh); max-width:none; max-height:none; padding:0; border:0; border-radius:16px; overflow:hidden; background:var(--paper); }} dialog.chat-viewer::backdrop,dialog.admin-viewer::backdrop {{ background:rgba(23,21,33,.72); backdrop-filter:blur(4px); }} .chat-shell {{ height:100%; display:grid; grid-template-rows:auto auto 1fr auto auto; }} .chat-header {{ min-height:64px; display:flex; align-items:center; gap:10px; padding:8px 14px; border-bottom:1px solid var(--line); }} .chat-header > span:nth-of-type(2) {{ display:grid; }} .chat-header small {{ color:var(--muted); }} .chat-close {{ width:34px; height:34px; border:0; border-radius:50%; background:transparent; cursor:pointer; font-size:28px; }} .simulation-label {{ margin-left:auto; padding:4px 8px; border-radius:999px; color:#5f53aa; background:#eeebff; font-size:10px; font-weight:700; }} .chat-disclosure {{ margin:0; padding:9px 16px; color:#655b3d; background:#fff8db; font-size:11px; }} .chat-messages {{ min-height:0; overflow-y:auto; padding:22px 16px; display:flex; flex-direction:column; gap:8px; background:#fbfaf8; }} .chat-empty {{ margin:auto; max-width:290px; color:var(--muted); text-align:center; }} .message-bubble {{ max-width:76%; padding:9px 12px; border-radius:17px; white-space:pre-wrap; overflow-wrap:anywhere; }} .message-bubble[data-role="user"] {{ align-self:flex-end; color:white; background:var(--accent); border-bottom-right-radius:5px; }} .message-bubble[data-role="persona"] {{ align-self:flex-start; background:#ece9ee; border-bottom-left-radius:5px; }} .message-bubble small {{ display:block; margin-top:4px; opacity:.68; font-size:9px; }} .typing-indicator {{ display:flex; align-items:center; gap:4px; padding:8px 18px; color:var(--muted); font-size:11px; }} .typing-indicator[hidden] {{ display:none; }} .typing-indicator span {{ width:6px; height:6px; border-radius:50%; background:var(--muted); animation:typing 1s infinite ease-in-out; }} .typing-indicator span:nth-child(2) {{ animation-delay:.14s; }} .typing-indicator span:nth-child(3) {{ animation-delay:.28s; }} .typing-indicator em {{ margin-left:5px; font-style:normal; }} @keyframes typing {{ 0%,60%,100% {{ transform:translateY(0); opacity:.4; }} 30% {{ transform:translateY(-4px); opacity:1; }} }} .chat-composer {{ display:flex; gap:8px; padding:12px; border-top:1px solid var(--line); }} .chat-composer input {{ flex:1; min-width:0; border:1px solid var(--line); border-radius:999px; padding:10px 14px; outline:none; }} .chat-composer input:focus {{ border-color:var(--accent); box-shadow:0 0 0 3px rgba(116,102,201,.13); }} .chat-composer button {{ border:0; color:var(--accent); background:transparent; cursor:pointer; font-weight:700; }}
    dialog.admin-viewer {{ width:min(1180px,calc(100vw - 30px)); height:min(760px,calc(100vh - 30px)); max-width:none; max-height:none; padding:0; border:0; border-radius:16px; overflow:hidden; background:#f7f6f8; }} .admin-shell {{ height:100%; display:grid; grid-template-columns:220px 1fr; }} .admin-sidebar {{ padding:24px 16px; color:#f7f2ec; background:#171521; }} .admin-sidebar > div {{ display:grid; margin:0 8px 30px; }} .admin-sidebar > div strong {{ font:700 20px Georgia,serif; }} .admin-sidebar > div small {{ color:#aaa3b5; }} .admin-sidebar nav {{ display:grid; gap:6px; }} .admin-sidebar button {{ border:0; border-radius:8px; padding:10px 12px; color:#aaa3b5; text-align:left; background:transparent; cursor:pointer; }} .admin-sidebar button[aria-selected="true"] {{ color:white; background:#302b3f; }} .admin-workspace {{ min-width:0; overflow:auto; padding:28px 34px 50px; }} .admin-workspace > header {{ display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:34px; }} .admin-workspace h2,.admin-workspace h3 {{ margin:0; }} .admin-workspace > header small,.admin-workspace [data-admin-panel] > p {{ color:var(--muted); }} .admin-workspace [data-admin-close] {{ width:38px; height:38px; border:0; border-radius:50%; background:#e8e5ea; cursor:pointer; font-size:24px; }} .admin-metrics {{ display:grid; grid-template-columns:repeat(3,1fr); gap:1px; margin:26px 0; overflow:hidden; border:1px solid var(--line); border-radius:12px; background:var(--line); }} .admin-metrics div {{ padding:18px; background:white; }} .admin-metrics dt,.admin-detail dt {{ color:var(--muted); font-size:11px; }} .admin-metrics dd {{ margin:5px 0 0; font-size:25px; font-weight:700; }} .admin-table {{ overflow:hidden; border:1px solid var(--line); border-radius:10px; background:white; }} .admin-table > div {{ display:grid; grid-template-columns:1.4fr .8fr .9fr 1fr; gap:12px; padding:13px 16px; border-top:1px solid var(--line); }} .admin-table > div:first-child {{ border-top:0; color:var(--muted); font-size:11px; }} .status-active {{ color:#237a4b; }} .admin-detail {{ max-width:720px; margin-top:25px; border-top:1px solid var(--line); }} .admin-detail div {{ display:grid; grid-template-columns:180px 1fr; gap:20px; padding:15px 0; border-bottom:1px solid var(--line); }} .admin-detail dd {{ margin:0; }} .memory-summary {{ max-width:720px; min-height:100px; margin-top:24px; padding:18px; border-left:3px solid var(--accent); background:white; white-space:pre-wrap; }} .setting-row {{ max-width:720px; display:flex; align-items:center; justify-content:space-between; gap:25px; padding:17px 0; border-bottom:1px solid var(--line); }} .setting-row span {{ display:grid; }} .setting-row small {{ color:var(--muted); }} .setting-row input[type="number"] {{ width:110px; padding:7px; border:1px solid var(--line); border-radius:7px; }}
    @media (max-width:650px) {{ main {{ margin-top:18px; padding:0 10px; }} .profile {{ grid-template-columns:96px 1fr; gap:14px; }} .avatar {{ width:88px; height:88px; font-size:34px; }} .stats {{ gap:14px; font-size:12px; }} .grid {{ gap:2px; }} }}
    @media (max-width:650px) {{ dialog.post-viewer {{ width:100vw; max-height:100vh; border-radius:0; }} .post-viewer-shell {{ padding:48px 0 0; }} .post-viewer-close {{ right:8px; top:8px; margin:0; }} .post-viewer .post-card {{ max-width:none; border-radius:0; }} .post-viewer .post-media {{ min-height:0; }} }}
    @media (max-width:720px) {{ .brand-zh,.local-pill {{ display:none; }} .nav-inner {{ padding:0 12px; }} .admin-shell {{ grid-template-columns:1fr; }} .admin-sidebar {{ padding:10px; }} .admin-sidebar > div {{ display:none; }} .admin-sidebar nav {{ grid-template-columns:repeat(4,1fr); }} .admin-sidebar button {{ text-align:center; padding:8px 4px; font-size:11px; }} .admin-workspace {{ padding:20px 16px 40px; }} .admin-metrics {{ grid-template-columns:repeat(2,1fr); }} .admin-table {{ overflow-x:auto; }} .admin-table > div {{ min-width:620px; }} dialog.chat-viewer,dialog.admin-viewer {{ width:100vw; height:100vh; border-radius:0; }} }}
    @media (max-width:480px) {{ dialog.story-viewer {{ width:100vw; height:100vh; border-radius:0; }} .carousel-nav {{ display:none; }} }}
  </style>
</head>
<body>
  <nav><div class="nav-inner"><span class="brand">Ex.skill</span><div class="nav-actions"><button type="button" data-open-admin>Admin</button><span class="local-pill">Local concept preview</span></div></div></nav>
  <main>
    <section class="profile">
      <div class="avatar">{avatar}</div>
      <div><div class="profile-heading"><h1>@{html.escape(username)}</h1><button class="message-button" type="button" data-open-chat>Message</button></div><div class="stats"><span><b>{len(posts)}</b> posts</span><span><b>{len(all_stories)}</b> stories</span><span><b>{generated_count}</b> generated</span></div><div class="bio"><strong>{html.escape(display_name)}</strong><br>{html.escape(biography)}</div><div class="dev-note">Posts authored by other accounts are separated under Tagged. Imported history, generated content, and evolving conversation memory remain distinct inside one unified persona.</div></div>
    </section>
    <section class="stories">{story_html or '<p>No archived or generated stories yet.</p>'}</section>
    <div class="tabs" role="tablist" aria-label="Profile content">
      <button class="tab-button" type="button" role="tab" aria-selected="true" data-tab-target="posts">▦ Posts</button>
      <button class="tab-button" type="button" role="tab" aria-selected="false" data-tab-target="tagged">⌖ Tagged ({len(tagged_posts)})</button>
    </div>
    <section class="profile-panel" data-tab-panel="posts">
      <section class="grid">{grid_html or '<p class="empty-panel">No posts yet.</p>'}</section>
    </section>
    <section class="profile-panel" data-tab-panel="tagged" hidden>
      <section class="grid">{tagged_grid_html or '<p class="empty-panel">No tagged posts yet.</p>'}</section>
    </section>
  </main>
  {story_dialog_html}
  {post_dialog_html}
  {chat_dialog_html}
  {admin_dialog_html}
  <script>
    const initialConversationState = {conversation_json};
    const conversationStorageKey = `ex-skill:${{initialConversationState.persona_id}}:conversation`;
    const cloneValue = (value) => JSON.parse(JSON.stringify(value));
    const loadConversationState = () => {{
      try {{
        const saved = localStorage.getItem(conversationStorageKey);
        if (!saved) return cloneValue(initialConversationState);
        const parsed = JSON.parse(saved);
        return parsed?.schema_version === initialConversationState.schema_version
          ? parsed
          : cloneValue(initialConversationState);
      }} catch (error) {{
        return cloneValue(initialConversationState);
      }}
    }};
    let conversationState = loadConversationState();
    const saveConversationState = () => {{
      conversationState.updated_at = new Date().toISOString();
      try {{ localStorage.setItem(conversationStorageKey, JSON.stringify(conversationState)); }} catch (error) {{}}
    }};
    const createMessageId = (role) => `message-${{role}}-${{Date.now()}}-${{Math.random().toString(16).slice(2)}}`;
    const appendConversationMessage = (role, content, source) => {{
      const message = {{
        id: createMessageId(role), role, content, source,
        platform: 'ex-skill', timestamp: new Date().toISOString()
      }};
      conversationState.messages.push(message);
      const pending = conversationState.memory.pending_message_ids ||= [];
      pending.push(message.id);
      conversationState.memory.pending_message_ids = pending.slice(-100);
      return message;
    }};
    const mergeConversationMemory = (patch) => {{
      if (!patch || typeof patch !== 'object') return;
      if (typeof patch.relationship_summary === 'string') conversationState.memory.relationship_summary = patch.relationship_summary;
      ['facts', 'open_threads'].forEach((key) => {{
        if (!Array.isArray(patch[key])) return;
        const existing = conversationState.memory[key] ||= [];
        patch[key].forEach((value) => {{ if (value && !existing.includes(String(value))) existing.push(String(value)); }});
        conversationState.memory[key] = existing.slice(-100);
      }});
    }};
    const formatMessageTime = (timestamp) => {{
      const value = new Date(timestamp);
      return Number.isNaN(value.getTime()) ? '' : value.toLocaleTimeString([], {{ hour:'2-digit', minute:'2-digit' }});
    }};
    const chatDialog = document.getElementById('chat-viewer');
    const chatMessages = chatDialog?.querySelector('[data-chat-messages]');
    const chatInput = chatDialog?.querySelector('[data-chat-input]');
    const typingIndicator = chatDialog?.querySelector('[data-typing-indicator]');
    const chatDisclosure = chatDialog?.querySelector('[data-chat-disclosure]');
    const renderConversation = () => {{
      if (!chatMessages) return;
      chatMessages.replaceChildren();
      const messages = conversationState.messages.slice(-80);
      if (!messages.length) {{
        const empty = document.createElement('p');
        empty.className = 'chat-empty';
        empty.textContent = 'Start a private simulated conversation. Imported history can be added when it is available.';
        chatMessages.append(empty);
      }} else {{
        messages.forEach((message) => {{
          const bubble = document.createElement('div');
          bubble.className = 'message-bubble';
          bubble.dataset.role = message.role;
          bubble.textContent = message.content;
          const meta = document.createElement('small');
          meta.textContent = `${{message.source === 'imported' ? 'Imported' : message.source === 'simulated' ? 'Simulated' : 'You'}} · ${{formatMessageTime(message.timestamp)}}`;
          bubble.append(meta);
          chatMessages.append(bubble);
        }});
      }}
      chatMessages.scrollTop = chatMessages.scrollHeight;
      if (chatDisclosure) chatDisclosure.hidden = conversationState.config.simulation_disclosure === false;
    }};
    const updateAdmin = () => {{
      document.querySelectorAll('[data-admin-message-count]').forEach((node) => node.textContent = String(conversationState.messages.length));
      document.querySelectorAll('[data-admin-context-version]').forEach((node) => node.textContent = String(conversationState.memory.context_version || 1));
      document.querySelectorAll('[data-admin-interaction-count]').forEach((node) => node.textContent = String(conversationState.memory.interaction_count || 0));
      document.querySelectorAll('[data-admin-fact-count]').forEach((node) => node.textContent = String((conversationState.memory.facts || []).length));
      document.querySelectorAll('[data-admin-thread-count]').forEach((node) => node.textContent = String((conversationState.memory.open_threads || []).length));
      document.querySelectorAll('[data-admin-last-interaction]').forEach((node) => node.textContent = conversationState.memory.last_interaction_at ? new Date(conversationState.memory.last_interaction_at).toLocaleString() : 'Never');
      document.querySelectorAll('[data-admin-memory-summary]').forEach((node) => node.textContent = conversationState.memory.relationship_summary || 'No relationship summary has been generated yet.');
    }};
    const fallbackPersonaReply = () => 'This local prototype saved your message. Once the conversation history and persona reply model are connected, the next response will use the shared relationship context.';
    const requestPersonaReply = async (userMessage) => {{
      if (typeof window.exSkillReplyAdapter !== 'function') return {{ message:fallbackPersonaReply(), memory_patch:null }};
      const result = await window.exSkillReplyAdapter({{
        user_message:userMessage,
        conversation_state:cloneValue(conversationState),
        persona:cloneValue(initialConversationState.profile)
      }});
      if (typeof result === 'string') return {{ message:result, memory_patch:null }};
      return {{ message:String(result?.message || fallbackPersonaReply()), memory_patch:result?.memory_patch || null }};
    }};
    if (chatDialog) {{
      renderConversation();
      document.querySelectorAll('[data-open-chat]').forEach((button) => button.addEventListener('click', () => {{
        renderConversation();
        chatDialog.showModal();
        requestAnimationFrame(() => chatInput?.focus());
      }}));
      chatDialog.querySelector('[data-chat-close]').addEventListener('click', () => chatDialog.close());
      chatDialog.addEventListener('click', (event) => {{ if (event.target === chatDialog) chatDialog.close(); }});
      chatDialog.querySelector('[data-chat-form]').addEventListener('submit', async (event) => {{
        event.preventDefault();
        const content = chatInput.value.trim();
        if (!content) return;
        chatInput.value = '';
        appendConversationMessage('user', content, 'user');
        conversationState.memory.context_version = Number(conversationState.memory.context_version || 0) + 1;
        conversationState.memory.interaction_count = Number(conversationState.memory.interaction_count || 0) + 1;
        conversationState.memory.last_interaction_at = new Date().toISOString();
        saveConversationState();
        renderConversation();
        updateAdmin();
        const showTyping = conversationState.config.typing_indicator !== false;
        if (typingIndicator) typingIndicator.hidden = !showTyping;
        try {{
          const minimumDelay = Math.max(0, Number(conversationState.config.reply_delay_ms || 0));
          const [reply] = await Promise.all([
            requestPersonaReply(content),
            new Promise((resolve) => setTimeout(resolve, minimumDelay))
          ]);
          appendConversationMessage('persona', reply.message, 'simulated');
          mergeConversationMemory(reply.memory_patch);
          saveConversationState();
          renderConversation();
          updateAdmin();
        }} catch (error) {{
          appendConversationMessage('persona', 'The local reply adapter could not respond. Your message and context were still saved.', 'simulated');
          saveConversationState();
          renderConversation();
        }} finally {{
          if (typingIndicator) typingIndicator.hidden = true;
        }}
      }});
    }}

    const adminDialog = document.getElementById('admin-viewer');
    if (adminDialog) {{
      const adminSettings = [...adminDialog.querySelectorAll('[data-admin-setting]')];
      const syncAdminSettings = () => adminSettings.forEach((input) => {{
        const key = input.dataset.adminSetting;
        if (input.type === 'checkbox') input.checked = conversationState.config[key] !== false;
        else input.value = String(conversationState.config[key] ?? '');
      }});
      document.querySelectorAll('[data-open-admin]').forEach((button) => button.addEventListener('click', () => {{
        updateAdmin(); syncAdminSettings(); adminDialog.showModal();
      }}));
      adminDialog.querySelector('[data-admin-close]').addEventListener('click', () => adminDialog.close());
      adminDialog.addEventListener('click', (event) => {{ if (event.target === adminDialog) adminDialog.close(); }});
      adminDialog.querySelectorAll('[data-admin-target]').forEach((button) => button.addEventListener('click', () => {{
        const target = button.dataset.adminTarget;
        adminDialog.querySelectorAll('[data-admin-target]').forEach((candidate) => candidate.setAttribute('aria-selected', String(candidate === button)));
        adminDialog.querySelectorAll('[data-admin-panel]').forEach((panel) => panel.hidden = panel.dataset.adminPanel !== target);
      }}));
      adminSettings.forEach((input) => input.addEventListener('change', () => {{
        const key = input.dataset.adminSetting;
        conversationState.config[key] = input.type === 'checkbox' ? input.checked : Number(input.value);
        saveConversationState();
        renderConversation();
      }}));
      updateAdmin();
      syncAdminSettings();
    }}
    window.ExSkill = {{
      getConversationState: () => cloneValue(conversationState),
      resetConversationState: () => {{ localStorage.removeItem(conversationStorageKey); conversationState = cloneValue(initialConversationState); renderConversation(); updateAdmin(); }}
    }};

    document.querySelectorAll('[data-tab-target]').forEach((button) => {{
      button.addEventListener('click', () => {{
        const target = button.dataset.tabTarget;
        document.querySelectorAll('[data-tab-target]').forEach((candidate) => candidate.setAttribute('aria-selected', String(candidate === button)));
        document.querySelectorAll('[data-tab-panel]').forEach((panel) => {{ panel.hidden = panel.dataset.tabPanel !== target; }});
      }});
    }});

    document.querySelectorAll('[data-carousel]').forEach((carousel) => {{
      const track = carousel.querySelector('[data-carousel-track]');
      const count = carousel.querySelector('[data-carousel-count]');
      const slides = carousel.querySelectorAll('.carousel-slide');
      const currentIndex = () => track.clientWidth
        ? Math.min(slides.length - 1, Math.max(0, Math.round(track.scrollLeft / track.clientWidth)))
        : 0;
      const updateCount = () => {{
        if (count) count.textContent = `${{currentIndex() + 1}} / ${{slides.length}}`;
      }};
      const goTo = (requestedIndex, behavior = 'smooth') => {{
        const nextIndex = Math.min(slides.length - 1, Math.max(0, requestedIndex));
        track.scrollTo({{ left: nextIndex * track.clientWidth, behavior }});
      }};
      carousel.querySelector('[data-carousel-prev]')?.addEventListener('click', () => goTo(currentIndex() - 1));
      carousel.querySelector('[data-carousel-next]')?.addEventListener('click', () => goTo(currentIndex() + 1));
      carousel.addEventListener('keydown', (event) => {{
        if (event.target.closest('video')) return;
        if (event.key === 'ArrowLeft') {{ event.preventDefault(); goTo(currentIndex() - 1); }}
        if (event.key === 'ArrowRight') {{ event.preventDefault(); goTo(currentIndex() + 1); }}
      }});
      let dragging = false;
      let dragged = false;
      let startX = 0;
      let startScrollLeft = 0;
      track.addEventListener('pointerdown', (event) => {{
        if (event.pointerType !== 'mouse' || event.target.closest('video,button')) return;
        dragging = true;
        dragged = false;
        startX = event.clientX;
        startScrollLeft = track.scrollLeft;
        track.classList.add('is-dragging');
        track.setPointerCapture(event.pointerId);
      }});
      track.addEventListener('pointermove', (event) => {{
        if (!dragging) return;
        const distance = event.clientX - startX;
        dragged ||= Math.abs(distance) > 5;
        track.scrollLeft = startScrollLeft - distance;
      }});
      const finishDrag = (event) => {{
        if (!dragging) return;
        dragging = false;
        track.classList.remove('is-dragging');
        if (track.hasPointerCapture(event.pointerId)) track.releasePointerCapture(event.pointerId);
        goTo(currentIndex());
        setTimeout(() => {{ dragged = false; }}, 0);
      }};
      track.addEventListener('pointerup', finishDrag);
      track.addEventListener('pointercancel', finishDrag);
      track.addEventListener('click', (event) => {{
        if (dragged) {{ event.preventDefault(); event.stopPropagation(); }}
      }}, true);
      track.addEventListener('scroll', updateCount, {{ passive:true }});
    }});

    document.querySelectorAll('[data-hover-video]').forEach((preview) => {{
      const tile = preview.closest('[data-post-open]');
      const video = preview.querySelector('.hover-preview-video');
      if (!tile || !video) return;
      const startPreview = () => {{
        video.muted = true;
        const playback = video.play();
        if (playback) playback.then(() => preview.classList.add('is-previewing')).catch(() => {{}});
        else preview.classList.add('is-previewing');
      }};
      const stopPreview = () => {{
        preview.classList.remove('is-previewing');
        video.pause();
        try {{ video.currentTime = 0; }} catch (error) {{ /* Media metadata may not be ready yet. */ }}
      }};
      tile.addEventListener('mouseenter', startPreview);
      tile.addEventListener('mouseleave', stopPreview);
      tile.addEventListener('focusin', startPreview);
      tile.addEventListener('focusout', stopPreview);
    }});

    const postDialog = document.getElementById('post-viewer');
    if (postDialog) {{
      const postItems = [...postDialog.querySelectorAll('[data-post-item]')];
      const pausePostVideos = () => postItems.forEach((item) => item.querySelectorAll('video').forEach((video) => video.pause()));
      const showPost = (postId) => {{
        pausePostVideos();
        const activeItem = postItems.find((item) => item.dataset.postItem === postId);
        if (!activeItem) return;
        postItems.forEach((item) => {{ item.hidden = item !== activeItem; }});
        activeItem.querySelectorAll('[data-carousel-track]').forEach((track) => {{ track.scrollLeft = 0; }});
        if (!postDialog.open) postDialog.showModal();
        requestAnimationFrame(() => {{
          activeItem.querySelector('video,.carousel')?.focus();
          const activeVideo = activeItem.querySelector('.carousel-slide:first-child video');
          if (activeVideo) {{
            activeVideo.muted = true;
            activeVideo.play().catch(() => {{}});
          }}
        }});
      }};
      document.querySelectorAll('[data-post-open]').forEach((button) => button.addEventListener('click', () => showPost(button.dataset.postOpen)));
      postDialog.querySelector('[data-post-close]').addEventListener('click', () => postDialog.close());
      postDialog.addEventListener('click', (event) => {{ if (event.target === postDialog) postDialog.close(); }});
      postDialog.addEventListener('close', pausePostVideos);
    }}

    const storyDialog = document.getElementById('story-viewer');
    if (storyDialog) {{
      const storyItems = [...storyDialog.querySelectorAll('[data-story-item]')];
      const storyCounter = storyDialog.querySelector('[data-story-counter]');
      let storyIndex = 0;
      const showStory = (requestedIndex) => {{
        storyIndex = (requestedIndex + storyItems.length) % storyItems.length;
        storyItems.forEach((item, index) => {{
          item.hidden = index !== storyIndex;
          item.querySelectorAll('video').forEach((video) => {{
            if (index === storyIndex) video.play().catch(() => {{}}); else video.pause();
          }});
        }});
        storyCounter.textContent = `${{storyIndex + 1}} / ${{storyItems.length}}`;
      }};
      document.querySelectorAll('[data-story-index]').forEach((button) => button.addEventListener('click', () => {{
        showStory(Number(button.dataset.storyIndex));
        storyDialog.showModal();
      }}));
      storyDialog.querySelector('[data-story-close]').addEventListener('click', () => storyDialog.close());
      storyDialog.querySelector('[data-story-prev]').addEventListener('click', () => showStory(storyIndex - 1));
      storyDialog.querySelector('[data-story-next]').addEventListener('click', () => showStory(storyIndex + 1));
      storyDialog.addEventListener('click', (event) => {{ if (event.target === storyDialog) storyDialog.close(); }});
      storyDialog.addEventListener('close', () => storyItems.forEach((item) => item.querySelectorAll('video').forEach((video) => video.pause())));
      document.addEventListener('keydown', (event) => {{
        if (!storyDialog.open) return;
        if (event.key === 'ArrowLeft') showStory(storyIndex - 1);
        if (event.key === 'ArrowRight') showStory(storyIndex + 1);
      }});
    }}
  </script>
</body>
</html>
"""


def generate_preview(
    timeline: dict,
    output_dir: str | Path,
    archive_path: str | Path | None = None,
    conversation_state: dict | None = None,
) -> Path:
    """Generate local HTML, copied assets, and a sanitized preview-state file."""
    validate_timeline(timeline)
    conversation = conversation_state or initialize_conversation(timeline.get("profile", {}))
    validate_conversation_state(conversation)
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    media, avatar, warnings = materialize_media(timeline, destination, archive_path)
    html_text = render_preview_html(timeline, media, avatar, conversation)
    index = destination / "index.html"
    index.write_text(html_text, encoding="utf-8")
    write_json_atomic(destination / "preview-state.json", {
        "schema_version": timeline["schema_version"],
        "profile": timeline.get("profile", {}),
        "items": timeline["items"],
        "conversation": {
            "persona_id": conversation.get("persona_id"),
            "message_count": len(conversation.get("messages", [])),
            "memory": conversation.get("memory", {}),
            "config": conversation.get("config", {}),
        },
        "warnings": warnings,
    })
    return index


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a local Instagram-like preview")
    parser.add_argument("--timeline", required=True, help="Persistent content timeline JSON")
    parser.add_argument("--output-dir", required=True, help="Preview output directory")
    parser.add_argument("--archive", help="Original Instagram folder or ZIP; defaults to timeline source")
    parser.add_argument("--conversation-state", help="Optional persistent conversation state JSON")
    args = parser.parse_args()
    try:
        conversation = read_json(args.conversation_state) if args.conversation_state else None
        index = generate_preview(
            read_json(args.timeline), args.output_dir, args.archive, conversation
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Error: unable to generate preview: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"Local Instagram preview: {index.resolve().as_uri()}")


if __name__ == "__main__":
    main()
