"""Run with: python -m unittest discover -s PATH_TO_SCRIPTS -p test_continuity.py"""
from contextlib import chdir
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch

import continuity as c


class ContinuityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "a.txt").write_text("one", encoding="utf-8")
        self.note = {"goal": "recover the same goal", "acceptance": ["observable result"],
                     "batch": {"id": "fix-one", "scope": "repair the reported regression", "done_when": "reproduction passes and result is recorded"},
                     "progress": {"done": [], "active": "fix", "remaining": ["verify"]},
                     "decisions": [], "preserve": ["dirty work"], "operations": [], "evidence": [],
                     "next": ["verify"], "blockers": [], "files": ["a.txt"], "sources": []}
        (self.root / "request.txt").write_bytes(b"Preserve dirty work. Never repeat a paid operation.\n")
        self.note["records"] = [self.record("boundary", "Preserve dirty work; no repeated paid calls.")]
        self.runtime("old")
        self.runtime("new")

    def runtime(self, session, effort="high", model="example-model"):
        transcript = self.root / (session + ".jsonl")
        transcript.write_text(json.dumps({"type": "session_meta", "payload": {"id": session}}) + "\n" +
                              json.dumps({"type": "turn_context", "timestamp": c.now(),
                                          "payload": {"effort": effort, "model": model}}) + "\n", encoding="utf8")
        _, directory = c.store(self.root, "task")
        c.atomic(directory / ("runtime-" + session + ".json"), c.encode({"transcript": {"path": str(transcript)}}))
        return transcript

    def test_runtime_thinking_inherited_and_frozen_across_transfer(self):
        transcript = self.runtime("old", "xhigh")
        with transcript.open("a", encoding="utf8") as stream:
            stream.write(json.dumps({"type": "turn_context", "timestamp": c.now(), "payload": {"model": "latest-model", "effort": "high"}}) + "\n")
        revision = self.saved()
        result = c.transfer(self.root, "task", "old", revision, "prepare")
        self.assertEqual(result["continuation_settings"], {"model": "latest-model", "thinking": "high"})
        self.assertEqual(result["handoff"]["settings_source"]["session"], "old")
        self.runtime("old", "low")  # Creation and later phases must use the same frozen request.
        self.runtime("new", "high", "latest-model")
        for action in ("target", "release", "accept"):
            result = c.transfer(self.root, "task", "new" if action == "accept" else "old",
                                result["revision"], action, successor="new")
            self.assertEqual(result["continuation_settings"], {"model": "latest-model", "thinking": "high"})

    def test_runtime_settings_missing_mismatched_or_unknown_do_not_reserve(self):
        revision = self.saved()
        for mode in ("missing", "wrong-session", "unknown", "missing-model", "runtime-null", "header-null", "turn-list", "scan-limit"):
            with self.subTest(mode=mode):
                transcript = self.runtime("old", "unsupported" if mode == "unknown" else "high", None if mode == "missing-model" else "example-model")
                if mode == "missing":
                    transcript.unlink()
                elif mode == "wrong-session":
                    transcript.write_text(transcript.read_text(encoding="utf8").replace('"old"', '"another"'), encoding="utf8")
                elif mode == "missing-model":
                    transcript = self.runtime("old")
                    with transcript.open("a", encoding="utf8") as stream:
                        stream.write(json.dumps({"type": "turn_context", "payload": {"effort": "xhigh"}}) + "\n")
                elif mode == "runtime-null":
                    c.atomic(self.root / '.dev-continuity/task/runtime-old.json', c.encode({'transcript': None}))
                elif mode == "header-null":
                    transcript.write_text(json.dumps({'type': 'session_meta', 'payload': None}) + '\n', encoding='utf8')
                elif mode == "turn-list":
                    with transcript.open('a', encoding='utf8') as stream:
                        stream.write(json.dumps({'type': 'turn_context', 'payload': []}) + '\n')
                elif mode == "scan-limit":
                    with transcript.open("ab") as stream:
                        stream.write(b' ' * 1025)
                bound = 1024 if mode == "scan-limit" else c.MAX_SETTINGS_SCAN
                with patch.object(c, "MAX_SETTINGS_SCAN", bound), self.assertRaisesRegex(ValueError, "cannot inherit settings"):
                    c.transfer(self.root, "task", "old", revision, "prepare")
                self.assertEqual(c.load(self.root, "task")[1], revision)

    def test_explicit_choice_and_default_reset_override_runtime(self):
        _, directory = c.store(self.root, "task")
        for explicit, expected in (({"thinking": "medium"}, {"model": "example-model", "thinking": "medium"}), ({}, {}),
                                   ({"model": "user-selected"}, {"model": "user-selected", "thinking": "high"})):
            result, _ = c.resolve_settings({"continuation_settings": {**explicit, "source_record": "user-choice", "for_session": "old"}}, directory, "old")
            self.assertEqual(result, expected)

    def test_legacy_high_does_not_override_latest_model_or_effort(self):
        _, directory = c.store(self.root, "task")
        note = {"continuation_settings": {"thinking": "high", "model": "obsolete-model", "source_record": "old-choice"}}
        for effort in ("low", "medium", "high", "xhigh", "max", "ultra"):
            with self.subTest(effort=effort):
                self.runtime("old", effort, "current-model")
                result, source = c.resolve_settings(note, directory, "old")
                self.assertEqual(result, {"model": "current-model", "thinking": effort})
                self.assertEqual(source["kind"], "runtime")

    def test_session_override_does_not_pin_successor_or_rebind_old_choice(self):
        self.note['records'].append(self.record('settings', 'Use medium for this continuation.', kind='requirement'))
        self.note['continuation_settings'] = {'thinking': 'medium', 'source_record': 'settings', 'for_session': 'old'}
        revision = self.saved()
        self.runtime('new', 'medium')
        for action in ('prepare', 'target', 'release', 'accept'):
            result = c.transfer(self.root, 'task', 'new' if action == 'accept' else 'old', revision, action, successor='new')
            revision = result['revision']
            self.assertEqual(result['continuation_settings'], {'model': 'example-model', 'thinking': 'medium'})
        changed = self.record('new-settings', 'Use low for this continuation.', kind='requirement')
        with self.assertRaisesRegex(ValueError, 'current writer'):
            c.save(self.root, 'task', 'new', {'records': [changed], 'continuation_settings': {
                'thinking': 'low', 'source_record': 'new-settings', 'for_session': 'old'}}, revision, patch=True)
        self.runtime('new', 'xhigh', 'changed-model')
        revision = c.save(self.root, 'task', 'new', self.note, revision)['revision']
        revision = self.review('new', revision)
        result = c.transfer(self.root, 'task', 'new', revision, 'prepare')
        self.assertEqual(result['continuation_settings'], {'model': 'changed-model', 'thinking': 'xhigh'})
        value, _ = c.load(self.root, 'task')
        self.assertEqual(value['note']['continuation_settings']['for_session'], 'old')

    def test_prepare_explicit_transcript_checks_identity_without_runtime_writes(self):
        transcript = self.runtime('old', 'xhigh', 'current-model')
        _, directory = c.store(self.root, 'task')
        runtime = directory / 'runtime-old.json'
        revision = self.saved()
        runtime.unlink()
        wrong = self.runtime('other', 'low', 'another-model')
        with self.assertRaisesRegex(ValueError, 'session mismatch'):
            c.transfer(self.root, 'task', 'old', revision, 'prepare', transcript=wrong)
        self.assertEqual(c.load(self.root, 'task')[1], revision)
        run = subprocess.run([sys.executable, str(Path(c.__file__)), 'transfer', '--project', str(self.root),
            '--task', 'task', '--session', 'old', '--expected', revision, '--action', 'prepare',
            '--transcript', str(transcript)], capture_output=True, check=True)
        result = json.loads(run.stdout)
        self.assertEqual(result['continuation_settings'], {'model': 'current-model', 'thinking': 'xhigh'})
        self.assertFalse(runtime.exists())
        with self.assertRaisesRegex(ValueError, 'only used at prepare'):
            c.transfer(self.root, 'task', 'old', result['revision'], 'target', successor='new', transcript=transcript)

    def test_accept_checks_actual_settings_before_writer_transfer(self):
        revision = self.saved()
        for action in ('prepare', 'target', 'release'):
            revision = c.transfer(self.root, 'task', 'old', revision, action, successor='new')['revision']
        for model, effort in (('other-model', 'high'), ('example-model', 'xhigh')):
            with self.subTest(model=model, effort=effort):
                transcript = self.runtime('new', effort, model)
                with self.assertRaisesRegex(ValueError, 'settings differ'):
                    c.transfer(self.root, 'task', 'new', revision, 'accept', transcript=transcript)
                value, actual_revision = c.load(self.root, 'task')
                self.assertEqual(actual_revision, revision)
                self.assertEqual(value['owner'], 'old')
                self.assertEqual(value['handoff']['phase'], 'RELEASED')
                self.assertFalse((self.root / '.dev-continuity/sessions/new.json').exists())
        (self.root / '.dev-continuity/task/runtime-new.json').unlink()
        with self.assertRaisesRegex(ValueError, 'transcript unavailable'):
            c.transfer(self.root, 'task', 'new', revision, 'accept')
        wrong = self.runtime('wrong', 'high')
        with self.assertRaisesRegex(ValueError, 'session mismatch'):
            c.transfer(self.root, 'task', 'new', revision, 'accept', transcript=wrong)
        transcript = self.runtime('new')
        result = c.transfer(self.root, 'task', 'new', revision, 'accept', transcript=transcript)
        self.assertEqual(result['handoff']['settings_check']['status'], 'matched')
        self.assertEqual(result['handoff']['settings_check']['source']['session'], 'new')
        reset = self.record('reset', 'Use host defaults for this continuation.', kind='requirement')
        revision = c.save(self.root, 'task', 'new', {'records': [reset], 'continuation_settings': {
            'source_record': 'reset', 'for_session': 'new'}}, result['revision'], patch=True)['revision']
        revision = self.review('new', revision)
        for action in ('prepare', 'target', 'release', 'accept'):
            result = c.transfer(self.root, 'task', 'default-new' if action == 'accept' else 'new', revision, action, successor='default-new')
            revision = result['revision']
        self.assertEqual(result['continuation_settings'], {})
        self.assertEqual(result['handoff']['settings_check']['status'], 'explicit_defaults_requested')

    def record(self, key, text, **kwargs):
        source = self.root / "request.txt"
        return {"id": key, "kind": "constraint", "text": text, "scope": "task",
                "basis": "user", "state": "confirmed", "critical": True,
                "sources": [c.make_anchor(source, 0, source.stat().st_size)], **kwargs}

    def review(self, owner, revision):
        check = c.verify(self.root, "task")
        return c.save(self.root, "task", owner, {"memory_review": {
            "basis_sha256": check["memory_basis_sha256"], "critical_ids": check["critical_ids"],
            "checked_sections": c.REVIEW_SECTIONS, "continuation": self.decision()}}, revision, patch=True)["revision"]

    def decision(self, decision="migrate", tools="available"):
        return {"decision": decision, "tools": tools, "reason": "Synthetic safe batch boundary",
                "next_check": "After the next material progress update or compaction", "at": c.now()}

    def saved(self):
        revision = c.save(self.root, "task", "old", self.note, "new")["revision"]
        return self.review("old", revision)

    def test_revision_and_failed_publication_preserve_previous(self):
        revision = self.saved()
        with self.assertRaisesRegex(ValueError, "stale"):
            c.save(self.root, "task", "old", self.note, "new")
        atomic = c.atomic
        def fail_pointer(path, raw):
            if path.name == "latest.json":
                raise OSError("simulated interrupted publication")
            return atomic(path, raw)
        changed = deepcopy(self.note)
        changed["next"] = ["second action"]
        with patch.object(c, "atomic", fail_pointer), self.assertRaises(OSError):
            c.save(self.root, "task", "old", changed, revision)
        self.assertEqual(c.load(self.root, "task")[1], revision)
        self.assertEqual(c.load(self.root, "task")[0]["note"]["next"], ["verify"])
        self.assertTrue(c.verify(self.root, "task")["ok"])

    def test_owner_paths_and_project_isolation(self):
        revision = self.saved()
        with self.assertRaisesRegex(ValueError, "writer"):
            c.save(self.root, "task", "other", self.note, revision)
        with self.assertRaises(ValueError):
            c.save(self.root, "../escape", "old", self.note, "new")
        with self.assertRaises(ValueError):
            c.save(self.root, "second-task", "old", self.note, "new")
        other = self.root / "other-project"
        other.mkdir()
        self.assertEqual(c.hook({"cwd": str(other), "session_id": "unregistered", "hook_event_name": "SessionStart"}), {})
        self.assertFalse((other / ".dev-continuity").exists())
        with self.assertRaises(FileNotFoundError):
            c.load(other, "task")

    def test_project_relative_sources_survive_foreign_cwd_and_retention(self):
        source = self.root / '原文.txt'
        original = '保留旧决定及未完成事项。'.encode('utf-8')
        source.write_bytes(original)
        anchor = {**c.make_anchor(source, 0, len(original)), 'path': source.name}
        self.note['records'][0]['sources'] = [anchor]
        foreign = self.root / 'elsewhere'
        foreign.mkdir()
        (foreign / source.name).write_bytes(b'wrong project')
        with chdir(foreign):
            self.assertEqual(c.read_source(anchor, self.root), original)
            revision = c.save(self.root, 'task', 'old', self.note, 'new', retain_sources=True)['revision']
            self.assertTrue(c.verify(self.root, 'task')['ok'])
            source.write_bytes(b'new current report')
            self.assertEqual(c.lookup(self.root, 'task', 'boundary', 'records', 0)['source']['text'], original.decode('utf-8'))
            self.assertEqual(c.load(self.root, 'task')[1], revision)

    def test_project_relative_source_never_falls_back_to_unrelated_cwd(self):
        source = self.root / 'request.txt'
        original = source.read_bytes().rstrip(b'\n')
        anchor = {**c.make_anchor(source, 0, len(original)), 'path': source.name}
        foreign = self.root / 'foreign'
        foreign.mkdir()
        (foreign / source.name).write_bytes(original)
        source.write_bytes(b'changed in intended project')
        with chdir(foreign):
            with self.assertRaisesRegex(ValueError, 'source changed'):
                c.read_source(anchor, self.root)
            c.retain_bytes(self.root, anchor['sha256'], original)
            self.assertEqual(c.read_source(anchor, self.root), original)

    def test_relative_escape_and_absolute_legacy_source(self):
        source = self.root / 'request.txt'
        anchor = c.make_anchor(source, 0, 8)
        project = self.root / 'project'
        project.mkdir()
        relative = {**anchor, 'path': '../request.txt'}
        with chdir(project):
            with self.assertRaisesRegex(ValueError, 'source changed'):
                c.read_source(relative, project)
            self.assertEqual(c.read_source(anchor, project), source.read_bytes()[:8])
            self.assertEqual(c.read_source(relative), source.read_bytes()[:8])

    def test_moved_source_candidate_recovers_old_reference_without_rewriting(self):
        source = self.root / 'request.txt'
        original = source.read_bytes().rstrip(b'\n')
        anchor = {**c.make_anchor(source, 0, len(original)), 'path': source.name}
        self.note['records'][0]['sources'] = [anchor]
        with chdir(self.root):
            revision = c.save(self.root, 'task', 'old', self.note, 'new')['revision']
        prefix = '新增进度\n'.encode('utf-8')
        source.write_bytes(prefix + original)
        anchor_file = self.root / 'original-anchor.json'
        anchor_file.write_bytes(c.encode(anchor))
        before = anchor_file.read_bytes()
        command = [sys.executable, '-B', str(Path(c.__file__).resolve()), 'source', '--project', str(self.root),
                   '--input', str(anchor_file), '--candidate', str(source), '--retain']
        failed = subprocess.run(command + ['--candidate-offset', '0'], cwd=self.root.parent, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertFalse((self.root / '.dev-continuity/sources' / (anchor['sha256'] + '.txt')).exists())
        good = subprocess.run(command + ['--candidate-offset', str(len(prefix))], cwd=self.root.parent, capture_output=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        with chdir(self.root.parent):
            self.assertEqual(c.read_source(anchor, self.root), original)
            self.assertTrue(c.verify(self.root, 'task')['ok'])
        self.assertEqual(anchor_file.read_bytes(), before)
        self.assertEqual(c.load(self.root, 'task')[1], revision)

    def test_source_anchor_append_allowed_change_rejected(self):
        source = self.root / "source.jsonl"
        source.write_bytes(b"first\nsecond\n")
        anchor = c.make_anchor(source, 6, 6)
        with source.open("ab") as stream:
            stream.write(b"third\n")
        self.assertEqual(c.read_source(anchor), b"second")
        source.write_bytes(b"first\nSECOND\n")
        with self.assertRaisesRegex(ValueError, "source changed"):
            c.read_source(anchor)
        with self.assertRaises(ValueError):
            c.make_anchor(source, 0, c.MAX_SOURCE + 1)

    def test_file_drift_and_transfer_ownership(self):
        revision = self.saved()
        (self.root / "a.txt").write_text("two", encoding="utf-8")
        self.assertFalse(c.verify(self.root, "task")["ok"])
        with self.assertRaises(ValueError):
            c.transfer(self.root, "task", "old", revision, "prepare")
        (self.root / "a.txt").write_text("one", encoding="utf-8")
        revision = c.transfer(self.root, "task", "old", revision, "prepare")["revision"]
        prompt = (self.root / ".dev-continuity/task/handoff-prompt.md").read_text(encoding="utf-8")
        self.assertIn("不要求用户回复", prompt)
        self.assertIn("直接执行 next", prompt)
        with self.assertRaisesRegex(ValueError, "reserved"):
            c.transfer(self.root, "task", "old", revision, "prepare")
        revision = c.transfer(self.root, "task", "old", revision, "target", "new")["revision"]
        with self.assertRaises(ValueError):
            c.transfer(self.root, "task", "new", revision, "accept")
        revision = c.transfer(self.root, "task", "old", revision, "release")["revision"]
        with self.assertRaises(ValueError):
            c.save(self.root, "task", "old", self.note, revision)
        revision = c.transfer(self.root, "task", "new", revision, "accept")["revision"]
        self.assertEqual(c.load(self.root, "task")[0]["owner"], "new")
        with self.assertRaises(ValueError):
            c.save(self.root, "task", "old", self.note, revision)
        self.assertTrue(c.save(self.root, "task", "new", self.note, revision)["revision"])

    def sample(self, stamp=None, used=85):
        path = self.root / "transcript.jsonl"
        value = {"timestamp": stamp or c.now(), "type": "event_msg", "payload": {"type": "token_count", "info": {
            "last_token_usage": {"total_tokens": used}, "total_token_usage": {"total_tokens": 999999}, "model_context_window": 100}}}
        header = {"type": "session_meta", "payload": {"id": "old", "thread_source": "agent_created_thread"}}
        path.write_text(json.dumps(header) + "\n" + json.dumps(value) + "\n", encoding="utf-8")
        return path

    def test_subagent_hook_cannot_consume_parent_stage_review(self):
        revision = self.saved()
        parent = self.sample(used=10)
        payload = {'cwd': str(self.root), 'session_id': 'old', 'hook_event_name': 'PostToolUse',
                   'transcript_path': str(parent)}
        c.hook(payload)
        revision = c.save(self.root, 'task', 'old', {'batch': {**self.note['batch'], 'id': 'acceptance'}},
                          revision, patch=True)['revision']
        runtime = self.root / '.dev-continuity/task/runtime-old.json'
        state = json.loads(runtime.read_text()); state['checked_at'] = 0
        runtime.write_text(json.dumps(state), encoding='utf-8')
        before = runtime.read_bytes()
        child = self.root / 'child.jsonl'
        child_meta = {'type': 'session_meta', 'payload': {'id': 'child', 'session_id': 'old',
                      'parent_thread_id': 'old', 'thread_source': 'subagent', 'agent_path': '/root/review'}}
        # Forked logs can contain a later copy of the parent's header. Only the first identity applies.
        child.write_text(json.dumps(child_meta) + '\n' + parent.read_text(encoding='utf-8'), encoding='utf-8')
        self.assertEqual(c.hook({**payload, 'transcript_path': str(child)}), {})
        self.assertEqual(runtime.read_bytes(), before)
        result = c.hook(payload)
        self.assertIn('阶段复核', result['hookSpecificOutput']['additionalContext'])
        self.assertEqual(c.load(self.root, 'task')[1], revision)

    def test_hook_rejects_missing_or_unknown_identity_without_parent_changes(self):
        self.saved()
        parent = self.sample(used=10)
        runtime = self.root / '.dev-continuity/task/runtime-old.json'
        before = runtime.read_bytes()
        candidate = self.root / 'unverified.jsonl'
        cases = [None, 'not-json\n', json.dumps({'type': 'session_meta', 'payload': None}) + '\n',
                 json.dumps({'type': 'session_meta', 'payload': {'id': 'different'}}) + '\n',
                 json.dumps({'type': 'session_meta', 'payload': {'id': 'old', 'thread_source': 'subagent'}}) + '\n',
                 json.dumps({'type': 'session_meta', 'payload': {'id': 'old', 'source': 'subagent'}}) + '\n',
                 json.dumps({'type': 'session_meta', 'payload': {'id': 'old', 'source': {'subagent': {'parent_thread_id': 'old'}}}}) + '\n',
                 json.dumps({'type': 'session_meta', 'payload': {'id': 'child', 'agent_path': '/root/review'}}) + '\n']
        for index, header in enumerate(cases):
            with self.subTest(identity=index):
                if header is not None:
                    candidate.write_text(header + parent.read_text(encoding='utf-8'), encoding='utf-8')
                self.assertEqual(c.hook({'cwd': str(self.root), 'session_id': 'old',
                    'hook_event_name': 'SessionStart', 'transcript_path': str(candidate) if header is not None else None}), {})
                self.assertEqual(runtime.read_bytes(), before)
        self.assertFalse(list((self.root / '.dev-continuity/task/events').glob('*.json')))

    def test_task_usage_rejects_legacy_subagent_runtime_path(self):
        self.saved()
        parent = self.sample()
        child = self.root / 'child.jsonl'
        child.write_text(json.dumps({'type': 'session_meta', 'payload': {
            'id': 'child', 'session_id': 'old', 'thread_source': 'subagent'}}) + '\n' +
            parent.read_text(encoding='utf-8'), encoding='utf-8')
        runtime = self.root / '.dev-continuity/task/runtime-old.json'
        runtime.write_text(json.dumps({'transcript': {'path': str(child)}}), encoding='utf-8')
        before = runtime.read_bytes()
        result = c.task_usage(self.root, 'task', 'old')
        self.assertEqual(result['status'], 'unknown')
        self.assertNotIn('remaining_percent_estimate', result)
        self.assertEqual(runtime.read_bytes(), before)  # Reading cannot rewrite old evidence.

    def test_usage_ignores_cumulative_and_rejects_stale_missing(self):
        path = self.sample()
        self.assertEqual(c.usage(path)["remaining_percent_estimate"], 15)
        self.assertEqual(c.usage(path, 90)["capacity"], 90)
        self.assertEqual(c.usage(None)["status"], "unknown")
        self.sample((datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat())
        self.assertEqual(c.usage(path)["status"], "unknown")
        path.write_bytes(b"x" * (c.TAIL + 5))
        self.assertEqual(c.usage(path)["status"], "unknown")

    def test_hooks_short_recovery_throttle_and_machine_receipt(self):
        revision = self.saved()
        transcript = self.sample()
        payload = {"cwd": str(self.root), "session_id": "old", "hook_event_name": "PostToolUse", "transcript_path": str(transcript)}
        result = c.hook(payload)
        self.assertIn("15.0%", result["hookSpecificOutput"]["additionalContext"])
        self.assertIn("不单独触发", result["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(c.hook(payload), {})
        payload["hook_event_name"] = "PreCompact"
        self.assertEqual(c.hook(payload), {})
        receipts = list((self.root / ".dev-continuity/task/events").glob("*.json"))
        self.assertEqual(len(receipts), 1)
        self.assertEqual(json.loads(receipts[0].read_text())["revision"], revision)
        payload["hook_event_name"] = "SessionStart"
        payload["source"] = "compact"
        self.assertIn("latest.json", c.hook(payload)["hookSpecificOutput"]["additionalContext"])
        self.assertIn("恢复后继续", c.hook(payload)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(c.load(self.root, "task")[1], revision)

    def test_lock_and_corrupt_checkpoint_fail_closed(self):
        revision = self.saved()
        _, directory = c.store(self.root, "task")
        with c.lock(directory), self.assertRaises(FileExistsError):
            c.save(self.root, "task", "old", self.note, revision)
        (directory / "checkpoints" / (revision + ".json")).write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            c.load(self.root, "task")

    def test_unknown_operations_and_secret_guard(self):
        self.note["operations"] = [{"id": "payment", "state": "STARTED_UNKNOWN", "receipt": "unknown", "retry": "query before retry"}]
        self.saved()
        self.note["operations"][0]["state"] = "maybe"
        with self.assertRaises(ValueError):
            c.validate_note(self.note)

    def test_cancel_requires_evidence_and_preserves_reservation(self):
        revision = self.saved()
        result = c.transfer(self.root, "task", "old", revision, "prepare")
        revision = result["revision"]
        request = result["handoff"]["request_id"]
        with self.assertRaises(ValueError):
            c.transfer(self.root, "task", "old", revision, "cancel")
        (self.root / "failure.txt").write_text("creation failed with definitive response", encoding="utf-8")
        result = c.transfer(self.root, "task", "old", revision, "cancel", cancel_receipt="failure.txt")
        self.assertEqual(result["handoff"]["request_id"], request)
        self.assertEqual(result["handoff"]["phase"], "CANCELLED")
        self.assertTrue(c.save(self.root, "task", "old", self.note, result["revision"])["revision"])
        self.note["operations"] = []
        self.note["decisions"] = ["sk-" + "x" * 30]
        with self.assertRaises(ValueError):
            c.validate_note(self.note)

    def test_review_coverage_sources_and_dependency_invalidation(self):
        legacy = deepcopy(self.note)
        legacy.pop("records")
        revision = c.save(self.root, "task", "old", legacy, "new")["revision"]
        self.assertTrue(c.verify(self.root, "task")["ok"])
        self.assertFalse(c.verify(self.root, "task")["handoff_ready"])
        with self.assertRaisesRegex(ValueError, "review"):
            c.transfer(self.root, "task", "old", revision, "prepare")
        revision = c.save(self.root, "task", "old", {"records": self.note["records"]}, revision, patch=True)["revision"]
        self.assertFalse(c.verify(self.root, "task")["review_current"])
        revision = self.review("old", revision)
        self.assertTrue(c.verify(self.root, "task")["handoff_ready"])
        revision = c.save(self.root, "task", "old", {"next": ["a different action"]}, revision, patch=True)["revision"]
        self.assertFalse(c.verify(self.root, "task")["review_current"])
        evidence = self.record("tested-version", "Code tested; real device unverified.", kind="validation", basis="file",
                               depends_on={"a.txt": c.file_hash(self.root, "a.txt")})
        revision = c.save(self.root, "task", "old", {"records": [evidence]}, revision, patch=True)["revision"]
        revision = self.review("old", revision)
        (self.root / "a.txt").write_text("changed", encoding="utf-8")
        # Refreshing general file fingerprints must not silently refresh historical validation.
        c.save(self.root, "task", "old", {}, revision, patch=True)
        self.assertIn("dependency_changed", c.recall(self.root, "task", "tested-version")["records"][0]["source_issues"])
        self.assertFalse(c.verify(self.root, "task")["handoff_ready"])
        (self.root / "request.txt").unlink()
        self.assertIn("source_unavailable_or_changed", c.recall(self.root, "task", "boundary")["records"][0]["source_issues"])
        self.assertIn("source_unavailable_or_changed", c.lookup(self.root, "task", "boundary", "records")["source_issues"])

    def test_corrections_archive_paging_and_no_resurrection(self):
        revision = self.saved()
        correction = self.record("boundary-2", "Preserve dirty work; investigate receipts first.",
                                 reason="User clarification", supersedes=["boundary"], critical=False)
        revision = c.save(self.root, "task", "old", {"records": [correction]}, revision, patch=True)["revision"]
        current = c.recall(self.root, "task")
        self.assertEqual([r["id"] for r in current["records"]], ["boundary-2"])
        self.assertTrue(current["records"][0]["critical"])
        self.assertEqual(len(c.recall(self.root, "task", history=True)["records"]), 2)
        revision = c.save(self.root, "task", "old", {}, revision, patch=True, archive_superseded=True)["revision"]
        archived_revision = c.recall(self.root, "task")["archive_head"]
        self.assertTrue(c.recall(self.root, "task", history=True, revision=archived_revision)["historical_view"])
        self.assertEqual(len(c.recall(self.root, "task", history=True, revision=archived_revision)["records"]), 2)
        history = c.recall(self.root, "task", history=True, query="paid calls", revision=revision, detail=False)
        self.assertEqual([r["id"] for r in history["records"]], ["boundary"])
        self.assertTrue(history["records"][0]["historical"])
        self.assertEqual(history["remaining_critical_ids"], [])
        self.assertFalse(history["execution_authorized"])
        with self.assertRaisesRegex(ValueError, "cannot be reused"):
            c.save(self.root, "task", "old", {"records": self.note["records"]}, revision, patch=True)
        many = [self.record("extra-" + str(n), "Other required constraint " + str(n)) for n in range(10)]
        revision = c.save(self.root, "task", "old", {"records": many}, revision, patch=True)["revision"]
        page = c.recall(self.root, "task")
        self.assertEqual(len(page["records"]), 8)
        self.assertEqual(len(page["unread_critical_ids"]), 3)
        self.assertEqual(len(c.recall(self.root, "task", offset=page["next_offset"])["records"]), 3)
        changed = deepcopy(page["records"][0])
        changed.pop("source_issues")
        changed["text"] = "erase original meaning"
        with self.assertRaisesRegex(ValueError, "immutable"):
            c.save(self.root, "task", "old", {"records": [changed]}, revision, patch=True)

    def test_five_transfers_retain_critical_facts_and_unknown_operations(self):
        self.note["records"].append(self.record("acceptance", "Code checked; real device NOT tested.", kind="validation", basis="file"))
        self.note["operations"] = [{"id": "provider-call", "state": "STARTED_UNKNOWN", "receipt": "no definitive receipt", "retry": "query first; do not replay"}]
        revision = self.saved()
        owner = "old"
        for n in range(5):
            self.runtime(owner)
            revision = c.transfer(self.root, "task", owner, revision, "prepare")["revision"]
            successor = "successor-" + str(n)
            revision = c.transfer(self.root, "task", owner, revision, "target", successor)["revision"]
            revision = c.transfer(self.root, "task", owner, revision, "release")["revision"]
            self.runtime(successor)
            revision = c.transfer(self.root, "task", successor, revision, "accept")["revision"]
            owner = successor
            # Fresh process reads only the saved entrypoint, not this test's in-memory note.
            run = subprocess.run([sys.executable, str(Path(c.__file__)), "recall", "--project", str(self.root), "--task", "task"],
                                 capture_output=True, text=True, encoding="utf-8", check=True)
            recovered = json.loads(run.stdout)
            self.assertEqual({r["id"] for r in recovered["records"]}, {"boundary", "acceptance"})
            self.assertEqual(next(r["text"] for r in recovered["records"] if r["id"] == "acceptance"), "Code checked; real device NOT tested.")
            self.assertEqual(recovered["current"]["operations"][0]["state"], "STARTED_UNKNOWN")
            revision = c.save(self.root, "task", owner, {"next": ["query receipt, pass " + str(n)], "records": [], "operations": []}, revision, patch=True)["revision"]
            revision = self.review(owner, revision)
        with self.assertRaisesRegex(ValueError, "unknown"):
            c.save(self.root, "task", owner, {"operations": [{"id": "provider-call", "state": "NOT_STARTED", "receipt": "none", "retry": "retry"}]}, revision, patch=True)

    def test_missing_sources_inference_and_completed_operation_guards(self):
        revision = self.saved()
        ungrounded = self.record("no-source", "Unverified assertion", sources=[], state="unverified")
        revision = c.save(self.root, "task", "old", {"records": [ungrounded]}, revision, patch=True)["revision"]
        self.assertFalse(c.verify(self.root, "task")["handoff_ready"])
        with self.assertRaisesRegex(ValueError, "inference"):
            c.save(self.root, "task", "old", {"records": [self.record("guess", "A guess", basis="inference")]}, revision, patch=True)
        done = {"id": "once", "state": "SUCCEEDED", "receipt": "receipt.txt", "retry": "never"}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            c.save(self.root, "task", "old", {"operations": [done, done]}, revision, patch=True)
        revision = c.save(self.root, "task", "old", {"operations": [done]}, revision, patch=True)["revision"]
        with self.assertRaisesRegex(ValueError, "cannot be reset"):
            c.save(self.root, "task", "old", {"operations": [{**done, "state": "FAILED"}]}, revision, patch=True)

    def test_existing_legacy_transfer_can_finish_without_fabricating_review(self):
        note = deepcopy(self.note)
        note.pop("records")
        c.save(self.root, "task", "old", note, "new")
        value, _ = c.load(self.root, "task")
        # Persist the exact handoff shape written by 1.1 before an upgrade.
        value["version"] = 1
        value["handoff"] = {"phase": "TARGET_RECORDED", "request_id": "legacy-request", "from": "old", "successor": "new"}
        _, directory = c.store(self.root, "task")
        revision = c.publish(directory, value)
        revision = c.transfer(self.root, "task", "old", revision, "release")["revision"]
        c.transfer(self.root, "task", "new", revision, "accept")
        current, _ = c.load(self.root, "task")
        self.assertEqual(current["owner"], "new")
        self.assertNotIn("memory_review", current["note"])
        self.assertFalse(c.verify(self.root, "task")["handoff_ready"])

    def test_status_replacement_removes_obsolete_next_step(self):
        revision = self.saved()
        before = self.record("local", "Local checks passed; not deployed.", kind="validation", basis="file", status_key="deployment")
        revision = c.save(self.root, "task", "old", {"records": [before]}, revision, patch=True)["revision"]
        after = self.record("deployed", "Deployed; real device remains unverified.", kind="validation", basis="runtime",
                            status_key="deployment", reason="Deployment receipt arrived")
        revision = c.save(self.root, "task", "old", {"records": [after]}, revision, patch=True, archive_superseded=True)["revision"]
        rows = c.recall(self.root, "task")["records"]
        self.assertEqual({r["id"] for r in rows}, {"boundary", "deployed"})
        old = c.recall(self.root, "task", history=True, revision=c.load(self.root, "task")[0]["note"]["archive_head"])
        self.assertIn("local", {r["id"] for r in old["records"]})
        self.assertEqual(next(r for r in old["records"] if r["id"] == "local")["superseded_by"], "deployed")

    def test_archive_retirement_preserves_unknowns_and_replay_guards(self):
        self.note["records"].append(self.record("release", "This exact release completed.", kind="operation", basis="runtime"))
        done = {"id": "once", "state": "SUCCEEDED", "receipt": "request.txt", "retry": "never replay"}
        unknown = {"id": "pending", "state": "STARTED_UNKNOWN", "receipt": "unknown", "retry": "query first"}
        self.note["operations"] = [done, unknown]
        revision = self.saved()
        delta = {"retire_records": [{"id": "release", "reason": "Completed release is historical evidence", "operation_id": "once"}]}
        preview = c.save(self.root, "task", "old", delta, revision, patch=True, archive_superseded=True, archive_completed=True, dry_run=True)
        self.assertEqual(c.load(self.root, "task")[1], revision)

        revision = c.save(self.root, "task", "old", delta, revision, patch=True, archive_superseded=True, archive_completed=True)["revision"]
        self.assertEqual(c.load(self.root, "task")[0]["note"]["operations"], [unknown])
        self.assertEqual(c.operation(self.root, "task", "once")["operation"], done)
        self.assertTrue(c.operation(self.root, "task", "once")["historical"])
        retired = c.lookup(self.root, "task", "release", "records")
        self.assertTrue(retired["historical"])
        self.assertEqual(retired["record"]["retired"]["operation_id"], "once")
        self.assertFalse(c.operation(self.root, "task", "missing")["execution_authorized"])
        with self.assertRaisesRegex(ValueError, "immutable"):
            c.save(self.root, "task", "old", {"operations": [{**done, "state": "NOT_STARTED"}]}, revision, patch=True)
        with self.assertRaisesRegex(ValueError, "unknown"):
            c.save(self.root, "task", "old", {"operations": [{**unknown, "state": "NOT_STARTED"}]}, revision, patch=True)
        with self.assertRaisesRegex(ValueError, "cannot be reused"):
            c.save(self.root, "task", "old", {"records": [self.note["records"][-1]]}, revision, patch=True)
        with self.assertRaisesRegex(ValueError, "managed"):
            c.save(self.root, "task", "old", {"archive_head": None}, revision, patch=True)
        with self.assertRaisesRegex(ValueError, "preserve requirements"):
            c.save(self.root, "task", "old", {"retire_records": [{"id": "boundary", "reason": "save space"}]}, revision, patch=True)
        self.assertLess(preview["capacity"]["note_bytes"], c.MAX_NOTE)

    def test_current_id_lookup_does_not_load_unrelated_archives(self):
        self.saved()
        def unavailable(*args):
            raise ValueError("archive damaged")
            yield  # A failing iterator proves the current match stops before archive reads.
        with patch.object(c, "archived_notes", unavailable):
            result = c.lookup(self.root, "task", "boundary", "records")
            self.assertTrue(result["found"])
            self.assertFalse(result["execution_authorized"])
            with self.assertRaisesRegex(ValueError, "archive damaged"):
                c.lookup(self.root, "task", "missing", "records")

    def test_closed_failure_archive_preserves_receipt_and_blocks_replay(self):
        failed = {"id": "failed-release", "state": "FAILED", "receipt": "request.txt", "retry": "query receipt; a new attempt needs a new ID"}
        unknown = {"id": "unknown", "state": "STARTED_UNKNOWN", "receipt": "unknown", "retry": "query first"}
        self.note["operations"] = [failed, unknown]
        revision = self.saved()
        value, _ = c.load(self.root, "task")
        value["version"] = 6  # Existing 1.7 checkpoints can adopt the new archival path.
        original_records = deepcopy(value["note"]["records"])
        _, directory = c.store(self.root, "task")
        revision = c.publish(directory, value)
        delta = {"retire_operations": [{"id": failed["id"], "reason": "Receipt confirms the failed attempt ended; later candidate succeeded."}]}
        preview = c.save(self.root, "task", "old", delta, revision, patch=True, dry_run=True)
        self.assertEqual(preview["retired_operations"], 1)
        self.assertEqual(c.load(self.root, "task")[1], revision)
        atomic = c.atomic
        def interrupted(path, raw):
            if path.name == "latest.json":
                raise OSError("interrupted publication")
            atomic(path, raw)
        with patch.object(c, "atomic", interrupted), self.assertRaises(OSError):
            c.save(self.root, "task", "old", delta, revision, patch=True)
        self.assertEqual(c.load(self.root, "task")[1], revision)
        self.assertFalse(c.operation(self.root, "task", failed["id"])["historical"])
        revision = c.save(self.root, "task", "old", delta, revision, patch=True)["revision"]
        value, _ = c.load(self.root, "task")
        self.assertEqual(value["version"], 7)
        self.assertEqual(value["note"]["operations"], [unknown])
        self.assertEqual(value["note"]["records"], original_records)
        self.assertFalse(c.verify(self.root, "task")["semantic_review_current"])
        result = c.operation(self.root, "task", failed["id"])
        self.assertTrue(result["historical"])
        self.assertFalse(result["execution_authorized"])
        self.assertEqual(result["receipt_issues"], [])
        self.assertEqual({k: v for k, v in result["operation"].items() if k != "retired"}, failed)
        with self.assertRaisesRegex(ValueError, "immutable"):
            c.save(self.root, "task", "old", {"operations": [{**failed, "state": "NOT_STARTED"}]}, revision, patch=True)
        revision = c.save(self.root, "task", "old", {"operations": [result["operation"]]}, revision, patch=True)["revision"]
        self.assertEqual(c.load(self.root, "task")[0]["note"]["operations"], [unknown])
        (self.root / "request.txt").write_text("changed receipt", encoding="utf8")
        self.assertEqual(c.operation(self.root, "task", failed["id"])["receipt_issues"], ["changed_or_unavailable"])

    def test_failure_retirement_cannot_hide_pending_or_newly_reclassified_work(self):
        operations = [{"id": state.lower(), "state": state, "receipt": "request.txt", "retry": "query before any attempt"}
                      for state in ("NOT_STARTED", "STARTED_UNKNOWN", "FAILED", "SUCCEEDED")]
        self.note["operations"] = operations
        revision = self.saved()
        def retire(key):
            return {"retire_operations": [{"id": key, "reason": "Closed after receipt review"}]}
        for key in ("not_started", "started_unknown", "succeeded", "missing"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "previously FAILED"):
                c.save(self.root, "task", "old", retire(key), revision, patch=True)
        changed = {**operations[1], "state": "FAILED"}
        with self.assertRaisesRegex(ValueError, "previously FAILED"):
            c.save(self.root, "task", "old", {**retire(changed["id"]), "operations": [changed]}, revision, patch=True)
        with self.assertRaisesRegex(ValueError, "managed"):
            c.save(self.root, "task", "old", {"operations": [{**operations[2], "retired": {"reason": "hide"}}]}, revision, patch=True)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            c.save(self.root, "task", "old", {"retire_operations": retire('failed')['retire_operations'] * 2}, revision, patch=True)
        with self.assertRaisesRegex(ValueError, "possible secret"):
            c.save(self.root, "task", "old", {"retire_operations": [{"id": "failed", "reason": 'sk-' + 'a' * 24}]}, revision, patch=True)
        (self.root / "request.txt").unlink()
        with self.assertRaises(ValueError):
            c.save(self.root, "task", "old", retire("failed"), revision, patch=True)
        self.assertEqual(c.load(self.root, "task")[1], revision)

    def test_record_original_slice_is_opt_in_and_retained(self):
        revision = c.save(self.root, 'task', 'old', self.note, 'new', retain_sources=True)['revision']
        original = (self.root / 'request.txt').read_bytes()
        (self.root / 'request.txt').write_text('New unrelated version.', encoding='utf8')
        self.assertNotIn('source', c.lookup(self.root, 'task', 'boundary', 'records'))
        run = subprocess.run([sys.executable, str(Path(c.__file__)), 'record', '--project', str(self.root),
                              '--task', 'task', '--id', 'boundary', '--source-index', '0'], capture_output=True, check=True)
        result = json.loads(run.stdout)
        self.assertEqual(result['source']['text'], original.decode('utf8'))
        self.assertFalse(result['execution_authorized'])
        self.assertEqual(c.load(self.root, 'task')[1], revision)
        with self.assertRaisesRegex(ValueError, 'out of range'):
            c.lookup(self.root, 'task', 'boundary', 'records', 1)

    def test_archive_crash_corruption_and_constant_size_head(self):
        revision = self.saved()
        revisions = []
        for i in range(12):
            op = {"id": "done-" + str(i), "state": "SUCCEEDED", "receipt": "receipt.txt", "retry": "never replay"}
            revision = c.save(self.root, "task", "old", {"operations": [op]}, revision, patch=True, archive_completed=True)["revision"]
            value, _ = c.load(self.root, "task")
            revisions.append(value["note"]["archive_head"])
            self.assertEqual(value["note"]["operations"], [])
            self.assertNotIn("record_archives", value["note"])
        self.assertTrue(c.operation(self.root, "task", "done-0")["found"])
        atomic = c.atomic
        def fail_pointer(path, raw):
            if path.name == "latest.json":
                raise OSError("interrupted hot publication")
            atomic(path, raw)
        with patch.object(c, "atomic", fail_pointer), self.assertRaises(OSError):
            c.save(self.root, "task", "old", {"operations": [{**op, "id": "new-done"}]}, revision, patch=True, archive_completed=True)
        self.assertEqual(c.load(self.root, "task")[1], revision)
        _, directory = c.store(self.root, "task")
        (directory / "checkpoints" / (revisions[0] + ".json")).write_bytes(b"{}")
        self.assertFalse(c.verify(self.root, "task")["ok"])
        with self.assertRaises(ValueError):
            c.operation(self.root, "task", "unseen")

    def test_brief_utf8_paging_and_capacity_diagnostics(self):
        self.note["goal"] = "继续已授权工作"
        self.note["decisions"] = ["Keep queued delivery: the earlier synchronous attempt timed out; see decision-1."]
        self.note["evidence"] = ["Local retry check passed; provider delivery remains unverified."]
        self.note["records"].extend(self.record("extra-" + str(i), "Important fact " + str(i)) for i in range(10))
        revision = self.saved()
        first = c.recall(self.root, "task", detail=False)
        last = c.recall(self.root, "task", offset=first["next_offset"], revision=revision, detail=False)
        self.assertEqual(last["remaining_critical_ids"], [])
        self.assertNotIn("unread_critical_ids", last)
        self.assertNotIn("sources", first["records"][0])
        self.assertEqual(first["current"]["decisions"], self.note["decisions"])
        self.assertEqual(first["current"]["evidence"], self.note["evidence"])
        self.assertNotIn("current", last)
        self.assertIn("sources", c.recall(self.root, "task", detail=True)["records"][0])
        run = subprocess.run([sys.executable, str(Path(c.__file__)), "recall", "--project", str(self.root), "--task", "task"],
                             capture_output=True, check=True, env={**os.environ, "PYTHONIOENCODING": "gbk"})
        self.assertIn("继续已授权工作", run.stdout.decode("utf-8"))
        self.assertEqual(json.loads(run.stdout)["current"]["decisions"], self.note["decisions"])
        with self.assertRaisesRegex(ValueError, "field_bytes"):
            c.save(self.root, "task", "old", {"next": ["x" * c.MAX_NOTE]}, revision, patch=True)
        self.assertEqual(c.load(self.root, "task")[1], revision)

    def test_full_scope_reference_survives_handoff_and_detects_plan_change(self):
        plan = self.root / "requirements.txt"
        plan.write_text("R1: login; R2: offline retry remains pending.\n", encoding="utf8")
        self.note["goal"] = "Deliver R1 and R2; authoritative scope: requirements.txt"
        self.note["batch"]["scope"] = "R1 only; R2 remains in requirements.txt"
        self.note["progress"] = {"done": ["R1"], "active": "R2", "remaining": ["R2"]}
        self.note["records"].append(self.record("full-scope", "R1 and R2 remain required; requirements.txt",
            kind="requirement", scope="requirements", sources=[c.make_anchor(plan, 0, plan.stat().st_size)],
            depends_on={"requirements.txt": c.file_hash(self.root, "requirements.txt")}))
        revision = c.save(self.root, "task", "old", self.note, "new", retain_sources=True)["revision"]
        revision = self.review("old", revision)
        for action in ("prepare", "target", "release", "accept"):
            result = c.transfer(self.root, "task", "new" if action == "accept" else "old", revision, action, successor="new")
            revision = result["revision"]
        restored = c.recall(self.root, "task", detail=False)["current"]
        self.assertEqual(restored["goal"], self.note["goal"])
        self.assertEqual(restored["progress"]["remaining"], ["R2"])
        self.assertFalse(restored["completed"])
        plan.write_text("R1: login; R2: offline retry; R3: export.\n", encoding="utf8")
        check = c.verify(self.root, "task")
        self.assertFalse(check["ok"])
        self.assertFalse(check["new_handoff_ready"])
        # Retained old text is available, but cannot establish the current scope.
        self.assertIn("R2", c.read_source(self.note["records"][-1]["sources"][0], self.root).decode("utf8"))
        with self.assertRaises(ValueError):
            c.transfer(self.root, "task", "new", revision, "prepare")

    def test_legacy_archive_migration_and_unknown_retirement_rejected(self):
        self.note["record_archives"] = []
        self.note["operations"] = [{"id": "pending", "state": "STARTED_UNKNOWN", "receipt": "unknown", "retry": "query first"}]
        self.note["records"].append(self.record("pending-record", "Provider status remains unknown", kind="operation", basis="runtime"))
        revision = self.saved()
        value, _ = c.load(self.root, "task")
        value["note"]["record_archives"] = [revision]
        _, directory = c.store(self.root, "task")
        revision = c.publish(directory, value)
        with self.assertRaisesRegex(ValueError, "succeeded ledger"):
            c.save(self.root, "task", "old", {"retire_records": [{"id": "pending-record", "reason": "not settled", "operation_id": "pending"}]}, revision, patch=True)
        done = {"id": "done", "state": "SUCCEEDED", "receipt": "receipt.txt", "retry": "never"}
        c.save(self.root, "task", "old", {"operations": [done]}, revision, patch=True, archive_completed=True)
        value, _ = c.load(self.root, "task")
        self.assertNotIn("record_archives", value["note"])
        self.assertTrue(value["note"]["archive_head"])
        self.assertEqual(c.operation(self.root, "task", "pending")["operation"]["state"], "STARTED_UNKNOWN")


    def test_batch_settings_and_capacity_are_preserved_at_handoff(self):
        self.note['records'].append(self.record('settings', 'User chose high reasoning.', kind='requirement'))
        self.note['continuation_settings'] = {'thinking': 'high', 'source_record': 'settings'}
        revision = self.saved()
        result = c.transfer(self.root, 'task', 'old', revision, 'prepare')
        self.assertEqual(result['continuation_settings'], {'model': 'example-model', 'thinking': 'high'})
        prompt = (self.root/'.dev-continuity/task/handoff-prompt.md').read_text(encoding='utf-8')
        self.assertIn('fix-one', prompt)
        self.assertIn('"thinking": "high"', prompt)
        self.assertIn('"model": "example-model"', prompt)
        self.assertIn('不重复新任务模型预检', prompt)
        # New reservations require a finite batch even when old-format memory can be read.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root/'a.txt').write_text('one')
            legacy = deepcopy(self.note)
            legacy.pop('batch')
            rev = c.save(root,'legacy','owner',legacy,'new')['revision']
            check = c.verify(root,'legacy')
            rev = c.save(root,'legacy','owner',{'memory_review':{'basis_sha256':check['memory_basis_sha256'],'critical_ids':check['critical_ids']}},rev,patch=True)['revision']
            with self.assertRaisesRegex(ValueError,'finite'):
                c.transfer(root,'legacy','owner',rev,'prepare')
        bad = deepcopy(self.note)
        bad['continuation_settings']['source_record'] = 'missing'
        with self.assertRaisesRegex(ValueError,'user source'):
            c.validate_note(bad)

    def test_capacity_warning_requires_resolution_before_new_handoff(self):
        self.note['evidence'] = ['x'*39500]
        revision = self.saved()
        self.assertTrue(c.verify(self.root,'task')['advisory'])
        with self.assertRaisesRegex(ValueError,'consolidate'):
            c.transfer(self.root,'task','old',revision,'prepare')
        check = c.verify(self.root,'task')
        revision = c.save(self.root,'task','old',{'memory_review':{
            'basis_sha256':check['memory_basis_sha256'],'critical_ids':check['critical_ids'],
            'checked_sections':c.REVIEW_SECTIONS,'continuation':self.decision(),
            'capacity_reason':'Essential active incident evidence; no settled facts remain to archive.'}},revision,patch=True)['revision']
        self.assertEqual(c.transfer(self.root,'task','old',revision,'prepare')['handoff']['phase'],'REQUESTED')

    def test_full_save_preserves_settings_and_reset_requires_new_user_basis(self):
        self.note['records'].append(self.record('settings', 'User chose high reasoning.', kind='requirement'))
        self.note['continuation_settings'] = {'thinking': 'high', 'source_record': 'settings'}
        revision = self.saved()
        legacy = deepcopy(self.note)
        legacy.pop('batch')
        legacy.pop('continuation_settings')
        revision = c.save(self.root, 'task', 'old', legacy, revision)['revision']
        current = c.recall(self.root, 'task')['current']
        self.assertEqual(current['continuation_settings'], self.note['continuation_settings'])
        self.assertEqual(current['batch'], self.note['batch'])
        with self.assertRaisesRegex(ValueError, 'new user source'):
            c.save(self.root, 'task', 'old', {'continuation_settings': {'source_record': 'settings'}}, revision, patch=True)
        reset = self.record('settings-reset', 'User explicitly restored default settings.', kind='requirement', supersedes=['settings'], reason='User changed preference')
        c.save(self.root, 'task', 'old', {'records': [reset], 'continuation_settings': {'source_record': 'settings-reset'}}, revision, patch=True)
        self.assertEqual(c.verify(self.root, 'task')['continuation_settings'], {})

    def test_retained_slices_survive_mutation_and_history_audit_detects_missing(self):
        revision = c.save(self.root,'task','old',self.note,'new',retain_sources=True)['revision']
        source = self.root/'request.txt'
        anchor = self.note['records'][0]['sources'][0]
        original = source.read_bytes()
        source.write_bytes(b'new unrelated content')
        self.assertEqual(c.read_source(anchor,self.root),original)
        with self.assertRaisesRegex(ValueError,'source changed'):
            c.read_source(anchor)
        self.assertTrue(c.verify(self.root,'task')['ok'])
        retained = self.root/'.dev-continuity/sources'/f"{anchor['sha256']}.txt"
        retained.write_bytes(b'tampered')
        self.assertFalse(c.verify(self.root,'task')['ok'])
        with self.assertRaisesRegex(ValueError,'source changed'):
            c.read_source(anchor,self.root)
        retained.write_bytes(original)
        correction = self.record('boundary-new','Same constraint with corrected detail.',supersedes=['boundary'],reason='User correction')
        revision = c.save(self.root,'task','old',{'records':[correction]},revision,patch=True,archive_superseded=True,retain_sources=True)['revision']
        retained.unlink()
        self.assertTrue(c.verify(self.root,'task')['ok'])
        self.assertFalse(c.verify(self.root,'task',history=True)['history']['ok'])
        run = subprocess.run([sys.executable, str(Path(c.__file__)), 'verify', '--project', str(self.root), '--task', 'task', '--history'], capture_output=True)
        self.assertEqual(run.returncode, 1)
        self.assertFalse(json.loads(run.stdout)['history']['ok'])
        self.assertFalse(c.lookup(self.root,'task','boundary','records')['execution_authorized'])

    def test_retention_is_dry_run_safe_and_rejects_secret_sources(self):
        c.save(self.root,'task','old',self.note,'new',dry_run=True,retain_sources=True)
        self.assertFalse((self.root/'.dev-continuity/sources').exists())
        secret = self.root/'.env'
        secret.write_bytes(b'not-a-real-secret')
        self.note['records'][0]['sources']=[c.make_anchor(secret,0,secret.stat().st_size)]
        with self.assertRaisesRegex(ValueError,'secret files'):
            c.save(self.root,'task','old',self.note,'new',retain_sources=True)
        self.assertFalse((self.root/'.dev-continuity/task/latest.json').exists())

    def test_thirty_updates_bound_current_memory_and_preserve_history(self):
        self.note['operations']=[{'id':'unknown','state':'STARTED_UNKNOWN','receipt':'query only','retry':'never replay'}]
        revision = self.saved()
        sizes=[]
        for n in range(30):
            row=self.record('status-'+str(n),'Version '+str(n)+' checked; device pending.',kind='validation',basis='file',status_key='current',reason='New version replaces prior validation')
            revision=c.save(self.root,'task','old',{'records':[row]},revision,patch=True,archive_superseded=True,retain_sources=True)['revision']
            sizes.append(c.verify(self.root,'task')['capacity']['note_bytes'])
        self.assertLess(max(sizes)-min(sizes),600)
        self.assertEqual(len(c.recall(self.root,'task')['records']),2)
        self.assertEqual(c.operation(self.root,'task','unknown')['operation']['state'],'STARTED_UNKNOWN')
        self.assertTrue(c.lookup(self.root,'task','status-0','records')['historical'])
        self.assertEqual(c.lookup(self.root,'task','boundary','records')['record']['text'],self.note['records'][0]['text'])
        self.assertTrue(c.verify(self.root,'task',history=True)['history']['ok'])

    def test_cost_deduplicates_counters_and_excludes_inherited_history(self):
        p=self.root/'usage.jsonl'
        rows=[]
        for count in [110,110,120]:
            rows.append({'type':'event_msg','payload':{'type':'token_count','info':{
                'total_token_usage':{'input_tokens':count,'cached_input_tokens':count-10,'output_tokens':0,'total_tokens':count},
                'last_token_usage':{'input_tokens':10,'cached_input_tokens':8,'output_tokens':0,'total_tokens':10}}}})
        p.write_text('\n'.join(json.dumps(x) for x in rows),encoding='utf-8')
        result=c.cost(p)
        self.assertEqual(result['usage']['total_tokens'],20)
        self.assertEqual(result['usage_advances'],2)
        self.assertEqual(result['uncached_input_tokens'],2)

    def test_usage_dip_does_not_repeat_warning_until_compaction(self):
        self.saved()
        payload={'cwd':str(self.root),'session_id':'old','hook_event_name':'PostToolUse','transcript_path':str(self.sample(used=85))}
        self.assertTrue(c.hook(payload))
        runtime=self.root/'.dev-continuity/task/runtime-old.json'
        for used in [65,85]:
            self.sample(used=used)
            value=json.loads(runtime.read_text());value['checked_at']=0;runtime.write_text(json.dumps(value))
            self.assertEqual(c.hook(payload),{})
        self.assertTrue(c.hook({**payload,'hook_event_name':'SessionStart','source':'compact'}))

    def test_image_payload_does_not_hide_fresh_usage_and_scan_is_bounded(self):
        path = self.sample()
        with path.open('ab') as stream:
            stream.write(json.dumps({'type':'response_item','payload':{'image':'x' * (3 * 1024 * 1024)}}).encode() + b'\n')
        self.assertEqual(c.usage(path)['used'], 85)
        self.assertGreater(c.usage(path)['scanned_bytes'], c.TAIL)
        with path.open('ab') as stream:
            stream.write(b'x' * c.MAX_USAGE_SCAN)
        result = c.usage(path)
        self.assertEqual(result['reason'], 'scan_limit')
        self.assertLessEqual(result['scanned_bytes'], c.MAX_USAGE_SCAN)
        self.assertNotIn('remaining_percent_estimate', result)
        self.sample((datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat())
        self.assertEqual(c.usage(path)['reason'], 'stale_or_future_sample')

    def test_usage_resolves_current_segment_and_unknown_warning_is_deduplicated(self):
        self.saved()
        first = self.sample()
        payload = {'cwd':str(self.root),'session_id':'old','hook_event_name':'PostToolUse','transcript_path':str(first)}
        c.hook(payload)
        second = self.root / 'new-segment.jsonl'
        second.write_bytes(first.read_bytes())
        first.unlink()
        c.hook({**payload,'hook_event_name':'SessionStart','transcript_path':str(second)})
        self.assertEqual(c.task_usage(self.root,'task','old')['used'],85)
        with self.assertRaisesRegex(ValueError,'owner'):
            c.task_usage(self.root,'task','another')
        with self.assertRaisesRegex(ValueError,'threshold'):
            c.task_usage(self.root,'task','old',0)
        second.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': 'old'}}) + '\nno compatible sample', encoding='utf-8')
        runtime = self.root / '.dev-continuity/task/runtime-old.json'
        for expected in [True,False]:
            state = json.loads(runtime.read_text());state['checked_at']=0;runtime.write_text(json.dumps(state))
            self.assertEqual(bool(c.hook({**payload,'transcript_path':str(second)})),expected)

    def test_decision_requires_capability_semantic_review_and_fresh_basis(self):
        revision = self.saved()
        self.assertTrue(c.verify(self.root,'task')['new_handoff_ready'])
        for decision,tools in [('defer','available'),('unavailable','unavailable'),('migrate','unknown')]:
            check=c.verify(self.root,'task')
            review={'basis_sha256':check['memory_basis_sha256'],'critical_ids':check['critical_ids'],
                    'checked_sections':c.REVIEW_SECTIONS,'continuation':self.decision(decision,tools)}
            revision=c.save(self.root,'task','old',{'memory_review':review},revision,patch=True)['revision']
            self.assertFalse(c.verify(self.root,'task')['new_handoff_ready'])
            with self.assertRaisesRegex(ValueError,'record a current migrate'):
                c.transfer(self.root,'task','old',revision,'prepare')
        revision=self.review('old',revision)
        revision=c.save(self.root,'task','old',{'next':['a changed next action']},revision,patch=True)['revision']
        self.assertFalse(c.verify(self.root,'task')['continuation_review']['current'])
        revision=self.review('old',revision)
        note,_=c.load(self.root,'task');review=note['note']['memory_review'];review.pop('checked_sections')
        revision=c.save(self.root,'task','old',{'memory_review':review},revision,patch=True)['revision']
        self.assertTrue(c.verify(self.root,'task')['handoff_ready'])
        self.assertFalse(c.verify(self.root,'task')['new_handoff_ready'])

    def test_unchanged_full_review_can_support_new_local_migration_decision(self):
        revision = self.saved()
        value, _ = c.load(self.root, 'task')
        review = deepcopy(value['note']['memory_review'])
        complete_evidence = {key: deepcopy(review[key]) for key in ('basis_sha256', 'critical_ids', 'checked_sections')}
        review['continuation'] = self.decision('defer')
        revision = c.save(self.root, 'task', 'old', {'memory_review': review}, revision, patch=True)['revision']
        self.assertFalse(c.verify(self.root, 'task')['new_handoff_ready'])
        # The agent has checked necessity, tools and current restrictions; unchanged evidence is reused.
        review['continuation'] = self.decision('migrate')
        review['continuation']['reason'] = 'Reviewed the current boundary, available tools and user restrictions.'
        revision = c.save(self.root, 'task', 'old', {'memory_review': review}, revision, patch=True)['revision']
        value, _ = c.load(self.root, 'task')
        self.assertEqual({key: value['note']['memory_review'][key] for key in complete_evidence}, complete_evidence)
        self.assertTrue(c.verify(self.root, 'task')['new_handoff_ready'])
        revision = c.save(self.root, 'task', 'old', {'next': ['a new unfinished action']}, revision, patch=True)['revision']
        self.assertFalse(c.verify(self.root, 'task')['new_handoff_ready'])
        with self.assertRaises(ValueError):
            c.transfer(self.root, 'task', 'old', revision, 'prepare')
        revision = c.save(self.root, 'task', 'old', {'next': self.note['next']}, revision, patch=True)['revision']
        result = c.transfer(self.root, 'task', 'old', revision, 'prepare')
        self.assertEqual(result['handoff']['phase'], 'REQUESTED')
        self.assertEqual(c.load(self.root, 'task')[0]['owner'], 'old')  # A local reservation neither creates a chat nor grants external permission.

    def test_expired_observation_blocks_handoff_without_erasing_user_constraints(self):
        until=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()
        self.note['records'].append(self.record('online','User is temporarily online',kind='validation',
                                                valid_until=until,status_key='availability'))
        revision=self.saved()
        with patch.object(c.time,'time',return_value=c.timestamp(until)+1):
            check=c.verify(self.root,'task')
            self.assertFalse(check['ok'])
            self.assertFalse(check['new_handoff_ready'])
            self.assertIn('expired_observation',str(check['issues']))
            self.assertTrue(c.lookup(self.root,'task','online','records')['found'])
        replacement=self.record('offline','Availability must be checked again',kind='validation',
            valid_until=(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat(),status_key='availability',reason='New user status')
        c.save(self.root,'task','old',{'records':[replacement]},revision,patch=True,archive_superseded=True)
        self.assertTrue(c.lookup(self.root,'task','online','records')['historical'])
        self.assertFalse(c.lookup(self.root,'task','boundary','records')['historical'])

    def test_legacy_pending_handoff_completes_without_rewriting_its_review(self):
        revision=self.saved()
        revision=c.transfer(self.root,'task','old',revision,'prepare')['revision']
        value,_=c.load(self.root,'task');value['version']=3;value['handoff']['memory_policy']=2
        value['note']['memory_review'].pop('checked_sections');value['note']['memory_review'].pop('continuation')
        _,directory=c.store(self.root,'task');revision=c.publish(directory,value)
        self.assertEqual(c.load(self.root,'task')[0]['version'],3)
        for action in ['target','release','accept']:
            revision=c.transfer(self.root,'task','new' if action=='accept' else 'old',revision,action,successor='new')['revision']
        value,_=c.load(self.root,'task')
        self.assertEqual(value['version'],7)  # The legacy reservation stays readable by v1.8.3.
        self.assertEqual(value['owner'],'new')
        self.assertEqual(value['handoff']['phase'],'ACCEPTED')

    def test_schema4_pending_settings_are_not_recomputed(self):
        self.saved()
        base, _ = c.load(self.root, 'task')
        _, directory = c.store(self.root, 'task')
        for frozen in ({'thinking': 'low'}, {}, None):
            with self.subTest(frozen=frozen):
                value = deepcopy(base)
                value['version'] = 4
                value['handoff'] = {'phase': 'REQUESTED', 'request_id': 'legacy', 'from': 'old', 'memory_policy': 3}
                if frozen is not None:
                    value['handoff'].update(continuation_settings=frozen, settings_source={'kind': 'legacy'})
                revision = c.publish(directory, value)
                for action in ('target', 'release', 'accept'):
                    result = c.transfer(self.root, 'task', 'new' if action == 'accept' else 'old', revision, action, successor='new')
                    revision = result['revision']
                    self.assertEqual(result['continuation_settings'], frozen or {})
                    if frozen is not None:
                        self.assertEqual(result['handoff']['settings_source'], {'kind': 'legacy'})

    def stage_event(self, event="PostToolUse", **extra):
        runtime = self.root / '.dev-continuity/task/runtime-old.json'
        state = json.loads(runtime.read_text())
        state['checked_at'] = 0
        runtime.write_text(json.dumps(state), encoding='utf-8')
        return c.hook({'cwd': str(self.root), 'session_id': 'old', 'hook_event_name': event,
                       'transcript_path': str(self.sample(used=10)), **extra})

    def test_stage_change_surfaces_stale_deferral_once_without_compaction_loop(self):
        revision = self.saved()
        self.stage_event()
        revision = c.save(self.root, 'task', 'old', {'next': ['run another check']}, revision, patch=True)['revision']
        self.assertEqual(self.stage_event(), {})  # An ordinary edit is not a new stage.
        batch = {**self.note['batch'], 'id': 'acceptance'}
        revision = c.save(self.root, 'task', 'old', {'batch': batch}, revision, patch=True)['revision']
        self.assertEqual(self.stage_event('Stop'), {})  # Never force another turn at Stop.
        result = self.stage_event()
        self.assertIn('阶段复核', result['hookSpecificOutput']['additionalContext'])
        self.assertEqual(self.stage_event(), {})
        self.stage_event('PreCompact')
        result = self.stage_event('SessionStart', source='compact')
        self.assertNotIn('阶段复核', result['hookSpecificOutput']['additionalContext'])
        self.assertEqual(self.stage_event(), {})
        self.assertEqual(c.load(self.root, 'task')[1], revision)

    def test_upgrade_catches_unreviewed_stage_once_and_short_review_is_not_transfer_approval(self):
        revision = self.saved()
        revision = c.save(self.root, 'task', 'old', {'next': ['changed after the old deferral']}, revision, patch=True)['revision']
        self.assertIn('阶段复核', self.stage_event()['hookSpecificOutput']['additionalContext'])
        self.assertEqual(self.stage_event(), {})
        value, _ = c.load(self.root, 'task')
        review = deepcopy(value['note']['memory_review'])
        review['continuation'] = self.decision('defer')
        review['continuation']['reason'] = 'Checkpoint recovery works; retain the original user restriction.'
        review['continuation']['next_check'] = 'Before implementing the accepted design'
        revision = c.save(self.root, 'task', 'old', {'memory_review': review}, revision, patch=True)['revision']
        self.assertEqual(self.stage_event(), {})
        self.assertFalse(c.verify(self.root, 'task')['new_handoff_ready'])
        state = json.loads((self.root / '.dev-continuity/task/runtime-old.json').read_text())
        self.assertFalse(state['stage_review']['pending'])
        # A real review of the next stage can be saved with its batch; changing only the timestamp is not a review.
        review['continuation']['at'] = c.now()
        review['continuation']['reason'] = 'Accepted design and preserved restrictions checked; continue implementation here.'
        review['continuation']['next_check'] = 'At the implementation acceptance boundary'
        c.save(self.root, 'task', 'old', {'batch': {**self.note['batch'], 'id': 'implementation'},
                                        'memory_review': review}, revision, patch=True)
        self.assertEqual(self.stage_event(), {})

    def test_stage_reminder_preserves_temporary_user_restriction_and_unknown_operation(self):
        pause = self.record('temporary-pause', 'Do not hand off during device setup.', scope='device-setup')
        self.note['records'].append(pause)
        self.note['operations'] = [{'id': 'setup', 'state': 'STARTED_UNKNOWN', 'receipt': 'pending.json', 'retry': 'query first'}]
        revision = self.saved()
        self.stage_event()
        revision = c.save(self.root, 'task', 'old', {'batch': {**self.note['batch'], 'id': 'next-stage'}}, revision, patch=True)['revision']
        before, _ = c.load(self.root, 'task')
        self.assertIn('阶段复核', self.stage_event()['hookSpecificOutput']['additionalContext'])
        after, _ = c.load(self.root, 'task')
        self.assertEqual(after, before)
        self.assertEqual(c.lookup(self.root, 'task', 'temporary-pause', 'records')['record']['text'], pause['text'])
        self.assertEqual(c.operation(self.root, 'task', 'setup')['operation']['state'], 'STARTED_UNKNOWN')
        self.assertEqual(after['owner'], 'old')
        self.assertEqual(after['handoff']['phase'], 'NONE')

    def test_stage_reminder_skips_completed_and_reserved_work(self):
        revision = self.saved()
        revision = c.save(self.root, 'task', 'old', {'completed': True, 'next': []}, revision, patch=True)['revision']
        result = self.stage_event()
        self.assertNotIn('阶段复核', str(result))
        revision = c.save(self.root, 'task', 'old', {'completed': False, 'next': ['continue']}, revision, patch=True)['revision']
        revision = self.review('old', revision)
        self.runtime('old')  # Restore the settings-bearing log after usage fixtures.
        revision = c.transfer(self.root, 'task', 'old', revision, 'prepare')['revision']
        self.assertNotIn('阶段复核', str(self.stage_event()))
        self.assertEqual(c.load(self.root, 'task')[1], revision)

    def test_compaction_invalidates_deferral_and_capacity_exception_has_ceiling(self):
        revision=self.saved()
        payload={'cwd':str(self.root),'session_id':'old','hook_event_name':'SessionStart','transcript_path':str(self.sample())}
        c.hook(payload)
        c.hook({**payload,'hook_event_name':'PreCompact'})
        runtime=self.root/'.dev-continuity/task/runtime-old.json'
        self.assertTrue(json.loads(runtime.read_text())['continuation_review']['due_at_safe_boundary'])
        revision=self.review('old',revision)
        c.hook(payload)
        self.assertFalse(json.loads(runtime.read_text())['continuation_review']['due_at_safe_boundary'])
        value,_=c.load(self.root,'task')
        padding='x'*(c.MAX_NOTE-len(c.encode(value['note']))-500)
        revision=c.save(self.root,'task','old',{'evidence':[padding]},revision,patch=True)['revision']
        revision=self.review('old',revision)
        value,_=c.load(self.root,'task');review=value['note']['memory_review'];review['capacity_reason']='Retained pending review'
        revision=c.save(self.root,'task','old',{'memory_review':review},revision,patch=True)['revision']
        with self.assertRaisesRegex(ValueError,'5%'):
            c.transfer(self.root,'task','old',revision,'prepare')


if __name__ == "__main__":
    unittest.main()
