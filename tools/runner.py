"""Operator-owned MyBench runner: isolated question folders, timing, evidence and grading."""
import argparse
import datetime as dt
import os
import re
import secrets
import time
import shutil
import signal
import stat
import subprocess
import sys
from pathlib import Path

import bench
import judge

ROOT = bench.ROOT
SUITE = bench.SUITE
PROMPT = ("你正在参加 MyBench 独立模型评测。请阅读当前目录 AGENTS.md 和 PROMPT.md，"
          "仅完成指定题目，独立验证并保存规定的答卷文件。不要自行评分、计时、推送 Git 或开始其他题目。")
RULES = """# MyBench 独立答题规则

- 当前目录是单题工作区。只读取本目录内的题面、规则和自己生成的文件。
- 不访问父目录、其他题目/模型工作区、评分器、密钥、榜单、历史答案或其他会话。
- 允许本地计算、终端、编译及验证；禁止联网检索、调用其他模型或修改评测环境。
- 仅将最终答卷保存到规定的 submission/Qxxx/ 路径，文件必须为普通文件。
- 不需要 Git commit 或 push；管理员将独立快照、计时、评分。
- 无法完成时保留真实进展，禁止伪造答案或验证结果。完成后停止。
"""


def git(path, *args):
    return subprocess.check_output(["git","-C",str(path),*args],text=True,stderr=subprocess.STDOUT).strip()


def init_git(path):
    git(path,"init","-q")
    git(path,"config","user.name","MyBench Operator")
    git(path,"config","user.email","mybench@localhost")
    hooks=path/".git"/"mybench-empty-hooks"
    hooks.mkdir(exist_ok=True)
    git(path,"config","core.hooksPath",str(hooks.resolve()))


def commit(path,message,*paths):
    if paths:
        git(path,"add","-f","--",*paths)
    git(path,"commit","-q","--allow-empty","-m",message)


def make_question(work,q):
    work.mkdir(parents=True,exist_ok=False)
    qid=q["id"]
    relative=Path("questions")/SUITE["suite"]/(qid+".md")
    target=work/relative
    target.parent.mkdir(parents=True)
    shutil.copyfile(ROOT/relative,target)
    (work/"AGENTS.md").write_text(RULES,encoding="utf-8")
    (work/"PROMPT.md").write_text(
        f"# {qid} 正式评测\n\n阅读 {relative.as_posix()}，只完成该题。\n"
        f"提交文件：{', '.join('submission/'+qid+'/'+n for n in q['files'])}。\n"
        "完成后停止，不需要提交 Git。若无法完成，保存实际进展。\n",encoding="utf-8")
    (work/"submission"/qid).mkdir(parents=True)
    init_git(work)
    commit(work,"MyBench single question","AGENTS.md","PROMPT.md","questions")


def normal_file(root,relative):
    p=root
    for part in relative.parts:
        p=p/part
        try:
            info=p.lstat()
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
            raise ValueError("link or reparse point")
    if not p.resolve().is_relative_to(root.resolve()) or not p.is_file():
        raise ValueError("not a regular file inside workspace")
    if p.stat().st_size>judge.LIMIT:
        raise ValueError("file exceeds 1 MiB")
    with p.open("rb") as f:
        data=f.read(judge.LIMIT+1)
    if len(data)>judge.LIMIT:
        raise ValueError("file exceeds 1 MiB")
    return data


def snapshot(work,evidence,q):
    qid=q["id"]
    dest=evidence/"submission"/qid
    dest.mkdir(parents=True,exist_ok=False)
    kept,rejected=[],[]
    for name in q["files"]:
        try:
            data=normal_file(work,Path("submission")/qid/name)
            if data is not None:
                (dest/name).write_bytes(data)
                kept.append(name)
        except (ValueError,OSError):
            rejected.append(name)
    commit(evidence,"Capture "+qid,*[str(Path("submission")/qid/n) for n in kept])
    return {"files":kept,"rejected":rejected,"commit":git(evidence,"rev-parse","HEAD")}


def expand(template,work,qid):
    values={"{prompt}":PROMPT,"{prompt_file}":str(work/"PROMPT.md"),
            "{workspace}":str(work),"{qid}":qid}
    return [re.sub(r"\{(?:prompt|prompt_file|workspace|qid)\}",lambda m:values[m.group()],s) for s in template]


def kill(proc):
    if proc.poll() is not None:
        return
    if os.name=="nt":
        try:
            subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
        except (OSError,subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(proc.pid,signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def run_cli(template,work,qid,log,timeout,stop_file=None):
    flags={"creationflags":subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=="nt" else {"start_new_session":True}
    with log.open("wb") as f:
        proc=subprocess.Popen(expand(template,work,qid),cwd=work,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,**flags)
        try:
            deadline=time.monotonic()+timeout if timeout else None
            while True:
                if stop_file is not None and stop_file.exists():
                    kill(proc)
                    return 130,False
                if deadline is not None and time.monotonic()>=deadline:
                    kill(proc)
                    return 124,True
                try:
                    return proc.wait(timeout=0.25),False
                except subprocess.TimeoutExpired:
                    continue
        except subprocess.TimeoutExpired:
            kill(proc)
            return 124,True
        except KeyboardInterrupt:
            kill(proc)
            return 130,False


def new_run(a,home):
    model=a.model or input("模型准确版本: ").strip()
    config=a.config or input("推理强度/预算/工具: ").strip() or "unspecified"
    harness=a.harness or input("Agent 软件及版本: ").strip() or a.mode
    if not model:
        raise ValueError("Model version required")
    command=None
    if a.mode=="opencode":
        mid=a.opencode_model or input("OpenCode provider/model ID（可含 #variant）: ").strip()
        if not mid:
            raise ValueError("Explicit model ID required")
        command=["opencode","run","--standalone","--model",mid,"{prompt}"]
        config+="; opencode_model="+mid
    elif a.mode=="custom":
        if not a.command_file:
            raise ValueError("--command-file required")
        command=bench.load(a.command_file)
        if not isinstance(command,list) or not command or not all(isinstance(x,str) and x for x in command):
            raise ValueError("Command must be a nonempty JSON string array")
        if not any("{prompt}" in s or "{prompt_file}" in s for s in command):
            raise ValueError("Command requires a prompt placeholder")
    if command and not shutil.which(command[0]):
        raise ValueError("CLI executable unavailable: "+command[0])
    timeout=a.timeout
    if timeout<0:
        raise ValueError("Timeout must be nonnegative")
    config+="; runner="+a.mode+"; "+("operator timing; no enforced deadline" if a.mode=="gui" else f"timeout={timeout or 'none'}s")
    slug=re.sub(r"[^A-Za-z0-9_.-]+","-",model).strip("-.")[:50] or "model"
    rid=a.run_id or slug+"-"+dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}",rid):
        raise ValueError("Invalid run ID")
    run=home/"runs"/rid
    work=home/"workspaces"/rid
    if run.exists() or work.exists():
        raise ValueError("Run already exists; use --resume or new ID")
    bench.initialize(run,model,"agent",config,harness)
    work.mkdir(parents=True)
    evidence=run/"evidence"
    evidence.mkdir()
    init_git(evidence)
    (evidence/"README.md").write_text(f"# MyBench evidence\n\nSuite: {SUITE['suite']}\nRun: {rid}\n",encoding="utf-8")
    commit(evidence,"Initialize evidence","README.md")
    state={"mode":a.mode,"command":command,"timeout":timeout,"completed":{},"work":str(work),
           "evidence":str(evidence),"key":str(a.key.resolve() if a.key else home/"private"/(SUITE["suite"]+".json")),
           "cpp_image":a.cpp_image or "gcc:14.2.0","lean_image":a.lean_image}
    bench.save(run/"runner.json",state)
    print("Run ID:",rid,flush=True)
    return run,state


def progress(run,phase,qid=None,**extra):
    bench.save(run/"progress.json",{"phase":phase,"qid":qid,"nonce":secrets.token_hex(12),
                                   "updated_at":bench.now(),**extra})


def evaluate(run,state,a):
    progress(run,"grading")
    key=a.key.resolve() if a.key else Path(state["key"])
    if not key.is_file():
        print(f"Private key missing: {key}\nAnswers preserved. Install key, then run --grade-only {run.name}.")
        progress(run,"awaiting_grade",reason="Private key missing")
        return
    result=judge.grade(argparse.Namespace(run=run,checkout=Path(state["evidence"]),key=key,
                      source_url=a.source_url or "",cpp_image=a.cpp_image or state["cpp_image"],
                      lean_image=a.lean_image or state["lean_image"]))
    result["runner"]=state["completed"]
    dest=ROOT/"results"/(run.name+".json")
    if dest.exists() and not a.grade_only:
        raise ValueError("Result exists; use --grade-only to re-evaluate captured evidence")
    bench.save(dest,result)
    subprocess.run([sys.executable,str(ROOT/"tools/leaderboard.py")],cwd=ROOT,check=True)
    scores=[x["score"] for x in result["questions"].values()]
    print("\nResult:",sum(x for x in scores if x is not None),"/",sum(q["points"] for q in SUITE["questions"]),
          "(pending)" if None in scores else "")
    for q,v in result["questions"].items():
        print(q,v["status"],"score:",v["score"],"time_ms:",v.get("duration_ms"))
    print(f"Evidence Git: {state['evidence']}\nResult: {dest}\nLeaderboard: {ROOT/'LEADERBOARD.md'}")
    print("Review before publishing. No GitHub push was performed.")
    progress(run,"graded")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--home",type=Path,default=ROOT.parent)
    p.add_argument("--model")
    p.add_argument("--mode",choices=["gui","opencode","custom"],default="gui")
    p.add_argument("--opencode-model")
    p.add_argument("--command-file",type=Path)
    p.add_argument("--config")
    p.add_argument("--harness")
    p.add_argument("--run-id")
    group=p.add_mutually_exclusive_group()
    group.add_argument("--resume",metavar="RUN_ID")
    group.add_argument("--grade-only",metavar="RUN_ID")
    p.add_argument("--timeout",type=int,default=1800)
    p.add_argument("--key",type=Path)
    p.add_argument("--cpp-image")
    p.add_argument("--lean-image")
    p.add_argument("--source-url")
    p.add_argument("--no-grade",action="store_true")
    a=p.parse_args()
    home=a.home.resolve()
    if home.is_relative_to(ROOT.resolve()):
        p.error("--home must be outside the admin repo")
    if a.resume or a.grade_only:
        rid=a.resume or a.grade_only
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}",rid):
            p.error("Invalid run ID")
        run=home/"runs"/rid
        state=bench.load(run/"runner.json")
        if bench.load(run/"manifest.json")["benchmark_revision"]!=bench.revision():
            p.error("Use original trusted benchmark revision")
    else:
        run,state=new_run(a,home)
    if a.grade_only:
        if set(state["completed"])!=set(bench.IDS):
            p.error("Run incomplete; resume first")
        evaluate(run,state,a)
        return
    stop_file=run/"stop.request"
    if stop_file.exists():
        stop_file.unlink()
    progress(run,"preparing")
    print("Sandbox the agent to its question folder; folder layout alone is not access control.")
    for q in SUITE["questions"]:
        qid=q["id"]
        if stop_file.exists():
            progress(run,"interrupted")
            return
        if qid in state["completed"]:
            print(qid,"already captured; skipped")
            continue
        if qid in bench.load(run/"timings.json"):
            p.error(qid+" started but not captured. Inspect manually; do not reset this attempt.")
        work=Path(state["work"])/qid
        if not work.exists():
            make_question(work,q)
        if state["mode"]=="gui":
            progress(run,"awaiting_start",qid,workspace=str(work),prompt=PROMPT)
            print(f"\n{qid}: {q['title']}\nOpen a NEW Agent session in:\n{work}\n\nPaste:\n{PROMPT}\n")
            if input("Ready? Press Enter immediately BEFORE sending the prompt: ").strip()=="stop":
                progress(run,"interrupted")
                return
        else:
            print(f"\nRunning {qid} in {work}; log: {run/(qid+'.log')}",flush=True)
        bench.start(run,qid,"operator" if state["mode"]=="gui" else "process")
        progress(run,"awaiting_finish" if state["mode"]=="gui" else "running",qid,workspace=str(work))
        code=None
        timed_out=False
        try:
            if state["mode"]=="gui":
                if input("After Agent has STOPPED and saved answers, press Enter: ").strip()=="stop":
                    code=130
            else:
                code,timed_out=run_cli(state["command"],work,qid,run/(qid+".log"),state["timeout"],stop_file)
        except OSError:
            # Failed process launch is not a model attempt.
            times=bench.load(run/"timings.json")
            times.pop(qid)
            bench.save(run/"timings.json",times)
            raise
        bench.finish(run,qid,code)
        progress(run,"capturing",qid)
        state["completed"][qid]={**snapshot(work,Path(state["evidence"]),q),"exit_code":code,"timed_out":timed_out}
        bench.save(run/"runner.json",state)
        print(qid,"captured:",state["completed"][qid]["files"],flush=True)
        if code==130:
            progress(run,"interrupted",qid)
            print(f"Interrupted attempt captured. Continue with --resume {run.name}")
            return
    if a.no_grade:
        progress(run,"awaiting_grade",reason="Grading deferred")
        print(f"All captured. Grade with --grade-only {run.name}")
    elif any(v["exit_code"] not in (None,0,124) for v in state["completed"].values()):
        progress(run,"awaiting_grade",reason="Review abnormal CLI exit")
        print(f"Abnormal CLI exit; review logs, then --grade-only {run.name}")
    else:
        evaluate(run,state,a)


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
