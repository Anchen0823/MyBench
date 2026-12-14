import sys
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


if __name__=="__main__":
    unittest.main()
