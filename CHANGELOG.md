# Changelog

## 1.12.0 — 2026-12-28

- 交接取消或工具受限后显示 review_blocker。给出具体解除条件，同一取消不因再次压缩而反复提醒。新增取消回执可识别只改时间的相同迁移理由。
- 同一批次按实际交付范围、恢复路径变化或新压缩重新提示。普通进度更新不触发接棒。先核对暂停、授权和在途操作。
- 恢复时定位还没最终答复的新请求，压缩前可保留时间线索，不复制聊天正文。命令行区分主账负责人、只读对话和待接棒者。
- 仅在交接核验时按需分块回查最多 64 MiB，防止大图片挤出模型和强度记录。身份不符、设置未知时仍拒绝接管。
- 继续使用格式 9 和原 Hook，无需迁移或新增依赖。创建与执行仍须用户授权及宿主允许。

### English

A failed handoff now points to its blocker. Fresh compaction or a changed delivery can rearm the reminder within the same batch. Recovery surfaces pending requests without copying message text, separates readers from successors, and checks model and effort beyond large tool outputs at transfer time. Existing reservations remain valid.

## 1.11.1 — 2026-12-22

- 修复大图片或长工具输出超过 2 MiB 时，后台在识别事件前就返回通用 ValueError 的问题。大输入分块读取，跳过超长字符串正文，只将五个顶层字段交给事件处理逻辑。
- 失败提示区分大小限制、格式、事件、身份、路径和读写问题。已验证负责人的普通采样遇到相同问题时，五分钟内合并提示。关键事件和身份无法核实的输入不按普通采样静默处理。
- 沿用原检查点格式、主动交接时机、唯一预约和模型强度核验。无需迁移、改配置或增加模型调用。

### English

Large Hook payloads now use bounded, chunked input processing. Oversized strings are discarded before the final JSON decode. Only five top-level routing fields reach the handler. Repeated sampling warnings are limited per verified owner, while lifecycle failures remain visible. No checkpoint migration, new dependencies or model calls.

## 1.11.0 — 2026-12-18

- 在格式 9 任务中，压缩事件或连续两个不同的高占用样本会留下当前负责人的交接提示。更新复核时间、暂缓决定或压缩后余量恢复，都不会让下个独立任务漏掉交接。
- 等待决定和暂停时，保留原状态。当范围明确、入口有效且有独立的下一项工作时，优先在安全节点交接。同一活动批次只发一次专门提示。未获授权、工具不可用或外部动作仍在进行时继续保护原任务。
- 新增 `transfer --action prepare --review FILE`，可将真实复核与唯一预约合并为一次操作。原有分步方式继续有效。已接手或取消的新版预约不能重用同一决定。
- 沿用原有格式、来源检查、写入权和模型强度校验。无需迁移、安装依赖或新增后台任务。创建新对话仍须用户明确授权和宿主支持，脚本本身不在后台创建对话。

### English

Long sessions keep a handoff signal across deferrals. At an authorized, safe boundary, use one reviewed reservation before starting the next independent unit of work. Paused tasks stay paused. Existing transfers, model and effort checks, and the original step-by-step workflow remain supported.

## 1.10.1 — 2026-12-18

- 普通采样在抢锁前先检查 45 秒间隔。压缩、停止、中断和退出独立保存最小回执，后台繁忙时短暂重试。Windows 新建的后台锁随进程退出释放。保留正式写入锁和旧锁，不自动删锁。
- 恢复先看暂停、最新改派和当前重点。`recall --brief` 用计数代替重复的页外编号，保留关键记录、来源核对和下一页位置。默认输出仍能查看编号。首屏可提示较新的已完成对话时间，不返回聊天原文。
- 修复相对项目路径误判及格式 9 容量预演。区分当前完整性、恢复入口、历史原文和新交接资格。历史检查可识别字节正确但中文被截断的片段。
- 格式 9 新交接若使用压缩前的迁移决定，先核对最新指示再更新短决定。原地保存、已开始的预约、唯一写入权和模型强度校验保持原规则。
- 兼容现有格式，无需重迁项目或更改 Hooks。新回执只保留事件与版本信息，详细运行状态仍在 runtime。历史回执原样保留。

### English

Lifecycle receipts survive a busy sampler. Windows releases new hook locks on process exit. Recovery surfaces the current scope and pause state first. Optional brief paging avoids repeated ID lists. Relative paths and format 9 capacity previews now agree with verification. History checks detect invalid UTF-8. New format 9 reservations recheck migration decisions after compaction. Existing reservations retain their original checks. No project migration or configuration change is required.

## 1.10.0 — 2026-12-09

- Opt-in format 9: bounded content-addressed note blocks; active IDs and paginated recall preserved; no 95% handoff cap after migration.
- Retain newly registered source slices before publishing format 9 state.
- Bind recovery to the authoritative project entry; changed/paused entries block executing stale next and handoff readiness.
- Stage acknowledgement binds delivery/instruction context rather than timestamp alone; clarify proactive safe-boundary handoff.
- Old reservations stay on their original policy; old readers reject format 9; downgrade never rewinds progress.
- Require a bound active recovery entry and matching stage acknowledgement for new format-9 handoffs; retain these checks through release/accept. Existing reservations finish their frozen policy. Missing handoff readiness does not block ordinary saves or otherwise-valid forward exports.
- Installing does not migrate live project memory. Real chat acceptance remains separate from protocol simulation.

## 1.9.1 — 2026-11-17

- Resolve relative source anchors within the supplied project, including containment checks; never fall back to the caller's working directory. Preserve explicit absolute sources, standalone source reads and hash-checked retained slices.
- Clarify preservation before mutable reports change, and recovery from an identical relocated slice with the original anchor untouched. No automatic history rewriting or whole-chat scanning.
- Clarify that an agreed review boundary also applies within an unchanged batch ID. Reuse the short continuation decision and valid evidence; no new reminder loop, scheduler or review fields.
- Keep formats 1–8, capacity gates, pending handoffs and runtime model/effort checks unchanged. Add source-path and source-recovery regressions; installation does not migrate or maintain project state.

## 1.9.0 — 2026-11-04

- Count the 48 KiB note budget using compact UTF-8 JSON. Do not change snapshot serialization, digests, the physical 96 KiB ceiling, or the 80% and 95% handoff gates. Report which meter applies.
- Read formats 1–8. Keep format 7 until a save needs additional capacity or a new reservation would fail v1.8.3's 80% reason or 95% reserve check. Publish format 8 with that state, and keep it until explicit conversion. The v1.8.3 loader refuses format 8 before it can advance ownership or change the head.
- Finish pending legacy reservations with their original capacity rules, request ID, target, policy and actual-setting checks. Installation neither reserves a new chat nor migrates an existing checkpoint.
- Add owner/revision-checked `export-v7` with a non-publishing preview. It validates current data, all reachable archive versions, historical sources (including note-level anchors) and retired failure receipts. Successful conversion preserves the current note, owner and frozen handoff in a new revision linked to the source revision; it never resets the pointer to earlier work.
- Integrate actual v1.8.3 interoperability tests into the existing CI matrix. No new runtime dependencies, periodic checks or model calls. Simulated handoffs and bytes saved are not proof of uninterrupted host execution or net token savings.

## 1.8.3 — 2026-10-23

### Keep subagent events out of owner state

- Verify the first transcript identity before Hooks update runtime state. A shared parent session ID, filename or inherited later parent metadata cannot identify a child transcript as the owner. Reject unrelated or unverifiable logs while retaining support for valid owner log segments.
- Child events cannot replace the parent's transcript pointer or usage, advance its throttle, or consume its one-time stage prompt. Project-based usage also validates the stored transcript, so an older polluted runtime cannot silently supply the parent's capacity. Preserve existing records and wait for a valid owner event instead of rewriting history.
- Keep the existing actual model/effort checks and frozen reservations. No default model selection or setting adjustment is introduced.

### Clarify review and evidence reuse

- At an agreed `next_check`, update the short continuation conclusion as part of normal work. Its `at` means a real review occurred; refreshing a timestamp alone is not a review. No new milestone parser, periodic reminder or workflow field.
- Clarify that an unchanged, valid full content review may be reused when changing the continuation decision. A new migrate decision still requires a current reason and checks of restrictions, next-step authorization and tools. It cannot replace a missing/stale content review or grant external permission through local `prepare`.
- Recover the complete goal and approved deliverable from the current authoritative entry before using a historical next step. This is a clarification of existing scope rules, not another project ledger or per-turn checklist.

### Compatibility and validation scope

- Reads schemas 1–7, writes schema 7 and retains policy 4, existing commands and frozen handoff checks. Installation does not migrate project checkpoints, clear history or change model settings. No new dependency, scheduler, Hook registration or model call.
- Regression coverage targets shared-session child logs, inherited metadata, valid owner segments, polluted runtime reads and valid-evidence reuse. These isolated checks do not establish live parent-prompt delivery, long-term semantic completeness or net token savings.

## 1.8.2 — 2026-10-16

### Review substantive stages without forcing migration

- Existing SessionStart/PostToolUse Hooks surface a missed stage review once, keyed by stable batch ID. The first observation of a stale legacy decision also gets one prompt. Ordinary note edits, repeated compactions and usage fluctuations do not reset this reminder; Stop never forces another turn. Completed tasks, reserved handoffs and former owners are excluded.
- Reuse `memory_review.continuation` for a short stage conclusion. Updating it acknowledges the stage without pretending that stale full-review evidence is current. Existing handoff readiness and source/model/effort checks remain unchanged. No new command, schema, Hook registration, polling or model call.
- Clarify agent responsibility at substantive batch completion, an agreed `next_check`, or a verified recovery problem. Inspect the goal, corrections and unfinished work at a safe boundary; reuse unchanged evidence. Natural-language milestones cannot be detected automatically by this local script.
- Preserve the source and scope of temporary no-handoff instructions. Revisit relevant conditions, keep ambiguous restrictions in force until clarified, and continue independently authorized work. Do not silently expire restrictions, extrapolate them indefinitely, or notify the user on every review.
- Four regression scenarios cover stale decisions, ordinary-save/compaction deduplication, short acknowledgements, completed/reserved tasks, and unchanged user constraints/unknown-operation records. Existing model inheritance, source retention and archival regressions remain in the suite. These are isolated tests, not proof of long-term memory completeness or measured net token savings.

### Compatibility and publication

- Includes the locally installed 1.8.1 maintenance changes below, which had not previously been published. Reads schemas 1–7, writes schema 7, and keeps handoff policy 4. Installation updates only selected skill files by default, preserves project checkpoints and does not start a successor. Runtime reminder state is rebuilt lazily by normal Hook events.

## 1.8.1 — 2026-10-13

### Shorter guidance and conservative maintenance

- Keep everyday recovery, source lookup, finite-batch progress and meaningful checkpoint updates in the skill entrypoint. Route detailed archival and handoff procedures to existing references, retaining ownership, actual-setting checks and original-conversation recovery.
- Clarify that keyword lookup uses substring matching; try relevant keywords and authoritative sources before treating a miss as missing history. No retrieval engine or dependency was added.
- Document bounded maintenance by the current writer: preserve a verified evidence chain, preview at a safe boundary, archive only confirmed closed operations, and check every affected ID and untouched state. Do not mix initial archival with requirement consolidation, set slimming quotas, or overwrite later progress when recovering.
- Schema 7, policy 4, command behavior, Hooks configuration and project data remain unchanged. Only the runtime guidance-version marker changes so existing low-frequency Hooks can request a reread. Installation does not archive records. No token-saving percentage is claimed.

## 1.8.0 — 2026-10-09

### Recover in place before considering migration

- Compaction, context percentages and finite-batch transitions now prompt a memory check instead of requiring a successor whenever tools and independent work exist. Continue in the same conversation when checkpoint/source recovery succeeds; migrate only when requested or when a concrete host/recovery problem makes it useful. Missing source evidence must be recovered rather than hidden by creating a new conversation.
- Routine `save --patch` no longer calls for refreshing a migration declaration. Prepare/release/accept still enforce their internal checks; documentation removes redundant verification between every phase. User stop instructions, writer ownership, source checks and actual model/effort matching remain in force.
- Clarified the division between native compaction, background local memories and current project records. Consult relevant records before declaring an earlier decision unknown or asking the user to repeat it. Client usage samples, not a model API's nominal context window, govern local observations.

### Archive closed failures without losing replay protection

- New `retire_operations: [{id, reason}]` input explicitly archives unchanged operations already recorded as FAILED, only after their local receipt is readable and their closure has been reviewed. The immutable archive keeps the original ID/state/receipt/retry plus reason, time and receipt SHA-256. Unknown, not-started and newly reclassified operations cannot use this path.
- `operation --id` retrieves archived failures and reports changed or missing closure receipts. Archived failure IDs cannot be reset or reused, and identical archival records remain idempotent. Publication interruption preserves the previous checkpoint.
- Reads schemas 1–7 and writes schema 7; this prevents older code from ignoring retired failure IDs. Handoff policy stays at 4. Existing reservations retain their checks. Installation does not archive project data automatically, and reverting installed files never authorizes rolling back task progress.

### Evidence and limits

- The update addresses observed migration churn and persistent failed-operation growth. Regression checks cover schema-6 adoption, explicit retirement, receipt drift, forbidden reclassification/replay and publication interruption. No new dependency, model call, scheduler or telemetry was added.
- Script tests establish mechanical invariants, not complete semantic recall. Input/output accounting and shorter notes do not establish net token savings; the effect of fewer migrations needs subsequent comparable use.

## 1.7.0 — 2026-09-30

### Recoverable memory and selective reading

- Fixed `recall --history --query` searching only the current note. It now searches the reachable archive chain at the selected revision, deduplicates stable record IDs with the current entry taking precedence, and marks historical rows and their source revision. Historical rows do not count as unread current requirements or grant execution permission.
- Current-ID lookup now lazily visits archives only after a current miss. A damaged unrelated archive no longer prevents reading a verified current record; an unresolved miss still fails on damaged history rather than reporting absence as permission.
- `record --id ID --source-index N` optionally reads one reviewed original slice using existing hash/source-retention checks, limited to 16 KiB. Default record and recovery views do not expand source bodies. Obvious-secret checks do not replace human redaction.

### Enforce actual setting checks before acceptance

- New policy-4 reservations compare the successor's latest verified model/effort with the frozen request before binding ownership. A mismatch, missing log or unknown setting leaves the same reservation RELEASED and the successor read-only. Correct host settings, obtain real evidence and retry; never create another successor to bypass the check.
- `--transcript` now supports prepare and accept when runtime does not hold the real session log. Identity and bounded-read checks apply; the script does not alter host settings. Successful comparison retains its actual source. Explicit default reset is recorded as requested defaults, not falsely claimed as matched settings.
- Unknown runtime/header/turn payload shapes produce controlled failures with no state publication, instead of uncaught attribute errors. No fallback to an older model or effort is introduced.

### Validation and upgrade

- Regression coverage includes archive search after retirement, selective current lookup, retained original-source reading, setting mismatch/identity/missing-log failures before writer transfer, explicit defaults, malformed objects, and old reservations finishing under their original policy.
- Reads schemas 1–6; new saves and transfers write schema 6. New reservations use policy 4; existing policy 1/2/3 reservations retain frozen values and checks. Installation does not migrate or rewrite project checkpoints. After schema-6 writes, resume with a compatible version and preserve progress rather than rolling back pointers.
- Default recovery content remains unchanged; source expansion and history search are opt-in. Setting verification adds one bounded local log read at acceptance, with no new model call, dependency or polling. File bytes, archive-read counts and scripted tests are not net token savings or proof of long-term semantic recall.

## 1.6.1 — 2026-09-30

### Fix setting inheritance

- Historical `continuation_settings.thinking` no longer permanently overrides the current conversation. Preparation inherits `model` and `effort` from the same latest verified owner `turn_context`, preserving manual changes instead of pinning all successors to an earlier `high` choice.
- Intentional user-evidenced adjustments require `for_session` matching the source owner. Partial adjustments inherit the other setting; a full explicit choice or explicit default reset remains supported. The binding expires with ownership transfer, while cancelled reservations can be retried by the same owner. Rebinding or changing choices requires new user evidence; a full save never silently reactivates a historical choice.
- `transfer --action prepare --transcript PATH` supports verified owner logs when hooks did not register their path. Identity and bounded-scan checks still apply. It never writes runtime state, guesses a model, combines fields from different turns, or falls back to an older setting when the latest required field is unavailable.
- Only `model/thinking` are returned as creation settings; source metadata is retained in the receipt. Target/release/accept return the frozen choice, including existing legacy reservations. The host must validate supported settings and check the successor's actual model and effort before accepting ownership.

### Validation and upgrade

- Regression coverage includes stale fixed `high`, changing models/efforts, partial adjustments, owner binding, explicit default reset, frozen reservations, missing latest fields, transcript identity and scan bounds, plus completing schema-4 reservations without recalculating their settings.
- Reads schema 1–5; new saves and transfer writes use schema 5 so older scripts reject the new inheritance semantics. Policy 3 remains unchanged. Installation requires no bulk checkpoint migration and does not rewrite project state. After schema-5 writes, resume with a compatible version; do not roll back task pointers.
- One safe-boundary hook hint asks active owners to reload the inheritance rule. No extra model calls, dependencies or polling were introduced; model and effort are read in the same existing bounded scan. Tests do not establish that every host honors creation settings, and no net token-savings claim is made.

## 1.6.0 — 2026-09-29

### Memory completeness before cost reduction

- The Skill now explicitly preserves the complete authorized goal across finite batches. It reuses the project's authoritative requirements table and existing critical requirement records, source anchors and dependency hashes. Agents reconcile scope on relevant changes, batch completion and before claiming goal completion; no second requirements database or new schema is introduced.
- Clarified six essential memory categories, including decision reasons, failed attempts and retry conditions. Material changes trigger incremental saves; unchanged context does not require repeated saves, full-history reads or repeated Skill loading. Relevant detail is retrieved by module/question and original record ID.
- Native Codex memory is a retrieval aid for stable preferences, lessons and historical pointers. Current project records and live evidence establish task state. The Skill does not directly edit generated memories or grant itself permission to write long-term rules.

### Recovery fix and validation

- The first unfiltered `recall` page now returns the existing `decisions` and `evidence` fields. Previously they were omitted even from the detailed view, making it possible to recover progress without its rationale or verification limits. Pagination and targeted queries avoid repeating those fields.
- Regression checks cover CLI recovery, non-repeated pagination, a full goal surviving all four handoff phases, and changed authoritative requirements invalidating a dependency-bound critical record even when the old source slice remains readable.
- Scope reconciliation is an agent instruction, not an automatic semantic coverage detector. Tests establish script behavior, not guaranteed long-term recall. No private audit records or transcripts are distributed, and no net token-savings claim is made.

### Upgrade

- Schema 4, policy 3, setting inheritance, source retention, replay guards and installer defaults are unchanged. Existing checkpoints and pending handoffs require no migration; installation does not mutate project state.
- Reload the Skill at the next safe boundary. The current writer can then add missing full-scope references using existing records; do not rewrite another active task's checkpoints.
- No new dependencies, model calls, background scheduler or polling. More complete first-page output has a small payload cost; avoid duplicating long reports in `decisions/evidence`.

## 1.5.1 — 2026-09-22

- Fixed omitted `thinking` during handoff: explicit user settings take priority; otherwise preparation inherits the current owner's latest `turn_context.effort` from its runtime transcript. An explicit user request to restore defaults remains supported. Model overrides still require an explicit user choice.
- Preparation checks transcript session identity, reads at most an 8 MiB tail plus a bounded header, and rejects missing/unknown evidence before reserving a successor. It never falls back to an older effort when the latest turn has an unsupported value.
- Resolved settings and their source are frozen in the handoff receipt and returned throughout target/release/accept. Host creation must pass these values, and actual successor settings must be checked before accepting ownership. The script does not itself control the host or enforce this host-level check.
- Regression tests cover latest effort changes, frozen settings, explicit overrides/default reset, missing or mismatched transcripts, unknown effort and scan bounds. The offline demonstration now exercises inherited `high`.
- Schema 4 and policy 3 remain compatible; existing pending handoffs retain their previous behavior. Installation does not rewrite project state or global defaults. No dependencies, polling or model calls were added; no measured token-savings claim is made.

## 1.5.0 — 2026-09-22

Fixes demonstrated during long-running task audits. No private task records, transcripts or account data are included.

### Fixed

- Usage sampling starts with a 256 KiB tail and expands only when needed, up to an 8 MiB range. Large image/tool records no longer hide nearby fresh token events within that bound. Unknown results distinguish stale samples, missing files, incompatible events and scan limits.
- `usage --project PROJECT --task TASK --session SESSION` follows the current owner's runtime transcript path after log rotation. Explicit `--transcript` remains supported.
- High-pressure, compaction and batch boundaries now require an explicit migrate/defer/unavailable decision, reason, capability status and next review point. Hooks flag renewed review after compaction; unavailable tools do not masquerade as successful automation.
- New handoffs require acknowledgement that goal, progress, decisions, evidence and next steps were compared. Temporary validation observations can carry `valid_until`; expired critical observations block handoff while preserving their source.
- All-critical current collections receive a maintenance advisory. New handoffs above 95% note capacity are blocked even with an exception reason; 80–95% still requires a concrete retention reason.

### Validation and cost boundaries

- Regression coverage includes large image output, bounded scans, stale samples, transcript changes, unavailable tools, stale decisions, expired observations, capacity limits and completing an existing legacy handoff.
- The installer smoke test allows cold PowerShell startup on hosted Windows runners; production hook timeouts are unchanged.
- Hooks retain throttling and deduplication, add no model calls and do not create tasks themselves. One upgrade hint asks active owners to reload the Skill at a safe boundary.
- Semantic review is an acknowledgement, not a claim of automatically detecting every contradiction. No claim of measured net token savings or guaranteed uninterrupted execution.

### Upgrade

- Reads schemas 1/2/3/4; new saves and transfer writes use schema 4. Installation does not rewrite project checkpoints.
- Existing policy 1/2 handoffs can finish under their original checks. New reservations use policy 3 and `new_handoff_ready`; `handoff_ready` retains its legacy meaning.
- After schema 4 writes, do not resume those tasks with 1.4 or restore an old state pointer. File rollback and task-state recovery are separate.
- Installer defaults, opt-in rules/hooks, ownership, source retention and replay protection are unchanged.

## 1.4.0 — 2026-09-20

First public open-source release. Earlier versions were used locally; no private project records or chat logs are included.

### Continuity

- Bounded current records, immutable source anchors, archived receipts, and revision-checked writes.
- Four-stage ownership transfer with replay guards and finite batch requirements.
- User-evidenced model/reasoning settings preserved across full saves and handoffs.
- Optional retained source slices and separate historical integrity checks.
- Capacity maintenance before new handoffs, deduplicated usage reminders, and observed token accounting.

### Public distribution

- Chinese and English introductions, usage examples, MIT license, contribution and security guidance.
- Skill-only installation by default; global rules and hooks require explicit flags.
- Current documented skill location and configurable destinations; unrelated personal rules preserved.
- Windows/Ubuntu CI for Python 3.11 and 3.14, with a disposable offline example.

### Compatibility

Reads checkpoint schemas 1/2; new saves use schema 3. File rollback does not roll back task state. Automatic task creation requires host tools and explicit user authorization. This release does not claim measured net token savings or support every Codex host integration.
