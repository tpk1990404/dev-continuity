# dev-continuity

[中文](README.md) · [License](LICENSE) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

**Resumable development memory for Codex, with evidence you can trace.**

dev-continuity is an independent community skill for long development tasks, interruption recovery, context compaction, and handoffs. It keeps current checkpoints small, retains searchable history, and links important decisions to original source slices. It uses Python 3.11+ and the standard library, with no database, telemetry, or extra summarization-model calls.

This is not an OpenAI product, infinite memory, a background agent, or a promise of uninterrupted execution.

## What's new in 1.12.0

Blocked handoffs retain one owner and a specific recovery condition. Compaction or a new deliverable can rearm the handoff reminder within one batch. Recovery can flag pending instructions, distinguish readers from successors and verify settings beyond large tool outputs. No migration, extra model calls or background polling. Thread creation requires explicit user permission and host support.

## What's new in 1.11.1

Large image results no longer trip the old 2 MiB input limit. Hooks read large inputs in chunks, discard oversized strings and pass only five top-level fields to the handler. The input cap is 32 MiB with a separate limit of 2,097,152 characters after filtering. Repeated sampling warnings are grouped for verified owners. Lifecycle failures remain visible. No migration or configuration change is needed.

## What's new in 1.11.0

Format 9 remembers compaction or two consecutive distinct high-usage samples for the current owner. At the next safe boundary, hand off before the next independent task when explicitly authorized and supported by the host. Deferring a decision no longer clears that signal. Pauses and existing reservations remain protected.

Use `transfer --action prepare --review FILE` with the same complete memory_review patch to reserve once under the writer lock. The separate save and prepare commands remain available. The CLI cannot create host chats. No additional services, model calls, or storage migration are required.

## What's new in 1.10.1

- Lifecycle events get a small independent receipt before sampling. Routine checks throttle before locking. Windows releases new hook locks when the process exits.
- Read the latest instructions and pause state first. `recall --brief` keeps records and pagination but replaces repeated off-page IDs with counts. The first live brief page can point to a later completed exchange by timestamp, without exposing its text.
- Relative project paths and format 9 capacity previews now agree with verification. Current integrity, resume state, historical text and reservation readiness have separate results. History flags malformed UTF-8.
- Refresh a pre-compaction migration decision before a new format 9 reservation. Ordinary saves and pending transfers keep their existing checks. No migration, hook reconfiguration or model change is required.

## What's new in 1.10.0

- Opt-in `save --segmented` stores complete notes as 48 KiB content-addressed blocks (format 9), while recall remains paginated. The old 48 KiB / 95% handoff thresholds apply only to formats 7/8. The 512-block / 24 MiB resource bound is not a model context or token budget.
- Bind `resume` to an existing authoritative file and active/paused/review state. Changed or paused instructions prevent executing stale next steps. New format-9 handoffs require a current binding and a matching `continuation.context_sha256` stage acknowledgement; routine memory saves do not require handoff readiness.
- New verified non-secret sources are retained automatically. Use `--retain-sources` on initial migration. Preserve original references and history; older writers reject format 9. Existing reservations keep their frozen checks; new reservations retain recovery checks through acceptance and preserve actual model/effort matching.
- Installation does not migrate projects. Back up, validate a replica, then migrate at the owner's safe boundary using the [migration guide](dev-continuity/references/memory.md#格式9迁移与恢复入口). Pauses remain in effect. Real handoff effectiveness and net token savings still require production-workflow observation.

### What's new in 1.9.1

- Resolve relative source paths against the supplied project, never an unrelated working directory. Absolute historical sources and verified retained slices remain compatible.
- Preserve mutable sources before rewriting them. Recover a moved slice only when its full original digest matches, without changing the old reference. Refresh the short continuation decision at the agreed boundary even within the same batch.
- No format migration, capacity increase, extra scheduler, reminder frequency or model call. Installation does not maintain project records or change model inheritance. [Release notes](CHANGELOG.md#191--2026-11-17).

### What's new in 1.9.0

- The 48 KiB note budget counts compact UTF-8 JSON. Snapshot encoding, hashes and the separate 96 KiB physical limit are unchanged. File bytes do not measure model tokens.
- Ordinary compatible writes stay at format 7. The first save or reservation that needs compact-only behavior publishes format 8 atomically with that change. v1.8.3 refuses the new head. Pending legacy reservations keep their original request, settings and readiness rules.
- Use `export-v7 --dry-run` with the current owner and revision before handing a task back to v1.8.3. Successful export creates a new revision of the latest progress, never a rewind. Installation does not migrate projects. [Release notes](CHANGELOG.md#190--2026-11-04).

### What's new in 1.8.3

- **Separate owner and subagent signals:** Hooks verify the transcript's actual identity before updating state. Subagents cannot overwrite parent usage or consume its stage prompt. Project usage also checks old runtime identity; unknown does not mean spare capacity.
- **Keep stage conclusions current:** update the short decision at the agreed boundary during normal work; its timestamp records a real review. Recover the complete goal and approved deliverable before following historical next steps.
- **Reuse valid evidence:** unchanged, valid content reviews can be reused. A migration decision still needs a current reason, restriction check, authorization and available tools; local preparation does not grant external permission.
- Schema 7, policy 4, commands and model inheritance remain unchanged. No project-data migration, new dependency, scheduler or model call. Isolated regressions do not establish long-term recall or measured net token savings. See [details](CHANGELOG.md#183--2026-10-23).

### What's new in 1.8.2

- **Stage review without reminder loops:** existing Hooks use stable batch IDs to prompt once when a new stage lacks a review. Ordinary saves and repeated compactions do not retrigger it or force conversation creation.
- **Scoped temporary handoff restrictions:** preserve the original instruction and its scope; revisit at the relevant business boundary. Never automatically revoke it or silently broaden it into a permanent ban. Continue in place when recovery works.
- Reuse a short `continuation` decision without repeating the full handoff audit. Source integrity, ownership and actual model/effort checks remain. No new dependencies, Hook registrations or model calls; net token savings have not been measured.
- Includes the previously local 1.8.1 guidance and maintenance improvements. Schema 7, policy 4 and commands are unchanged; installation does not migrate project records. See [details](CHANGELOG.md#182--2026-10-16).

### What's new in 1.8.1

- Shorter everyday guidance; detailed archival and handoff procedures stay in existing references. Recovery in place, ownership and actual model/effort checks remain in force.
- Conservative maintenance guidance: the current writer previews at a safe boundary, preserves verifiable history and source evidence, and checks each archived ID. Keep initial archival separate from requirement consolidation; never overwrite later progress with an old backup.
- Data formats, commands and Hook configuration are unchanged. Installation does not modify project memory. No new search service, dependency or model call. See [details](CHANGELOG.md#181--2026-10-13).

### What's new in 1.8.0

- Prefer recovery in the same conversation. Context percentages, compaction and small batch transitions prompt a memory check, not mandatory conversation creation. Necessary handoffs retain their ownership and actual-setting checks.
- Explicit `retire_operations` entries can archive verified, closed FAILED attempts with their original state, closure reason and receipt hash. Archived IDs cannot be reused; unknown and not-started operations remain current.
- Routine delta saves do not need a refreshed migration review. Transfer stages already verify internally. Consult relevant records and original sources before asking users to repeat earlier decisions.
- Reads schemas 1–7 and writes schema 7; policy 4 remains in use and existing reservations keep their checks. See [upgrade details](CHANGELOG.md#180--2026-10-09).

### What's new in 1.7.0

- Historical keyword queries now search reachable archives, deduplicate record IDs, and mark historical provenance. Archiving a decision no longer makes it invisible to keyword recovery.
- Current-ID lookup does not eagerly read unrelated archives. `record --id ID --source-index N` optionally reads one hash-verified, reviewed source slice; default recovery output remains unchanged.
- New reservations verify the successor's actual model and effort before accepting ownership. Unknown/mismatched settings preserve read-only status; correct the host settings and retry the same reservation. Malformed log objects return controlled failures.
- Reads schemas 1–6, writes schema 6, and creates policy-4 reservations. Existing reservations retain their original checks. See [upgrade details](CHANGELOG.md#170--2026-09-30).

### What's new in 1.6.1

- Inherit the current owner's latest actual model and reasoning effort together. Historical `high` choices no longer permanently override later manual changes.
- Intentional, user-evidenced adjustments use `for_session` to bind the source owner; they stop applying after ownership transfers. Creation uses settings frozen at reservation, not historical note values.
- Preparation can accept a verified `--transcript` path when runtime lacks one. Unknown identity/settings block reservation rather than using defaults. Reads schemas 1–5, writes schema 5, and preserves existing frozen reservations. See [upgrade details](CHANGELOG.md#161--2026-09-30).

### What's new in 1.6.0

- Recover the complete authorized goal using the project's existing requirements table. Batches reference its entries; batch completion does not establish goal completion. Reconcile scope at relevant changes, batch boundaries and before claiming completion.
- The first unfiltered recovery page now includes `decisions/evidence`, preserving tradeoffs and verification boundaries. Later pages do not repeat them. Existing fields, schema 4 and policy 3 remain compatible.
- Keep six essential kinds of memory, save meaningful changes promptly, and retrieve module details on demand. Preserve reasons and failed attempts that source code cannot explain; keep one full record per fact. Native memory helps locate context; current project evidence establishes project state.
- Regression coverage checks full-scope handoff and changed requirement dependencies. Agents still perform semantic review; this release does not automatically detect all omissions or claim measured net token savings. See [release notes](CHANGELOG.md#160--2026-09-29).

### What's new in 1.5.1

- Preserve the current owner's latest observed reasoning effort when no explicit user choice was recorded, instead of silently using the app default (for example, `high` becoming `xhigh`).
- Freeze resolved settings at reservation and return them throughout transfer. Missing or unverifiable evidence blocks reservation, retaining the original writer. Model overrides still require an explicit user choice.
- Bounded local reads occur only at preparation; no extra model calls or polling. Existing checkpoints need no migration. See [release notes](CHANGELOG.md#151--2026-09-22).

### What's new in 1.5.0

- Bounded adaptive usage reads recover fresh samples hidden behind large image/tool payloads. Project-based usage follows the current owner's transcript after rotation.
- Migration decisions record migrate/defer/unavailable, actual tool capability, a reason and the next review point. New compaction requires another safe-boundary review.
- New handoffs require acknowledgement of cross-checking goal, progress, decisions, evidence and next steps. Temporary observations may expire; original records remain searchable.
- All-critical collections are flagged for review, and notes above 95% capacity cannot start a new handoff. Schema 4 prevents older writers from ignoring these semantics. See [upgrade details](CHANGELOG.md#150--2026-09-22).

## What it does

- Records goals, acceptance criteria, finite batches, progress, constraints, uncertain operations, and next steps.
- Uses revision checks, hashes, and a single checkpoint writer to reject stale updates.
- Archives completed evidence while preserving original records and operation receipts.
- Retains optional, reviewed source slices up to 16 KiB and verifies them by SHA-256.
- Transfers ownership through `REQUESTED → TARGET_RECORDED → RELEASED → ACCEPTED`.
- Within authorized setting inheritance, preserves the latest actual model and reasoning effort; intentional changes require user evidence and a source-owner binding.
- Distinguishes current-state validity, historical source availability, and actual business acceptance.

The checkpoint lock does not lock all application files. New Codex tasks require host tools and user authorization; the Python script cannot create conversations on its own.

Codex already supports compaction and local memories. Memory generation happens in the background and can lag active work. This skill adds reviewable project state, user corrections, verification boundaries and non-repeatable operations. Resume the current step first. Hand off at the next eligible boundary. See [official memory documentation](https://learn.chatgpt.com/docs/customization/memories) and [compaction guidance](https://developers.openai.com/cookbook/examples/gpt-5/codex_prompting_guide).

## Install

Ask Codex's `skill-installer` to install the `dev-continuity` directory from this repository, or review and run:

```bash
git clone https://github.com/tpk1990404/dev-continuity.git
cd dev-continuity
python3 install.py plan --file install-plan.json
# Review destinations, hashes, and content in the plan.
python3 install.py apply --file install-plan.json
```

On Windows, replace `python3` with `py -3 -X utf8 -B`.

By default, the installer writes only `~/.agents/skills/dev-continuity`. Use `--skill-dir /absolute/path/to/dev-continuity` on both commands for a custom destination. `--home` selects the Codex configuration directory; when explicitly supplied without `--skill-dir`, it uses that directory's `skills/dev-continuity` for isolated or legacy installations. Keep these options consistent for apply and restore. Update the existing location instead of creating duplicate skills.

The default configuration home is `CODEX_HOME` or `~/.codex`. Global rules and hooks are opt-in:

```bash
python3 install.py plan --with-rules --with-hooks --file integration-plan.json
# Review the managed instructions and local hook commands.
python3 install.py apply --file integration-plan.json
```

Each flag can be used independently. The installer preserves unrelated rules and hook handlers. Codex must trust the hook definitions before they run; the installer does not bypass trust or change model defaults. See the official [skills](https://learn.chatgpt.com/docs/build-skills) and [hooks](https://learn.chatgpt.com/docs/hooks) documentation.

## Use

```text
Use $dev-continuity for this task. Keep a compact goal, acceptance criteria,
current progress, constraints, and next action. Trace important decisions
to their sources. Stay in this task; ask before creating a successor.
```

You may separately authorize automatic continuation of the same unfinished goal. Installing this skill grants no authority to create tasks, deploy, spend money, or send messages.

Run a disposable, offline example:

```bash
python3 examples/demo.py
```

It uses simulated IDs in a temporary project. Use real session IDs for real work.

```bash
python3 dev-continuity/scripts/continuity.py recall --project PROJECT --task TASK
python3 dev-continuity/scripts/continuity.py save --project PROJECT --task TASK --session SESSION --input delta.json --expected REVISION --patch --retain-sources
python3 dev-continuity/scripts/continuity.py record --project PROJECT --task TASK --id RECORD_ID
python3 dev-continuity/scripts/continuity.py operation --project PROJECT --task TASK --id OPERATION_ID
python3 dev-continuity/scripts/continuity.py verify --project PROJECT --task TASK --history
```

Use a full note with `--expected new` and no `--patch` for initial registration. Subsequent writes need the current revision. Read the [record schema](dev-continuity/references/memory.md) and [operations reference](dev-continuity/references/operations.md) for details; these references and the skill instructions are currently in Simplified Chinese.

## Data and limitations

Data lives in the registered project's `.dev-continuity/`: immutable checkpoints, source slices, session mappings, handoff prompts, and hook events. Scripts make no network calls. Nevertheless, notes, paths, retained text, and command output may contain private information. Keep this directory, installation plans, and backups out of public repositories. Secret detection is intentionally limited and is not automatic redaction.

For formats 7/8 the note limit is 48 KiB. Above 80%, a new handoff requires consolidation or a specific justification; above 95%, it is blocked to leave update headroom. Usage starts with a 256 KiB tail and expands to at most an 8 MiB range when needed, skipping large image/tool lines. Unknown reasons remain explicit and never imply low pressure. These reads do not add model calls.

Save meaningful changes at 70% and check recovery at 80% or after compaction. A single estimate, repeated sample or unknown usage does not trigger a handoff. Never start a transfer from a pause, an undecided scope or an unconfirmed external operation.

`verify --history` can report current state as valid while returning exit code 1 for missing historical originals. Smaller files do not establish net token or monetary savings.

## Test and restore

```bash
python3 -B -m unittest discover -s dev-continuity/scripts -p test_continuity.py
python3 -B -m unittest discover -s . -p test_install.py
python3 -B -m unittest test_compat  # requires a git checkout containing v1.8.3 and v1.9.0
python3 -B examples/demo.py
python3 install.py restore --file /path/to/receipt.json
```

CI targets Windows/Ubuntu and Python 3.11/3.14. It does not prove every Codex host's hook or task-creation integration. macOS is not included in this CI matrix.

Restore refuses to overwrite files changed after installation. Supply the original `--home`/`--skill-dir` when applicable. Version 1.10 reads formats 1–9 and does not migrate task data on install. If an older writer rejects format 8/9, restore a compatible program and resume the latest revision. When an older writer is essential, back up the latest checkpoint, archives, sources and receipts; run `export-v7 --project PROJECT --task TASK --session OWNER --expected LATEST_REV --dry-run` with v1.10, then repeat without `--dry-run` only if the preview passes. Pending reservations, an oversized legacy note, an incompatible reachable archive or failed integrity checks prevent conversion.

Verify the exported revision, prior references and next action before using the older writer. Never restore an old task pointer to make old software run.

Use [Issues](https://github.com/tpk1990404/dev-continuity/issues) for reproducible bugs and proposals, and private security reporting for sensitive findings. Licensed under the [MIT License](LICENSE).
