#!/usr/bin/env python3
"""reports.py — 证据账本检查（work/report/<unit_id>.json）。

`prompts/02-unit-rewrite.md` 要求每个改写单元同时产出：
  - work/rewrite/<unit_id>.md
  - work/report/<unit_id>.json  （证据账本）

本脚本检查账本的结构与必需字段，不评估内容真假。
用法：
    note-kit reports work
    note-kit reports work --strict   # 有改写稿但缺报告、或报告 ID 不在计划里 → 失败
    note-kit reports work --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCHEMA_VERSION = 1
NOTE_TYPES = ("mixed", "concept", "howto", "theory", "compare",
              "troubleshoot", "reference", "project", "retrospective")
SEVERITIES = ("P0", "P1", "P2", "P3")
STATUSES = ("observed", "verified", "inferred", "unverified")
ACTIONS = ("keep", "rewrite", "restructure", "rewrite+restructure", "merge", "split")


def _nonempty(x) -> bool:
    return isinstance(x, str) and bool(x.strip())


def check_report(path: Path, unit_ids: set[str]) -> tuple[list[str], list[str]]:
    """返回 (errors, warnings)。"""
    errs: list[str] = []
    warns: list[str] = []
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return [f"无法解析 JSON: {exc}"], warns
    if not isinstance(d, dict):
        return ["顶层必须是对象"], warns

    if d.get("schema_version") != SCHEMA_VERSION:
        errs.append(f"schema_version 应为 {SCHEMA_VERSION}")
    uid = d.get("unit_id")
    if not _nonempty(uid):
        errs.append("缺少 unit_id")
    elif uid != path.stem:
        errs.append(f"unit_id={uid!r} 与文件名 {path.stem!r} 不一致")
    elif unit_ids and uid not in unit_ids:
        msg = f"unit_id={uid!r} 不在 chunk_plan 的单元里"
        (warns if not unit_ids else errs).append(msg)

    if d.get("note_type") not in NOTE_TYPES:
        errs.append(f"note_type 应为 {NOTE_TYPES} 之一")
    actions = d.get("actions")
    if not isinstance(actions, list) or not actions:
        errs.append("actions 应为非空数组")
    else:
        for a in actions:
            if a not in ACTIONS:
                warns.append(f"actions 含未知动作 {a!r}")

    for key in ("fixed_errors", "removed", "added", "unverified"):
        if not isinstance(d.get(key), list):
            errs.append(f"{key} 应为数组")
            continue
        for i, item in enumerate(d[key]):
            if key in ("removed", "added"):
                if isinstance(item, str):
                    warns.append(f"{key}[{i}] 是旧字符串格式，建议改为 {{what, why}}")
                elif not (isinstance(item, dict) and _nonempty(item.get("what")) and _nonempty(item.get("why"))):
                    errs.append(f"{key}[{i}] 需要 what 与 why")
                continue
            if not isinstance(item, dict):
                errs.append(f"{key}[{i}] 应为对象")
                continue
            if key == "fixed_errors":
                for f in ("severity", "evidence", "source", "now", "status"):
                    if not _nonempty(item.get(f)):
                        errs.append(f"fixed_errors[{i}] 缺少 {f}")
                if item.get("severity") and item["severity"] not in SEVERITIES:
                    errs.append(f"fixed_errors[{i}].severity 无效: {item['severity']!r}")
                if item.get("status") and item["status"] not in STATUSES:
                    errs.append(f"fixed_errors[{i}].status 无效: {item['status']!r}")
                if item.get("status") == "verified" and not _nonempty(item.get("source")):
                    errs.append(f"fixed_errors[{i}] 标了 verified 但没有 source")
            elif key == "unverified":
                for f in ("claim", "why"):
                    if not _nonempty(item.get(f)):
                        errs.append(f"unverified[{i}] 缺少 {f}")
    return errs, warns


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--strict", action="store_true",
                    help="有改写稿但没有报告，或报告 ID 不在计划里，也算失败")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    work = Path(args.work).expanduser().resolve()
    plan_path = work / "chunk_plan.json"
    unit_ids: set[str] = set()
    if plan_path.exists():
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            unit_ids = {u["unit_id"] for u in plan.get("units", [])}
        except Exception as exc:  # noqa: BLE001
            print(f"无法读取 chunk_plan.json: {exc}")
    # 大纲允许新增单元（action=add）；它们也有改写稿和证据账本，不能再按
    # “不在 chunk_plan”判错。
    outline_path = work / "outline_report.json"
    if outline_path.exists():
        try:
            outline = json.loads(outline_path.read_text(encoding="utf-8"))
            for item in outline.get("target", []):
                if item.get("action") == "add" and item.get("unit_id"):
                    unit_ids.add(item["unit_id"])
        except Exception as exc:  # noqa: BLE001
            print(f"无法读取 outline_report.json: {exc}")
    rdir = work / "report"
    rdir.mkdir(exist_ok=True) if args.strict else None
    reports = sorted(rdir.glob("*.json")) if rdir.exists() else []
    rewrites = sorted((work / "rewrite").glob("*.md")) if (work / "rewrite").exists() else []

    all_errs: dict[str, list[str]] = {}
    all_warns: dict[str, list[str]] = {}
    report_ids = {p.stem for p in reports}
    for p in reports:
        e, w = check_report(p, unit_ids)
        if e:
            all_errs[p.name] = e
        if w:
            all_warns[p.name] = w

    missing = [p.stem for p in rewrites if p.stem not in report_ids]
    if missing and args.strict:
        all_errs["__missing__"] = [f"有改写稿但缺 report: {m}" for m in missing]
    elif missing:
        all_warns["__missing__"] = [f"有改写稿但缺 report（--strict 会失败）: {m}" for m in missing]

    passed = not all_errs
    payload = {
        "schema_version": SCHEMA_VERSION,
        "tool": "note-kit reports",
        "reports": len(reports),
        "rewrites": len(rewrites),
        "missing_reports": missing,
        "errors": all_errs,
        "warnings": all_warns,
        "passed": passed,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"证据账本 {len(reports)} 份 / 改写稿 {len(rewrites)} 份 — "
              f"{'通过' if passed else '有错误'}"
              + (f"，{len(missing)} 个改写稿缺报告" if missing else ""))
        for f, errs in all_errs.items():
            for e in errs:
                print(f"  ERROR {f}: {e}")
        for f, warns in all_warns.items():
            for w in warns:
                print(f"  WARN  {f}: {w}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
