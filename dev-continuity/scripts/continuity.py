"""Local, opt-in development checkpoints. Python 3.11+, no network or dependencies."""
import argparse
import codecs
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
from itertools import chain
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import uuid

LEGACY_VERSION = 7  # Highest format understood by v1.8.3.
VERSION = 9
SKILL_VERSION = "1.12.0"
MAX_HOOK_INPUT = 32 * 1024 * 1024
MAX_NOTE = 48 * 1024
TAIL = 256 * 1024
MAX_USAGE_SCAN = 8 * 1024 * 1024
MAX_SETTINGS_SCAN = 64 * 1024 * 1024
MAX_SOURCE = 16 * 1024
MAX_BLOCKS = 512
HOOK_EVENTS = {"SessionStart", "PreCompact", "PostToolUse", "Stop", "Interrupt", "SessionEnd"}
REVIEW_SECTIONS = ["goal", "progress", "decisions", "evidence", "next"]
SECRET_PATTERN = r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|\b(?:sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16})\b"


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", value), "invalid task/session ID")
    return value


def bounded_json(path, limit=MAX_NOTE * 2):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, "JSON exceeds size budget")
    return json.loads(raw.decode("utf-8-sig"))


def inside(root, relative):
    path = (root / relative).resolve()
    require(path.is_relative_to(root), "path escapes project")
    return path


def store(project, task):
    root = Path(project).resolve(strict=True)
    require(root.is_dir(), "project is not a directory")
    return root, inside(root, Path(".dev-continuity") / identifier(task))


def atomic(path, raw):
    require(path.parent.resolve() == path.parent.absolute() and not path.is_symlink(), "refuse linked storage path")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)  # Only our failed temporary file; historical records stay.


@contextmanager
def lock(directory, name="write.lock"):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(json.dumps({"pid": os.getpid(), "at": now()}))
        yield
    finally:
        path.unlink()


def load(project, task, revision=None):
    root, directory = store(project, task)
    current = revision is None
    if revision is None:
        revision = bounded_json(directory / "latest.json")["revision"]
    require(isinstance(revision, str) and re.fullmatch(r"[0-9a-f]{64}", revision), "invalid revision")
    snapshot = directory / "checkpoints" / (revision + ".json")
    with snapshot.open("rb") as stream:
        raw = stream.read(MAX_NOTE * 2 + 1)
    require(len(raw) <= MAX_NOTE * 2 and digest(raw) == revision, "checkpoint hash mismatch; keep previous snapshots")
    value = json.loads(raw)
    require(type(value.get("version")) is int and 1 <= value["version"] <= VERSION
            and value["project"] == str(root) and value["task"] == task, "checkpoint belongs to another project/task/version")
    require(not current or not value.get("archive_only"), "archive snapshot cannot be the current checkpoint")
    if value["version"] == 9:
        refs = value.pop("note_blocks")
        require(isinstance(refs, list) and 0 < len(refs) <= MAX_BLOCKS, "invalid note blocks")
        chunks = []
        for ref in refs:
            require(isinstance(ref, str) and re.fullmatch(r"[0-9a-f]{64}", ref), "invalid block hash")
            with (directory / "blocks" / (ref + ".bin")).open("rb") as stream:
                chunk = stream.read(MAX_NOTE + 1)
            require(len(chunk) <= MAX_NOTE and digest(chunk) == ref, "note block missing or changed")
            chunks.append(chunk)
        value["note"] = json.loads(b"".join(chunks))
    return value, revision


def snapshot(directory, value):
    wire = value
    if value["version"] == 9:
        raw_note = json.dumps(value["note"], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        require(len(raw_note) <= MAX_NOTE * MAX_BLOCKS, "segmented storage budget exceeded")
        refs = []
        for offset in range(0, len(raw_note), MAX_NOTE):
            chunk = raw_note[offset:offset + MAX_NOTE]
            ref = digest(chunk)
            path = directory / "blocks" / (ref + ".bin")
            if path.exists():
                require(path.read_bytes() == chunk, "existing block changed")
            else:
                atomic(path, chunk)
            refs.append(ref)
        wire = {k: v for k, v in value.items() if k != "note"}
        wire["note_blocks"] = refs
    raw = encode(wire)
    require(len(raw) <= MAX_NOTE * 2, "checkpoint too large; move detail to referenced evidence")
    revision = digest(raw)
    target = directory / "checkpoints" / (revision + ".json")
    atomic(target, raw)
    require(digest(target.read_bytes()) == revision, "saved snapshot failed verification")
    return revision


def publish(directory, value):
    revision = snapshot(directory, value)
    atomic(directory / "latest.json", encode({"revision": revision}))
    return revision


def is_current(record):
    return not record.get("superseded_by") and not record.get("retired")


def timestamp(value):
    require(isinstance(value, str), "timestamp must be an ISO 8601 string with timezone")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(stamp.tzinfo is not None, "timestamp requires timezone")
    return stamp.timestamp()


def continuation_review(note):
    """An acknowledgement, not automatic semantic verification or permission."""
    review = note.get("memory_review", {})
    if not isinstance(review, dict):
        review = {}
    decision = review.get("continuation", {})
    valid = (isinstance(decision, dict) and decision.get("decision") in {"migrate", "defer", "unavailable"}
             and decision.get("tools") in {"available", "unavailable", "unknown"}
             and all(isinstance(decision.get(k), str) and 0 < len(decision[k].strip()) <= 500
                     for k in ("reason", "next_check")))
    if valid:
        try:
            valid = timestamp(decision.get("at")) <= time.time() + 10
        except (ValueError, TypeError):
            valid = False
    current = review.get("basis_sha256") == memory_basis(note)
    return {"valid": valid, "current": current and valid, "decision": decision if valid else None,
            "next_check": decision.get("next_check") if valid else "next safe business boundary"}


def resume_status(project, note):
    binding = note.get("resume")
    if binding is None:
        return {"state": "unbound", "instruction": "Read the current authoritative project entry before executing next."}
    try:
        observed = file_hash(Path(project).resolve(strict=True), binding["path"])
        current = observed == binding["sha256"]
    except (OSError, ValueError, KeyError):
        observed, current = None, False
    return {"state": binding.get("state") if current else "review", "current": current, "observed_sha256": observed,
            "execution_ready": current and binding.get("state") == "active", "path": binding.get("path")}


def handoff_action(value, resume, runtime=None):
    """A routing hint only. Permission, safety and the next unit of work are external."""
    note = value["note"]
    if value["handoff"]["phase"] in {"REQUESTED", "TARGET_RECORDED", "RELEASED"}:
        return "resume_reservation"
    if note.get("completed") or value["version"] != 9:
        return None
    cancelled = value["handoff"]["phase"] == "CANCELLED"
    if runtime is None:
        _, directory = store(value["project"], value["task"])
        try:
            runtime = bounded_json(directory / ("runtime-" + identifier(value["owner"]) + ".json"))
        except (OSError, ValueError):
            runtime = {}  # A cancellation has its own durable receipt.
    if not cancelled and not (isinstance(runtime, dict) and (runtime.get("handoff_due") or runtime.get("compacted_since_decision"))):
        return None
    if not resume.get("execution_ready"):
        return "wait_scope"
    decision = (note.get("memory_review") or {}).get("continuation") or {}
    if cancelled and decision.get("decision") == "migrate":
        handoff = value["handoff"]
        if (decision.get("tools") == "available" and handoff.get("decision_sha256") != digest(encode(decision))
                and handoff.get("cancelled_reason_sha256") != digest(encode(decision["reason"].strip()))
                and continuation_review(note)["current"]):
            return "prepare_at_boundary"
    if cancelled or decision.get("decision") == "unavailable":
        return "review_blocker"
    return "prepare_at_boundary"


def stage_basis(note):
    return digest(encode({k: note.get(k) for k in ("goal", "batch", "resume")}))


def stage_review(note, previous, decision, resume=None):
    """Bounded reminder state, never semantic approval or permission to migrate."""
    if "resume" in note:
        basis = stage_basis(note)
        changed_entry = resume is not None and resume.get("current") is False
        acknowledged = not changed_entry and decision["valid"] and decision["decision"].get("context_sha256") == basis
        if changed_entry:
            basis = digest(encode([basis, resume]))
        same = previous.get("context_sha256") == basis
        return {"batch_id": note.get("batch", {}).get("id"), "context_sha256": basis,
                "pending": not acknowledged and not note.get("completed"),
                "notified": previous.get("notified", False) if same and not acknowledged else False}
    batch_id = note.get("batch", {}).get("id")
    key = digest(encode(decision["decision"])) if decision["valid"] else None
    acknowledged = bool(key and key != previous.get("decision_key"))
    if not batch_id or note.get("completed"):
        return {"batch_id": batch_id, "decision_key": key, "pending": False, "notified": False}
    if batch_id != previous.get("batch_id"):
        # A fresh full review also covers first use; stale legacy decisions get one prompt.
        reviewed = decision["current"] or (bool(previous) and acknowledged)
        return {"batch_id": batch_id, "decision_key": key, "pending": not reviewed, "notified": False}
    if acknowledged:
        return {"batch_id": batch_id, "decision_key": key, "pending": False, "notified": False}
    return previous


def archived_notes(root, task, note, max_version=VERSION):
    """Walk immutable evidence locally; a single head replaces growing hot indexes."""
    pending = list(note.get("record_archives", []))
    if note.get("archive_head"):
        pending.append(note["archive_head"])
    seen = set()
    while pending:
        revision = pending.pop()
        if revision in seen:
            continue
        seen.add(revision)
        value, _ = load(root, task, revision)
        require(value["version"] <= max_version, "archive requires a newer format; keep the compatible program and current revision")
        yield revision, value["note"]
        pending.extend(value["note"].get("record_archives", []))
        if value["note"].get("archive_head"):
            pending.append(value["note"]["archive_head"])


def lookup(project, task, key, collection, source_index=None):
    require(isinstance(key, str) and key, "record or operation ID required")
    require(source_index is None or collection == "records" and type(source_index) is int and source_index >= 0,
            "source index is only valid for a record")
    value, revision = load(project, task)
    for rev, note in chain([(revision, value["note"])], archived_notes(project, task, value["note"])):
        match = next((item for item in note.get(collection, []) if item["id"] == key), None)
        if match:
            result = {"found": True, collection[:-1]: match, "revision": rev,
                    "historical": rev != revision or (collection == "records" and not is_current(match)),
                    "execution_authorized": False}
            if collection == "records":
                result["source_issues"] = record_issues(Path(value["project"]), match)
                if source_index is not None:
                    require(source_index < len(match.get("sources", [])), "record source index out of range")
                    anchor = match["sources"][source_index]
                    raw = read_source(anchor, project)
                    check_public_source(anchor, raw)
                    result["source"] = {"index": source_index, "sha256": anchor["sha256"], "text": raw.decode("utf-8")}
            elif match.get("retired"):
                result["receipt_issues"] = []
                try:
                    require(file_hash(Path(value["project"]), match["receipt"]) == match["retired"]["receipt_sha256"], "receipt changed")
                except (OSError, ValueError, KeyError, TypeError):
                    result["receipt_issues"] = ["changed_or_unavailable"]
            return result
    return {"found": False, "execution_authorized": False}


def operation(project, task, key):
    return lookup(project, task, key, "operations")


def note_bytes(value, legacy=False):
    if legacy:
        return len(encode(value))
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def within_handoff_limits(size, note):
    reason = note.get("memory_review", {}).get("capacity_reason")
    return size <= MAX_NOTE * .95 and (size <= MAX_NOTE * .8 or
            isinstance(reason, str) and 0 < len(reason.strip()) <= 500)


def capacity(note, legacy=False, segmented=False):
    return {"note_bytes": note_bytes(note, legacy), "limit_bytes": MAX_NOTE * (MAX_BLOCKS if segmented else 1),
            "basis": "segmented_utf8" if segmented else "v1.8.3" if legacy else "compact_utf8",
            "block_bytes": MAX_NOTE, "input_limit_bytes": MAX_NOTE * 2,
            "field_bytes": {k: note_bytes(v, legacy) for k, v in note.items()},
            "archivable_records": sum(not is_current(r) for r in note.get("records", [])),
            "archivable_operations": sum(op["state"] == "SUCCEEDED" for op in note.get("operations", []))}


def bind(root, task, session):
    path = inside(root, Path(".dev-continuity") / "sessions" / (identifier(session) + ".json"))
    with lock(path.parent):
        if path.exists():
            require(bounded_json(path)["task"] == task, "session already registered to another task")
        atomic(path, encode({"task": task}))


def file_hash(root, relative):
    require(isinstance(relative, str) and not Path(relative).is_absolute(), "files must use project-relative paths")
    path = inside(root, relative)
    require(not path.name.startswith(".env") and path.name != "auth.json" and path.suffix.lower() not in {".pem", ".key", ".pfx"}, "do not fingerprint secret files")
    require(path.is_file() and path.stat().st_size <= 16 * 1024 * 1024, "watched file missing or exceeds 16 MiB")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_note(note, segmented=False):
    require(isinstance(note, dict), "note must be an object")
    if note_bytes(note) > (MAX_NOTE * MAX_BLOCKS if segmented else MAX_NOTE):
        raise ValueError("note exceeds capacity; archive settled evidence, preserve constraints: " + json.dumps(capacity(note, segmented=segmented)))
    require(isinstance(note.get("goal"), str) and note["goal"].strip(), "goal required")
    for key in ("acceptance", "decisions", "preserve", "operations", "evidence", "next", "blockers", "files", "sources"):
        require(isinstance(note.get(key), list), key + " must be a list")
    require(note["acceptance"] and (note["next"] or note.get("completed") is True), "acceptance and next action required")
    require(isinstance(note.get("progress"), dict), "progress required")
    if "memory_review" in note:
        require(isinstance(note["memory_review"], dict), "memory_review must be an object")
        if "continuation" in note["memory_review"]:
            require(continuation_review(note)["valid"], "continuation requires decision, tools, reason, next_check and dated at")
    require(len(note["files"]) <= 100 and len(note["sources"]) <= 100, "reference budget exceeded")
    for op in note["operations"]:
        require(isinstance(op, dict) and op.get("id") and op.get("state") in {"NOT_STARTED", "STARTED_UNKNOWN", "SUCCEEDED", "FAILED"}, "operation requires ID and explicit state")
        require(op.get("receipt") and op.get("retry"), "operation receipt and retry rule required")
    require(len({op["id"] for op in note["operations"]}) == len(note["operations"]), "duplicate operation ID")
    if "compaction_limit" in note:
        require(type(note["compaction_limit"]) is int and note["compaction_limit"] > 0, "invalid compaction threshold")
    if "batch" in note:
        batch = note["batch"]
        require(isinstance(batch, dict) and all(isinstance(batch.get(k), str) and 0 < len(batch[k].strip()) <= 1000
                for k in ("id", "scope", "done_when")), "batch requires bounded id, scope and done_when")
    if "continuation_settings" in note:
        settings = note["continuation_settings"]
        require(isinstance(settings, dict) and set(settings) <= {"model", "thinking", "source_record", "for_session"}
                and "source_record" in settings, "continuation settings require a user source")
        require(all(isinstance(v, str) and 0 < len(v) <= 160 for v in settings.values()), "invalid continuation setting")
        if "thinking" in settings:
            require(settings["thinking"] in {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}, "unknown reasoning effort")
        if "for_session" in settings:
            identifier(settings["for_session"])
        source = next((r for r in note.get("records", []) if r["id"] == settings.get("source_record") and is_current(r)), {})
        require(source.get("basis") == "user" and source.get("state") == "confirmed" and source.get("critical") is True,
                "continuation settings need a current critical user source record")
    # This only catches obvious accidental credentials; authors must still sanitize notes.
    require(not re.search(SECRET_PATTERN, json.dumps(note)), "possible secret in note")


def merge_records(root, previous, updates):
    """Immutable statements; corrections add IDs and preserve the replaced statement."""
    require(isinstance(updates, list), "records must be a list")
    records = {r["id"]: deepcopy(r) for r in previous}
    seen = set()
    for incoming in updates:
        require(isinstance(incoming, dict), "record must be an object")
        record = deepcopy(incoming)
        key = identifier(record.get("id"))
        require(key not in seen, "duplicate record ID")
        seen.add(key)
        if key in records:
            managed = {"recorded", "superseded_by", "retired"}
            original = {k: v for k, v in records[key].items() if k not in managed}
            supplied = {k: v for k, v in record.items() if k not in managed}
            supplied.setdefault("depends_on", {})
            supplied.setdefault("supersedes", [])
            require(supplied == original and all(record[k] == records[key].get(k) for k in managed if k in record),
                    "record is immutable; add a new ID with supersedes")
            continue
        require(record.get("kind") in {"requirement", "constraint", "decision", "validation", "operation"}, "invalid record kind")
        require(record.get("basis") in {"user", "file", "runtime", "e2e", "inference"}, "invalid record basis")
        require(record.get("state") in {"confirmed", "unverified"}, "invalid record state")
        require(record["basis"] != "inference" or record["state"] == "unverified", "inference is not a confirmed fact")
        require(type(record.get("critical")) is bool, "record critical must be explicit")
        for field in ("text", "scope"):
            require(isinstance(record.get(field), str) and record[field].strip(), "record " + field + " required")
        require(len(record["text"]) <= 2000, "record too long; reference the project document")
        if "valid_until" in record:
            require(record["kind"] == "validation", "valid_until is for temporary observations, never authorizations or constraints")
            timestamp(record["valid_until"])
        require(isinstance(record.get("sources"), list) and len(record["sources"]) <= 10, "record sources must be a bounded list")
        require(not any(field in record for field in ("superseded_by", "recorded", "retired")), "record lifecycle is managed automatically")
        dependencies = record.setdefault("depends_on", {})
        require(isinstance(dependencies, dict), "depends_on maps project paths to SHA-256")
        for path, expected in dependencies.items():
            require(file_hash(root, path) == expected, "new record dependency does not match current file")
        supersedes = record.setdefault("supersedes", [])
        require(isinstance(supersedes, list) and len(set(supersedes)) == len(supersedes), "invalid supersedes")
        if "status_key" in record:
            require(record["kind"] in {"validation", "operation"} and (record["basis"] != "user" or "valid_until" in record),
                    "status_key is for versioned status, not stable user requirements")
            require(isinstance(record["status_key"], str) and 0 < len(record["status_key"]) <= 160,
                    "bounded status_key required")
            supersedes[:] = list(dict.fromkeys([*supersedes, *(r["id"] for r in records.values()
                if is_current(r) and r.get("status_key") == record["status_key"] and r["scope"] == record["scope"])]))
        if record["kind"] == "decision" or supersedes:
            require(isinstance(record.get("reason"), str) and record["reason"].strip(), "decision/correction reason required")
        for old_id in supersedes:
            require(old_id in records and is_current(records[old_id]), "supersedes must name an active record")
            require(records[old_id]["scope"] == record["scope"], "correction scope mismatch")
            record["critical"] = record["critical"] or records[old_id]["critical"]
            records[old_id]["superseded_by"] = key
        record["recorded"] = now()
        records[key] = record
    return list(records.values())


def record_issues(root, record):
    issues = []
    if "valid_until" in record:
        try:
            if timestamp(record["valid_until"]) <= time.time():
                issues.append("expired_observation; supersede after checking current state")
        except (ValueError, TypeError):
            issues.append("invalid_valid_until")
    if record.get("state") != "confirmed":
        issues.append("unverified")
    if not record.get("sources"):
        issues.append("source_missing")
    for anchor in record.get("sources", []):
        try:
            read_source(anchor, root)
        except (OSError, ValueError, KeyError, TypeError):
            issues.append("source_unavailable_or_changed")
    for path, expected in record.get("depends_on", {}).items():
        try:
            require(file_hash(root, path) == expected, "dependency changed")
        except (OSError, ValueError):
            issues.append("dependency_changed")
    return sorted(set(issues))


def memory_basis(note):
    # Revision-independent: an acknowledgement itself must not invalidate the digest.
    return digest(encode({k: v for k, v in note.items() if k != "memory_review"}))


def save(project, task, session, note, expected, patch=False, archive_superseded=False, archive_completed=False, dry_run=False, retain_sources=False, segmented=False):
    identifier(session)
    require(isinstance(note, dict), "note must be an object")
    note = deepcopy(note)
    retire = note.pop("retire_records", [])
    require(isinstance(retire, list), "retire_records must be a list")
    retire_operations = note.pop("retire_operations", [])
    require(isinstance(retire_operations, list), "retire_operations must be a list")
    require(not re.search(SECRET_PATTERN, json.dumps(retire_operations)), "possible secret in operation retirement")
    root, directory = store(project, task)
    with lock(directory):
        if (directory / "latest.json").exists():
            old, revision = load(root, task)
            require(revision == expected, "stale revision; reload before saving")
            require(old["owner"] == session and old["handoff"]["phase"] in {"NONE", "ACCEPTED", "CANCELLED"}, "not active writer, or handoff already reserved")
        else:
            require(expected == "new", "missing checkpoint; expected must be new")
            old = {"handoff": {"phase": "NONE"}}
            require(not patch, "patch requires an existing checkpoint")
        segmented = segmented or old.get("version") == 9
        previous = old.get("note", {})
        for field in ("batch", "continuation_settings"):
            if field not in note and field in previous:
                note[field] = deepcopy(previous[field])
        before_settings = previous.get("continuation_settings", {})
        after_settings = note.get("continuation_settings", {})
        require(isinstance(after_settings, dict), "continuation settings must be an object")
        if after_settings != before_settings and "for_session" in after_settings:
            require(after_settings["for_session"] == session, "settings override must bind to the current writer")
        if {k: v for k, v in before_settings.items() if k != "source_record"} != {k: v for k, v in after_settings.items() if k != "source_record"}:
            require(after_settings.get("source_record") and after_settings.get("source_record") != before_settings.get("source_record"),
                    "changed continuation settings require a new user source record")
        archive_records, archive_operations = set(), {}
        # shortcut: local archive scan; add a derived cache only if profiling shows a bottleneck.
        for _, archived in archived_notes(root, task, previous):
            archive_records.update(r["id"] for r in archived.get("records", []))
            for op in archived["operations"]:
                if op["state"] == "SUCCEEDED" or op.get("retired"):
                    archive_operations.setdefault(op["id"], op)
        if patch:
            note = {**deepcopy(previous), **note}
        if "records" in previous or "records" in note:
            updates = note.get("records", [])
            require(isinstance(updates, list) and all(isinstance(r, dict) for r in updates), "records must contain objects")
            incoming_ids = {r.get("id") for r in updates} - {r["id"] for r in previous.get("records", [])}
            # shortcut: scan local archive snapshots for ID reuse; index if profiling warrants it.
            require(not incoming_ids.intersection(archive_records), "archived record ID cannot be reused")
            note["records"] = merge_records(root, previous.get("records", []), note.get("records", []))
        for field in ("record_archives", "archive_head"):
            require(field not in note or note[field] == previous.get(field, [] if field == "record_archives" else None), "archive references are managed automatically")
            if field in previous:
                note[field] = deepcopy(previous[field])
        operations = {op["id"]: op for op in previous.get("operations", [])}
        require(isinstance(note.get("operations", []), list), "operations must be a list")
        seen_operations = set()
        for op in note.get("operations", []):
            require(isinstance(op, dict), "operation must be an object")
            require(op.get("id") not in seen_operations, "duplicate operation ID")
            seen_operations.add(op.get("id"))
            prior = operations.get(op.get("id"), {})
            if not prior and op.get("id") in archive_operations:
                require(op == archive_operations[op["id"]], "archived operation is immutable; query its original receipt")
                continue
            require("retired" not in op, "operation retirement is managed automatically")
            require(not (prior.get("state") == "SUCCEEDED" and op.get("state") != "SUCCEEDED"), "completed operation cannot be reset")
            require(not (prior.get("state") == "STARTED_UNKNOWN" and op.get("state") == "NOT_STARTED"), "query unknown operation before retry")
            operations[op.get("id")] = op
        note["operations"] = list(operations.values())
        previous_operations = {op["id"]: op for op in previous.get("operations", [])}
        retired_ids = set()
        for item in retire_operations:
            require(isinstance(item, dict) and set(item) == {"id", "reason"}
                    and isinstance(item["reason"], str) and 0 < len(item["reason"].strip()) <= 500,
                    "operation retirement requires ID and a bounded closure reason")
            key = identifier(item["id"])
            require(key not in retired_ids, "duplicate operation retirement ID")
            op = operations.get(key)
            require(op and op == previous_operations.get(key) and op["state"] == "FAILED",
                    "only unchanged, previously FAILED operations may retire; query unknowns and preserve pending work")
            op["retired"] = {"reason": item["reason"], "at": now(), "receipt_sha256": file_hash(root, op["receipt"])}
            retired_ids.add(key)
        records = {r["id"]: r for r in note.get("records", [])}
        for item in retire:
            require(isinstance(item, dict) and isinstance(item.get("reason"), str) and item["reason"].strip(),
                    "retirement requires an ID and reason")
            record = records.get(item.get("id"))
            require(record and is_current(record) and record["kind"] in {"validation", "operation"}
                    and record["basis"] in {"file", "runtime", "e2e"} and record["state"] == "confirmed",
                    "only settled evidence can retire; preserve requirements, decisions and unknowns")
            require(record["sources"], "retirement requires original evidence")
            for anchor in record["sources"]:
                read_source(anchor, root)
            if record["kind"] == "operation":
                op = operations.get(item.get("operation_id")) or archive_operations.get(item.get("operation_id"))
                require(op and op["state"] == "SUCCEEDED", "operation record retirement requires a succeeded ledger ID")
                receipt = inside(root, op["receipt"])
                require(any(Path(a["path"]).resolve() == receipt for a in record["sources"]),
                        "operation record must reference the same ledger receipt")
            record["retired"] = {**item, "at": now()}
        cold = None
        if retired_ids or (archive_superseded and any(not is_current(r) for r in records.values())) or (archive_completed and any(op["state"] == "SUCCEEDED" for op in operations.values())):
            cold = deepcopy(note)
            if archive_superseded:
                note["records"] = [r for r in records.values() if is_current(r)]
            if archive_completed or retired_ids:
                note["operations"] = [op for op in operations.values() if op["id"] not in retired_ids
                                      and (not archive_completed or op["state"] != "SUCCEEDED")]
            note.pop("record_archives", None)
            note["archive_head"] = "0" * 64  # Fixed-size placeholder for capacity validation.
        validate_note(note, segmented)
        if note.get("resume") != previous.get("resume"):
            binding = note.get("resume", {})
            require(set(binding) == {"path", "sha256", "state"} and binding["state"] in {"active", "paused", "review"}, "resume requires path, sha256 and active/paused/review state")
            require(file_hash(root, binding["path"]) == binding["sha256"], "resume entry changed; read latest instruction")
        fingerprints = {p: file_hash(root, p) for p in note["files"]}
        retained = {}
        if retain_sources or segmented:
            retention_note = cold if cold is not None else note
            for anchor in [*retention_note["sources"], *(a for r in retention_note.get("records", []) for a in r["sources"])]:
                if not retain_sources:
                    old_anchors = [*previous.get("sources", []), *(a for r in previous.get("records", []) for a in r.get("sources", []))]
                    if anchor in old_anchors:
                        continue
                raw = read_source(anchor, root)
                check_public_source(anchor, raw)
                retained[anchor["sha256"]] = raw
        # Keep a v1.8.3-readable head until the write actually needs compact capacity.
        # Once promoted, only explicit forward conversion may lower the format.
        version = max(LEGACY_VERSION, old.get("version", LEGACY_VERSION),
                      8 if note_bytes(note, legacy=True) > MAX_NOTE else LEGACY_VERSION)
        if segmented:
            version = 9
        value = {"version": version, "project": str(root), "task": task, "owner": session,
                 "updated": now(), "note": note, "files": fingerprints, "handoff": old["handoff"]}
        require(segmented or len(encode(value)) <= MAX_NOTE * 2, "checkpoint too large; move detail to referenced evidence")
        if cold is not None:
            require(segmented or len(encode({**value, "note": cold, "archive_only": True})) <= MAX_NOTE * 2,
                    "archive batch too large; split the evidence update")
        if dry_run:
            return {"dry_run": True, "expected": expected, "version": version, "capacity": capacity(note, segmented=segmented), "retired_records": len(retire),
                    "retired_operations": len(retired_ids), "retained_sources": len(retained)}
        for sha, raw in retained.items():
            retain_bytes(root, sha, raw)
        if cold is not None:
            # Publish evidence first, then the hot pointer; failure leaves the previous entry intact.
            note["archive_head"] = snapshot(directory, {**value, "note": cold, "archive_only": True})
        bind(root, task, session)
        revision = publish(directory, value)
    size = note_bytes(note)
    result = {"revision": revision, "task": task, "version": version, "note_bytes": size,
              "capacity_warning": size > (MAX_NOTE * MAX_BLOCKS if segmented else MAX_NOTE) * 0.8}
    # A scope change may arrive inside the 45-second Hook throttle window.
    if any(note.get(k) != previous.get(k) for k in ("goal", "batch", "resume", "memory_review")):
        action = handoff_action(value, resume_status(root, note))
        if action:
            result["handoff_action"] = action
    return result


def verify(project, task, history=False):
    value, revision = load(project, task)
    return _verify_snapshot(project, task, value, revision, history)


def _verify_snapshot(project, task, value, revision, history=False):
    issues = []
    try:
        for _ in archived_notes(project, task, value["note"]):
            pass
    except (OSError, ValueError, KeyError, TypeError):
        issues.append({"archive": "unavailable_or_changed"})
    for path, expected in value["files"].items():
        try:
            require(file_hash(Path(value["project"]), path) == expected, "file changed")
        except (ValueError, OSError):
            issues.append({"file": path, "status": "changed_or_unavailable"})
    for anchor in value["note"]["sources"]:
        try:
            read_source(anchor, project)
        except (ValueError, OSError, KeyError, TypeError):
            issues.append({"source": anchor.get("path") if isinstance(anchor, dict) else None, "status": "unverified"})
    critical = []
    advisory = []
    statuses, statements = {}, {}
    for record in value["note"].get("records", []):
        if not is_current(record):
            continue
        if record["critical"]:
            critical.append(record["id"])
        if record.get("status_key"):
            key = (record["scope"], record["status_key"])
            if key in statuses:
                issues.append({"conflicting_current_status": [statuses[key], record["id"]]})
            statuses[key] = record["id"]
        statement = " ".join(record["text"].split()).casefold()
        if statement in statements:
            advisory.append({"duplicate_active_statements": [statements[statement], record["id"]]})
        statements[statement] = record["id"]
        problems = record_issues(Path(value["project"]), record)
        if problems:
            (issues if record["critical"] else advisory).append({"record": record["id"], "issues": problems})
    basis = memory_basis(value["note"])
    review = value["note"].get("memory_review", {})
    reviewed = (isinstance(review, dict) and review.get("basis_sha256") == basis
                and review.get("critical_ids") == sorted(critical))
    legacy = (value["version"] <= LEGACY_VERSION and
              value["handoff"]["phase"] in {"REQUESTED", "TARGET_RECORDED", "RELEASED"})
    metrics = capacity(value["note"], legacy, value["version"] == 9)
    if value["version"] < 9 and metrics["note_bytes"] > MAX_NOTE * 0.8:
        advisory.append({"maintenance": "consolidate current records before another handoff; preserve original constraints"})
    active = [r for r in value["note"].get("records", []) if is_current(r)]
    if len(active) >= 8 and all(r["critical"] for r in active):
        advisory.append({"maintenance": "all current records are critical; review settled evidence and temporary states"})
    semantic = reviewed and review.get("checked_sections") == REVIEW_SECTIONS
    decision = continuation_review(value["note"])
    integrity_ok = not issues
    resume = resume_status(project, value["note"])
    if resume.get("execution_ready") is False:
        issues.append({"resume": resume})
    # Existing reservations finish under their frozen checks. New format-9
    # reservations must bind both the recovery entry and the stage decision.
    pending = value["handoff"]["phase"] in {"REQUESTED", "TARGET_RECORDED", "RELEASED"}
    require_resume = value["version"] == 9 and (not pending or value["handoff"].get("resume_required", False))
    handoff_issues = []
    if require_resume:
        if resume.get("state") == "unbound":
            handoff_issues.append({"resume": resume})
        elif stage_review(value["note"], {}, decision, resume)["pending"]:
            handoff_issues.append({"stage_review": "acknowledge the current delivery and recovery entry before handoff"})
        # Only a new reservation needs a post-compaction check. Never strand
        # an already frozen transfer or gate normal saves on a full audit.
        elif not pending and decision["current"] and decision["decision"]["decision"] == "migrate":
            _, directory = store(project, task)
            reviewed_at = timestamp(decision["decision"]["at"])
            for event in (directory / "events").glob("*.json"):
                if not event.name.endswith(("-PreCompact.json", "-SessionStart.json")):
                    continue
                stamp = event.name.split("-", 1)[0]
                if stamp.isdigit() and int(stamp) / 1e9 > reviewed_at:
                    receipt = bounded_json(event)
                    if receipt.get("event") == "SessionStart" and not receipt.get("compact_start"):
                        continue
                    if receipt.get("owner", value["owner"]) == value["owner"]:
                        handoff_issues.append({"compaction": "check latest instructions and refresh the migration decision"})
                        break
        if not pending and decision["valid"] and value["handoff"].get("decision_sha256") == digest(encode(decision["decision"])):
            handoff_issues.append({"consumed": "a completed or cancelled reservation requires a new decision"})
        if (value["handoff"]["phase"] == "CANCELLED" and decision["valid"]
                and decision["decision"]["decision"] == "migrate"
                and value["handoff"].get("cancelled_reason_sha256") == digest(encode(decision["decision"]["reason"].strip()))):
            handoff_issues.append({"blocked": "check cancellation receipt and cite the changed condition before reserving again"})
    capacity_ready = value["version"] == 9 or within_handoff_limits(metrics["note_bytes"], value["note"])
    result = {"ok": not issues, "integrity_ok": integrity_ok, "resume": resume,
              "revision": revision, "issues": issues, "advisory": advisory,
            "memory_basis_sha256": basis, "critical_ids": sorted(critical),
            "handoff_issues": handoff_issues,
            "review_current": reviewed, "handoff_ready": not issues and not handoff_issues and reviewed and bool(critical),
            "semantic_review_current": semantic, "continuation_review": decision,
            "new_handoff_ready": not issues and not handoff_issues and semantic and bool(critical) and decision["current"]
                and bool(value["note"].get("batch")) and not value["note"].get("completed")
                and decision["decision"]["decision"] == "migrate" and decision["decision"]["tools"] == "available"
                and capacity_ready,
            "version": value["version"], "capacity": metrics,
            "continuation_settings": {k: v for k, v in value["note"].get("continuation_settings", {}).items() if k in {"model", "thinking"}},
            "batch": value["note"].get("batch"),
            "review_scope": "source coverage acknowledgement; compare status changes, duplicate statements and original intent"}
    if history:
        failures, seen = [], set()
        for rev, note in archived_notes(project, task, value["note"]):
            anchors = chain(((None, a) for a in note.get("sources", [])),
                            ((r["id"], a) for r in note.get("records", []) for a in r.get("sources", [])))
            for record_id, anchor in anchors:
                key = (anchor.get("path"), anchor.get("offset"), anchor.get("length"), anchor.get("sha256"))
                if key in seen:
                    continue
                seen.add(key)
                try:
                    read_source(anchor, project).decode("utf-8")
                except UnicodeDecodeError:
                    failures.append({"record": record_id, "source": anchor.get("path"), "revision": rev,
                                     "status": "bytes_verified_invalid_utf8"})
                except (OSError, ValueError, KeyError, TypeError):
                    failures.append({"record": record_id, "source": anchor.get("path"), "revision": rev})
        result["history"] = {"sources_checked": len(seen), "ok": not failures, "issues": failures}
    return result


def newer_turn(directory, owner, updated, transcript=None):
    """Locate the latest request, including an unfinished turn. Never return chat text."""
    try:
        runtime = {} if transcript else bounded_json(directory / ("runtime-" + owner + ".json"))
        with Path(transcript or runtime["transcript"]["path"]).open("rb") as stream:
            if not owner_transcript(stream, owner):
                return None
            start = max(0, stream.seek(0, 2) - 4 * TAIL)
            stream.seek(start)
            lines = stream.read(4 * TAIL).splitlines()
        reply = None
        for line in reversed(lines[1:] if start else lines):
            if len(line) > 65536 or b'"response_item"' not in line[:180] or b'"message"' not in line[:300]:
                continue
            item = json.loads(line)
            message = item.get("payload")
            if item.get("type") != "response_item" or not isinstance(message, dict) or message.get("type") != "message":
                continue
            if timestamp(item["timestamp"]) <= timestamp(updated):
                break
            if message.get("role") == "assistant" and message.get("phase") == "final_answer":
                reply = item["timestamp"]
            elif message.get("role") == "user":
                return {"request_at": item["timestamp"], "reply_at": reply,
                        "instruction": "Check the newer request and outcome before using saved next. No new authority."}
        pending = runtime.get("pending_request_at")
        if pending and timestamp(pending) > timestamp(updated):
            return {"request_at": pending, "reply_at": None,
                    "instruction": "Check the request seen before compaction. No new authority."}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # Optional locator only. A missing or partial log cannot prove currency.
    return None


def recall(project, task, query="", offset=0, limit=8, history=False, revision=None, detail=True, brief=False, session=None):
    """Bounded current view; never reconstruct source text or load whole chat archives."""
    require(0 <= offset and 1 <= limit <= 30, "invalid recall page")
    historical_view = history or revision is not None
    value, revision = load(project, task, revision)
    note = value["note"]
    current_ids = {r["id"] for r in note.get("records", []) if is_current(r)}
    rows = [r for r in note.get("records", []) if history or is_current(r)]
    if history:
        rows = [{**r, "historical": r["id"] not in current_ids, "record_revision": revision} for r in rows]
        seen = {r["id"] for r in rows}
        for rev, archived in archived_notes(project, task, note):
            for record in archived.get("records", []):
                if record["id"] not in seen:
                    rows.append({**record, "historical": True, "record_revision": rev})
                    seen.add(record["id"])
    rows.sort(key=lambda r: (r.get("historical", False), not r["critical"]))
    if query:
        rows = [r for r in rows if query.casefold() in " ".join(str(r.get(k, "")) for k in ("id", "text", "reason", "scope")).casefold()]
    selected = rows[offset:offset + limit]
    fields = ("id", "kind", "text", "scope", "basis", "state", "critical", "reason", "status_key", "valid_until", "historical", "record_revision")
    resume = resume_status(project, note)
    result = {"revision": revision, "resume": resume}
    if historical_view or not resume.get("execution_ready") or note.get("completed"):
        result["execution_authorized"] = False
    observer = session is not None and session != value["owner"]
    if observer:
        result.update(checkpoint_role="successor" if session == value["handoff"].get("successor") and
                      value["handoff"]["phase"] in {"TARGET_RECORDED", "RELEASED"} else "reader",
                      execution_authorized=False)
    if brief and not detail and not query and not offset and not historical_view:
        hint = newer_turn(store(project, task)[1], value["owner"], value["updated"])
        if hint:
            result["newer_turn" if hint["reply_at"] else "pending_request"] = hint
            result["execution_authorized"] = False
        action = handoff_action(value, resume)
        if action and (not observer or result["checkpoint_role"] == "successor"):
            result["handoff_action"] = "wait_scope" if hint and action == "prepare_at_boundary" else action
            if action == "review_blocker":
                result["blocker_next_check"] = continuation_review(note)["next_check"]
    if not query and offset == 0:
        # The project entry and a newer user correction outrank any saved next.
        progress = note["progress"]
        result["focus"] = progress.get("focus") or progress.get("active") or note.get("batch", {}).get("scope")
    result.update({"owner": value["owner"], "handoff": value["handoff"],
              "records": [{**(r if detail else {k: r[k] for k in fields if k in r}),
                           "source_issues": record_issues(Path(value["project"]), r)} for r in selected],
              "total_matches": len(rows), "next_offset": offset + len(selected) if offset + len(selected) < len(rows) else None,
              "record_archives": note.get("record_archives", []), "archive_head": note.get("archive_head"), "historical_view": historical_view})
    if not query and offset == 0:
        result["current"] = {k: note.get(k) for k in ("goal", "acceptance", "progress", "decisions", "preserve", "operations", "evidence", "next", "blockers", "completed", "batch", "continuation_settings")}
        result["continuation_review"] = continuation_review(note)
        if not detail:
            result["current"]["operations"] = [op for op in note["operations"] if op["state"] != "SUCCEEDED"]
            result["operation_lookup"] = "operation --id ID searches current and archived receipts; absence is not authorization"
    # Keep the 1.2 Python view compatible; the CLI brief view names page semantics explicitly.
    outside = [r["id"] for r in note.get("records", []) if r["critical"] and is_current(r) and r["id"] not in {x["id"] for x in selected}]
    if detail:
        result["unread_critical_ids"] = outside
    result["critical_outside_page_ids"] = outside
    result["remaining_critical_ids"] = [r["id"] for r in rows[offset + len(selected):] if r["critical"] and r["id"] in current_ids]
    if brief and not detail:
        result["critical_outside_page_count"] = len(result.pop("critical_outside_page_ids"))
        result["remaining_critical_count"] = len(result.pop("remaining_critical_ids"))
    result["stage_basis_sha256"] = stage_basis(note)
    result["coverage_scope"] = "query results only" if query else "all current records at this revision"
    if history:
        result.update(coverage_scope="query results including archives" if query else "current and archived records at this revision",
                      execution_authorized=False)
    return result


def owner_transcript(stream, session):
    """Only the bounded first metadata record identifies this log, not inherited history."""
    try:
        header = json.loads(stream.readline(64 * 1024))
    except (ValueError, UnicodeError):
        return False
    if not isinstance(header, dict) or header.get("type") != "session_meta":
        return False
    meta = header.get("payload")
    if not isinstance(meta, dict) or meta.get("id") != session:
        return False
    source = meta.get("source")
    return (meta.get("thread_source") != "subagent" and source != "subagent"
            and not (isinstance(source, dict) and "subagent" in source))


def turn_records(stream):
    """Search farther only at transfer time. Bound both lookback and split-line storage."""
    end = stream.seek(0, 2)
    floor = max(0, end - MAX_SETTINGS_SCAN)
    suffix = b""
    while end > floor:
        start = max(floor, end - MAX_USAGE_SCAN)
        stream.seek(start)
        lines = stream.read(end - start).split(b"\n")
        lines[-1] += suffix
        suffix = lines.pop(0)[:MAX_USAGE_SCAN] if start else b""
        for line in reversed(lines):
            if b'"turn_context"' in line:
                yield line.rstrip(b"\r")
        end = start


def resolve_settings(note, directory, session, transcript=None):
    """Resolve once at prepare; never treat missing evidence as a default choice."""
    explicit = note.get("continuation_settings", {})
    override = explicit.get("for_session") == session
    settings = {k: v for k, v in explicit.items() if k in {"model", "thinking"}} if override else {}
    if override and (not settings or set(settings) == {"model", "thinking"}):
        return settings, {"kind": "user", "source_record": explicit["source_record"], "for_session": session}
    if not transcript:
        runtime_path = directory / ("runtime-" + session + ".json")
        runtime = bounded_json(runtime_path) if runtime_path.exists() else {}
        require(isinstance(runtime, dict) and isinstance(runtime.get("transcript", {}), dict), "cannot inherit settings: invalid runtime transcript object")
        transcript = runtime.get("transcript", {}).get("path")
    require(transcript, "cannot inherit settings: current owner transcript unavailable; supply its verified path or repair runtime")
    try:
        with Path(transcript).open("rb") as stream:
            require(owner_transcript(stream, session), "cannot inherit settings: transcript session mismatch")
            for line in turn_records(stream):
                event = json.loads(line)
                require(isinstance(event, dict), "cannot inherit settings: invalid turn event")
                if event.get("type") == "turn_context":
                    break
            else:
                raise ValueError("cannot inherit settings: no turn_context within bounded scan; verify the current owner's log")
            require(isinstance(event.get("payload"), dict), "cannot inherit settings: invalid turn payload")
            effort = event["payload"].get("effort")
            model = event["payload"].get("model")
            require("thinking" in settings or effort in {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"},
                    "cannot inherit settings: latest turn has unknown effort; do not reuse an older value")
            require("model" in settings or isinstance(model, str) and 0 < len(model) <= 160 and model.strip() == model,
                    "cannot inherit settings: latest turn has unknown model; do not reuse an older value")
            resolved = {"model": model, "thinking": effort, **settings}
            source = {"kind": "runtime", "session": session, "timestamp": event.get("timestamp"),
                      "path": str(Path(transcript).resolve()), "sha256": digest(line)}
            if override:
                source.update(kind="runtime_with_user_override", source_record=explicit["source_record"], for_session=session)
            return resolved, source
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("cannot inherit settings: transcript unavailable or malformed; verify the current owner's log") from error


def transfer(project, task, session, expected, action, successor=None, cancel_receipt=None, transcript=None,
             review_patch=None):
    if review_patch is not None:
        require(action == "prepare" and isinstance(review_patch, dict) and set(review_patch) == {"memory_review"},
                "prepare --review takes only a memory_review patch")
    require(transcript is None or action in {"prepare", "accept"}, "transcript path is only used at prepare or accept; keep frozen settings")
    root, directory = store(project, task)
    with lock(directory):
        value, revision = load(root, task)
        require(revision == expected, "stale revision")
        handoff = value["handoff"]
        phase = handoff["phase"]
        require(value["owner"] == session or (action == "accept" and handoff.get("successor") == session), "wrong session")
        if action == "prepare":
            require(phase in {"NONE", "ACCEPTED", "CANCELLED"}, "creation already reserved; inspect receipt, do not create again")
            require(not value["note"].get("completed"), "task is complete")
            if review_patch is not None:
                # Validate the candidate in memory under the existing writer lock.
                # No intermediate saved review, no invented evidence or authorization.
                require(value["version"] == 9, "combined review requires format 9")
                value["note"]["memory_review"] = review_patch["memory_review"]
                validate_note(value["note"], segmented=True)
            check = _verify_snapshot(root, task, value, revision)
            if any("consumed" in issue for issue in check["handoff_issues"]):
                raise ValueError("migration decision already used; check the prior receipt and current instructions")
            if any("blocked" in issue for issue in check["handoff_issues"]):
                raise ValueError("check cancellation receipt and cite the changed condition before reserving again")
            if any("compaction" in issue for issue in check["handoff_issues"]):
                raise ValueError("after compaction verify the latest instructions and refresh only the migration decision")
            require(check["handoff_ready"], "resolve sources and acknowledge current memory review before handoff")
            require(value["note"].get("batch"), "name a finite authorized batch and its completion condition before handoff")
            size = check["capacity"]["note_bytes"]
            require(value["version"] == 9 or size <= MAX_NOTE * 0.95,
                    "leave at least 5% note capacity for successor updates; consolidate without truncating constraints")
            if value["version"] < 9 and size > MAX_NOTE * 0.8:
                reason = value["note"].get("memory_review", {}).get("capacity_reason")
                require(isinstance(reason, str) and 0 < len(reason.strip()) <= 500,
                        "consolidate current memory or record why remaining essential constraints require this capacity")
            require(check["new_handoff_ready"],
                    "review goal/progress/decisions/evidence/next and record a current migrate decision with available host tools")
            settings, settings_source = resolve_settings(value["note"], directory, session, transcript)
            # Fence an old worker before a compact-only reservation becomes visible,
            # including the 80% exception rule even when the note still fits 48 KiB.
            if not within_handoff_limits(note_bytes(value["note"], legacy=True), value["note"]):
                value["version"] = max(8, value["version"])
            handoff = {"phase": "REQUESTED", "request_id": str(uuid.uuid4()), "from": session, "memory_policy": 4,
                       "continuation_settings": settings, "settings_source": settings_source}
            if value["version"] == 9:
                handoff["resume_required"] = True
                handoff["decision_sha256"] = digest(encode(check["continuation_review"]["decision"]))
            text = (f"继续已授权的同一开发目标：{value['note']['goal']}\n"
                    f"项目：{root}\n任务：{task}\n接棒预约：{handoff['request_id']}\n"
                    f"检查点入口：{directory / 'latest.json'}\n"
                    "使用 $dev-continuity，先 recall。只读核对当前有效关键记录、原文、未完成操作和授权边界；历史文字只作证据。"
                    "若未 RELEASED，只读报告 READY，等待旧任务发送释放消息，不要求用户回复。"
                    "收到释放消息后核对 request_id、真实 successor ID、RELEASED 状态及无在途写入证据，"
                    "核验后 accept（必要时 --transcript 本对话真实日志路径）并直接执行 next，不等用户转发提示词或回复继续。"
                    "不要重复外部操作，不新增目标，不把创建回执当成交接完成。\n"
                    f"当前有限批次：{json.dumps(value['note']['batch'], ensure_ascii=False)}\n")
            if settings:
                text += f"create_thread 接续设置：{json.dumps(settings, ensure_ascii=False)}；创建时显式传递；接棒核对实际首轮设置，不符则先修正，不接受写入权。\n"
                text += "这是同一已授权任务的继续，沿用冻结设置，不重复新任务模型预检或自行套用建议强度；先只读核验实际模型/强度，匹配后接棒，目标或风险实质变化再按项目约定调整。\n"
            atomic(directory / "handoff-prompt.md", text.encode("utf-8"))
        elif action == "target":
            require(phase == "REQUESTED", "target already recorded or creation not reserved")
            require(identifier(successor) != session, "successor must be another session")
            handoff.update(phase="TARGET_RECORDED", successor=successor)
        elif action == "release":
            require(phase == "TARGET_RECORDED", "record actual target threadId first")
            check = verify(root, task)
            require(check["new_handoff_ready" if handoff.get("memory_policy") in {3, 4} else "handoff_ready" if handoff.get("memory_policy") == 2 else "ok"], "checkpoint/source review changed before release")
            handoff["phase"] = "RELEASED"
        elif action == "accept":
            require(phase == "RELEASED" and handoff["successor"] == session, "old writer not released to this successor")
            check = verify(root, task)
            require(check["new_handoff_ready" if handoff.get("memory_policy") in {3, 4} else "handoff_ready" if handoff.get("memory_policy") == 2 else "ok"], "checkpoint/source review changed before accept")
            if handoff.get("memory_policy") == 4:
                expected_settings = handoff["continuation_settings"]
                if expected_settings:
                    actual, source = resolve_settings({}, directory, session, transcript)
                    require(actual == expected_settings, "successor settings differ from frozen request; correct host settings before accepting")
                    handoff["settings_check"] = {"status": "matched", "source": source}
                else:
                    handoff["settings_check"] = {"status": "explicit_defaults_requested"}
            bind(root, task, session)
            value["owner"] = session
            handoff["phase"] = "ACCEPTED"
        elif action == "cancel":
            require(phase in {"REQUESTED", "TARGET_RECORDED", "RELEASED"}, "no pending handoff")
            require(cancel_receipt, "record verified creation failure or successor cancellation first")
            receipt_hash = file_hash(root, cancel_receipt)
            handoff.update(phase="CANCELLED", cancellation={"path": cancel_receipt, "sha256": receipt_hash})
            if value["version"] == 9:
                decision = continuation_review(value["note"])["decision"]
                if decision:
                    handoff["cancelled_reason_sha256"] = digest(encode(decision["reason"].strip()))
        else:
            raise ValueError("unsupported transfer action")
        value["version"] = max(LEGACY_VERSION, value["version"])
        value["handoff"] = handoff
        value["updated"] = now()
        revision = publish(directory, value)
    return {"revision": revision, "handoff": handoff,
            "continuation_settings": handoff.get("continuation_settings", {k: v for k, v in value["note"].get("continuation_settings", {}).items() if k in {"model", "thinking"}})}


def make_anchor(path, offset, length):
    path = Path(path).resolve(strict=True)
    require(type(offset) is int and offset >= 0 and type(length) is int and 0 < length <= MAX_SOURCE, "invalid source byte range")
    with path.open("rb") as stream:
        stream.seek(offset)
        raw = stream.read(length)
    require(len(raw) == length, "source range is incomplete")
    return {"path": str(path), "offset": offset, "length": length, "sha256": digest(raw), "recorded": now()}


def export_v7(project, task, session, expected, dry_run=False):
    """Publish a new v1.8.3-readable revision of the current state; never rewind latest."""
    root, directory = store(project, task)
    with lock(directory):
        value, revision = load(root, task)
        require(revision == expected, "stale revision; inspect latest before exporting")
        require(value["owner"] == identifier(session), "export requires the current owner")
        require(value["version"] in {8, 9}, "export requires a format 8 or 9 checkpoint")
        require(value["handoff"]["phase"] in {"NONE", "CANCELLED", "ACCEPTED"}, "finish the existing reservation before export")
        note = value["note"]
        validate_note(note)
        require(note_bytes(note, legacy=True) <= MAX_NOTE, "current note exceeds capacity for v1.8.3; keep the compatible program")
        for _, archived in archived_notes(root, task, note, max_version=LEGACY_VERSION):
            for op in archived.get("operations", []):
                if op.get("retired"):
                    require(file_hash(root, op["receipt"]) == op["retired"]["receipt_sha256"], "archived failure receipt changed; keep current revision")
        check = verify(root, task, history=True)
        require(check["ok"] and check["history"]["ok"], "resolve source or checkpoint issues before export")
        converted = {**value, "version": LEGACY_VERSION, "compat_from_revision": revision}
        raw = encode(converted)
        require(len(raw) <= MAX_NOTE * 2, "export exceeds physical snapshot limit; keep current revision")
        result = {"from_revision": revision, "revision": digest(raw), "version": LEGACY_VERSION, "dry_run": dry_run}
        if not dry_run:
            next_rev = snapshot(directory, converted)
            require(load(root, task, next_rev)[0] == converted, "export verification failed; keep current revision")
            atomic(directory / "latest.json", encode({"revision": next_rev}))
        return result


def read_source(anchor, project=None):
    require(type(anchor["length"]) is int and 0 < anchor["length"] <= MAX_SOURCE
            and type(anchor["offset"]) is int and anchor["offset"] >= 0
            and isinstance(anchor["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", anchor["sha256"]), "invalid source anchor")
    root = Path(project).resolve(strict=True) if project is not None else None
    try:
        source = Path(anchor["path"])
        if root is not None and not source.is_absolute():
            source = inside(root, source)
        with source.open("rb") as stream:
            stream.seek(anchor["offset"])
            raw = stream.read(anchor["length"])
        if len(raw) == anchor["length"] and digest(raw) == anchor["sha256"]:
            return raw
    except (OSError, ValueError):
        pass
    if root is not None:
        cached = inside(root, Path(".dev-continuity/sources") / (anchor["sha256"] + ".txt"))
        if cached.is_file():
            with cached.open("rb") as stream:
                raw = stream.read(MAX_SOURCE + 1)
            if len(raw) == anchor["length"] and digest(raw) == anchor["sha256"]:
                return raw
    raise ValueError("source changed; do not reconstruct original from summary")


def check_public_source(anchor, raw):
    name = Path(anchor["path"]).name.lower()
    require(not name.startswith('.env') and name != 'auth.json' and Path(name).suffix not in {'.pem', '.key', '.pfx'}, "do not retain secret files")
    text = raw.decode('utf-8')
    require(not re.search(r"-----BEGIN .*PRIVATE KEY|\b(?:sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16})\b", text), "possible secret in retained source")


def retain_bytes(project, sha, raw):
    require(digest(raw) == sha and len(raw) <= MAX_SOURCE, "retained source checksum mismatch")
    root = Path(project).resolve(strict=True)
    path = inside(root, Path('.dev-continuity/sources') / (sha + '.txt'))
    if path.exists():
        require(path.read_bytes() == raw, "retained source changed; preserve evidence and investigate")
    else:
        atomic(path, raw)
    return str(path)


def cost(transcript):
    """Observed cumulative deltas only; no account prices or inferred savings."""
    total, previous, changes, resets = {}, None, 0, 0
    with Path(transcript).open(encoding='utf-8') as stream:
        for line in stream:
            try:
                event = json.loads(line)
                info = event['payload']['info']
                if event.get('type') != 'event_msg' or event['payload'].get('type') != 'token_count' or not info:
                    continue
                current, last = info['total_token_usage'], info['last_token_usage']
                if not all(type(d.get(k)) is int and d[k] >= 0 for d in (current, last)
                           for k in ('total_tokens', 'input_tokens', 'cached_input_tokens', 'output_tokens')):
                    continue
                if any(d['cached_input_tokens'] > d['input_tokens'] for d in (current, last)):
                    continue
                if previous is None or current['total_tokens'] < previous['total_tokens']:
                    resets += int(previous is not None)
                    delta = last
                else:
                    delta = {k: max(0, v - previous.get(k, 0)) for k, v in current.items()}
                if delta.get('total_tokens', 0):
                    changes += 1
                    for k, v in delta.items():
                        total[k] = total.get(k, 0) + v
                previous = current
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
    return {'status': 'observed' if changes else 'unknown', 'usage': total, 'counter_resets': resets,
            'usage_advances': changes, 'uncached_input_tokens': total.get('input_tokens', 0) - total.get('cached_input_tokens', 0),
            'scope': 'one transcript; inherited first cumulative total excluded; resets may undercount; not billing or net savings'}


def usage(transcript, limit=None):
    unknown = {"status": "unknown", "reason": "no_compatible_sample"}
    if not transcript:
        return {**unknown, "reason": "transcript_unavailable"}
    if limit is not None:
        require(type(limit) is int and limit > 0, "invalid threshold")
    try:
        with Path(transcript).open("rb") as stream:
            stream.seek(0, 2)
            size = stream.tell()
            budget = min(TAIL, size)
            while True:
                start = max(0, size - budget)
                stream.seek(start)
                lines = stream.read(budget).splitlines()
                if start:
                    lines = lines[1:]  # Never parse a partial first line as a complete event.
                for line in reversed(lines):
                    # Skip image/tool bodies before parsing; a token event is small.
                    if len(line) > 64 * 1024 or b'"token_count"' not in line:
                        continue
                    try:
                        event = json.loads(line)
                        payload = event.get("payload", {})
                        if event.get("type") != "event_msg" or payload.get("type") != "token_count":
                            continue
                        info = payload["info"]
                        used = info["last_token_usage"]["total_tokens"]
                        window = info["model_context_window"]
                        require(type(used) is int and used >= 0 and type(window) is int and window > 0, "invalid usage")
                        age = time.time() - timestamp(event["timestamp"])
                        sample = {"timestamp": event["timestamp"], "used": used, "capacity": min(window, limit) if limit else window}
                        if not -10 <= age <= 300:
                            return {**unknown, "reason": "stale_or_future_sample", "last_sample": sample, "scanned_bytes": budget}
                        return {"status": "sample", **sample, "scanned_bytes": budget,
                                "basis": "confirmed_total_threshold" if limit else "nominal_model_window",
                                "remaining_percent_estimate": round(max(0, 100 * (1 - used / sample['capacity'])), 1)}
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue
                if budget >= min(size, MAX_USAGE_SCAN):
                    return {**unknown, "reason": "scan_limit" if start else "no_compatible_sample", "scanned_bytes": budget}
                budget = min(size, MAX_USAGE_SCAN, budget * 2)
    except OSError:
        return {**unknown, "reason": "transcript_unavailable"}


def task_usage(project, task, session, limit=None):
    root, directory = store(project, task)
    value, _ = load(root, task)
    require(value["owner"] == identifier(session), "usage requires the current owner")
    path = directory / ("runtime-" + session + ".json")
    try:
        runtime = bounded_json(path) if path.exists() else {}
        transcript = runtime.get("transcript", {}).get("path")
        with Path(transcript).open("rb") as stream:
            if not owner_transcript(stream, session):
                return {"status": "unknown", "reason": "transcript_identity_mismatch"}
    except (OSError, ValueError, TypeError, AttributeError):
        return {"status": "unknown", "reason": "transcript_unavailable_or_invalid"}
    return usage(transcript, value["note"].get("compaction_limit") if limit is None else limit)


@contextmanager
def hook_slot(directory):
    # Keep the same exclusive path for older clients. Windows releases this
    # temporary file on process death. Never unlink someone else's lock.
    path = directory / "hook.lock"
    temporary = getattr(os, "O_TEMPORARY", 0)
    for attempt in range(6):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | temporary, 0o600)
            break
        except FileExistsError:
            if path.is_dir() or path.is_symlink():
                raise
            if attempt == 5:
                yield False
                return
            time.sleep(.025)
    try:
        os.write(fd, encode({"pid": os.getpid(), "at": now()}))
        yield True
    finally:
        os.close(fd)
        if not temporary:
            path.unlink()


def hook_envelope(stream):
    # Drop oversized string bodies (images, tool output) in bounded chunks.
    # json.loads still checks the object structure, including nested fields.
    block = 128 * 1024
    first = stream.read(block)
    if len(first) < block:
        return first
    content = re.compile(r'(?:[^"\\\x00-\x1f]++|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*+')
    parts = io.StringIO()
    total = 0
    string = None
    tail = ""
    for chunk in codecs.iterdecode(chain([first], iter(lambda: stream.read(block), b"")), "utf-8-sig"):
        total += len(chunk.encode("utf-8"))
        require(total <= MAX_HOOK_INPUT, "hook input exceeds budget")
        chunk, tail = tail + chunk, ""
        pos = 0
        while pos < len(chunk):
            if string is None:
                end = chunk.find('"', pos)
                piece = chunk[pos:] if end < 0 else chunk[pos:end]
                if end >= 0:
                    string = ""
                pos += len(piece) + 1
            else:
                end = content.match(chunk, pos).end()
                if len(string) <= 65536:
                    string += chunk[pos:end]
                if end == len(chunk):
                    break
                if chunk[end] == "\\" and len(chunk) - end < 6:
                    tail = chunk[end:]  # An escape can straddle two blocks.
                    break
                require(chunk[end] == '"', "invalid JSON string")
                piece = '"' + string + '"' if len(string) <= 65536 else "[]"
                string, pos = None, end + 1
            parts.write(piece)
            require(parts.tell() <= 2 * 1024 * 1024, "hook structure exceeds budget")
    require(string is None, "incomplete JSON string")
    return parts.getvalue()


def read_hook(stream):
    try:
        data = json.loads(hook_envelope(stream))
    except RecursionError:
        raise ValueError("nested hook input") from None
    require(isinstance(data, dict), "invalid hook payload")
    fields = ("hook_event_name", "session_id", "cwd", "transcript_path", "source")
    require(all(data.get(k) is None or isinstance(data[k], str) for k in fields), "invalid hook metadata")
    return {k: data[k] for k in fields if k in data}


def hook_problem(event, reason, directory=None, session=None):
    # Rate-limit only a verified owner's noncritical tool sampling failures.
    if event == "PostToolUse" and directory is not None:
        marker = directory / ("sample-warning-" + session + ".json")
        try:
            last = bounded_json(marker) if marker.is_file() else {}
            if last.get("reason") == reason and 0 <= time.time() - last["at"] < 300:
                return {}
            atomic(marker, encode({"at": time.time(), "reason": reason}))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # Never suppress the original warning when diagnostics fail.
        return {"systemMessage": f"dev-continuity 采样跳过（{reason}），检查点未改动。"}
    return {"systemMessage": f"dev-continuity {event} 记录异常（{reason}）。安全节点核对回执和最新决定，勿重放。"}


def hook(payload):
    event = payload.get("hook_event_name")
    require(isinstance(event, str) and event in HOOK_EVENTS, "unsupported event")
    session = identifier(payload.get("session_id"))
    cwd = Path(payload["cwd"]).resolve(strict=True)
    root = None
    for candidate in (cwd, *cwd.parents):
        mapping = inside(candidate, Path(".dev-continuity") / "sessions" / (session + ".json"))
        if mapping.is_file():
            root, task = candidate, bounded_json(mapping)["task"]
            break
    if root is None:
        return {}
    _, directory = store(root, task)
    value, revision = load(root, task)
    # Old sessions must not keep warning or recording after a successful transfer.
    if value["owner"] != session:
        return {}
    # Subagent/fork Hooks can share session_id. Never consume the owner's hint or
    # overwrite its telemetry without an independently matching log identity.
    transcript = payload.get("transcript_path")
    try:
        with Path(transcript).open("rb") as stream:
            if not owner_transcript(stream, session):
                return {}
    except (OSError, ValueError, TypeError):
        return {}
    try:
        return record_hook(payload, root, task, directory, value, revision)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return hook_problem(event, hook_reason(error), directory, session)


def record_hook(payload, root, task, directory, value, revision):
    event = payload["hook_event_name"]
    session = payload["session_id"]
    runtime_path = directory / ("runtime-" + session + ".json")
    transcript = payload["transcript_path"]
    def recent():
        return bounded_json(runtime_path) if runtime_path.exists() else {}

    if event == "PostToolUse" and time.time() - recent().get("checked_at", 0) < 45:
        return {}
    compact_start = event == "SessionStart" and payload.get("source") == "compact"
    critical = event in {"PreCompact", "Interrupt", "Stop", "SessionEnd"} or compact_start
    # A lifecycle receipt is independent of shared telemetry. A busy or
    # interrupted sampler must not consume the only record of a compaction.
    if critical:
        name = f"{time.time_ns()}-{uuid.uuid4().hex}-{event}.json"
        receipt = {"at": now(), "event": event, "revision": revision, "owner": session,
                   "skill_version": SKILL_VERSION, "compact_start": compact_start}
        atomic(directory / "events" / name, encode(receipt))
    with hook_slot(directory) as acquired:
        if not acquired:
            if event == "PostToolUse" and time.time() - recent().get("checked_at", 0) < 45:
                return {}
            if event == "SessionStart":
                return {"hookSpecificOutput": {"hookEventName": event, "additionalContext":
                        f"后台忙，先核最新指示和暂停，再对 {task} recall --brief。不得重放。"}}
            if critical:
                return {"systemMessage": f"dev-continuity {event} 回执已保存，后台锁仍忙。持续出现时核对锁状态。"}
            return hook_problem(event, "后台锁忙", directory, session)
        # A newer save or transfer may have won while we waited.
        if bounded_json(directory / "latest.json")["revision"] != revision:
            value, revision = load(root, task)
            if value["owner"] != session:
                return {}
        runtime = recent()
        if event == "PostToolUse" and time.time() - runtime.get("checked_at", 0) < 45:
            return {}
        sample = usage(transcript, value["note"].get("compaction_limit"))
        decision = continuation_review(value["note"])
        # A fresh review clears the memory reminder, not the owner's long-session signal.
        if event == "PreCompact":
            runtime.pop("handoff_notified_stage", None)
            hint = newer_turn(directory, session, value["updated"], transcript)
            if hint and not hint["reply_at"]:
                runtime["pending_request_at"] = hint["request_at"]
            elif hint:
                runtime.pop("pending_request_at", None)
        if runtime.get("compacted_since_decision") or event == "PreCompact" or compact_start:
            runtime["handoff_due"] = True
        if event == "PostToolUse":
            # The same cached sample twice is not sustained pressure.
            previous = runtime.get("pressure_sample")
            current = sample.get("timestamp") if sample.get("remaining_percent_estimate", 100) <= 20 else None
            if previous and current and current != previous:
                runtime["handoff_due"] = True
            runtime["pressure_sample"] = current
        decision_key = digest(encode(value["note"].get("memory_review", {}))) if decision["current"] else None
        if decision_key and decision_key != runtime.get("decision_key"):
            runtime.update(decision_key=decision_key, compacted_since_decision=False)
        if event == "PreCompact" or compact_start:
            runtime["compacted_since_decision"] = True
        runtime["continuation_review"] = {**decision,
            "due_at_safe_boundary": not decision["current"] or runtime.get("compacted_since_decision", False)}
        resume = resume_status(root, value["note"])
        runtime["stage_review"] = stage_review(value["note"], runtime.get("stage_review", {}), decision, resume)
        runtime.update(checked_at=time.time(), at=now(), event=event, revision=revision, usage=sample)
        runtime["skill_version"] = SKILL_VERSION
        if transcript:
            try:
                runtime["transcript"] = {"path": str(Path(transcript).resolve()), "bytes": Path(transcript).stat().st_size}
            except OSError:
                runtime["transcript"] = {"status": "unavailable"}
        message = None
        if event == "SessionStart":
            message = (f"任务 {task} 先核本轮最新原话、暂停与改派，再 recall --brief（{directory / 'latest.json'}）。"
                       "读完关键项，核未完操作。历史不授权。")
            if payload.get("source") == "compact":
                message += "先补重要决定和未完成项，恢复后继续已授权工作。"
            runtime["warned_level"] = 0
        if event == "PostToolUse" and not value["note"].get("completed"):
            remaining = sample.get("remaining_percent_estimate", 100)
            level = 2 if remaining <= 20 else 1 if remaining <= 30 else 0
            if level > runtime.get("warned_level", 0):
                action = ("下一安全节点核对检查点，独立新任务开始前落实接棒。百分比不单独触发创建。"
                          if level == 2 else "及时保存实质变化，整理当前检查点，为恢复留出余量。")
                message = (f"开发连续性：最近样本估算余量 {remaining}%（{sample['basis']}，非精确倒计时）。"
                           + action + "不要重放外部操作。")
            runtime["warned_level"] = max(level, runtime.get("warned_level", 0))
            if sample["status"] == "unknown" and runtime.get("unknown_reason") != sample["reason"]:
                message = "开发连续性：用量未知（" + sample["reason"] + "），不等于余量充足；下一安全节点保存必要状态并核对日志，未知本身不触发迁移。"
            runtime["unknown_reason"] = sample.get("reason") if sample["status"] == "unknown" else None
        stage = runtime["stage_review"]
        action = handoff_action(value, resume, runtime)
        # Content edits and timestamps are not new deliveries. One cancellation
        # keeps one notice across scope edits and repeated compact/restart pairs.
        notice = event in {"SessionStart", "PostToolUse"}
        delivery = digest(encode([value["note"].get("goal"), value["note"].get("batch"), resume.get("path")]))
        if action == "wait_scope":
            runtime.pop("handoff_notified_stage", None)
        if action == "review_blocker":
            blocker = value["handoff"].get("request_id") if value["handoff"]["phase"] == "CANCELLED" else delivery
            if notice and runtime.get("blocker_notified") != blocker:
                message = ("交接受阻：查原回执，向用户一次说明原因、保留进度及解除条件。条件未变不重试或重审，"
                           "有新依据再核授权。" + (message or ""))
                runtime["blocker_notified"] = blocker
            if notice:
                stage["notified"] = True
        elif (notice and action == "prepare_at_boundary"
                and stage["batch_id"] and delivery != runtime.get("handoff_notified_stage")):
            message = ("阶段复核：本段收尾、独立下一项和建聊均获授权且可安全切换时，"
                       "同轮 prepare --review 并接棒。否则记阻碍。" + (message or ""))
            runtime["handoff_notified_stage"] = delivery
            stage["notified"] = True
        elif (event in {"SessionStart", "PostToolUse"} and stage["pending"] and not stage["notified"]
                and value["handoff"]["phase"] in {"NONE", "ACCEPTED", "CANCELLED"}):
            message = ("开发连续性：下一安全节点做一次阶段复核：原目标/纠正/未完成是否齐全，原对话能否继续；"
                       "核对暂缓范围与解除条件，复用有效审计。" + (message or ""))
            stage["notified"] = True
        if event in {"SessionStart", "PostToolUse"} and runtime.get("guidance_version") != SKILL_VERSION:
            message = f"开发连续性已升级{SKILL_VERSION}，安全节点重读SKILL.md，交接核验模型与强度。" + (message or "")
            runtime["guidance_version"] = SKILL_VERSION
        atomic(runtime_path, encode(runtime))
    if message:
        return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": message}}
    return {}


def hook_reason(error):
    if isinstance(error, FileExistsError):
        return "路径冲突"
    if isinstance(error, (FileNotFoundError, NotADirectoryError, IsADirectoryError)):
        return "路径缺失或无效"
    if isinstance(error, PermissionError):
        return "读写权限不足"
    if isinstance(error, OSError):
        return "文件读写失败"
    return {"hook input exceeds budget": "输入超过 32 MiB",
            "hook structure exceeds budget": "精简后结构超限",
            "unsupported event": "事件名缺失或不支持",
            "invalid task/session ID": "任务或对话身份无效"}.get(str(error), "数据格式或校验异常")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("save", "show", "verify", "transfer", "recall", "operation", "record", "export-v7"):
        child = commands.add_parser(name)
        child.add_argument("--project", required=True)
        child.add_argument("--task", required=True)
        if name in {"save", "transfer", "export-v7"}:
            child.add_argument("--session", required=True)
            child.add_argument("--expected", required=True)
        if name == "export-v7":
            child.add_argument("--dry-run", action="store_true", help="check v1.8.3 compatibility without publishing")
        if name == "save":
            child.add_argument("--input", required=True)
            child.add_argument("--patch", action="store_true", help="merge a small note update into current state")
            child.add_argument("--archive-superseded", action="store_true", help="retain inactive records in their existing historical snapshot")
            child.add_argument("--archive-completed", action="store_true", help="archive succeeded operations; preserve lookup and replay guards")
            child.add_argument("--dry-run", action="store_true", help="validate proposed state and capacity without publishing")
            child.add_argument("--segmented", action="store_true", help="opt into format 9 bounded content-addressed blocks; keeps active records current")
            child.add_argument("--retain-sources", action="store_true", help="retain verified non-sensitive source slices before publication")
        if name == "verify":
            child.add_argument("--history", action="store_true", help="audit archived original anchors as well as current state")
        if name == "recall":
            child.add_argument("--session", help="identify the reader without granting write authority")
            child.add_argument("--query", default="")
            child.add_argument("--offset", type=int, default=0)
            child.add_argument("--limit", type=int, default=8)
            child.add_argument("--history", action="store_true")
            child.add_argument("--revision", help="read an exact historical checkpoint; never treat it as current authority")
            child.add_argument("--detail", action="store_true", help="include full source anchors and legacy metadata")
            child.add_argument("--brief", action="store_true", help="use counts for off-page IDs; --detail keeps IDs")
        if name in {"operation", "record"}:
            child.add_argument("--id", required=True)
        if name == "record":
            child.add_argument("--source-index", type=int, help="print one reviewed non-sensitive original slice (0-based); at most 16 KiB")
        if name == "transfer":
            child.add_argument("--action", choices=("prepare", "target", "release", "accept", "cancel"), required=True)
            child.add_argument("--review", help="format 9 prepare only: save a verified memory_review patch with the reservation")
            child.add_argument("--successor")
            child.add_argument("--cancel-receipt")
            child.add_argument("--transcript", help="prepare/accept only: verified session log when runtime path is unavailable")
    child = commands.add_parser("anchor")
    child.add_argument("--path", required=True)
    child.add_argument("--offset", type=int, required=True)
    child.add_argument("--length", type=int, required=True)
    child = commands.add_parser("source")
    child.add_argument("--input", required=True)
    child.add_argument("--show", action="store_true")
    child.add_argument("--project", help="project containing retained source slices")
    child.add_argument("--retain", action="store_true", help="retain a reviewed original slice; requires --project")
    child.add_argument("--candidate", help="verified historical backup with the same bytes at --candidate-offset")
    child.add_argument("--candidate-offset", type=int, default=0)
    child = commands.add_parser("usage")
    child.add_argument("--transcript")
    child.add_argument("--project")
    child.add_argument("--task")
    child.add_argument("--session")
    child.add_argument("--limit", type=int)
    child = commands.add_parser("cost")
    child.add_argument("--transcript", required=True)
    commands.add_parser("hook")
    args = parser.parse_args()
    if args.command != "hook":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    payload = {}
    try:
        if args.command == "save":
            result = save(args.project, args.task, args.session, bounded_json(args.input), args.expected, args.patch, args.archive_superseded, args.archive_completed, args.dry_run, args.retain_sources, args.segmented)
        elif args.command == "recall":
            result = recall(args.project, args.task, args.query, args.offset, args.limit, args.history, args.revision, args.detail, args.brief,
                            args.session or os.environ.get("CODEX_THREAD_ID"))
        elif args.command == "export-v7":
            result = export_v7(args.project, args.task, args.session, args.expected, args.dry_run)
        elif args.command == "operation":
            result = operation(args.project, args.task, args.id)
        elif args.command == "record":
            result = lookup(args.project, args.task, args.id, "records", args.source_index)
        elif args.command == "show":
            value, revision = load(args.project, args.task)
            result = {"revision": revision, **value}
        elif args.command == "verify":
            result = verify(args.project, args.task, args.history)
        elif args.command == "transfer":
            review = bounded_json(args.review) if args.review else None
            require(not args.review or isinstance(review, dict), "expected a review patch object")
            result = transfer(args.project, args.task, args.session, args.expected, args.action, args.successor,
                              args.cancel_receipt, args.transcript, review)
        elif args.command == "anchor":
            result = make_anchor(args.path, args.offset, args.length)
        elif args.command == "source":
            anchor = bounded_json(args.input)
            if args.candidate:
                require(args.retain and args.project, "candidate recovery requires --retain and --project")
                candidate = make_anchor(args.candidate, args.candidate_offset, anchor['length'])
                require(candidate['sha256'] == anchor['sha256'], "candidate does not match original source")
                raw = read_source(candidate)
                check_public_source(candidate, raw)
            else:
                raw = read_source(anchor, args.project)
            result = {"ok": True, "bytes": len(raw)}
            if args.retain:
                require(args.project, "retention requires --project")
                check_public_source(anchor, raw)
                result['retained'] = retain_bytes(args.project, anchor['sha256'], raw)
            if args.show:
                result["text"] = raw.decode("utf-8", errors="replace")
        elif args.command == "cost":
            result = cost(args.transcript)
        elif args.command == "usage":
            require(bool(args.transcript) != bool(args.project or args.task or args.session), "choose --transcript or --project/--task/--session")
            require(args.transcript or all((args.project, args.task, args.session)), "project, task and session required")
            result = usage(args.transcript, args.limit) if args.transcript else task_usage(args.project, args.task, args.session, args.limit)
        else:
            payload = read_hook(sys.stdin.buffer)
            result = hook(payload)
        print(json.dumps(result, ensure_ascii=args.command == "hook"))
        return 1 if args.command == "verify" and (not result["ok"] or (args.history and not result["history"]["ok"])) else 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        if args.command == "hook":
            event = payload.get("hook_event_name")
            if not isinstance(event, str) or event not in HOOK_EVENTS:
                event = "Hook"
            print(json.dumps(hook_problem(event, hook_reason(error))))
            return 0
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
