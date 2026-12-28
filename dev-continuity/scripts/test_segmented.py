"""Format 9 regression scenarios. All writes use temporary projects."""
import json
import io
import sys
import subprocess
import types
import unittest
from pathlib import Path
from unittest.mock import patch
import continuity as c
import test_continuity as fixtures

class SegmentedTest(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ContinuityTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.root = self.f.root
        self.rev = self.f.saved()

    def save(self, delta, owner="old", **kw):
        self.rev = c.save(self.root, "task", owner, delta, self.rev, patch=True, **kw)["revision"]

    def review(self):
        self.save({"resume":{"path":"a.txt", "sha256":c.file_hash(self.root,"a.txt"), "state":"active"}})
        self.rev = self.f.review("old", self.rev)
        note = c.load(self.root,"task")[0]["note"]
        review = note["memory_review"]
        review["continuation"]["context_sha256"] = c.stage_basis(note)
        self.save({"memory_review":review})

    def test_relative_root_and_preview_use_the_same_format_as_verify(self):
        from contextlib import chdir
        self.save({"evidence": ["a"*17000]*4}, segmented=True)
        self.review()
        with chdir(self.root):
            preview = c.save(".", "task", "old", {}, self.rev, patch=True, dry_run=True)
            result = c.verify(".", "task")
            self.assertEqual(result["capacity"], preview["capacity"])
            self.assertEqual(result["capacity"]["limit_bytes"], c.MAX_NOTE * c.MAX_BLOCKS)
            self.assertTrue(result["new_handoff_ready"])
            self.assertTrue(c.recall(".", "task")["resume"]["current"])
            self.assertFalse(c.resume_status(".", {"resume":{"path":"../outside", "sha256":"0"*64}})["current"])

    def test_brief_recovery_keeps_priorities_and_current_records(self):
        self.save({"resume":{"path":"a.txt", "sha256":c.file_hash(self.root,"a.txt"), "state":"paused"},
                   "progress":{"focus":"discuss only", "active":"old deliverable"},
                   "records":[self.f.record("more","Second boundary")]},segmented=True)
        first = c.recall(self.root, "task", detail=False, brief=True, limit=1)
        self.assertLess(list(first).index("resume"),list(first).index("records"))
        self.assertFalse(first["execution_authorized"])
        self.assertEqual(first["focus"],"discuss only")
        self.assertEqual(first["remaining_critical_count"],1)
        second = c.recall(self.root,"task",detail=False,brief=True,offset=first["next_offset"])
        self.assertEqual(second["remaining_critical_count"],0)
        self.assertEqual(second["records"][0]["id"],"more")
        self.assertTrue(c.verify(self.root,"task")["integrity_ok"])
        self.assertFalse(c.verify(self.root,"task")["new_handoff_ready"])

    def run_hook(self, data):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        return json.loads(subprocess.check_output([sys.executable, "-B", c.__file__, "hook"], input=raw))

    def test_image_before_metadata_and_large_lifecycle_receipts(self):
        self.save({}, segmented=True)
        self.review()
        _, d = c.store(self.root, "task")
        payload = {"tool_response": [{"session_id":"wrong", "hook_event_name":"Stop",
                                     "data": "data:image/png;base64," + "A" * (7 * 1024 * 1024)}],
                   "cwd":str(self.root), "session_id":"old", "transcript_path":str(self.root/"old.jsonl")}
        for event in ("PostToolUse", "PreCompact", "SessionStart", "Stop"):
            out = self.run_hook({**payload, "source":"compact", "hook_event_name":event})
            self.assertNotIn("systemMessage", out)
            runtime = c.bounded_json(d/"runtime-old.json")
            self.assertEqual(runtime["event"], event)
            self.assertNotIn("base64", str(runtime))
            if event != "PostToolUse":
                self.assertTrue(runtime["handoff_due"])
                self.assertEqual(len(list((d/"events").glob("*-"+event+".json"))), 1)
            if event == "SessionStart":
                self.assertIn("--brief", str(out))
        self.assertEqual(c.load(self.root,"task")[1],self.rev)
        self.assertEqual(c.recall(self.root,"task",brief=True,detail=False)["handoff_action"],"prepare_at_boundary")

    def test_sample_warnings_are_local_and_never_mute_receipt_failures(self):
        self.save({}, segmented=True)
        self.review()
        payload = {"cwd":str(self.root), "session_id":"old", "transcript_path":str(self.root/"old.jsonl")}
        def send(event):
            return c.hook({**payload, "hook_event_name":event})
        with patch.object(c, "record_hook", side_effect=PermissionError("private-value")):
            self.assertIn("权限", send("PostToolUse")["systemMessage"])
            self.assertEqual(send("PostToolUse"), {})
            for event in ("PreCompact","PreCompact","Stop","SessionEnd","Interrupt","SessionStart"):
                self.assertIn(event, send(event)["systemMessage"])
            with patch.object(c.time, "time", return_value=c.time.time()+301):
                self.assertIn("权限", send("PostToolUse")["systemMessage"])
        with patch.object(c, "record_hook", side_effect=FileNotFoundError()):
            self.assertIn("路径", send("PostToolUse")["systemMessage"])
        self.assertEqual(c.load(self.root,"task")[1],self.rev)

    def test_only_metadata_survives_large_input(self):
        data = {"tool_input": {"session_id":"wrong", "cwd":"bad"}, "hook_event_name":"PostToolUse",
                "tool_response": ['图"\\\n' * 300000, {"source":"compact"}],
                "cwd":str(self.root), "session_id":"old", "transcript_path":str(self.root/"old.jsonl")}
        raw = json.dumps(data).encode()
        self.assertEqual(c.read_hook(io.BytesIO(raw)), {k:v for k,v in data.items() if not k.startswith("tool_")})
        with self.assertRaises(ValueError):
            c.read_hook(io.BytesIO(raw[:-1]))

    def test_split_escapes_utf8_and_budgets(self):
        for value in ('\\u4e2d', '\\"', '图', '\\\\'):
            for cut in range(1, len(value.encode())):
                start = b'{"ignored":"'
                raw = start + b'x'*(128*1024-len(start)-cut) + value.encode() + b'","session_id":"old"}'
                self.assertEqual(c.read_hook(io.BytesIO(raw)), {"session_id":"old"})
        with patch.object(c, "MAX_HOOK_INPUT", 128*1024):
            with self.assertRaisesRegex(ValueError, "budget"):
                c.read_hook(io.BytesIO(b' '*(128*1024)+b'{}'))
        for raw in [b'{"cwd":"' + b'x'*200000 + b'"}',
                    b'{"data":"' + b'x'*200000 + b'\\q"}', b' '*(2*1024*1024)+b'{}']:
            with self.assertRaises(ValueError):
                c.read_hook(io.BytesIO(raw))

    def test_invalid_input_has_safe_reason(self):
        for raw, reason in [(b'{"secret":"private-value"', "格式"), ({"hook_event_name":"Unknown"}, "事件"),
                            ({"hook_event_name":"Stop","cwd":str(self.root),"session_id":"*"}, "身份")]:
            out = self.run_hook(raw)["systemMessage"]
            self.assertIn(reason, out)
            self.assertNotIn("private-value", out)
            self.assertNotIn("ValueError", out)

    def test_busy_hook_keeps_compaction_and_blocks_only_new_reservations(self):
        self.save({}, segmented=True)
        self.review()
        _, d = c.store(self.root,"task")
        payload = {"cwd":str(self.root),"session_id":"old","transcript_path":str(self.root/"old.jsonl")}
        self.assertTrue(c.verify(self.root,"task")["new_handoff_ready"])
        c.hook({**payload,"hook_event_name":"PostToolUse"})
        with c.lock(d, "hook.lock"):
            with patch.object(c,"hook_slot",side_effect=AssertionError("unexpected lock attempt")):
                self.assertEqual(c.hook({**payload,"hook_event_name":"PostToolUse"}),{})
            for event in ("PreCompact","Stop","Interrupt","SessionEnd"):
                result=c.hook({**payload,"hook_event_name":event})
                self.assertIn("回执已保存",result["systemMessage"])
                files=list((d/"events").glob("*-"+event+".json"))
                self.assertEqual(len(files),1)
                self.assertEqual(c.bounded_json(files[0])["revision"],self.rev)
            self.assertTrue((d/"hook.lock").exists())
        check=c.verify(self.root,"task")
        self.assertTrue(check["integrity_ok"])
        self.assertIn("compaction",check["handoff_issues"][0])
        with self.assertRaises(ValueError):
            c.transfer(self.root,"task","old",self.rev,"prepare")
        self.review()
        self.rev=c.transfer(self.root,"task","old",self.rev,"prepare")["revision"]
        c.hook({**payload,"hook_event_name":"PreCompact"})
        for phase in ("target","release","accept"):
            result=c.transfer(self.root,"task","new" if phase=="accept" else "old",self.rev,phase,successor="new")
            self.rev=result["revision"]
        self.assertEqual(result["handoff"]["phase"],"ACCEPTED")

    def test_concurrent_hook_sampling_and_lifecycle(self):
        from concurrent.futures import ThreadPoolExecutor
        p={"cwd":str(self.root),"session_id":"old","transcript_path":str(self.root/"old.jsonl")}
        with ThreadPoolExecutor(5) as pool:
            out=list(pool.map(lambda e:c.hook({**p,"hook_event_name":e}), ["PostToolUse"]*10))
        self.assertFalse(any("systemMessage" in item for item in out))
        self.assertFalse((self.root/".dev-continuity/task/hook.lock").exists())

    def test_history_flags_verified_bytes_with_cut_character(self):
        _, d = c.store(self.root,"task")
        (self.root/"text.txt").write_bytes("字".encode())
        v,_=c.load(self.root,"task")
        v["note"]["sources"]=[c.make_anchor(self.root/"text.txt",0,2)]
        v["archive_only"]=True
        archive=c.snapshot(d,v)
        v.pop("archive_only")
        v["note"]["sources"]=[]
        v["note"]["archive_head"]=archive
        c.publish(d,v)
        check=c.verify(self.root,"task",history=True)
        self.assertTrue(check["integrity_ok"])
        self.assertEqual(check["history"]["issues"][0]["status"],"bytes_verified_invalid_utf8")

    def test_brief_locates_newer_finished_exchange_without_exposing_text(self):
        from datetime import datetime, timezone, timedelta
        self.save({},segmented=True)
        self.review()
        log = self.root / "old.jsonl"
        start = datetime.now(timezone.utc) + timedelta(seconds=1)
        def append(role, phase, seconds):
            item = {"timestamp":(start + timedelta(seconds=seconds)).isoformat(),
                    "type":"response_item","payload":{"role":role,"phase":phase,
                    "type":"message","content":"private exchange"}}
            with log.open("ab") as stream:
                stream.write(json.dumps(item).encode()+b"\n")
        def read():
            return c.recall(self.root,"task",brief=True,detail=False)
        append("user",None,0)
        append("assistant","commentary",1)
        self.assertNotIn("newer_turn",read())
        self.assertEqual(read()["pending_request"]["request_at"],start.isoformat())
        self.assertFalse(read()["execution_authorized"])
        self.assertNotIn("private exchange",json.dumps(read()))
        append("assistant","final_answer",2)
        view=read()
        self.assertEqual(view["newer_turn"]["request_at"],start.isoformat())
        self.assertNotIn("private exchange",json.dumps(view))
        self.assertFalse(view["execution_authorized"])
        log.write_bytes(log.read_bytes().replace(b'"id": "old"',b'"id": "other"'))
        self.assertNotIn("newer_turn",read())

    def test_unanswered_request_survives_compaction_without_chat_text(self):
        self.save({},segmented=True)
        self.review()
        path=self.root/"old.jsonl"
        stamp=c.now()
        with path.open("a",encoding="utf8") as f:
            f.write(json.dumps({"type":"response_item","timestamp":stamp,"payload":{
                "type":"message","role":"user","content":"private correction"}})+"\n")
        p={"session_id":"old","transcript_path":str(path),"cwd":str(self.root)}
        c.hook({**p,"hook_event_name":"PreCompact"})
        with path.open("ab") as f:
            f.write(b'x'*(4*c.TAIL+10)+b'\n')
        c.hook({**p,"hook_event_name":"SessionStart","source":"compact"})
        def read():
            return c.recall(self.root,"task",brief=True,detail=False)
        self.assertEqual(read()["pending_request"]["request_at"],stamp)
        self.assertEqual(read()["handoff_action"],"wait_scope")
        c.hook({**p,"hook_event_name":"PreCompact"})
        c.hook({**p,"hook_event_name":"SessionStart","source":"compact"})
        self.assertEqual(read()["pending_request"]["request_at"],stamp)
        runtime=self.root/".dev-continuity/task/runtime-old.json"
        self.assertNotIn("private correction",runtime.read_text(encoding="utf8"))
        self.save({"next":["corrected"]})
        self.assertNotIn("pending_request",read())

    def test_same_batch_rearms_on_new_compaction_or_delivery_only(self):
        self.save({},segmented=True)
        self.review()
        p={"session_id":"old","transcript_path":str(self.root/"old.jsonl"),"cwd":str(self.root)}
        def start():
            return str(c.hook({**p,"hook_event_name":"SessionStart","source":"compact"}))
        for _ in range(2):
            c.hook({**p,"hook_event_name":"PreCompact"})
            self.assertIn("prepare --review",start())
            self.assertNotIn("prepare --review",start())
        self.save({"progress":{"active":"ordinary update"}})
        self.assertNotIn("prepare --review",start())
        batch=c.load(self.root,"task")[0]["note"]["batch"]
        self.save({"batch":{**batch,"scope":"another independent deliverable"}})
        self.assertIn("prepare --review",start())
        self.assertNotIn("prepare --review",start())

    def test_cancel_is_not_a_permanent_retry_or_a_new_permission(self):
        self.save({},segmented=True)
        self.review()
        res=c.transfer(self.root,"task","old",self.rev,"prepare")
        (self.root/"denied.txt").write_text("denied",encoding="utf8")
        self.rev=c.transfer(self.root,"task","old",res["revision"],"cancel",cancel_receipt="denied.txt")["revision"]
        p={"session_id":"old","transcript_path":str(self.root/"old.jsonl"),"cwd":str(self.root)}
        def compact():
            c.hook({**p,"hook_event_name":"PreCompact"})
            return str(c.hook({**p,"hook_event_name":"SessionStart","source":"compact"}))
        self.assertIn("交接受阻",compact())
        self.assertNotIn("交接受阻",compact())
        view=c.recall(self.root,"task",brief=True,detail=False)
        self.assertEqual(view["handoff_action"],"review_blocker")
        self.assertNotIn("prepare --review",compact())
        self.review()
        review=c.load(self.root,"task")[0]["note"]["memory_review"]
        review["continuation"]["reason"]="New permission verified in user message xyz"
        result=c.transfer(self.root,"task","old",self.rev,"prepare",review_patch={"memory_review":review})
        self.assertNotEqual(result["handoff"]["request_id"],res["handoff"]["request_id"])

    def test_settings_after_large_tool_output(self):
        self.save({},segmented=True)
        self.review()
        _,d=c.store(self.root,"task")
        path=self.root/"old.jsonl"
        original=c.resolve_settings({},d,"old")[0]
        with path.open("ab") as f:
            f.write(b'{"type":"response_item","payload":"' + b'X'*(c.MAX_USAGE_SCAN+500) + b'"}\n')
        self.assertEqual(c.resolve_settings({},d,"old")[0],original)
        with path.open("ab") as f:
            f.write(b'{"type":"turn_context","payload":{"effort":"unknown"}}\n')
        with self.assertRaisesRegex(ValueError,"unknown effort"):
            c.resolve_settings({},d,"old")

    def test_long_owner_survives_deferral_and_notifies_once_per_active_batch(self):
        self.save({}, segmented=True)
        self.review()
        p = {"cwd": str(self.root), "session_id": "old", "transcript_path": str(self.root/"old.jsonl")}
        def emit(event):
            return str(c.hook({**p, "hook_event_name":event}))
        def action():
            return c.recall(self.root, "task", detail=False, brief=True).get("handoff_action")
        self.assertIsNone(action())
        emit("PreCompact")
        self.assertIn("prepare", emit("SessionStart"))
        self.assertNotIn("prepare", emit("SessionStart"))
        note = c.load(self.root,"task")[0]["note"]
        review = note["memory_review"]
        review["continuation"].update(decision="defer", at=c.now(), reason="Waiting for the next deliverable.")
        self.save({"memory_review":review})
        self.assertNotIn("prepare",emit("SessionStart"))
        self.assertEqual(action(),"prepare_at_boundary")
        self.save({"resume":{**note["resume"],"state":"paused"}})
        self.assertNotIn("prepare",emit("SessionStart"))
        self.assertEqual(action(),"wait_scope")
        result=c.save(self.root,"task","old",{"resume":note["resume"]},self.rev,patch=True)
        self.rev=result["revision"]
        self.assertEqual(result["handoff_action"],"prepare_at_boundary")
        self.assertIn("prepare",emit("SessionStart"))
        self.save({"batch":{**note["batch"],"id":"next"}})
        self.assertIn("prepare",emit("SessionStart"))
        self.assertNotIn("prepare",emit("SessionStart"))
        self.save({"completed":True,"next":[]})
        self.assertIsNone(action())

    def test_review_reserves_once_and_does_not_bounce_to_another_owner(self):
        self.save({},segmented=True)
        self.review()
        note=c.load(self.root,"task")[0]["note"]
        patch={"memory_review":note["memory_review"]}
        self.save({"memory_review":{}})
        result=c.transfer(self.root,"task","old",self.rev,"prepare",review_patch=patch)
        self.rev=result["revision"]
        self.assertEqual(c.recall(self.root,"task",brief=True,detail=False)["handoff_action"],"resume_reservation")
        with self.assertRaisesRegex(ValueError,"already reserved"):
            c.transfer(self.root,"task","old",self.rev,"prepare",review_patch=patch)
        for phase in ("target","release","accept"):
            result=c.transfer(self.root,"task","new" if phase=="accept" else "old",self.rev,phase,successor="new")
            self.rev=result["revision"]
        self.assertFalse(c.verify(self.root,"task")["new_handoff_ready"])
        with self.assertRaises(ValueError):
            c.transfer(self.root,"task","new",self.rev,"prepare",review_patch=patch)
        self.assertNotIn("handoff_action",c.recall(self.root,"task",brief=True,detail=False))

    def test_combined_prepare_has_no_partial_write(self):
        self.save({},segmented=True)
        self.review()
        original=c.load(self.root,"task")[0]["note"]["memory_review"]
        for delta in ({"decision":"defer"},{"tools":"unknown"},{"context_sha256":"bad"}):
            review={**original,"continuation":{**original["continuation"],**delta}}
            with self.assertRaises(ValueError):
                c.transfer(self.root,"task","old",self.rev,"prepare",review_patch={"memory_review":review})
            self.assertEqual(c.load(self.root,"task")[1],self.rev)
        with self.assertRaises(ValueError):
            c.transfer(self.root,"task","old",self.rev,"prepare",review_patch={"memory_review":original,"next":[]})
        self.assertEqual(c.load(self.root,"task")[1],self.rev)
        self.save({"next":["changed"]})
        with self.assertRaises(ValueError):
            c.transfer(self.root,"task","old",self.rev,"prepare",review_patch={"memory_review":original})
        self.assertEqual(c.load(self.root,"task")[1],self.rev)

    def test_two_distinct_high_samples_not_cache_or_unknown(self):
        self.save({},segmented=True)
        self.review()
        payload={"cwd":str(self.root),"session_id":"old","hook_event_name":"PostToolUse",
                 "transcript_path":str(self.root/"old.jsonl")}
        path=self.root/".dev-continuity/task/runtime-old.json"
        def sample(stamp):
            rt=c.bounded_json(path)
            rt["checked_at"]=0
            c.atomic(path,c.encode(rt))
            data=({"status":"sample","timestamp":stamp,"remaining_percent_estimate":16,"basis":"test"}
                  if stamp else {"status":"unknown","reason":"no sample"})
            with patch.object(c,"usage",return_value=data):
                return str(c.hook(payload))
        for stamp in ("a","a",None,"b"):
            self.assertNotIn("prepare --review", sample(stamp))
        self.assertIn("prepare --review",sample("c"))
        self.assertNotIn("prepare --review",sample("d"))

    def test_cancel_does_not_reuse_migration_decision(self):
        self.save({},segmented=True)
        self.review()
        prepared=c.transfer(self.root,"task","old",self.rev,"prepare")
        (self.root/"failure.txt").write_text("confirmed creation failure",encoding="utf-8")
        result=c.transfer(self.root,"task","old",prepared["revision"],"cancel",cancel_receipt="failure.txt")
        self.rev=result["revision"]
        with self.assertRaisesRegex(ValueError,"already used"):
            c.transfer(self.root,"task","old",self.rev,"prepare")
        self.review()
        self.assertFalse(c.verify(self.root,"task")["new_handoff_ready"])
        with self.assertRaisesRegex(ValueError,"changed condition"):
            c.transfer(self.root,"task","old",self.rev,"prepare")
        review=c.load(self.root,"task")[0]["note"]["memory_review"]
        review["continuation"]["reason"]="Creation outage resolved; checked status receipt"
        self.save({"memory_review":review})
        self.assertTrue(c.verify(self.root,"task")["new_handoff_ready"])

    def test_secondary_reader_cannot_act_on_owner_or_successor_hint(self):
        self.save({},segmented=True)
        self.review()
        def read(session):
            return c.recall(self.root,"task",brief=True,detail=False,session=session)
        self.assertEqual(read("worker")["checkpoint_role"],"reader")
        self.assertFalse(read("worker")["execution_authorized"])
        res=c.transfer(self.root,"task","old",self.rev,"prepare")
        res=c.transfer(self.root,"task","old",res["revision"],"target",successor="new")
        self.assertNotIn("handoff_action",read("worker"))
        self.assertEqual(read("new")["checkpoint_role"],"successor")
        self.assertEqual(read("new")["handoff_action"],"resume_reservation")
        self.assertFalse(read("new")["execution_authorized"])
        self.assertEqual(read("old")["handoff_action"],"resume_reservation")
        self.assertEqual(c.load(self.root,"task")[1],res["revision"])

    def test_large_handoff_append_and_old_version_fence(self):
        self.save({"decisions": ["完整原话" * 1000] * 12}, segmented=True)
        self.assertGreater(c.note_bytes(c.load(self.root,"task")[0]["note"]), c.MAX_NOTE)
        raw = subprocess.check_output(["git", "show", "e2e309553a017590fd8b3dd66f2a5278778e71c1:dev-continuity/scripts/continuity.py"], cwd=Path(__file__).resolve().parents[2])
        old = types.ModuleType("old"); exec(compile(raw,"old", "exec"),old.__dict__)
        with self.assertRaises(ValueError): old.save(self.root,"task","old",{},self.rev,patch=True)
        with self.assertRaises(ValueError): c.export_v7(self.root,"task","old",self.rev)
        self.review()
        for phase in ("prepare","target","release","accept"):
            result=c.transfer(self.root,"task","new" if phase=="accept" else "old",self.rev,phase,successor="new")
            self.rev=result["revision"]
        self.assertEqual(result["handoff"]["phase"],"ACCEPTED")
        self.assertEqual(result["continuation_settings"],{"model":"example-model","thinking":"high"})
        for i in range(6): self.save({"next":["new action " + str(i)]},owner="new")
        self.assertEqual(c.recall(self.root,"task")["current"]["next"],["new action 5"])
        self.assertTrue(c.lookup(self.root,"task","boundary","records",0)["source"]["text"])

    def test_missing_binding_allows_save_but_not_reservation(self):
        self.save({},segmented=True)
        self.rev = self.f.review("old",self.rev)
        self.assertFalse(c.verify(self.root,"task")["new_handoff_ready"])
        with self.assertRaises(ValueError):
            c.transfer(self.root,"task","old",self.rev,"prepare")
        self.assertEqual(c.load(self.root,"task")[1],self.rev)
        self.save({"next":["memory can still be saved"]})

    def test_stage_ack_must_match_and_survive_transfer(self):
        self.save({},segmented=True)
        self.review()
        good = c.load(self.root,"task")[0]["note"]["memory_review"]
        for key in (None, "0"*64):
            review=json.loads(json.dumps(good))
            if key is None: review["continuation"].pop("context_sha256")
            else: review["continuation"]["context_sha256"]=key
            self.save({"memory_review":review})
            self.assertFalse(c.verify(self.root,"task")["new_handoff_ready"])
            with self.assertRaises(ValueError): c.transfer(self.root,"task","old",self.rev,"prepare")
        self.save({"memory_review":good})
        self.assertTrue(c.verify(self.root,"task")["new_handoff_ready"])
        for phase in ("prepare","target","release","accept"):
            result=c.transfer(self.root,"task","new" if phase=="accept" else "old",self.rev,phase,successor="new")
            self.rev=result["revision"]
            self.assertTrue(result["handoff"]["resume_required"])

    def test_preexisting_format9_reservation_finishes_original_policy(self):
        # A frozen pre-fix format-9 reservation had no resume_required marker.
        result=c.transfer(self.root,"task","old",self.rev,"prepare")
        value,_=c.load(self.root,"task")
        value["version"]=9
        self.rev=c.publish(self.root/".dev-continuity/task",value)
        for action in ("target","release","accept"):
            result=c.transfer(self.root,"task","new" if action=="accept" else "old",self.rev,action,successor="new")
            self.rev=result["revision"]
        self.assertEqual(result["handoff"]["phase"],"ACCEPTED")
        self.assertEqual(result["continuation_settings"],{"model":"example-model","thinking":"high"})
        self.assertFalse(c.verify(self.root,"task")["new_handoff_ready"])

    def test_source_survives_original_change(self):
        self.save({"records":[self.f.record("fresh", "Keep new decision")]},segmented=True)
        (self.root/"request.txt").write_text("changed",encoding="utf8")
        self.assertIn("Preserve", c.lookup(self.root,"task","fresh","records",0)["source"]["text"])

    def test_failed_pointer_keeps_old_head_and_corruption_rejected(self):
        self.save({},segmented=True); old=self.rev; atomic=c.atomic
        def fail(path,raw):
            if path.name=="latest.json": raise OSError("interrupted")
            atomic(path,raw)
        with patch.object(c,"atomic",fail),self.assertRaises(OSError): self.save({"next":["changed"]})
        self.assertEqual(c.load(self.root,"task")[1],old)
        d=self.root/".dev-continuity/task"
        manifest=json.loads((d/"checkpoints"/(old+".json")).read_text())
        (d/"blocks"/(manifest["note_blocks"][0]+".bin")).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"block"):c.load(self.root,"task")

    def test_pause_changed_entry_and_timestamp_cannot_clear_review(self):
        binding={"path":"a.txt","sha256":c.file_hash(self.root,"a.txt"),"state":"active"}
        self.save({"resume":binding},segmented=True)
        (self.root/"a.txt").write_text("Pause old work",encoding="utf8")
        self.assertFalse(c.recall(self.root,"task")["resume"]["execution_ready"])
        binding.update(sha256=c.file_hash(self.root,"a.txt"),state="paused")
        self.save({"resume":binding})
        self.assertFalse(c.recall(self.root,"task")["resume"]["execution_ready"])
        self.assertFalse(c.verify(self.root,"task")["new_handoff_ready"])
        n=c.load(self.root,"task")[0]["note"]
        state=c.stage_review(n,{},c.continuation_review(n))
        n["memory_review"]["continuation"]["at"]=c.now()
        self.assertTrue(c.stage_review(n,state,c.continuation_review(n))["pending"])
        n["memory_review"]["continuation"]["context_sha256"]=c.stage_basis(n)
        self.assertFalse(c.stage_review(n,state,c.continuation_review(n))["pending"])
        changed={"current":False,"observed_sha256":"changed"}
        pending=c.stage_review(n,state,c.continuation_review(n),changed)
        self.assertTrue(pending["pending"])
        pending["notified"]=True
        self.assertTrue(c.stage_review(n,pending,c.continuation_review(n),changed)["notified"])
        self.assertFalse(c.stage_review(n,pending,c.continuation_review(n),{"current":False,"observed_sha256":"changed-again"})["notified"])

    def test_export_from_latest_small_segmented_state(self):
        self.save({},segmented=True)
        self.save({"next":["latest progress must survive downgrade"]})
        result=c.export_v7(self.root,"task","old",self.rev)
        value,revision=c.load(self.root,"task")
        self.assertEqual(revision,result["revision"])
        self.assertEqual(value["version"],7)
        self.assertEqual(value["note"]["next"],["latest progress must survive downgrade"])

    def test_inflight_reservation_cannot_migrate(self):
        q=c.transfer(self.root,"task","old",self.rev,"prepare")
        self.rev=q["revision"]
        with self.assertRaisesRegex(ValueError,"reserved"):
            self.save({},segmented=True)
        self.assertEqual(c.load(self.root,"task")[1],self.rev)
        for action in ("target","release","accept"):
            q=c.transfer(self.root,"task","new" if action=="accept" else "old",self.rev,action,successor="new")
            self.rev=q["revision"]
        self.assertEqual(q["handoff"]["phase"],"ACCEPTED")

if __name__=="__main__":unittest.main()
