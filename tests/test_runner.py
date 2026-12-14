import sys
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import runner


class RunnerTests(unittest.TestCase):
    def test_question_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            q=runner.SUITE["questions"][0]
            work=root/"Q001"
            runner.make_question(work,q)
            self.assertTrue((work/"questions/v0.1/Q001.md").is_file())
            for path in ["questions/v0.1/Q002.md","tools","results"]:
                self.assertFalse((work/path).exists())
            evidence=root/"evidence"
            evidence.mkdir()
            runner.init_git(evidence)
            (work/"submission/Q001/answer.txt").write_text("123\n")
            (work/"submission/Q001/other.txt").write_text("ignored")
            snap=runner.snapshot(work,evidence,q)
            self.assertEqual(snap["files"],["answer.txt"])
            self.assertEqual(runner.git(evidence,"show","HEAD:submission/Q001/answer.txt"),"123")
            self.assertFalse((evidence/"submission/Q001/other.txt").exists())

    def test_cli_and_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            result=runner.run_cli([sys.executable,"-c","from pathlib import Path; Path('test').write_text('ok')"],root,"Q001",root/"log",10)
            self.assertEqual(result,(0,False))
            self.assertEqual((root/"test").read_text(),"ok")
            result=runner.run_cli([sys.executable,"-c","import time; time.sleep(10)"],root,"Q001",root/"timeout",1)
            self.assertEqual(result,(124,True))

    def test_placeholders(self):
        self.assertEqual(runner.expand(["agent","--qid={qid}","{prompt}"],Path("/tmp/work"),"Q002"),
                         ["agent","--qid=Q002",runner.PROMPT])

    def test_reject_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            work=root/"work"
            work.mkdir()
            (root/"private.txt").write_text("private")
            try:
                (work/"link").symlink_to(root/"private.txt")
            except OSError:
                self.skipTest("symlink unavailable")
            with self.assertRaises(ValueError):
                runner.normal_file(work,Path("link"))


    def test_full_mock_run(self):
        # No real model, API keys, Docker, or actual Q001 answer are used.
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            admin=home/"admin"
            admin.mkdir()
            for dirname in ("tools","questions"):
                shutil.copytree(ROOT/dirname,admin/dirname,ignore=shutil.ignore_patterns("__pycache__"))
            (admin/"results").mkdir()
            runner.init_git(admin)
            runner.commit(admin,"Mock benchmark","tools","questions")
            key=home/"private"/"v0.1.json"
            key.parent.mkdir()
            key.write_text(json.dumps({"suite":"v0.1","Q001":"123","Q002_seed":"mock"}))
            command=home/"command.json"
            fake=("from pathlib import Path; import sys; "
                  "p=Path('submission')/sys.argv[1]; "
                  "(p/'answer.txt').write_text('123') if sys.argv[1]=='Q001' else None")
            command.write_text(json.dumps([sys.executable,"-c",fake,"{qid}","{prompt}"]))
            subprocess.run([sys.executable,str(admin/"tools/runner.py"),
                            "--home",str(home),"--mode","custom","--model","MOCK",
                            "--config","test","--harness","mock subprocess","--run-id","mock-r1",
                            "--command-file",str(command),"--timeout","10"],check=True,capture_output=True,timeout=40)
            result=json.loads((admin/"results/mock-r1.json").read_text())
            self.assertEqual([result["questions"][q]["score"] for q in ("Q001","Q002","Q003")],[10,0,0])
            self.assertTrue(all(v["duration_ms"]>=0 for v in result["questions"].values()))
            self.assertEqual(len(result["runner"]),3)
            self.assertIn("MOCK",(admin/"LEADERBOARD.md").read_text(encoding="utf-8"))
            self.assertEqual(runner.git(home/"runs/mock-r1/evidence","rev-list","--count","HEAD"),"4")


if __name__=="__main__":
    unittest.main()
