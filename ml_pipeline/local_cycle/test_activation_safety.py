from copy import deepcopy
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import io
import json
from contextlib import redirect_stdout
from urllib.error import HTTPError

from .github_ledger import ContentsWriteConflict, GitHubLedger, META, PATH, attest_commit_shape, lock_message
from .lifecycle import StaleSnapshot, when
from .run_cycle import cycle, coverage_valid
from .watchdog import inspect, ISSUE


class ActivationSafety(TestCase):
    def setUp(self):
        self.sha, self.parent, self.blob = "a"*40, "b"*40, "c"*40
        self.race_id = "20261204-ohi-9r"
        self.recorded = "2026-12-04T09:30:01Z"
        self.sig = {"sha":self.sha, "parents":[{"sha":self.parent}],
                    "author":{"login":"github-actions[bot]"}, "committer":{"login":"web-flow"},
                    "files":[{"filename":PATH,"status":"modified","sha":self.blob}],
                    "commit":{"message":lock_message(self.race_id,"11","2"),
                              "committer":{"date":self.recorded},
                              "verification":{"verified":True,"reason":"valid"}}}

    def test_signature_attribution_path_and_blob(self):
        self.assertEqual(attest_commit_shape(self.sig,self.sha)[1:],(self.parent,self.blob))
        for patcher in [
            lambda z: z["commit"]["verification"].update(verified=False),
            lambda z: z["commit"]["verification"].update(reason="unverified_email"),
            lambda z: z["author"].update(login="github-actions"),
            lambda z: z["committer"].update(login="look-alike"),
            lambda z: z["files"][0].update(filename="monitor/public/local-races.json"),
            lambda z: z["files"][0].update(status="renamed"),
            lambda z: z["files"].append({"filename":"unrelated"}),
        ]:
            with self.subTest(patcher=patcher):
                v=deepcopy(self.sig)
                patcher(v)
                with self.assertRaises(ValueError):
                    attest_commit_shape(v,self.sha)

    def test_immediate_and_resume_share_native_proof(self):
        self.sig["commit"]["committer"]["date"]=self.recorded
        synthetic={"stream_id":"LOCAL","race_id":self.race_id}
        plan={"actions":{"run_id":"11","run_attempt":"2"},"locked_at":"2026-12-04T18:30:00+09:00"}
        row={**synthetic,"ticket_plan":plan}
        old={"races":[synthetic]}
        final={"races":[row]}
        ledger=object.__new__(GitHubLedger)
        ledger.file=lambda path,ref="main": (old,"e"*40) if ref==self.parent else (final,self.blob)
        ledger.request=lambda endpoint, value=None: [self.sig] if endpoint.startswith("/commits?") else self.sig
        ledger.run_meta=lambda run,attempt: {"run_started_at":"2026-12-04T09:29:00Z"}
        ctx={"sha":self.sha,"committer":{"date":self.recorded}}
        self.assertEqual(ledger.read_receipt(row,ctx)[0]["server_attribution"]["blob"],self.blob)
        self.assertEqual(ledger.recover_receipt(row)[0],ledger.read_receipt(row,ctx)[0])
        self.sig["files"][0]["sha"]="f"*40
        with self.assertRaisesRegex(ValueError,"readback"):
            ledger.read_receipt(row,ctx)
        self.sig["commit"]["verification"]["verified"]=False
        with self.assertRaisesRegex(ValueError,"signature"):
            ledger.recover_receipt(row)

    def test_scheduled_pass_recovers_partial_program_without_backdating(self):
        day=date(2026,12,4)
        one={"race_id":"20261204-ohi-1r","race_date":str(day),"stream_id":"LOCAL",
             "basho":"大井","race_number":1,"post_time":"2026-12-04T14:30:00+09:00",
             "program_source":"https://www.keiba.go.jp/KeibaWeb/TodayRaceInfo/RaceList?k_babaCode=20",
             "notes":"original"}
        two={**one,"race_id":"20261204-ohi-2r","race_number":2,"post_time":"2026-12-04T15:00:00+09:00"}
        class FakeLedger:
            def __init__(self):
                self.rows={"races":[one],"JRA_private_field":"unchanged"}
                self.writes=0
            def read(self): return deepcopy(self.rows),str(self.writes)
            def write(self, latest, version, message):
                assert version==str(self.writes)
                self.rows=latest
                self.writes+=1
                return {"ok":True}
        class FakeOfficial:
            limited={}
            def get(self, url): raise AssertionError("cannot request odds outside the window")
        db=FakeLedger()
        self.assertFalse(coverage_valid(db.rows,day))
        now=lambda:when("2026-12-04T19:30:00+09:00")
        with patch("ml_pipeline.local_cycle.run_cycle.program.collect",return_value=([one,two],[])) as collect:
            cycle(db,FakeOfficial(),day,"cycle",True,now=now)
            cycle(db,FakeOfficial(),day,"cycle",True,now=now)
            collect.assert_called_once()
        self.assertTrue(coverage_valid(db.rows,day))
        self.assertEqual(db.writes,1)
        self.assertEqual(db.rows["races"],[one,two])
        self.assertEqual(db.rows["JRA_private_field"],"unchanged")

    def test_watchdog_grace_latest_heartbeat_and_issue_dedup(self):
        now=when("2026-12-04T10:55:00+09:00")
        run={"databaseId":41,"event":"schedule","headBranch":"main","status":"completed","createdAt":"2026-12-04T01:11:00Z"}
        heartbeat={"run_id":"41","finished_at":"2026-12-04T10:15:00+09:00","writes_enabled":True}
        self.assertEqual(inspect(when("2026-12-04T10:25:00+09:00"),[],{},[])["status"],"outside_due_window")
        self.assertEqual(inspect(now,[],{},[])["status"],"missing_schedule")
        self.assertTrue(inspect(now,[run],{},[])["open_issue"])
        self.assertFalse(inspect(now,[run],{},[{"title":ISSUE,"state":"OPEN"}])["open_issue"])
        self.assertTrue(inspect(now,[run],{},[{"title":ISSUE+" test","state":"OPEN"}])["open_issue"])
        self.assertEqual(inspect(now,[{**run,"event":"workflow_dispatch"}],heartbeat,[])["status"],"missing_schedule")
        self.assertEqual(inspect(now,[{**run,"status":"in_progress"}],{},[])["status"],"scheduled_in_progress")
        self.assertEqual(inspect(now,[run],{**heartbeat,"writes_enabled":False},[])["status"],"missing_heartbeat")
        self.assertEqual(inspect(now,[run],heartbeat,[])["status"],"received")


    def test_contents_conflict_is_bounded_and_sanitized(self):
        adapter=object.__new__(GitHubLedger)
        token='ghs_MUST_NOT_PRINT'
        body={'message':'GH013','errors':[{'message':'Changes must be made through a pull request. '+token}],'content':'source-secret'}
        error=HTTPError('https://api.github.com/internal',409,token,
                        {'X-GitHub-Request-Id':'DEAD:BEEF:1234:5678'},io.BytesIO(json.dumps(body).encode()))
        def put(*_): raise error
        def missing(*_): raise HTTPError('https://api.github.com/internal',404,'Not Found',{},None)
        adapter.request=put
        adapter.file=missing
        output=io.StringIO()
        with redirect_stdout(output),self.assertRaises(ContentsWriteConflict) as raised:
            adapter.put(META, {'source':'private-content'},None,'private-message')
        result=json.loads(str(raised.exception))
        self.assertEqual(result,{'status':409,'target':'heartbeat','readback':'path_not_found','retryable':False,
                                 'github_reason':'pull_request_required','request_id':'DEAD:BEEF:1234:5678'})
        for secret in (token,'source-secret','private-content','private-message','https://api.github.com/internal'):
            self.assertNotIn(secret,output.getvalue()+str(raised.exception))

    def test_contents_conflict_retries_only_a_changed_blob(self):
        adapter=object.__new__(GitHubLedger)
        for code,actual,expected,exc in [(409,'b'*40,'a'*40,StaleSnapshot),(422,'a'*40,'a'*40,ContentsWriteConflict)]:
            with self.subTest(code=code):
                def put(*_):
                    raise HTTPError('https://api.github.com/internal',code,'Conflict',
                                    {'X-GitHub-Request-Id':'secret-invalid'},io.BytesIO(b'x'*5000))
                adapter.request=put
                adapter.file=lambda _: ({},actual)
                output=io.StringIO()
                with redirect_stdout(output),self.assertRaises(exc):
                    adapter.put(PATH,{},expected,'private-message')
                captured=json.loads(output.getvalue().partition('LOCAL Contents conflict ')[2])
                self.assertEqual(captured['retryable'],actual!=expected)
                self.assertEqual(captured['github_reason'],'unclassified')
                self.assertIsNone(captured['request_id'])
