from datetime import date, datetime
from io import BytesIO
import json
from urllib.error import HTTPError
import unittest

from .nar import card, odds, refund, Official, LimitedVenue, JST, url_for
from .public_witness import exported
from . import test_lifecycle

DAY = date(2026,12,4)
POST = datetime(2026,12,4,18,55,tzinfo=JST)
HEAD = "<h4>2026年12月4日（金） 大 井 第9競走 18:55発走</h4>"


class NarFixtures(unittest.TestCase):
    def test_card_and_market_link_identity(self):
        html = HEAD + """<table><tr><td class="horseNum">1</td><td><a class="horseName">A</a></td>
        <td><div class="raceInfo"><span class="pastRank">1</span></div></td>
        <td><div class="raceInfo"><span class="pastRank">取消</span></div></td>
        <td><div class="raceInfo"><span class="pastRank">2</span></div></td></tr>
        <tr><td class="horseNum">2</td><td><a class="horseName">B</a></td></tr></table>"""
        runners = card(html,DAY,"大井",9,POST)
        self.assertEqual(runners[1]["last5_top3"],2)
        market = HEAD + """<h4>単勝・複勝 オッズ （18:20 現在）</h4><table class="odd_popular_table_02">
            <tr><td>1</td><td>1</td><td>A</td><td>2.1</td><td></td></tr>
            <tr><td>2</td><td>B</td><td>-</td><td>取消</td></tr></table>"""
        instant, rows = odds(market,DAY,"大井",9,POST,runners)
        self.assertEqual(instant.minute,20)
        self.assertEqual([x["withdrawn"] for x in rows],[False, True])
        self.assertRaises(ValueError,odds,market,DAY,"大井",8,POST,runners)
        self.assertRaises(ValueError,odds,market.replace(">B<",">C<"),DAY,"大井",9,POST,runners)

    def test_refund_pending_final_and_three_pairs(self):
        header='<h3 class="refund">2026年12月4日（金） 大井競馬場 払戻金</h3>'
        start='<div class="roundWrapper"><p class="roundNum">2R</p>'
        self.assertIsNone(refund(header+start+'</div>',DAY,"20","大井",2))
        tbl = '<table class="raceResult">'
        for r,b,n in [(1,1,2),(2,2,7),(3,3,3)]:
            tbl += f"<tr><td>{r}</td><td>{b}</td><td>{n}</td><td>A</td><td>B</td></tr>"
        tbl += "</table><table>"
        for label, pair, amount in [("ワイド","7-2","1,200円"),("","2-3","180円"),("","3-7","180円")]:
            tbl += f"<tr><th>{label}</th><td>{pair}</td><td>{amount}</td><td></td></tr>"
        link = '<a class="resultBtn" href="../TodayRaceInfo/RaceMarkTable?k_raceDate=2026%2F12%2F04&amp;k_raceNo=2&amp;k_babaCode=20">競走成績</a>'
        page = header+start+link+tbl+"</table></div>"
        _, finishing, pay = refund(page,DAY,"20","大井",2)
        self.assertEqual(finishing,[2,7,3])
        self.assertEqual(pay,{"wide:2-7":1200,"wide:2-3":180,"wide:3-7":180})
        self.assertRaises(ValueError,refund,page.replace("3-7","2-3"),DAY,"20","大井",2)

    def test_rate_limit_stops_venue_and_global_pacing_keeps_other_venue(self):
        class Fake:
            history = []
            def open(self,request,timeout):
                self.history.append(request.full_url)
                raise HTTPError(request.full_url,429 if "Code=20" in request.full_url else 403,"fixture",{},BytesIO())
        adapter = Fake()
        wait = []
        fetcher = Official(adapter,monotonic=lambda: 100,sleep=wait.append)
        for endpoint in ("DebaTable","OddsTanFuku"):
            self.assertRaises(LimitedVenue,fetcher.get,url_for(endpoint,DAY,"20",9))
        self.assertRaises(LimitedVenue,fetcher.get,url_for("DebaTable",DAY,"27",9))
        self.assertEqual(len(adapter.history),2)
        self.assertEqual(wait,[3])

    def test_no_witness_and_mismatched_witness_fail_closed(self):
        case = test_lifecycle.Lifecycle()
        case.setUp()
        row = case.verified["races"][1]
        receipt=row["lock_receipt"]
        manifest = {"version":1,"races":{case.rid: {"post_time":row["post_time"],
            "ticket_plan":row["ticket_plan"],"lock_receipt":receipt}}}
        self.assertEqual(exported(case.verified,manifest)["races"],{})
        row["ticket_plan"]["actions"]={"run_id":"1","run_attempt":"1"}
        from .lifecycle import digest
        receipt["plan_sha256"] = digest(row["ticket_plan"])
        self.assertEqual(len(exported(case.verified,manifest)["races"]),1)
        bad=json.loads(json.dumps(manifest))
        bad["races"][case.rid]["lock_receipt"]["recorded_at"]="2026-12-04T18:20:00+09:00"
        self.assertEqual(exported(case.verified,bad)["races"],{})
