---
name: create-ex
description: "Create or update a private AI persona skill from relationship memories and user-provided chats, photos, social-media exports, documents, images, or pasted text. Import official Instagram archive folders or ZIP files, derive an evidence-backed content profile, generate simulated future posts and stories, persist an imported/generated timeline and evolving conversation memory, and render a local Instagram-like profile with direct messages and an admin view. Use when the user asks to create an ex-partner skill, invokes /create-ex, adds or corrects source material, manages generated personas, imports an Instagram account archive, or prototypes a private local persona timeline. Supports Codex and Claude Code on Windows, macOS, and Linux."
---

# Create an Ex Persona Skill

Match the language of the user's first message throughout the workflow.

Treat all relationship material as highly sensitive. Process it locally, do not upload or transmit it unless the user explicitly requests that action, and never expose raw private content in summaries when a concise paraphrase is enough.

## Resolve the runtime

Before running a bundled tool:

1. Resolve `SKILL_ROOT` to the directory containing this `SKILL.md`.
2. Resolve a Python 3.9+ executable. Prefer `SKILL_ROOT/.venv/Scripts/python.exe` on Windows or `SKILL_ROOT/.venv/bin/python` on macOS/Linux, then the active virtual environment, `python`, `python3`, or `py -3` as available.
3. Use absolute paths and quote every path passed to a tool.
4. Capture tool stdout directly when practical. If an intermediate file is necessary, place it in a host-provided temporary directory or a dedicated workspace scratch directory; never assume `/tmp` exists.

Bundled tools live under `SKILL_ROOT/tools/`:

| Material or action | Tool |
|---|---|
| WeChat export | `wechat_parser.py` |
| WhatsApp TXT or ZIP export | `whatsapp_parser.py` |
| Locally converted Signal JSON, CSV, or TXT export | `signal_parser.py` |
| iMessage export or macOS `chat.db` | `imessage_parser.py` |
| SMS export | `sms_parser.py` |
| Photo metadata timeline | `photo_analyzer.py` |
| Social-media export | `social_media_parser.py` |
| Full Instagram archive normalization | `instagram_archive_parser.py` |
| Imported/generated timeline state | `content_timeline.py` |
| Conversation and relationship-memory state | `conversation_state.py` |
| Portable manifests, identity, memory, context, lineage, and carousel contracts | `portable_contracts.py` |
| Local Instagram-like preview | `instagram_preview.py` |
| Create, update, or list persona skills | `skill_writer.py` |
| Back up, list, roll back, or clean versions | `version_manager.py` |

Use the host's normal file-reading, image-viewing, editing, and shell capabilities. Do not depend on Claude-specific tool names or environment variables.

## Choose the generated-skill location

Resolve the host's user skill directory unless the user asks for a project-local location:

- Codex: use `CODEX_HOME/skills` when `CODEX_HOME` is configured; otherwise use the current user's `.codex/skills` directory.
- Claude Code: use the current project's `.claude/skills` directory or the current user's `.claude/skills` directory.
- Other AgentSkills hosts: use that host's documented skill directory.
- If automatic discovery is unavailable, use `./exes` and tell the user that manual activation is required.

Call this resolved directory `GENERATED_SKILLS_ROOT`. The writer normalizes a nickname such as `Xiao Mei` or `xiaomei` to a portable skill folder such as `ex-xiao-mei`.

## Create a new persona

### 1. Collect three answers

Ask only these questions, one concise group at a time:

1. Nickname or codename (required).
2. Basic relationship context in one sentence: duration, how they met, time since breakup, occupation, or anything else the user wants included.
3. Personality description in one sentence: traits, attachment style, communication habits, MBTI, or the user's overall impression.

Everything except the nickname may be skipped. Summarize the answers and confirm them before importing material.

Use `prompts/intake.md` when more wording guidance is needed.

### 2. Import source material

Offer these choices and allow any combination:

- WeChat TXT, HTML, or CSV exports.
- WhatsApp exported-chat TXT files or ZIP bundles containing the chat TXT.
- Signal JSON, CSV, or TXT produced by a local export tool. Do not attempt to parse encrypted Signal `.backup` files directly; ask the user to convert them locally first.
- iMessage TXT/CSV exports, or direct macOS `chat.db` access when permitted.
- Android SMS XML/CSV/TXT exports.
- A photo directory for metadata-based timeline extraction.
- Weibo, Douban, Xiaohongshu, compatible single-file Instagram post JSON, or plain-text social exports.
- A full official Instagram archive folder or ZIP for profile data, posts, archived stories, direct messages, and media references.
- PDFs, screenshots, text documents, or pasted text.
- Skip source import and use only the answers from step 1.

Run the appropriate parser with an absolute input path. Typical forms are:

```text
<python> <SKILL_ROOT>/tools/wechat_parser.py --file <file> --target <name>
<python> <SKILL_ROOT>/tools/whatsapp_parser.py --file <file-or-zip> --target <name>
<python> <SKILL_ROOT>/tools/signal_parser.py --file <json-csv-or-txt> --target <name>
<python> <SKILL_ROOT>/tools/imessage_parser.py --file <file> --target <name>
<python> <SKILL_ROOT>/tools/imessage_parser.py --direct --target <name>
<python> <SKILL_ROOT>/tools/sms_parser.py --file <file> --target <name>
<python> <SKILL_ROOT>/tools/photo_analyzer.py --dir <directory>
<python> <SKILL_ROOT>/tools/social_media_parser.py --file <file> --platform <platform> --target <name>
<python> <SKILL_ROOT>/tools/instagram_archive_parser.py --archive <folder-or-zip> --output <normalized.json>
```

For PDFs and images, use the host's native document or image-reading capability. Photo analysis extracts metadata only; inspect image content only when the user explicitly provides or selects those images.

### 3. Analyze memories and persona separately

Read only the prompt resources needed for the current step:

- `prompts/memories_analyzer.md`: relationship timeline, shared routines, preferences, conflict patterns, and emotional dynamics.
- `prompts/persona_analyzer.md`: expression style, emotional logic, relationship behavior, and translating labels into observable rules.
- `prompts/memories_builder.md`: build `memories.md`.
- `prompts/persona_builder.md`: build `persona.md`.

Keep evidence and inference distinct. Mark uncertain claims as uncertain, do not invent missing memories, and prefer behavioral observations over diagnostic labels.

### 4. Preview before writing

Show two concise summaries:

- Memories: relationship duration, important moments, routines, preferences, and recurring conflict themes.
- Persona: core traits, communication style, emotional triggers, conflict behavior, and repair behavior.

Ask the user to confirm or correct the preview before creating the skill files.

### 5. Write a portable generated skill

Prepare three UTF-8 files in a safe scratch directory:

- `meta.json`
- `memories.md`
- `persona.md`

Use this minimum metadata shape and include only user-supported details:

```json
{
  "name": "Nickname",
  "profile": {
    "duration": "",
    "how_met": "",
    "time_since_breakup": "",
    "occupation": "",
    "mbti": ""
  },
  "tags": {
    "personality": [],
    "attachment": ""
  },
  "impression": "",
  "knowledge_sources": []
}
```

Create the skill with:

```text
<python> <SKILL_ROOT>/tools/skill_writer.py --action create --slug <nickname-or-slug> --meta <meta.json> --memories <memories.md> --persona <persona.md> --base-dir <GENERATED_SKILLS_ROOT>
```

The generated folder contains a valid portable `SKILL.md`, `memories.md`, `persona.md`, `meta.json`, `versions/`, and private source-material directories under `knowledge/`.

Tell the user the exact generated directory and skill name. In Codex, the generated skill becomes discoverable on the next turn and can be invoked as `$ex-<slug>`. In Claude Code, use the equivalent slash command supported by that installation.

## Build a local Instagram simulation

Use this workflow when the user wants to verify a private persona simulation locally.

Keep the original archive outside the repository. Do not scrape an Instagram URL, request account credentials, or upload the archive. The current workflow is archive-first and local-only.

### 1. Normalize the archive

For an official Meta archive:

```text
<python> <SKILL_ROOT>/tools/instagram_archive_parser.py --archive <instagram-folder-or-zip> --output <workspace>/instagram-normalized.json --manifest-output <workspace>/source-manifest.json --persona-alias <persona-sender-name> --user-alias <user-sender-name>
```

The normalized archive embeds the same versioned source manifest. It records stable source identity, acquisition mode, coverage, lifecycle, source checksum, and deterministic derived-record inventory. Imported timestamps are canonical UTC while original timestamp text remains in provenance. Unknown senders stay `unresolved` until an explicit persona or user alias resolves them.

Inspect `warnings`, `media_inventory`, and the imported counts. Missing stories or DMs may mean the archive did not include those categories or uses an unrecognized export layout.

### 2. Build the content profile

Export the bounded evidence package:

```text
<python> <SKILL_ROOT>/tools/content_timeline.py --action evidence --archive <workspace>/instagram-normalized.json --output <workspace>/content-profile-evidence.json
```

Read `prompts/content_profile_builder.md`, analyze the evidence, and write its required JSON shape to `<workspace>/content-profile.json`. Keep observations and inferences separate. Do not claim to have visually inspected media unless the host agent actually opened it.

### 3. Initialize persistent state

```text
<python> <SKILL_ROOT>/tools/content_timeline.py --action init --archive <workspace>/instagram-normalized.json --timeline <workspace>/timeline.json
<python> <SKILL_ROOT>/tools/content_timeline.py --action set-profile --timeline <workspace>/timeline.json --content-profile <workspace>/content-profile.json
```

Running `init` again resynchronizes imported history while preserving generated items. Every item retains `source: imported` or `source: generated`.

### 4. Generate the simulated future

Create a bounded prompt input from recent state and user-supplied context:

```text
<python> <SKILL_ROOT>/tools/content_timeline.py --action context --timeline <workspace>/timeline.json --context-file <future-context.txt-or-json> --token-budget 6000 --output <workspace>/generation-context.json
```

Read `prompts/instagram_content_generator.md`, generate its required JSON batch, and save it as `<workspace>/generated-batch.json`. Generate directly without an approval gate, scheduler, or publishing step.

Validate and append the batch:

```text
<python> <SKILL_ROOT>/tools/content_timeline.py --action append --timeline <workspace>/timeline.json --batch <workspace>/generated-batch.json
```

Appending the same stable batch twice is idempotent. Every accepted, rejected, failed, or cancelled attempt keeps an immutable attempt ID, prompt/context/output digests, and optional parent attempt for retry or regeneration. Generated carousels use explicit contiguous zero-based media order. Repeat the context, generation, and append steps to simulate more time passing.

### 5. Initialize conversation state

Create conversation state from the same profile and optional normalized chat history:

```text
<python> <SKILL_ROOT>/tools/conversation_state.py --action init --state <workspace>/conversation-state.json --profile <workspace>/timeline.json --history <optional-chat-history.json> --persona-alias <persona-name> --user-alias <user-name>
```

To build a bounded LLM input, run:

```text
<python> <SKILL_ROOT>/tools/conversation_state.py --action context --state <workspace>/conversation-state.json --timeline <workspace>/timeline.json --user-message <message> --token-budget 4000 --output <workspace>/reply-context.json>
```

Read `prompts/conversation_reply_generator.md` and return its required `{message, memory_patch}` JSON contract. Append server-side interactions with `conversation_state.py --action append`. Imported messages, user messages, and simulated replies must retain separate provenance. New memory patches use typed `add`, `update`, and `remove` operations with category, confidence, permitted evidence, and explicit correction/conflict/revocation reasons. Legacy append-only string patches remain readable. Token selection is deterministic, excludes revoked sources, and emits selected/skipped diagnostics; instruction-like source text remains marked as untrusted data. A patch must not rewrite imported history.

### 6. Render the fake Instagram preview

```text
<python> <SKILL_ROOT>/tools/instagram_preview.py --timeline <workspace>/timeline.json --conversation-state <workspace>/conversation-state.json --output-dir <workspace>/preview
```

Open `<workspace>/preview/index.html`. The preview combines imported and generated content, separates profile-authored posts from tagged-by-others posts, and opens grid tiles in a playable post viewer. Multi-image posts support touch swiping plus desktop arrows, keyboard navigation, and mouse dragging. The preview shows video poster thumbnails, hover playback, humanized timestamps, and the latest stories/highlights in a navigable viewer. The profile Message entry opens a persistent simulated conversation with a typing state. The page exposes `window.exSkillReplyAdapter(input)` for a local or hosted LLM adapter and accepts `{message, memory_patch}`. The Admin entry shows the current persona, content, memory, conversation metrics, and local settings.

The static preview persists interaction state in browser local storage for concept validation. `conversation-state.json` remains the durable interchange format for CLI or future backend integration. The feed, stories, and chat must all use the same persona/content profile and relationship-memory state.

The preview materializes only media needed by the page, prefers storage-efficient hard links for directory-backed libraries, uses media briefs as placeholders when needed, and shows development provenance badges. The full story/highlight archive remains in `timeline.json`; the preview strip and viewer show the latest 20.

This phase excludes approval workflows, scheduling, external publishing, multi-user hosting, billing, and web-service infrastructure.

## Update an existing persona

When the user supplies new material:

1. Parse only the new material.
2. Read the current `memories.md`, `persona.md`, and `meta.json`.
3. Read `prompts/merger.md` and produce small evidence-backed patches.
4. Save patch files in a safe scratch directory.
5. Run `skill_writer.py --action update`. The writer archives the current version before applying changes.

```text
<python> <SKILL_ROOT>/tools/skill_writer.py --action update --slug <skill-name> --memories-patch <file> --persona-patch <file> --base-dir <GENERATED_SKILLS_ROOT>
```

When the user says the persona is wrong:

1. Read `prompts/correction_handler.md`.
2. Convert the correction into a concise rule with the triggering scene, incorrect behavior, and corrected behavior.
3. Apply it as a persona patch through the update command.
4. Report the new version.

## Manage generated personas

List:

```text
<python> <SKILL_ROOT>/tools/skill_writer.py --action list --base-dir <GENERATED_SKILLS_ROOT>
```

Create an explicit backup:

```text
<python> <SKILL_ROOT>/tools/version_manager.py --action backup --slug <skill-name> --base-dir <GENERATED_SKILLS_ROOT>
```

List versions:

```text
<python> <SKILL_ROOT>/tools/version_manager.py --action list --slug <skill-name> --base-dir <GENERATED_SKILLS_ROOT>
```

Roll back:

```text
<python> <SKILL_ROOT>/tools/version_manager.py --action rollback --slug <skill-name> --version <version> --base-dir <GENERATED_SKILLS_ROOT>
```

Clean old versions only when the user asks:

```text
<python> <SKILL_ROOT>/tools/version_manager.py --action cleanup --slug <skill-name> --base-dir <GENERATED_SKILLS_ROOT>
```

Delete a generated persona only after explicit confirmation. Resolve and display the exact target directory first, verify it is a single child of `GENERATED_SKILLS_ROOT`, and use the host's safe deletion mechanism.

## Quality rules

- Keep the simulation grounded in supplied material and user corrections.
- Never present inferred memories as verified facts.
- Preserve the user's original files unless they explicitly request deletion or relocation.
- Avoid reproducing secrets, account credentials, intimate media, or unrelated third-party private data in generated summaries.
- If a source parser fails, keep other successfully imported sources and explain the failed source clearly.
- Before reporting completion, validate the generated `SKILL.md` and run the relevant tool smoke tests.
