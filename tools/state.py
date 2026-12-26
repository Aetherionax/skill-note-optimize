#!/usr/bin/env python3
"""state.py — `note-kit status work`：从磁盘事实推导当前进度与下一步。

只读事实，不跑模型。每次调用会把结果写入 <work>/state.json（带 schema_version）。
状态不是“相信 Agent 说自己做完了”，而是由文件、哈希与报告推导出来的。

用法：
    note-kit status work
    note-kit status work --out notes-v2 --json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
RULESET_HINT = "note-kit validate 的 ruleset_version 与本机校验器一致才算当前"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--out", default="notes-v2")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    work = Path(args.work).expanduser().resolve()
    out = Path(args.out).expanduser().resolve()
    result: dict = {
        "schema_version": SCHEMA_VERSION,
        "tool": "note-kit status",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "work": str(work),
        "out": str(out),
        "stages": {},
        "next": [],
    }
    st = result["stages"]

    outline = _load(work / "outline.json") if (work / "outline.json").exists() else None
    plan = _load(work / "chunk_plan.json") if (work / "chunk_plan.json").exists() else None
    st["extract"] = "done" if outline else "missing"
    st["chunk"] = "done" if plan else "missing"
    if not outline:
        result["next"].append("note-kit extract 原稿 -o work")
        print("extract: missing → 先运行 note-kit extract")
        return _finish(work, result, args)
    if not plan:
        result["next"].append("note-kit chunk work")
        print("extract: done; chunk: missing → 运行 note-kit chunk work")
        return _finish(work, result, args)

    units = plan.get("units", [])
    ids = [u.get("unit_id") for u in units]
    rw_dir = work / "rewrite"
    rep_dir = work / "report"
    rws = {p.stem for p in rw_dir.glob("*.md")} if rw_dir.exists() else set()
    reps = {p.stem for p in rep_dir.glob("*.json")} if rep_dir.exists() else set()
    st["rewrite"] = {"done": len(ids and [i for i in ids if i in rws]), "total": len(ids)}
    st["reports"] = {"done": len(reps), "total": len(ids)}
    st["outline_review"] = "done" if (work / "outline_report.json").exists() else "not-required"
    st["figures"] = "done" if (work / "figure_verdicts.json").exists() else "not-run"
    st["assemble"] = "missing"
    st["validate"] = "missing"
    st["gate"] = "missing"

    if out.exists() and (out / "notes.md").exists():
        m = _load(out / "manifest.json")
        if m and m.get("notes_sha256") == _sha(out / "notes.md"):
            st["assemble"] = "done"
        else:
            st["assemble"] = "stale"

    vp = out / "validate.json"
    if vp.exists() and (out / "notes.md").exists():
        rep = _load(vp)
        same = bool(rep and rep.get("target_sha256") == _sha(out / "notes.md"))
        st["validate"] = "done" if same else "stale"
        if rep and same:
            sev = rep.get("severity") or {}
            st["validate_counts"] = {k: sev.get(k, 0) for k in ("P0", "P1", "P2", "P3")}
            st["gate"] = "pass" if (sev.get("P0", 0) == 0 and sev.get("P1", 0) == 0) else "fail"

    # 下一步建议
    if len(rws) < len(ids):
        result["next"].append(f"改写 {len(ids) - len(rws)} 个单元（work/rewrite/）并按 prompts/02-unit-rewrite.md 写 report")
    if len(reps) < len(rws):
        result["next"].append("note-kit reports work --strict（补齐 work/report/<unit_id>.json）")
    if st["figures"] == "not-run":
        result["next"].append("如有图片：note-kit figures work --verbose")
    if st["assemble"] != "done":
        result["next"].append("note-kit assemble work -o notes-v2")
    if st["validate"] in ("missing", "stale"):
        result["next"].append("note-kit validate notes-v2/notes.md -o notes-v2/validate.json")
    if st["gate"] != "pass":
        result["next"].append("note-kit gate notes-v2/notes.md --report notes-v2/validate.json")
    if not result["next"]:
        result["next"].append("交付验收：prompts/04-novice-test.md + templates/audit-report-template.md")

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"work: {work}")
        print(f"extract={st['extract']} chunk={st['chunk']} rewrite={st['rewrite']['done']}/{st['rewrite']['total']} "
              f"reports={st['reports']['done']} figures={st['figures']} "
              f"assemble={st['assemble']} validate={st['validate']} gate={st['gate']}")
        for n in result["next"]:
            print(f"  next: {n}")
    return _finish(work, result, args)


def _finish(work: Path, result: dict, args) -> int:
    try:
        (work / "state.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
