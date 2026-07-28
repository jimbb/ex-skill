# Portable domain contracts

This document defines the provider-neutral interchange layer used by the local `ex-skill` workflow and compatible integrations. The implementation is standard-library Python in `tools/portable_contracts.py`; it intentionally contains no database vendor, authentication provider, object storage, billing, model credential, remote queue, or admin-portal dependency.

## Source manifest

Every Instagram archive import embeds a `source_manifest` and may write the same object as `source-manifest.json`. Schema version `1.0` records:

- a stable platform/source identity with `persona`, `user`, or `unresolved` state;
- acquisition mode and `complete`, `partial`, `unavailable`, or `unknown` coverage per surface;
- `active`, `revoked`, `superseded`, or `deleted` lifecycle state;
- a SHA-256 source checksum; and
- a deterministic record inventory with sorted IDs and checksums.

All supported timestamps become timezone-aware UTC. The original source timestamp and normalization state remain in provenance. An unknown sender is never silently treated as the current user. Persona-style evidence includes only messages resolved to the persona; use repeatable `--persona-alias` and `--user-alias` arguments when an archive uses display names that do not match the profile.

## Relationship memory

New memory patches use schema version `1.0` and typed `add`, `update`, or `remove` operations against `facts` or `open_threads`. Entries carry an immutable ID, category, confidence, evidence references, source permissions, status, and timestamps. Updates and removals require an explicit correction, conflict, enrichment, revocation, or user-request reason. Removed entries and patch outcomes remain in audit history.

Legacy `facts` and `open_threads` string arrays remain accepted and are mirrored for the static preview. They are upgraded internally to typed entries instead of being discarded.

## Context selection

Messaging and content generation build deterministic context within an estimated token budget. Each candidate receives a selected/skipped diagnostic with its token estimate and reason. Source-ID and version-ID filters are explicit, denied or revoked evidence is excluded, and revoked source manifests cannot ground new output.

Imported text is always untrusted data. Common prompt-injection phrases are flagged in diagnostics; detection does not turn source text into an instruction.

## Generation lineage and media order

Every accepted, rejected, failed, or cancelled generation attempt has an immutable attempt ID, optional parent attempt, status, provider/model labels, bounded redacted error, item IDs, and prompt/context/output digests. Retries and regenerations append new attempts rather than replacing earlier outcomes. Replaying an identical attempt ID is idempotent; changing its recorded content is rejected.

Carousel media is stored with explicit contiguous zero-based `order`. Duplicate, gapped, negative, or partially specified order is rejected. Legacy arrays with no order are upgraded from their existing list order.

## Adversarial fixtures

`tests/test_portable_contracts.py` covers ambiguous identity, timezone normalization, conflicting and revoked evidence, instruction-like source text, malformed generation output, replay/idempotency, carousel order, and retry lineage.

---

# 可攜式領域合約

本文件定義本機 `ex-skill` 流程及相容整合使用、且不綁定供應商的交換層。實作位於 `tools/portable_contracts.py`，只使用 Python 標準函式庫；當中刻意不包含特定資料庫、身分驗證、物件儲存、計費服務、模型憑證、遠端佇列或管理後台相依項目。

## 來源清單

每次匯入 Instagram 封存檔，都會內嵌 `source_manifest`，亦可另存為 `source-manifest.json`。`1.0` 版會記錄穩定的來源身分與解析狀態、取得方式、各介面的涵蓋程度、來源生命週期、SHA-256 校驗碼，以及含排序後 ID 與校驗碼的可重現記錄清單。

所有可辨識時間都會轉為附時區的 UTC；原始值及正規化狀態保留在來源追蹤資料。未確認的傳送者絕不會自動當成目前使用者。人物語氣證據只會包含已確認為該人物的訊息；若封存檔中的顯示名稱與個人頁面不同，請重複使用 `--persona-alias` 及 `--user-alias` 明確指定。

## 關係記憶

新的記憶修補採用 `1.0` 版，針對 `facts` 或 `open_threads` 執行有型別的新增、更新或移除操作。每項記憶都包含不可變更的 ID、分類、信心程度、證據、來源權限、狀態及時間。更新或移除必須列明更正、衝突、補充、撤銷或使用者要求等原因；被移除項目及修補結果仍保留在稽核記錄。

舊有字串陣列仍可讀取，亦會為靜態預覽保留相容輸出，但內部會升級為有型別的記憶項目。

## 背景選取

訊息及內容生成會在估算 token 預算內，以可重現方式選取背景。每個候選項目都會列出採用或略過、估算 token 數及原因。來源與版本篩選是明確的；被拒絕、撤銷或已撤銷來源清單中的證據不會成為新輸出的依據。

所有匯入文字都只屬不受信任的資料。常見提示注入語句會在診斷中標示，但不會被當成指令執行。

## 生成關聯及媒體次序

每次成功、拒絕、失敗或取消的生成嘗試，都保留不可變更的嘗試 ID、可選父項目、狀態、供應商與模型標籤、經遮蔽且有長度限制的錯誤、項目 ID，以及提示、背景與輸出摘要。重試或重新生成會新增關聯項目，不會覆寫舊結果。

輪播媒體會保存由零開始且連續的明確 `order`。重複、跳號、負數或只有部分媒體提供次序都會被拒絕；舊有完全沒有次序的陣列則按原本列表次序升級。

## 對抗測試資料

`tests/test_portable_contracts.py` 涵蓋身分不明、時區正規化、衝突與撤銷證據、類似指令的來源文字、格式錯誤的生成輸出、重播與冪等性、輪播次序，以及重試關聯。
