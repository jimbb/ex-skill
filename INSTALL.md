# Installation and source preparation

[English](#english) · [繁體中文](#繁體中文)

## English

### OpenAI Codex

#### Windows PowerShell

```powershell
git clone https://github.com/OWNER/ex-skill.git "$HOME\.codex\skills\create-ex"
python -m venv "$HOME\.codex\skills\create-ex\.venv"
& "$HOME\.codex\skills\create-ex\.venv\Scripts\python.exe" -m pip install -r "$HOME\.codex\skills\create-ex\requirements.txt"
```

Start a new Codex turn and invoke `$create-ex`.

Generated personas are written to the Codex user skill directory by default and become discoverable on the following turn.

#### macOS or Linux

```bash
git clone https://github.com/OWNER/ex-skill.git ~/.codex/skills/create-ex
python3 -m venv ~/.codex/skills/create-ex/.venv
~/.codex/skills/create-ex/.venv/bin/python -m pip install -r ~/.codex/skills/create-ex/requirements.txt
```

### Claude Code

Install in the current project:

```bash
mkdir -p .claude/skills
git clone https://github.com/OWNER/ex-skill.git .claude/skills/create-ex
```

Or install for the current user:

```bash
git clone https://github.com/OWNER/ex-skill.git ~/.claude/skills/create-ex
```

Invoke `/create-ex`. Generated personas should be written to the project or user `.claude/skills/` directory so Claude Code can discover them.

### Optional dependency

The parsers use the Python standard library. `pypinyin` is optional but recommended for converting Chinese names into readable skill slugs.

```bash
python -m pip install -r requirements.txt
```

### Local verification

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m coverage run --branch -m unittest discover -s tests
.\.venv\Scripts\python.exe -m coverage report --include="tools\*" --fail-under=80
.\.venv\Scripts\python.exe tools\wechat_parser.py --help
.\.venv\Scripts\python.exe tools\skill_writer.py --action list --base-dir .\exes
.\.venv\Scripts\python.exe tools\instagram_archive_parser.py --help
.\.venv\Scripts\python.exe tools\content_timeline.py --help
.\.venv\Scripts\python.exe tools\instagram_preview.py --help
```

### Preparing source material

#### WeChat

Export a single conversation to TXT, HTML, or CSV using a tool such as [WechatExporter](https://github.com/nicktang1990/WechatExporter). Check the export before processing it and remove unrelated third-party content where practical.

#### WhatsApp

Use WhatsApp's **Export chat** function. The parser accepts the resulting TXT file or the ZIP bundle created when attachments are included. Attachment files are not extracted or analyzed; only the chat TXT inside the ZIP is read.

#### Signal

Signal's encrypted `.backup` file is not a portable chat-export format and is not parsed directly. Use a trusted local export tool to convert selected conversations to JSON, CSV, or consistently formatted TXT, then provide the converted file. Do not upload the encrypted backup to an online converter.

#### iMessage

- On macOS, direct `chat.db` access requires Full Disk Access for the terminal or agent host.
- Alternatively, export the conversation to TXT or CSV with a local device-management tool.

#### SMS

Use Android SMS Backup & Restore XML, CSV, or a consistently formatted TXT export.

#### Photos

Place selected photos in a dedicated folder. The tool extracts EXIF dates and file timestamps; it does not analyze image content itself.

#### Social media

Use official account-data exports where available. The generic parser supports Weibo, Douban, Xiaohongshu, compatible single-file Instagram post JSON, and plain text.

#### Full Instagram archive and local simulation

Request an official Instagram account-data download and keep the resulting folder or ZIP outside the repository. The full archive parser recognizes common Meta paths for profile metadata, posts, archived stories, and `messages/inbox` conversations. It inventories referenced media without bulk-extracting the ZIP.

It does not accept an Instagram profile URL, bypass private-account access, or fetch content from the network.

The Instagram importer embeds a versioned source manifest and can write the same object as `source-manifest.json`. It records source identity, acquisition mode, coverage, lifecycle, checksum, and deterministic derived-record inventory. Timestamps are normalized to UTC with their source value preserved in provenance; an unknown sender remains unresolved until you provide an explicit persona or user alias. Context commands accept `--token-budget` and return selected/skipped diagnostics. Generated carousels retain explicit zero-based order, and accepted, rejected, failed, or cancelled generation attempts remain in immutable lineage.

```powershell
$state = "C:\private\ex-local-state"
.\.venv\Scripts\python.exe tools\instagram_archive_parser.py --archive "C:\private\instagram-export.zip" --output "$state\instagram.json" --manifest-output "$state\source-manifest.json"
.\.venv\Scripts\python.exe tools\content_timeline.py --action evidence --archive "$state\instagram.json" --output "$state\content-profile-evidence.json"
.\.venv\Scripts\python.exe tools\content_timeline.py --action init --archive "$state\instagram.json" --timeline "$state\timeline.json"
```

Use `prompts/content_profile_builder.md` with the evidence JSON, save the returned object as `content-profile.json`, and attach it:

```powershell
.\.venv\Scripts\python.exe tools\content_timeline.py --action set-profile --timeline "$state\timeline.json" --content-profile "$state\content-profile.json"
.\.venv\Scripts\python.exe tools\content_timeline.py --action context --timeline "$state\timeline.json" --context-file "$state\future-context.txt" --output "$state\generation-context.json"
```

Use `prompts/instagram_content_generator.md` with the generation context, save the returned object as `generated-batch.json`, then append and preview it:

```powershell
.\.venv\Scripts\python.exe tools\content_timeline.py --action append --timeline "$state\timeline.json" --batch "$state\generated-batch.json"
.\.venv\Scripts\python.exe tools\instagram_preview.py --timeline "$state\timeline.json" --output-dir "$state\preview"
```

Open `$state\preview\index.html`. The static preview includes authored/tagged tabs, a playable post viewer for grid tiles, carousels with touch swiping and desktop controls, video posters, humanized timestamps, and a clickable story viewer. Repeat context generation, batch generation, append, and preview to simulate time moving forward.

### Privacy notes

- Bundled parsers run locally and contain no upload logic.
- Keep private archives outside shared repositories.
- Review source material for credentials, intimate content, and unrelated third-party data.
- Generated persona output is a reconstruction, not the real person.

---

## 繁體中文

### OpenAI Codex

#### Windows PowerShell

```powershell
git clone https://github.com/OWNER/ex-skill.git "$HOME\.codex\skills\create-ex"
python -m venv "$HOME\.codex\skills\create-ex\.venv"
& "$HOME\.codex\skills\create-ex\.venv\Scripts\python.exe" -m pip install -r "$HOME\.codex\skills\create-ex\requirements.txt"
```

開始新的 Codex 對話輪次，然後使用 `$create-ex`。

人物 Skill 預設會寫入 Codex 使用者的 skills 目錄，並在下一輪對話中自動出現。

#### macOS 或 Linux

```bash
git clone https://github.com/OWNER/ex-skill.git ~/.codex/skills/create-ex
python3 -m venv ~/.codex/skills/create-ex/.venv
~/.codex/skills/create-ex/.venv/bin/python -m pip install -r ~/.codex/skills/create-ex/requirements.txt
```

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

使用 `/create-ex`。產生的人物 Skill 應寫入專案或使用者的 `.claude/skills/` 目錄，讓 Claude Code 可以自動發現。

### 選用相依套件

解析器主要使用 Python 標準函式庫。建議安裝 `pypinyin`，以便將中文姓名轉換成容易閱讀的 Skill slug。

```bash
python -m pip install -r requirements.txt
```

### 本機驗證

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m coverage run --branch -m unittest discover -s tests
.\.venv\Scripts\python.exe -m coverage report --include="tools\*" --fail-under=80
.\.venv\Scripts\python.exe tools\wechat_parser.py --help
.\.venv\Scripts\python.exe tools\skill_writer.py --action list --base-dir .\exes
.\.venv\Scripts\python.exe tools\instagram_archive_parser.py --help
.\.venv\Scripts\python.exe tools\content_timeline.py --help
.\.venv\Scripts\python.exe tools\instagram_preview.py --help
```

### 準備來源資料

#### 微信

使用 [WechatExporter](https://github.com/nicktang1990/WechatExporter) 等工具，將單一對話匯出成 TXT、HTML 或 CSV。處理前請先檢查內容，並盡量移除無關第三方的資料。

#### WhatsApp

使用 WhatsApp 的「匯出聊天」功能。解析器可讀取產生的 TXT，或包含附件時建立的 ZIP 封裝檔。工具不會解壓縮或分析附件，只會讀取 ZIP 內的聊天 TXT。

#### Signal

Signal 加密的 `.backup` 檔案不是可攜式聊天匯出格式，因此不會直接解析。請使用可信任的本機匯出工具，將指定對話轉換成 JSON、CSV 或格式一致的 TXT，再提供轉換後的檔案。請勿將加密備份上傳到線上轉換服務。

#### iMessage

- 在 macOS 直接讀取 `chat.db` 時，終端機或 Agent 宿主需要完整磁碟存取權限。
- 也可以使用本機裝置管理工具，將對話匯出成 TXT 或 CSV。

#### 簡訊

使用 Android SMS Backup & Restore XML、CSV，或格式一致的 TXT 匯出檔。

#### 照片

將選取的照片放入獨立資料夾。工具只會擷取 EXIF 日期與檔案時間，不會自行分析影像內容。

#### 社群媒體

若平台提供官方帳號資料匯出，應優先使用。通用解析器支援微博、豆瓣、小紅書、相容的單一 Instagram 貼文 JSON 與純文字格式。

#### 完整 Instagram 封存檔與本機模擬

請使用 Instagram 官方帳號資料下載功能，並將產生的資料夾或 ZIP 保存在程式碼儲存庫之外。完整封存解析器會辨識常見 Meta 路徑中的個人資料、貼文、已封存限時動態與 `messages/inbox` 私訊，並在不整批解壓 ZIP 的情況下整理媒體引用。

工具不接受 Instagram 個人頁面網址、不會繞過私人帳號限制，也不會從網路抓取內容。

Instagram 匯入工具會內嵌有版本的來源清單，也可另存成 `source-manifest.json`。清單會記錄來源身分、取得方式、涵蓋範圍、生命週期、校驗碼及可重現的衍生記錄清單。時間會統一轉為 UTC，原始值保留在來源追蹤資料；未能確認的傳送者會維持未解析狀態，直至明確提供本人或使用者別名。背景選取會按 token 預算執行並列出採用或略過原因；輪播媒體保留由零開始的明確次序，所有成功、拒絕、失敗或取消的生成嘗試亦會保留不可覆寫的關聯記錄。

完整本機流程與指令請參閱上方英文「Full Instagram archive and local simulation」段落。依序建立 `instagram.json`、`content-profile.json`、`timeline.json` 與 `generated-batch.json`，再執行 `instagram_preview.py` 並開啟 `preview/index.html`。格狀縮圖會開啟可播放影片的貼文檢視器，多圖貼文亦提供觸控滑動與桌面箭頭、鍵盤及滑鼠操作。重複產生背景、生成批次、加入時間線與建立預覽，即可模擬時間持續向前。

### 隱私說明

- 內附解析器只在本機執行，不包含上傳邏輯。
- 私人封存資料不應放入共用程式碼儲存庫。
- 處理前請檢查密碼、私密內容與無關第三方資料。
- 產生的人物內容只是重建結果，並不是真實本人。
