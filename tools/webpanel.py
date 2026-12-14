"""Local-only MyBench dashboard. Python 3.10+, no third-party packages."""
import argparse
import datetime as dt
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import bench
import leaderboard

ROOT=bench.ROOT
ASSETS=ROOT/"web"
RUN_ID=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\Z")
MODEL_ID=re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:@+#-]{0,199}\Z")
ACTIVE_PHASES={"preparing","awaiting_start","awaiting_finish","running","capturing","grading"}


def read_json(path,default=None):
    try:
        return bench.load(path)
    except (FileNotFoundError,PermissionError,json.JSONDecodeError):
        return default


def text_field(data,name,max_length=300,required=True):
    value=data.get(name,"")
    if not isinstance(value,str) or len(value)>max_length or "\x00" in value:
        raise ValueError("Invalid field: "+name)
    value=value.strip()
    if required and not value:
        raise ValueError("Required field: "+name)
    return value


class Manager:
    def __init__(self,home,key=None,cpp_image="gcc:14.2.0",lean_image=None,profiles=None,
                 clear_detached=False,root=ROOT):
        self.root=Path(root).resolve()
        self.home=Path(home).resolve()
        if self.home.is_relative_to(self.root):
            raise ValueError("Data directory must be outside admin repository")
        self.key=Path(key).resolve() if key else self.home/"private"/(bench.SUITE["suite"]+".json")
        self.cpp_image=cpp_image
        self.lean_image=lean_image
        self.profiles=profiles or {}
        self.lock=threading.RLock()
        self.proc=None
        self.sent_nonce=None
        self.dir=self.home/"dashboard"
        (self.dir/"logs").mkdir(parents=True,exist_ok=True)
        self.job_path=self.dir/"job.json"
        self.job=read_json(self.job_path,{})
        if self.job.get("status")=="active":
            self.job["status"]="detached"
            bench.save(self.job_path,self.job)
        if self.job.get("status")=="detached" and clear_detached:
            self.job["status"]="operator_cleared"
            bench.save(self.job_path,self.job)

    def refresh(self):
        if self.proc is not None and self.proc.poll() is not None:
            self.job.update(status="exited",exit_code=self.proc.returncode,ended_at=bench.now())
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc=None
            bench.save(self.job_path,self.job)

    def ensure_idle(self):
        self.refresh()
        if self.proc is not None or self.job.get("status") in ("active","detached"):
            raise ValueError("Another dashboard job is active or detached; review it first")

    def run_path(self,rid):
        if not isinstance(rid,str) or not RUN_ID.fullmatch(rid):
            raise ValueError("Invalid run ID")
        path=self.home/"runs"/rid
        if path.is_symlink() or not path.resolve().is_relative_to((self.home/"runs").resolve()):
            raise ValueError("Invalid run path")
        return path

    def start(self,data):
        with self.lock:
            self.ensure_idle()
            model=text_field(data,"model",160)
            mode=text_field(data,"mode",20)
            config=text_field(data,"config",500)
            harness=text_field(data,"harness",200)
            rid=text_field(data,"run_id",96,False)
            if not rid:
                slug=re.sub(r"[^A-Za-z0-9_.-]+","-",model).strip("-.")[:45] or "model"
                rid=slug+"-"+dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            if self.run_path(rid).exists() or (self.home/"workspaces"/rid).exists():
                raise ValueError("Run ID already exists")
            timeout=data.get("timeout",1800)
            if type(timeout) is not int or not 0<=timeout<=86400:
                raise ValueError("Timeout must be an integer between 0 and 86400")
            args=["--run-id",rid,"--model="+model,"--mode",mode,"--config="+config,
                  "--harness="+harness,"--timeout",str(timeout)]
            if mode=="opencode":
                mid=text_field(data,"opencode_model",200)
                if not MODEL_ID.fullmatch(mid):
                    raise ValueError("Invalid provider/model ID")
                if not shutil.which("opencode"):
                    raise ValueError("OpenCode CLI not found on PATH")
                args+=["--opencode-model="+mid]
            elif mode=="custom":
                name=text_field(data,"profile",80)
                if name not in self.profiles:
                    raise ValueError("Unknown administrator-configured profile")
                args+=["--command-file",str(self.profiles[name])]
            elif mode!="gui":
                raise ValueError("Unknown mode")
            if data.get("no_grade") is True:
                args+=["--no-grade"]
            self.spawn(rid,"run",args,mode,model)
            return {"run_id":rid}

    def spawn(self,rid,action,args,mode,model):
        cmd=[sys.executable,"-u",str(self.root/"tools/runner.py"),"--home",str(self.home),
             "--key",str(self.key),"--cpp-image",self.cpp_image]
        if self.lean_image:
            cmd+=["--lean-image",self.lean_image]
        cmd+=args
        log=self.dir/"logs"/(rid+".log")
        with log.open("ab") as out:
            out.write(("\n--- "+action+" "+bench.now()+" ---\n").encode())
            out.flush()
            self.proc=subprocess.Popen(cmd,cwd=self.root,stdin=subprocess.PIPE,
                                       stdout=out,stderr=subprocess.STDOUT)
        self.sent_nonce=None
        self.job={"run_id":rid,"action":action,"mode":mode,"model":model,"status":"active",
                  "pid":self.proc.pid,"started_at":bench.now()}
        bench.save(self.job_path,self.job)

    def followup(self,data,action):
        with self.lock:
            self.ensure_idle()
            rid=text_field(data,"run_id",96)
            run=self.run_path(rid)
            manifest=read_json(run/"manifest.json",{})
            state=read_json(run/"runner.json",{})
            if not manifest or not state:
                raise ValueError("No captured runner state for this run")
            if manifest.get("benchmark_revision")!=self.revision():
                raise ValueError("Use the original benchmark revision for resume/regrade")
            done=set(state.get("completed",{}))
            if action=="grade":
                if done!=set(bench.IDS):
                    raise ValueError("Capture all questions before grading")
                args=["--grade-only",rid]
            else:
                if done==set(bench.IDS):
                    raise ValueError("All answers captured; use grade")
                if set(read_json(run/"timings.json",{}))-done:
                    raise ValueError("An uncaptured attempt needs manual review; do not reset it")
                args=["--resume",rid]
            self.spawn(rid,action,args,state.get("mode","gui"),manifest.get("model",""))
            return {"run_id":rid}

    def revision(self):
        return subprocess.check_output(["git","-C",str(self.root),"rev-parse","HEAD"],text=True).strip()

    def control(self,data,stop=False):
        with self.lock:
            self.refresh()
            rid=text_field(data,"run_id",96)
            if self.proc is None or self.job.get("run_id")!=rid:
                raise ValueError("No active local job for this run")
            run=self.run_path(rid)
            phase=read_json(run/"progress.json",{})
            nonce=text_field(data,"nonce",64)
            if not nonce or nonce!=phase.get("nonce") or nonce==self.sent_nonce:
                raise ValueError("The phase changed or this action was already sent")
            state=phase.get("phase")
            if state in ("awaiting_start","awaiting_finish"):
                if stop and state=="awaiting_finish" and data.get("agent_stopped") is not True:
                    raise ValueError("Confirm the external GUI agent is stopped before capture")
                self.proc.stdin.write(b"stop\n" if stop else b"\n")
                self.proc.stdin.flush()
            elif stop and state=="running":
                (run/"stop.request").touch()
            else:
                raise ValueError("Action is unavailable in this phase")
            self.sent_nonce=nonce
            return {"accepted":True}

    def summary(self,run,revision):
        m=read_json(run/"manifest.json",{})
        state=read_json(run/"runner.json",{})
        progress=read_json(run/"progress.json",{})
        times=read_json(run/"timings.json",{})
        result=read_json(self.root/"results"/(run.name+".json"),{})
        done=state.get("completed",{})
        active=self.proc is not None and self.job.get("run_id")==run.name
        phase=progress.get("phase","unknown")
        if active and self.job.get("action") in ("resume","grade") and phase not in ACTIVE_PHASES:
            phase="preparing"
        detached=self.job.get("status")=="detached" and self.job.get("run_id")==run.name
        if detached:
            phase="detached"
        elif not active and phase in ACTIVE_PHASES:
            phase="interrupted"
        rows=[]
        for q in bench.SUITE["questions"]:
            qid=q["id"]
            t=times.get(qid,{})
            score=result.get("questions",{}).get(qid,{})
            capture=done.get(qid,{})
            rows.append({"id":qid,"title":q["title"],"points":q["points"],
                         "captured":qid in done,"files":capture.get("files",[]),
                         "timed_out":capture.get("timed_out",False),
                         "started_at":t.get("started_at"),"duration_ms":t.get("duration_ms"),
                         "score":score.get("score"),"grade_status":score.get("status")})
        same_revision=m.get("benchmark_revision")==revision
        all_done=set(done)==set(bench.IDS)
        has_uncaptured=bool(set(times)-set(done))
        return {"run_id":run.name,"model":m.get("model",self.job.get("model") if active else "Unknown"),
                "mode":state.get("mode"),"config":m.get("config"),"harness":m.get("harness"),
                "created_at":m.get("created_at"),"phase":phase,"qid":progress.get("qid"),
                "nonce":progress.get("nonce") if active and progress.get("nonce")!=self.sent_nonce else None,
                "workspace":progress.get("workspace") if active else None,
                "prompt":progress.get("prompt") if active else None,
                "reason":progress.get("reason"),"active":active,"questions":rows,
                "can_resume":bool(state and same_revision and not all_done and not has_uncaptured),
                "can_grade":bool(state and same_revision and all_done),"graded":bool(result),
                "evidence":str(run/"evidence") if state else None,
                "revision":m.get("benchmark_revision")}

    def state(self):
        with self.lock:
            self.refresh()
            revision=self.revision()
            runs=[self.summary(p,revision) for p in (self.home/"runs").glob("*")
                  if p.is_dir() and not p.is_symlink() and RUN_ID.fullmatch(p.name)]
            if self.proc is not None and not any(r["run_id"]==self.job["run_id"] for r in runs):
                runs.append(self.summary(self.run_path(self.job["run_id"]),revision))
            runs.sort(key=lambda r:(r.get("created_at") or "",r["run_id"]),reverse=True)
            return {"suite":bench.SUITE["suite"],"questions":bench.SUITE["questions"],
                    "job":self.job,"busy":self.proc is not None or self.job.get("status")=="detached",
                    "runs":runs,"leaderboard":leaderboard.aggregate(self.root),
                    "environment":{"git":bool(shutil.which("git")),"docker":bool(shutil.which("docker")),
                                   "opencode":bool(shutil.which("opencode")),"key_present":self.key.is_file(),
                                   "lean_configured":bool(self.lean_image)},
                    "profiles":sorted(self.profiles)}

    def tail(self,rid,kind):
        run=self.run_path(rid)
        if kind=="runner":
            path=self.dir/"logs"/(rid+".log")
        elif kind in bench.IDS:
            path=run/(kind+".log")
        else:
            raise ValueError("Invalid log kind")
        if not path.is_file() or path.is_symlink():
            return ""
        with path.open("rb") as f:
            f.seek(max(0,path.stat().st_size-40000))
            return f.read(40000).decode("utf-8",errors="replace")

    def models(self):
        if not shutil.which("opencode"):
            raise ValueError("OpenCode CLI not found")
        p=subprocess.run(["opencode","models"],cwd=self.root,capture_output=True,timeout=25,
                         text=True,encoding="utf-8",errors="replace")
        if p.returncode:
            raise ValueError("OpenCode model listing failed; verify provider login in terminal")
        ids=sorted({s.strip() for s in p.stdout.splitlines() if "/" in s and MODEL_ID.fullmatch(s.strip())})
        return {"models":ids[:3000]}


class Handler(BaseHTTPRequestHandler):
    server_version="MyBench"
    sys_version=""

    def log_message(self,fmt,*args):
        # Do not log requests or access tokens.
        pass

    def send_data(self,code,content,mime):
        self.send_response(code)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(content)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(content)

    def json(self,code,data):
        self.send_data(code,json.dumps(data,ensure_ascii=False).encode("utf-8"),"application/json; charset=utf-8")

    def valid_host(self):
        return self.headers.get("Host")==self.server.expected_host

    def authorized(self,post=False):
        token=self.headers.get("X-MyBench-Token","")
        if not self.valid_host() or not secrets.compare_digest(token.encode(),self.server.token.encode()):
            return False
        if post and self.headers.get("Origin")!="http://"+self.server.expected_host:
            return False
        return True

    def do_GET(self):
        if not self.valid_host():
            return self.json(403,{"error":"Host rejected"})
        parts=urlsplit(self.path)
        route=parts.path
        static={"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),"/style.css":("style.css","text/css")}
        if route in static:
            name,mime=static[route]
            data=(ASSETS/name).read_bytes()
            if route=="/":
                data=data.replace(b"__MYBENCH_TOKEN__",self.server.token.encode())
            return self.send_data(200,data,mime+"; charset=utf-8")
        if not self.authorized():
            return self.json(403,{"error":"Authorization rejected"})
        try:
            if route=="/api/state":
                return self.json(200,self.server.manager.state())
            if route=="/api/log":
                q=parse_qs(parts.query)
                return self.json(200,{"text":self.server.manager.tail(q.get("run",[""])[0],q.get("kind",["runner"])[0])})
            return self.json(404,{"error":"Not found"})
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            return self.json(400,{"error":str(exc)})

    def do_POST(self):
        if not self.authorized(post=True):
            return self.json(403,{"error":"Origin or authorization rejected"})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=16384 or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                raise ValueError("Expected a small JSON body")
            data=json.loads(self.rfile.read(length))
            if not isinstance(data,dict):
                raise ValueError("Expected a JSON object")
            manager=self.server.manager
            actions={"/api/start":manager.start,"/api/advance":manager.control,
                     "/api/stop":lambda d:manager.control(d,True),"/api/resume":lambda d:manager.followup(d,"resume"),
                     "/api/grade":lambda d:manager.followup(d,"grade"),"/api/models":lambda d:manager.models()}
            action=actions.get(urlsplit(self.path).path)
            if action is None:
                return self.json(404,{"error":"Not found"})
            return self.json(200,action(data))
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            return self.json(400,{"error":str(exc)})


def server_for(manager,port):
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    server.manager=manager
    server.token=secrets.token_urlsafe(32)
    server.expected_host=f"127.0.0.1:{server.server_address[1]}"
    return server


def lock_dashboard(home):
    """Prevent two dashboard instances on different ports from managing one data root."""
    directory=Path(home).resolve()/"dashboard"
    directory.mkdir(parents=True,exist_ok=True)
    f=(directory/"server.lock").open("a+b")
    f.seek(0,2)
    if f.tell()==0:
        f.write(b"\0")
        f.flush()
    f.seek(0)
    try:
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError as exc:
        f.close()
        raise ValueError("Another dashboard holds the data directory lock") from exc
    return f


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--home",type=Path,default=ROOT.parent)
    p.add_argument("--port",type=int,default=8765)
    p.add_argument("--key",type=Path)
    p.add_argument("--cpp-image",default="gcc:14.2.0")
    p.add_argument("--lean-image")
    p.add_argument("--profiles",type=Path,help="Trusted local JSON mapping profile names to command JSON files")
    p.add_argument("--no-open",action="store_true")
    p.add_argument("--clear-detached",action="store_true",help="Use only after manually verifying prior processes stopped")
    a=p.parse_args()
    profiles={}
    if a.profiles:
        raw=bench.load(a.profiles)
        if not isinstance(raw,dict):
            p.error("Profiles must be an object")
        for name,path in raw.items():
            if not isinstance(name,str) or not isinstance(path,str):
                p.error("Profiles must map names to paths")
            profiles[name]=(a.profiles.resolve().parent/path).resolve()
            if not profiles[name].is_file():
                p.error("Profile command file not found: "+name)
    # Bind before starting the manager, so another dashboard at the same port cannot touch job state.
    if a.home.resolve().is_relative_to(ROOT.resolve()):
        p.error("Data directory must be outside admin repository")
    server=server_for(None,a.port)
    held=None
    try:
        held=lock_dashboard(a.home)
        server.manager=Manager(a.home,a.key,a.cpp_image,a.lean_image,profiles,a.clear_detached)
        url="http://"+server.expected_host
        print("MyBench dashboard:",url,flush=True)
        print("Keep this terminal open during evaluations. Local access only.",flush=True)
        if not a.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            with server.manager.lock:
                server.manager.refresh()
                if server.manager.proc is not None:
                    print("\nActive runner may continue or lose GUI stdin; reopen only after checking processes.")
                    server.manager.job["status"]="detached"
                    bench.save(server.manager.job_path,server.manager.job)
        finally:
            server.server_close()
    except Exception:
        server.server_close()
        raise
    finally:
        if held is not None:
            held.close()


if __name__=="__main__":
    main()
