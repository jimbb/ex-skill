<div align="center">

# Ex.skill

> Distill relationship memories into a private AI persona skill.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://python.org)
[![OpenAI Codex](https://img.shields.io/badge/OpenAI-Codex-black)](https://developers.openai.com/codex/)
[![Claude Code](https://img.shields.io/badge/Claude%20Code-Skill-blueviolet)](https://claude.ai/code)
[![AgentSkills](https://img.shields.io/badge/AgentSkills-Standard-green)](https://agentskills.io)

[English](#english) · [繁體中文](#繁體中文)

</div>

---

# English

Ex.skill turns user-provided relationship material into a private Agent Skill with two separate layers:

- **Memories**: shared events, routines, preferences, conflict patterns, and relationship context.
- **Persona**: communication style, emotional logic, conversational habits, and correction rules.

It supports both **OpenAI Codex** and **Claude Code**. The Python parsers run locally, and generated persona skills use portable AgentSkills frontmatter and paths.

The repository also includes an optional local simulation workflow. It can import an Instagram archive and conversation history, derive a unified persona, continue a feed, stories, and direct messages, and carry evolving relationship memory across those surfaces. See [the portable domain contracts](docs/PORTABLE_CONTRACTS.md).

## Supported sources

| Source | Supported input |
|---|---|
| WeChat | TXT, HTML, and CSV exports |
| WhatsApp | Exported-chat TXT files and ZIP bundles |
| Signal | Locally converted JSON, CSV, and TXT exports |
| iMessage | Exported TXT/CSV or direct macOS `chat.db` access |
| SMS | Android backup XML, CSV, and TXT |
| Photos | EXIF metadata and file timestamps |
| Social media | Weibo, Douban, Xiaohongshu, compatible Instagram post JSON, and plain text |
| Instagram archive | Official account archive folder or ZIP |
| Documents | PDFs, screenshots, Markdown, and text files through the host agent |
| Direct input | User-pasted descriptions or conversations |

## Install

### OpenAI Codex

#### Windows PowerShell

```powershell
git clone https://github.com/OWNER/ex-skill.git "$HOME\.codex\skills\create-ex"
python -m venv "$HOME\.codex\skills\create-ex\.venv"
& "$HOME\.codex\skills\create-ex\.venv\Scripts\python.exe" -m pip install -r "$HOME\.codex\skills\create-ex\requirements.txt"
```

#### macOS or Linux

```bash
git clone https://github.com/OWNER/ex-skill.git ~/.codex/skills/create-ex
python3 -m venv ~/.codex/skills/create-ex/.venv
~/.codex/skills/create-ex/.venv/bin/python -m pip install -r ~/.codex/skills/create-ex/requirements.txt
```

Start a new Codex turn, then invoke:

```text
$create-ex
```

You can also ask naturally: `Help me create an ex persona skill.`

### Claude Code

Install for the current project:

```bash
mkdir -p .claude/skills
git clone https://github.com/OWNER/ex-skill.git .claude/skills/create-ex
```

Or install for the current user:

```bash
git clone https://github.com/OWNER/ex-skill.git ~/.claude/skills/create-ex
```

Then invoke `/create-ex`.

See [INSTALL.md](INSTALL.md) for platform details and source-data preparation.

## How it works

1. The agent asks for a nickname, basic relationship context, and a short personality description.
2. The user optionally supplies chat exports, photo folders, social-media exports, documents, screenshots, or pasted text.
3. Local parsers extract relevant content without uploading it.
4. The agent previews separate Memories and Persona summaries.
5. Nothing is generated until the user confirms the preview.
6. The writer creates a portable skill named `ex-<slug>`.

Codex discovers the generated skill on the next turn and exposes it as `$ex-<slug>`. Claude Code uses the equivalent slash command supported by its installation.

## Local simulation proof of concept

This phase validates the complete local loop before any web-service work:

1. Normalize an official Instagram archive folder or ZIP.
2. Build an evidence package for an agent-derived content profile.
3. Persist imported posts and stories in a mixed timeline.
4. Generate future posts and stories from supplied context.
5. Append the batch and render a static fake-Instagram preview.
6. Initialize conversation state from the same profile and optional imported chat history.
7. Continue the relationship from the profile's Message entry point; each turn advances shared context and can apply a bounded memory patch.
8. Inspect persona, content, conversation, memory, and settings in the local admin view.
9. Repeat generation and conversation to simulate time moving forward.

```powershell
python tools\instagram_archive_parser.py --archive "C:\private\instagram-export.zip" --output ".\local-state\instagram.json"
python tools\content_timeline.py --action evidence --archive ".\local-state\instagram.json" --output ".\local-state\content-profile-evidence.json"
python tools\content_timeline.py --action init --archive ".\local-state\instagram.json" --timeline ".\local-state\timeline.json"
```

Use `prompts/content_profile_builder.md` to create `content-profile.json`, then attach it:

```powershell
python tools\content_timeline.py --action set-profile --timeline ".\local-state\timeline.json" --content-profile ".\local-state\content-profile.json"
python tools\content_timeline.py --action context --timeline ".\local-state\timeline.json" --context-file ".\local-state\future-context.txt" --output ".\local-state\generation-context.json"
```

Use `prompts/instagram_content_generator.md` to create `generated-batch.json`, then append and preview it:

```powershell
python tools\content_timeline.py --action append --timeline ".\local-state\timeline.json" --batch ".\local-state\generated-batch.json"
python tools\conversation_state.py --action init --state ".\local-state\conversation-state.json" --profile ".\local-state\timeline.json"
python tools\instagram_preview.py --timeline ".\local-state\timeline.json" --conversation-state ".\local-state\conversation-state.json" --output-dir ".\local-state\preview"
```

Open `local-state/preview/index.html`. The preview separates authored and tagged tabs and opens grid tiles in a post viewer where videos can play. Multi-image posts support touch swiping, desktop arrows, keyboard navigation, and mouse dragging. Video thumbnails can preview on hover, stories/highlights open in a navigable viewer, and only the profile grids appear below the tabs.

The **Message** button opens a persistent simulated DM. Imported history, user messages, and simulated replies retain separate provenance. The preview shows a typing state, stores the local conversation between reloads, and exposes `window.exSkillReplyAdapter(input)` for a provider-independent LLM integration. Use `prompts/conversation_reply_generator.md` with the bounded context from `conversation_state.py --action context`; replies return both `message` and an optional `memory_patch`. The **Admin** button provides the local one-persona proof of concept for user/persona status, relationship memory, and simulation settings.

This phase has no approval gate, scheduling, external publishing, URL scraping, or hosted web service.

## Management

The bundled tools support:

- Creating, updating, and listing generated persona skills.
- Explicit version backups.
- Incremental memory or persona updates.
- Rollback to an archived version.
- Cleanup of older archived versions when requested.

Examples:

```powershell
python tools\skill_writer.py --action list --base-dir "$HOME\.codex\skills"
python tools\version_manager.py --action backup --slug ex-alex --base-dir "$HOME\.codex\skills"
python tools\version_manager.py --action rollback --slug ex-alex --version v1 --base-dir "$HOME\.codex\skills"
```

## Local development

```powershell
git clone https://github.com/OWNER/ex-skill.git
cd ex-skill
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m coverage run --branch -m unittest discover -s tests
.\.venv\Scripts\python.exe -m coverage report --include="tools\*" --fail-under=80
```

The current suite covers parser behavior, Instagram archive normalization, timeline idempotency, conversation-state normalization and memory updates, local preview rendering, CLI entry points, generated-skill validation, updates, backups, rollback, and cleanup.

## Privacy

- Source material is processed locally by the bundled Python tools.
- The parsers do not contain network clients or upload logic.
- Instagram ZIP files are read in place without bulk extraction; the preview copies only referenced media into its local output directory.
- Imported and generated timeline items retain separate provenance in persistent state.
- Photo analysis extracts metadata only; image content is viewed only through the host agent when the user selects it.
- Generated skills separate source archives from synthesized Memories and Persona files.
- Users should review imported material for unrelated third-party private data before processing it.

---

# 繁體中文

Ex.skill 將使用者提供的感情資料整理成一個私人的 Agent Skill，並分成兩個獨立層次：

- **共同回憶**：重要事件、日常習慣、偏好、衝突模式與關係背景。
- **人物設定**：溝通風格、情緒邏輯、對話習慣與修正規則。

專案同時支援 **OpenAI Codex** 與 **Claude Code**。Python 解析工具會在本機執行，而產生的人物 Skill 會使用可攜式的 AgentSkills frontmatter 與路徑。

本專案也包含可選用的本機模擬流程：匯入 Instagram 封存檔與對話歷史，建立統一人物，接續動態牆、限時動態及私訊，並讓所有互動共用一份持續演進的關係記憶。請參閱[可攜式領域合約](docs/PORTABLE_CONTRACTS.md)。

## 支援的資料來源

| 來源 | 支援格式 |
|---|---|
| 微信 | TXT、HTML 與 CSV 匯出檔 |
| WhatsApp | 聊天匯出 TXT 與 ZIP 封裝檔 |
| Signal | 經本機轉換的 JSON、CSV 與 TXT 匯出檔 |
| iMessage | TXT/CSV 匯出檔，或直接讀取 macOS `chat.db` |
| 簡訊 | Android 備份 XML、CSV 與 TXT |
| 照片 | EXIF 中繼資料與檔案時間 |
| 社群媒體 | 微博、豆瓣、小紅書、相容的 Instagram 貼文 JSON 與純文字 |
| Instagram 封存檔 | 官方帳號封存資料夾或 ZIP |
| 文件 | 由宿主 Agent 讀取 PDF、螢幕截圖、Markdown 與文字檔 |
| 直接輸入 | 使用者貼上的描述或對話 |

## 安裝

### OpenAI Codex

#### Windows PowerShell

```powershell
git clone https://github.com/OWNER/ex-skill.git "$HOME\.codex\skills\create-ex"
python -m venv "$HOME\.codex\skills\create-ex\.venv"
& "$HOME\.codex\skills\create-ex\.venv\Scripts\python.exe" -m pip install -r "$HOME\.codex\skills\create-ex\requirements.txt"
```

#### macOS 或 Linux

```bash
git clone https://github.com/OWNER/ex-skill.git ~/.codex/skills/create-ex
python3 -m venv ~/.codex/skills/create-ex/.venv
~/.codex/skills/create-ex/.venv/bin/python -m pip install -r ~/.codex/skills/create-ex/requirements.txt
```

開始新的 Codex 對話輪次，然後使用：

```text
$create-ex
```

也可以直接說：`幫我建立一個前任人物 Skill。`

### Claude Code

安裝到目前專案：

```bash
mkdir -p .claude/skills
git clone https://github.com/OWNER/ex-skill.git .claude/skills/create-ex
```

或安裝到目前使用者：

```bash
git clone https://github.com/OWNER/ex-skill.git ~/.claude/skills/create-ex
```

然後使用 `/create-ex`。

平台細節與資料準備方式請參閱 [INSTALL.md](INSTALL.md)。

## 運作方式

1. Agent 會詢問暱稱、基本關係背景與簡短的人物描述。
2. 使用者可以選擇提供聊天匯出檔、照片資料夾、社群媒體匯出檔、文件、螢幕截圖或貼上的文字。
3. 本機解析工具會擷取相關內容，不會上傳資料。
4. Agent 會分別預覽共同回憶與人物設定摘要。
5. 使用者確認預覽之前，不會產生任何 Skill。
6. 寫入工具會建立名稱為 `ex-<slug>` 的可攜式 Skill。

Codex 會在下一輪對話發現新 Skill，並以 `$ex-<slug>` 提供使用；Claude Code 則使用該安裝環境支援的對應 slash command。

## 本機模擬概念驗證

目前階段會先驗證完整本機循環，再考慮網頁服務：

1. 標準化官方 Instagram 封存資料夾或 ZIP。
2. 建立供 Agent 整理內容設定的證據資料。
3. 將匯入的貼文與限時動態保存到混合時間線。
4. 根據提供的背景生成未來貼文與限時動態。
5. 加入生成批次並建立靜態假 Instagram 預覽。
6. 以相同人物及可選的匯入聊天歷史建立對話狀態。
7. 從個人頁面的 Message 入口接續關係；每次互動都會推進共用背景，並可套用受限制的記憶更新。
8. 在本機管理畫面檢查人物、內容、對話、記憶及設定。
9. 重複內容生成及對話，模擬時間繼續向前。

完整指令請參閱上方英文範例或 [INSTALL.md](INSTALL.md)。開啟 `local-state/preview/index.html` 即可檢查結果。點擊個人頁面格狀縮圖會開啟貼文檢視器，影片可直接播放；多圖貼文支援觸控滑動、桌面箭頭、鍵盤方向鍵與滑鼠拖曳。影片可在游標停留時預覽，限時及精選動態可點擊開啟，分頁下方只保留個人頁面格狀內容。

**Message** 按鈕會開啟可持續保存的模擬私訊。匯入歷史、使用者訊息及模擬回覆會保留不同來源；介面支援輸入中狀態、重新載入後保留對話，並透過 `window.exSkillReplyAdapter(input)` 接駁不綁定供應商的模型。`prompts/conversation_reply_generator.md` 定義回覆及記憶更新格式。**Admin** 按鈕則提供單一人物的本機管理概念驗證。本階段不包括核准流程、排程、外部發佈、網址抓取或託管網頁服務。

## 管理功能

內附工具支援：

- 建立、更新與列出人物 Skill。
- 明確建立版本備份。
- 增量更新共同回憶或人物設定。
- 還原到已封存的版本。
- 在使用者要求時清理較舊的封存版本。

## 本機開發

```powershell
git clone https://github.com/OWNER/ex-skill.git
cd ex-skill
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m coverage run --branch -m unittest discover -s tests
.\.venv\Scripts\python.exe -m coverage report --include="tools\*" --fail-under=80
```

目前的測試涵蓋解析器行為、Instagram 封存標準化、時間線重複執行安全性、對話狀態及記憶更新、本機預覽建立、CLI 入口、產生後的 Skill 驗證、更新、備份、還原與清理。

## 隱私

- 來源資料由內附的 Python 工具在本機處理。
- 解析工具不包含網路客戶端或上傳邏輯。
- Instagram ZIP 會直接讀取而不整批解壓；預覽只會把引用到的媒體複製到本機輸出目錄。
- 匯入與生成的時間線項目會在持續保存的狀態中保留不同來源。
- 照片分析只擷取中繼資料；只有使用者選取照片時，才會由宿主 Agent 查看影像內容。
- 產生的 Skill 會將原始資料封存與整理後的共同回憶、人物設定分開保存。
- 處理前應先檢查匯入資料，避免包含無關第三方的私人內容。

---

MIT License © ex-skill contributors
