"""Format 9 regression scenarios. All writes use temporary projects."""
import json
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
