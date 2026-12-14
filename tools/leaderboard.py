"""Deterministically regenerate the public leaderboard from reviewed judge results."""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def esc(s):
    return str(s).replace("\\","\\\\").replace("|","\\|").replace("\r"," ").replace("\n"," ").replace("<","&lt;").replace(">","&gt;")


def aggregate(root=ROOT):
    groups=defaultdict(list)
    seen=set()
    for path in sorted((root/"results").glob("*.json")):
        r=json.loads(path.read_text(encoding="utf-8"))
        if r.get("schema") != 1 or r["run_id"] != path.stem or r["run_id"] in seen:
            raise ValueError(f"Invalid/duplicate result: {path}")
        seen.add(r["run_id"])
        suite=r["suite"]
        if not re.fullmatch(r"v[0-9]+(?:\.[0-9]+)*",suite) or r["track"] not in ("agent","chat"):
            raise ValueError(f"Invalid suite/track: {path}")
        catalog=json.loads((root/"questions"/suite/"suite.json").read_text(encoding="utf-8"))
        points={q["id"]:q["points"] for q in catalog["questions"]}
        if set(r["questions"])!=set(points):
            raise ValueError(f"Question set mismatch: {path}")
        total=0
        complete=True
        times=[]
        for q,max_score in points.items():
            a=r["questions"][q]
            score=a["score"]
            if score is None:
                complete=False
            elif type(score) is not int or not 0<=score<=max_score:
                raise ValueError(f"Invalid score: {path}/{q}")
            else:
                total+=score
            t=a.get("duration_ms")
            if t is not None and (type(t) is not int or t<0):
                raise ValueError(f"Invalid time: {path}/{q}")
            times.append(t)
        groups[(suite,r["track"])].append({
            **r,"total_score":total,"max_score":sum(points.values()),"complete":complete,
            "total_duration_ms":sum(times) if all(t is not None for t in times) else None,
        })
    output=[]
    for (suite,track),rows in sorted(groups.items()):
        rows.sort(key=lambda r:(not r["complete"],-r["total_score"],
                               r["total_duration_ms"] is None,r["total_duration_ms"] or 0,r["run_id"]))
        rank=0
        for r in rows:
            if r["complete"]:
                rank+=1
                r["rank"]=rank
            else:
                r["rank"]=None
        output.append({"suite":suite,"track":track,"runs":rows})
    return output


def duration(ms):
    return "—" if ms is None else f"{ms/1000:.3f}s"


def markdown(groups):
    lines=["# MyBench Leaderboard","","仅收录管理员评测结果。Chat/Agent 分榜；分数优先，完整计时作为同分排序依据。","",
           "数值正确、测试通过与 Lean 内核检查分别记录；不把人工证明审查计入自动分。缺失评测不参与排名。",""]
    if not groups:
        return "\n".join(lines+["暂无评测结果。",""])
    for g in groups:
        rows=g["runs"]
        ids=list(rows[0]["questions"])
        lines += [f"## {g['suite']} · {g['track']}","",
                  "| 排名 | 模型 / 配置 | 得分 | "+" | ".join(q+" 分 / 耗时" for q in ids)+" | 总耗时 | Run |",
                  "|---:|---|---:|"+"---:|"*len(ids)+"---:|---|"]
        for r in rows:
            cells=[]
            for q in ids:
                a=r["questions"][q]
                cells.append(("pending" if a["score"] is None else str(a["score"]))+" / "+duration(a.get("duration_ms")))
            rank=r["rank"] if r["rank"] is not None else "—"
            score=f"{r['total_score']}/{r['max_score']}"+("" if r["complete"] else " (pending)")
            lines.append(f"| {rank} | {esc(r['model'])} · {esc(r['config'])} | {score} | "+
                         " | ".join(cells)+f" | {duration(r['total_duration_ms'])} | [{r['run_id']}](results/{r['run_id']}.json) |")
        lines.append("")
    return "\n".join(lines)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check",action="store_true",help="Fail if generated files differ")
    args=p.parse_args()
    groups=aggregate()
    outputs={ROOT/"LEADERBOARD.md":markdown(groups),
             ROOT/"leaderboard.json":json.dumps({"schema":1,"groups":groups},ensure_ascii=False,indent=2)+"\n"}
    for path,content in outputs.items():
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8")!=content:
                raise SystemExit(f"Stale {path.name}; run python tools/leaderboard.py")
        else:
            path.write_text(content,encoding="utf-8")


if __name__ == "__main__":
    main()
