from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import publication_proof as proof
from .github_ledger import GitHubLedger, PATH


class PublicationFixtures(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd=Path(self.tmp.name)
        self.git("init","--initial-branch=main")
        self.git("config","user.name","Fixture")
        self.git("config","user.email","fixture@example.invalid")
        self.git("config","commit.gpgsign","false")
        path=self.cwd/proof.LEDGER
        path.parent.mkdir(parents=True)
        self.initial=self.commit(proof.LEDGER,b'{"races":[]}\n',"initial LOCAL")

    def git(self,*args):
        return subprocess.run(["git",*args],cwd=self.cwd,capture_output=True,check=True).stdout.decode().strip()

    def commit(self,path,contents,message):
        (self.cwd/path).write_bytes(contents)
        self.git("add",path)
        self.git("commit","-m",message)
        return self.git("rev-parse","HEAD")

    def staged(self):
        return proof.prepare(self.cwd,"99","1")

    def test_first_parent_latest_local_not_aux_or_nested_merge(self):
        self.git("switch","-c","feature")
        self.commit(proof.LEDGER,b'{"races":[1]}\n',"inside feature")
        self.git("switch","main")
        self.commit("readme.txt",b"readme","main progress")
        self.git("merge","--no-edit","feature")
        landed=proof.head(self.cwd)
        self.commit("readme.txt",b"latest","unrelated after LOCAL merge")
        actual=self.staged()
        self.assertEqual(actual["ledger_source_commit"],landed)
        self.assertNotEqual(actual["source_commit"],landed)
        self.assertEqual(actual["ledger_sha256"],proof.digest(b'{"races":[1]}\n'))
        self.assertIsNone(actual["local_cycle_run_id"])

    def test_build_exact_bytes_and_newer_primary_rejection(self):
        expected=self.staged()
        dest=self.cwd/"dist"
        dest.mkdir()
        (dest/proof.MANIFEST).write_text(json.dumps(expected))
        payload=(self.cwd/proof.LEDGER).read_bytes()
        (dest/"local_races.json").write_bytes(payload)
        proof.verify_build(self.cwd,dest,expected)
        (dest/"local_races.json").write_bytes(payload.rstrip())
        with self.assertRaisesRegex(ValueError,"byte-for-byte"):
            proof.verify_build(self.cwd,dest,expected)
        self.commit("readme.txt",b"unrelated","unrelated")
        proof.verify_candidate(self.cwd,expected)
        self.commit(proof.HEARTBEAT,b"{}\n","new heartbeat")
        with self.assertRaisesRegex(ValueError,"stale"):
            proof.verify_candidate(self.cwd,expected)
        self.commit(proof.LEDGER,b'{"races":[2]}\n',"new ledger")
        with self.assertRaisesRegex(ValueError,"stale"):
            proof.verify_candidate(self.cwd,expected)

    def test_no_downgrade_and_run_order(self):
        old=self.staged()
        self.commit(proof.LEDGER,b'{"races":[2]}\n',"new ledger")
        current=proof.prepare(self.cwd,"100","1")
        proof.prior_release(self.cwd,current,old)
        with self.assertRaisesRegex(ValueError,"downgrade"):
            proof.prior_release(self.cwd,old,current)
        with self.assertRaisesRegex(ValueError,"older deployment"):
            proof.prior_release(self.cwd,current,{**current,"deploy_run_id":"101"})
        with self.assertRaisesRegex(ValueError,"conflicting"):
            proof.prior_release(self.cwd,current,{**current,"ledger_sha256":"a"*64})

    def test_source_run_requires_its_native_exact_receipt_latest_observation_separate(self):
        ledger=self.staged()
        blob=ledger["ledger_blob_sha"]
        checksum=ledger["ledger_sha256"]
        witness={"commit_sha":self.initial,"blob_sha":blob,"sha256":checksum}
        pulse={"run_id":"31","run_attempt":"1","writes_enabled":True,
               "ledger_observation":{"blob_sha":blob,"sha256":checksum,"write_receipt":witness}}
        written=self.commit(proof.HEARTBEAT,json.dumps(pulse).encode(),"writer heartbeat")
        noop={**pulse,"run_id":"32","ledger_observation":{**pulse["ledger_observation"], "write_receipt":None}}
        observed=self.commit(proof.HEARTBEAT,json.dumps(noop).encode(),"no-op heartbeat")
        def api(path):
            if path.startswith("actions/"):
                _,_,run,_,attempt=path.split("/")
                return {"id":run,"run_attempt":attempt,"head_branch":"main","path":proof.CYCLE,"status":"completed",
                        "event":"schedule","head_repository":{"full_name":proof.REPO}}
            end=path.split("/")[-1]
            content=proof.LEDGER if end==self.initial else proof.HEARTBEAT
            _, actual=proof.from_git(content,end,self.cwd)
            return {"sha":end,"files":[{"filename":content,"sha":actual,"status":"added"}],
                    "commit":{"verification":{"verified":True,"reason":"valid"}},
                    "author":{"login":"github-actions[bot]"},"committer":{"login":"web-flow"}}
        exact=proof.prepare(self.cwd,"99","1","32",api)
        self.assertEqual(exact["local_cycle_run_id"],"31")
        self.assertEqual(exact["observed_cycle_run_id"],"32")
        self.assertEqual(exact["trigger_cycle_run_id"],"32")
        def forged(path):
            report=api(path)
            if path=="commits/"+self.initial:
                report["commit"]["verification"]["verified"]=False
            return report
        held=proof.prepare(self.cwd,"99","1","32",forged)
        self.assertIsNone(held["local_cycle_run_id"])
        self.assertEqual(held["observed_cycle_run_id"],"32")

    def test_post_deploy_requires_new_manifest_and_exact_bytes_and_lag_recovers(self):
        template=self.staged()
        ledger=(self.cwd/proof.LEDGER).read_bytes()
        states=iter([json.dumps({**template,"deploy_run_id":"98"}).encode(),json.dumps(template).encode()])
        def getter(url):
            if proof.MANIFEST in url:
                return next(states)
            return ledger
        proof.verify_served(template,getter,n=2,sleep=lambda _: None)
        def corrupt(url):
            if proof.MANIFEST in url:
                return json.dumps(template).encode()
            return ledger+b" "
        with self.assertRaisesRegex(ValueError,"expected manifest"):
            proof.verify_served(template,corrupt,n=1)
        self.assertFalse(proof.lag_current(self.cwd,corrupt))
        self.assertTrue(proof.lag_current(self.cwd,lambda url:json.dumps(template).encode() if proof.MANIFEST in url else ledger))

    def test_writer_response_immutable_readback_and_no_op_observation(self):
        ledger=object.__new__(GitHubLedger)
        blob="b"*40
        sha="c"*40
        payload={"races":[{"stream_id":"LOCAL","race_id":"fixture"}]}
        sha256=hashlib.sha256(ledger.ledger_bytes(payload)).hexdigest()
        ledger.put=lambda path,*_:{"commit":{"sha":sha},"content":{"sha":blob}}
        ledger.file_raw=lambda path,ref:(ledger.ledger_bytes(payload),blob)
        ledger.last_ledger_write=None
        self.assertIsNone(ledger.observe_publication()["write_receipt"])
        ledger.write(payload,"a"*40,"fixture")
        self.assertEqual(ledger.observe_publication()["write_receipt"],{"commit_sha":sha,"blob_sha":blob,"sha256":sha256})
        ledger.file_raw=lambda path,ref:(b'{}\n',"d"*40)
        self.assertIsNone(ledger.observe_publication()["write_receipt"])
        with self.assertRaisesRegex(ValueError,"exact Git"):
            ledger.write(payload,"a"*40,"fixture")
