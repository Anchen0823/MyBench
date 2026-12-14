"""Unit tests for trusted non-container components; no private answer key."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import bench
import judge
import leaderboard


class CoreTests(unittest.TestCase):
    def test_integer(self):
        self.assertTrue(judge.exact_integer(b"000123\n","123"))
        self.assertFalse(judge.exact_integer(b"123.0","123"))
        self.assertFalse(judge.exact_integer(None,"123"))

    def test_oracle(self):
        self.assertEqual(judge.brute([1,2,1,2,1,2,3,3,3,1,1,1]),7)
        self.assertEqual(judge.brute([4]*6),5)
        self.assertEqual(judge.small_alphabet([0,1,0,1,0,1],2),1)
        for a,want in list(judge.cases("unit-test"))[:30]:
            self.assertEqual(judge.brute(a),want)

    def test_audit(self):
        self.assertEqual(judge.parse_axioms("'mybench_verified_v01' depends on axioms: [propext, Classical.choice]"),{"propext","Classical.choice"})
        self.assertEqual(judge.parse_axioms("'mybench_verified_v01' does not depend on any axioms"),set())
        self.assertIsNone(judge.parse_axioms("not an audit"))

    def test_timer(self):
        with tempfile.TemporaryDirectory() as tmp:
            run=Path(tmp)/"r1"
            bench.initialize(run,"example","agent","max","test")
            bench.start(run,"Q001","operator")
            bench.finish(run,"Q001")
            self.assertGreaterEqual(bench.load(run/"timings.json")["Q001"]["duration_ms"],0)
            with self.assertRaises(ValueError):
                bench.start(run,"Q001","operator")

    def test_leaderboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"results").mkdir()
            (root/"questions/v0.1").mkdir(parents=True)
            (root/"questions/v0.1/suite.json").write_text(json.dumps(bench.SUITE),encoding="utf-8")
            for rid,score,t in [("slow",10,30),("fast",10,20),("pending",None,1)]:
                r={"schema":1,"run_id":rid,"suite":"v0.1","track":"agent","model":rid,"config":"test",
                   "questions":{q:{"score":score,"duration_ms":t} for q in bench.IDS}}
                (root/"results"/(rid+".json")).write_text(json.dumps(r),encoding="utf-8")
            rows=leaderboard.aggregate(root)[0]["runs"]
            self.assertEqual([r["run_id"] for r in rows],["fast","slow","pending"])
            self.assertEqual([r["rank"] for r in rows],[1,2,None])

if __name__=="__main__":
    unittest.main()
