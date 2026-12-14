"""Exercise the local HTTP API with a synthetic agent and key, never real model credentials."""
import http.client
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import runner
import webpanel


class WebPanelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.home=Path(self.tmp.name)
        self.admin=self.home/"admin"
        self.admin.mkdir()
        for dirname in ("tools","questions"):
            shutil.copytree(ROOT/dirname,self.admin/dirname,ignore=shutil.ignore_patterns("__pycache__"))
        (self.admin/"results").mkdir()
        runner.init_git(self.admin)
        runner.commit(self.admin,"Mock benchmark","tools","questions")
        key=self.home/"private"/"v0.1.json"
        key.parent.mkdir()
        key.write_text(json.dumps({"suite":"v0.1","Q001":"123","Q002_seed":"mock"}))
        profile=self.home/"mock.json"
        profile.write_text(json.dumps([sys.executable,"-c",
             "from pathlib import Path; import sys; (Path('submission')/sys.argv[1]/'answer.txt').write_text('123') if sys.argv[1]=='Q001' else None",
             "{qid}","{prompt}"]))
        self.manager=webpanel.Manager(self.home,profiles={"mock":profile},root=self.admin)
        self.server=webpanel.server_for(self.manager,0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.origin="http://"+self.server.expected_host

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        with self.manager.lock:
            p=self.manager.proc
            if p is not None:
                if p.poll() is None:
                    # Tests use a synthetic agent only; close GUI input or stop runner.
                    if p.stdin:
                        p.stdin.close()
                    try:
                        p.wait(timeout=3)
                    except Exception:
                        p.kill()
                        p.wait()
                elif p.stdin:
                    p.stdin.close()
        self.tmp.cleanup()

    def req(self,path,data=None,token=True,origin=None,host=None):
        conn=http.client.HTTPConnection("127.0.0.1",self.server.server_address[1],timeout=8)
        headers={}
        if token:
            headers["X-MyBench-Token"]=self.server.token
        if host is not None:
            headers["Host"]=host
        if data is not None:
            headers["Origin"]=origin if origin is not None else self.origin
            headers["Content-Type"]="application/json"
        try:
            conn.request("GET" if data is None else "POST",path,
                         body=None if data is None else json.dumps(data),headers=headers)
            r=conn.getresponse()
            raw=r.read()
            return r.status,raw,r.getheaders()
        finally:
            conn.close()

    def api(self,path,data=None):
        status,raw,_=self.req(path,data)
        self.assertEqual(status,200,raw.decode(errors="replace"))
        return json.loads(raw)

    def poll(self,fn,seconds=25):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            d=self.api("/api/state")
            result=fn(d)
            if result:
                return result
            time.sleep(.15)
        self.fail("Timed out waiting for dashboard phase")

    def start(self,mode,run_id):
        return self.api("/api/start",{"model":"MOCK","mode":mode,"config":"test","harness":"mock",
            "timeout":10,"profile":"mock","run_id":run_id})

    def phase(self,rid,phase,qid=None):
        return self.poll(lambda d:next((r for r in d["runs"] if r["run_id"]==rid and
             r["phase"]==phase and (qid is None or r["qid"]==qid) and r["nonce"]),None))

    def test_security_and_static_assets(self):
        code,body,headers=self.req("/",token=False)
        self.assertEqual(code,200)
        self.assertIn(self.server.token.encode(),body)
        self.assertIn("Content-Security-Policy",dict(headers))
        self.assertEqual(self.req("/app.js",token=False)[0],200)
        self.assertEqual(self.req("/style.css",token=False)[0],200)
        self.assertEqual(self.req("/api/state",token=False)[0],403)
        self.assertEqual(self.req("/api/state",host="evil.example")[0],403)
        self.assertEqual(self.req("/api/start",{},origin="https://evil.example")[0],403)
        self.assertEqual(self.req("/api/log?run=..%2Fprivate&kind=runner")[0],400)
        self.assertEqual(self.req("/private/v0.1.json")[0],404)
        self.assertNotIn(b"Q002_seed",self.req("/api/state")[1])
        self.assertEqual(self.req("/api/start",{"model":"x","mode":"custom","config":"x","harness":"x","profile":"unknown"})[0],400)

    def test_full_http_cli_run(self):
        self.start("custom","mock-cli")
        state=self.poll(lambda d:d if not d["busy"] and d["leaderboard"] else None)
        self.assertEqual(state["job"]["exit_code"],0)
        self.assertEqual(state["leaderboard"][0]["runs"][0]["total_score"],10)
        r=state["runs"][0]
        self.assertEqual(r["phase"],"graded")
        self.assertTrue(all(q["captured"] for q in r["questions"]))
        self.assertTrue(all(q["duration_ms"]>=0 for q in r["questions"]))
        self.assertIn("Result:",self.api("/api/log?run=mock-cli&kind=runner")["text"])
        self.api("/api/grade",{"run_id":"mock-cli"})
        state=self.poll(lambda d:d if not d["busy"] and d["job"]["action"]=="grade" else None)
        self.assertEqual(state["job"]["exit_code"],0)

    def test_gui_nonce_pause_and_resume(self):
        self.start("gui","mock-gui")
        r=self.phase("mock-gui","awaiting_start","Q001")
        payload={"run_id":"mock-gui","nonce":r["nonce"]}
        self.api("/api/advance",payload)
        self.assertEqual(self.req("/api/advance",payload)[0],400)
        r=self.phase("mock-gui","awaiting_finish","Q001")
        work=Path(r["workspace"])
        (work/"submission/Q001/answer.txt").write_text("123")
        self.api("/api/advance",{"run_id":"mock-gui","nonce":r["nonce"]})
        r=self.phase("mock-gui","awaiting_start","Q002")
        self.api("/api/stop",{"run_id":"mock-gui","nonce":r["nonce"]})
        state=self.poll(lambda d:d if not d["busy"] else None)
        self.assertTrue(state["runs"][0]["can_resume"])
        self.api("/api/resume",{"run_id":"mock-gui"})
        r=self.phase("mock-gui","awaiting_start","Q002")
        self.api("/api/stop",{"run_id":"mock-gui","nonce":r["nonce"]})
        state=self.poll(lambda d:d if not d["busy"] else None)
        self.assertTrue(state["runs"][0]["questions"][0]["captured"])
        self.assertFalse(state["runs"][0]["questions"][1]["captured"])

    def test_lock(self):
        held=webpanel.lock_dashboard(self.home)
        try:
            with self.assertRaises(ValueError):
                webpanel.lock_dashboard(self.home)
        finally:
            held.close()


if __name__=="__main__":
    unittest.main()
