"""Trusted host-side timer. Python 3.10+, standard library only."""
import argparse
import datetime as dt
import json
import platform
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE = json.loads((ROOT / "questions/v0.1/suite.json").read_text(encoding="utf-8"))
IDS = [q["id"] for q in SUITE["questions"]]


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def revision():
    return subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()


def initialize(run, model, track, config, harness):
    run = Path(run).resolve()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", run.name):
        raise ValueError("run directory name must be a safe unique run id")
    run.mkdir(parents=True, exist_ok=False)
    save(run / "manifest.json", {
        "schema": 1, "suite": SUITE["suite"], "run_id": run.name,
        "benchmark_revision": revision(), "model": model, "track": track,
        "config": config, "harness": harness, "host": platform.platform(),
        "created_at": now(),
    })
    save(run / "timings.json", {})


def start(run, q, mode):
    path = Path(run) / "timings.json"
    times = load(path)
    if q in times:
        raise ValueError("Question already started; use a new run for a new attempt")
    times[q] = {"started_at": now(), "start_ns": time.monotonic_ns(), "mode": mode}
    save(path, times)


def finish(run, q, exit_code=None):
    path = Path(run) / "timings.json"
    times = load(path)
    item = times[q]
    if "duration_ms" in item:
        raise ValueError("Question already finished")
    elapsed = time.monotonic_ns() - item["start_ns"]
    if elapsed < 0:
        raise ValueError("Monotonic clock changed; cannot measure across reboot")
    item.update(finished_at=now(), duration_ms=round(elapsed / 1_000_000), exit_code=exit_code)
    save(path, times)
    print(f"{q}: {item['duration_ms'] / 1000:.3f} seconds ({item['mode']})")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    init = sub.add_parser("init")
    init.add_argument("--run", type=Path, required=True)
    init.add_argument("--model", required=True)
    init.add_argument("--track", choices=["chat", "agent"], required=True)
    init.add_argument("--config", required=True, help="exact model version, effort, budget, tools")
    init.add_argument("--harness", required=True, help="UI/CLI/version and environment")
    for name in ("start", "finish", "time"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--run", type=Path, required=True)
        cmd.add_argument("--question", choices=IDS, required=True)
        if name == "time":
            cmd.add_argument("--cwd", type=Path, required=True)
            cmd.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args()
    if a.action == "init":
        initialize(a.run, a.model, a.track, a.config, a.harness)
    elif a.action == "start":
        start(a.run, a.question, "operator")
    elif a.action == "finish":
        finish(a.run, a.question)
    else:
        command = a.command[1:] if a.command[:1] == ["--"] else a.command
        if not command:
            p.error("time requires a command after --")
        start(a.run, a.question, "process")
        code = -1
        try:
            code = subprocess.run(command, cwd=a.cwd, check=False).returncode
        finally:
            finish(a.run, a.question, code)
        raise SystemExit(code)


if __name__ == "__main__":
    main()
