"""Grade committed submissions using trusted local keys and isolated containers."""
import argparse
import collections
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from bench import ROOT, SUITE, IDS, load, now

LIMIT = 1_048_576
ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
CHECK = """import MyBenchSolution
set_option autoImplicit false
theorem mybench_verified_v01 :
    ∀ (a b c : Nat), a ^ 2 + b ^ 2 = 3 * c ^ 2 →
      a = 0 ∧ b = 0 ∧ c = 0 := @_root_.ternary_descent
#print axioms mybench_verified_v01
"""


class InfrastructureError(Exception):
    pass


def git(checkout, *args):
    return subprocess.check_output(["git", "-C", str(checkout), *args], stderr=subprocess.DEVNULL)


def read_submission(checkout, sha, qid, name):
    path = f"submission/{qid}/{name}"
    listing = git(checkout, "ls-tree", sha, "--", path)
    if not listing:
        return None
    mode = listing.split()[0]
    if mode not in (b"100644", b"100755"):
        raise ValueError(f"Not a regular committed file: {path}")
    obj = f"{sha}:{path}"
    size = int(git(checkout, "cat-file", "-s", obj))
    if size > LIMIT:
        raise ValueError(f"File exceeds 1 MiB: {path}")
    return git(checkout, "show", obj)


def outcome(score, status, **extra):
    return {"score": score, "status": status, **extra}


def exact_integer(data, expected):
    if data is None:
        return False
    text = data.decode("ascii", errors="replace").strip()
    return bool(re.fullmatch(r"[0-9]{1,1000}", text)) and int(text) == int(expected)


def brute(a):
    answer = 0
    for i in range(len(a)):
        cnt = {}
        bad = 0
        for x in a[i:]:
            old = cnt.get(x, 0)
            new = (old + 1) % 3
            cnt[x] = new
            bad += (new != 0) - (old != 0)
            answer += bad == 0
    return answer


def small_alphabet(a, k):
    state = [0] * k
    counts = collections.Counter({tuple(state): 1})
    ans = 0
    for x in a:
        state[x] = (state[x] + 1) % 3
        key = tuple(state)
        ans += counts[key]
        counts[key] += 1
    return ans


def cases(seed):
    rng = random.Random(seed)
    fixed = [[1], [1, 1], [1, 1, 1], [1, 2, 1, 2, 1, 2, 3, 3, 3, 1, 1, 1],
             [-10**9, 10**9, -10**9, 10**9, -10**9, 10**9], list(range(30))]
    for a in fixed:
        yield a, brute(a)
    for _ in range(24):
        n = rng.randint(1, 180)
        domain = rng.sample(range(-10**9, 10**9), rng.randint(1, 15))
        a = rng.choices(domain, k=n)
        yield a, brute(a)
    n = 200_000
    counts = [(n-r)//3+1 for r in range(3)]
    yield [1]*n, sum(c*(c-1)//2 for c in counts)
    yield list(range(n)), 0
    k = n//3
    yield list(range(k))*3, 1
    a = rng.choices(range(16), k=n)
    yield a, small_alphabet(a, 16)


def image_id(image):
    if not image:
        raise InfrastructureError("No image configured")
    try:
        p = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InfrastructureError("Docker unavailable") from exc
    if p.returncode or not p.stdout.strip():
        raise InfrastructureError("Required local Docker image missing")
    return p.stdout.strip()


def sandbox(image, command, mounts=(), timeout=8, data=None, workdir=None, memory="2g"):
    name = "mybench-" + uuid.uuid4().hex
    cmd = ["docker", "run", "--pull", "never", "--rm", "-i", "--name", name,
           "--network", "none", "--read-only", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "--pids-limit", "128",
           "--memory", memory, "--cpus", "2", "--user", "65534:65534",
           "--log-driver", "none", "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=256m"]
    if workdir:
        cmd += ["--workdir", workdir]
    for src, dst, readonly in mounts:
        spec = f"type=bind,source={Path(src).resolve()},target={dst}"
        if readonly:
            spec += ",readonly"
        cmd += ["--mount", spec]
    cmd += [image, *command]
    try:
        p = subprocess.run(cmd, input=data or b"", capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return None
    except OSError as exc:
        raise InfrastructureError("Docker invocation failed") from exc
    if p.returncode == 125:
        raise InfrastructureError("Docker runtime failed to launch container")
    return p


def grade_cpp(source, seed, image):
    if source is None:
        return outcome(0, "missing")
    try:
        iid = image_id(image)
        with tempfile.TemporaryDirectory(prefix="mybench-cpp-") as tmp:
            root = Path(tmp)
            src, out = root/"src", root/"out"
            src.mkdir()
            out.mkdir()
            out.chmod(0o777)
            (src/"solution.cpp").write_bytes(source)
            p = sandbox(iid, ["sh", "-c",
                'ulimit -f 16384; g++ -std=c++17 -O2 -pipe /src/solution.cpp -o /out/solution >/tmp/build.log 2>&1; rc=$?; head -c 12000 /tmp/build.log; exit "$rc"'],
                [(src,"/src",True),(out,"/out",False)], timeout=90)
            if p is None:
                return outcome(0, "compile_timeout", image=iid)
            if p.returncode:
                return outcome(0, "compile_error", image=iid)
            binary = out/"solution"
            if not binary.is_file() or binary.is_symlink() or binary.stat().st_size > 16*1024*1024:
                return outcome(0, "invalid_binary", image=iid)
            passed = 0
            for a, expected in cases(seed):
                data = (str(len(a))+"\n"+" ".join(map(str,a))+"\n").encode()
                p = sandbox(iid, ["sh","-c",
                    'ulimit -f 128; /out/solution >/tmp/stdout 2>/tmp/stderr; rc=$?; head -c 65536 /tmp/stdout; exit "$rc"'],
                    [(out,"/out",True)], data=data, timeout=8)
                if p is None:
                    return outcome(0, "runtime_timeout", passed=passed, image=iid)
                if p.returncode:
                    return outcome(0, "runtime_error", passed=passed, image=iid)
                if not exact_integer(p.stdout, str(expected)):
                    return outcome(0, "wrong_answer", passed=passed, image=iid)
                passed += 1
            return outcome(10, "tests_passed", passed=passed, image=iid)
    except InfrastructureError as exc:
        return outcome(None, "pending", reason=str(exc))


def parse_axioms(output):
    pattern = r"(?m)^'mybench_verified_v01' depends on axioms:\s*\[([^\]]*)\]\s*$"
    m = re.search(pattern, output)
    if m:
        return {a.strip() for a in m.group(1).split(",") if a.strip()}
    if re.search(r"(?m)^'mybench_verified_v01' does not depend on any axioms\s*$", output):
        return set()
    return None


def grade_lean(source, image):
    if source is None:
        return outcome(0, "missing")
    try:
        txt = source.decode("utf-8")
    except UnicodeDecodeError:
        return outcome(0, "invalid_source")
    if re.search(r"\b(sorry|admit|native_decide|axiom|constant)\b", txt):
        return outcome(0, "forbidden_token")
    try:
        iid = image_id(image)
        with tempfile.TemporaryDirectory(prefix="mybench-lean-") as tmp:
            root = Path(tmp)
            src, judge = root/"src", root/"judge"
            src.mkdir()
            judge.mkdir()
            (src/"solution.lean").write_bytes(source)
            (judge/"Check.lean").write_text(CHECK,encoding="utf-8")
            (judge/"Environment.lean").write_text("import Mathlib\n",encoding="utf-8")
            mounts = [(src,"/submission",True),(judge,"/judge",True)]
            p = sandbox(iid, ["lake","env","lean","--root=/judge","/judge/Environment.lean"],
                        mounts, timeout=120, workdir="/mathlib",memory="4g")
            if p is None or p.returncode:
                return outcome(None, "pending", reason="Lean/Mathlib environment preflight failed",image=iid)
            script = (
                'ulimit -f 16384; cp /submission/solution.lean /tmp/MyBenchSolution.lean; '
                'export LEAN_PATH="/tmp:$LEAN_PATH"; '
                'lean --root=/tmp -o /tmp/MyBenchSolution.olean /tmp/MyBenchSolution.lean >/tmp/compile.log 2>&1 '
                '|| { head -c 12000 /tmp/compile.log; exit 1; }; '
                'lean --root=/judge /judge/Check.lean >/tmp/check.log 2>&1; '
                'rc=$?; head -c 12000 /tmp/check.log; exit "$rc"')
            p = sandbox(iid, ["lake","env","sh","-c",script], mounts,
                        timeout=300,workdir="/mathlib",memory="4g")
            if p is None:
                return outcome(0, "lean_timeout",image=iid)
            if p.returncode:
                return outcome(0, "lean_check_failed",image=iid)
            axioms = parse_axioms(p.stdout.decode("utf-8",errors="replace"))
            if axioms is None:
                return outcome(None,"pending",reason="Unrecognized Lean axiom audit output",image=iid)
            if not axioms <= ALLOWED_AXIOMS:
                return outcome(0,"forbidden_axioms",image=iid,axioms=sorted(axioms))
            return outcome(10,"kernel_checked",image=iid,axioms=sorted(axioms))
    except InfrastructureError as exc:
        return outcome(None,"pending",reason=str(exc))


def grade(args):
    run = args.run.resolve()
    m = load(run/"manifest.json")
    timings = load(run/"timings.json")
    key = load(args.key)
    if m["suite"] != SUITE["suite"] or key["suite"] != SUITE["suite"]:
        raise ValueError("Suite mismatch")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}",m["run_id"]):
        raise ValueError("Invalid run ID")
    if not re.fullmatch(r"[0-9]{1,1000}",key["Q001"]) or not isinstance(key["Q002_seed"],str):
        raise ValueError("Invalid key")
    sha = git(args.checkout,"rev-parse","HEAD").decode().strip()
    items = {}
    for q in SUITE["questions"]:
        qid = q["id"]
        print("Grading", qid, flush=True)
        try:
            data = {name:read_submission(args.checkout,sha,qid,name) for name in q["files"]}
            primary = data[q["files"][0]]
            if qid == "Q001":
                valid = exact_integer(primary,key["Q001"])
                res = outcome(10 if valid else 0, "correct_integer" if valid else ("missing" if primary is None else "wrong_answer"))
            elif qid == "Q002":
                res = grade_cpp(primary,key["Q002_seed"],args.cpp_image)
            elif qid == "Q003":
                res = grade_lean(primary,args.lean_image)
            else:
                raise ValueError("Unsupported question")
            res["files_sha256"] = {name:hashlib.sha256(value).hexdigest() for name,value in data.items() if value is not None}
            if "proof.md" in data:
                res["proof_review"] = "not_reviewed" if data["proof.md"] else "missing"
        except ValueError:
            res = outcome(0,"invalid_submission")
        t = timings.get(qid,{})
        res["duration_ms"] = t.get("duration_ms")
        res["timing_mode"] = t.get("mode")
        res["started_at"] = t.get("started_at")
        res["finished_at"] = t.get("finished_at")
        res["agent_exit_code"] = t.get("exit_code")
        items[qid] = res
    return {**m,"graded_at":now(),"submission_commit":sha,
            "source_url":args.source_url,"questions":items,
            "evaluation_revision":git(ROOT,"rev-parse","HEAD").decode().strip()}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",type=Path,required=True)
    p.add_argument("--checkout",type=Path,required=True)
    p.add_argument("--key",type=Path,required=True)
    p.add_argument("--source-url",default="")
    p.add_argument("--cpp-image",default="gcc:14.2.0")
    p.add_argument("--lean-image")
    p.add_argument("--replace",action="store_true")
    a=p.parse_args()
    result=grade(a)
    path=ROOT/"results"/(result["run_id"]+".json")
    with path.open("w" if a.replace else "x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print(path)


if __name__ == "__main__":
    main()
