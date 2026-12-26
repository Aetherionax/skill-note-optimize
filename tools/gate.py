#!/usr/bin/env python3
"""gate.py — 发布门禁：校验 validate 报告是否属于当前产物。

validate 的 JSON 报告带 target_sha256 / ruleset_version；本脚本检查：

- report 存在且属于当前 notes.md（哈希一致，不是旧报告）；
- ruleset_version 与当前校验器一致；
- 严重度符合门禁：默认 P0/P1=0，--strict 加 P2=0；
- 同目录 manifest.json 的 notes_sha256 与当前 notes.md 一致（若存在）。

用法
----
    note-kit validate notes-v2/notes.md -o notes-v2/validate.json
    note-kit gate notes-v2/notes.md --report notes-v2/validate.json
    note-kit gate notes-v2/notes.md --report notes-v2/validate.json --strict --json -o gate.json

退出码：0 通过；1 未通过（证据不足或门禁失败）；2 用法/缺文件错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from validate import RULESET_VERSION, SCHEMA_VERSION, file_sha256

TOOL_VERSION = "2.0.0"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="成品 Markdown（如 notes-v2/notes.md）")
    ap.add_argument("--report", default=None, help="validate 的 JSON 报告；默认同目录 validate.json")
    ap.add_argument("--strict", action="store_true", help="P2 也必须为零")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("-o", "--out", default=None, help="可选：把 gate 结果写成 JSON 回执")
    args = ap.parse_args()

    target = Path(args.target).expanduser().resolve()
    report_path = Path(args.report).expanduser().resolve() if args.report else target.with_name("validate.json")
    reasons: list[str] = []

    if not target.is_file():
        ap.error(f"找不到成品: {target}")
    if not report_path.is_file():
        print(f"GATE FAIL 缺少校验报告: {report_path}（先运行 note-kit validate {target} -o {report_path}）")
        return 2

    try:
        report = _load(report_path)
    except Exception as exc:  # noqa: BLE001
        print(f"GATE FAIL 报告无法解析: {exc}")
        return 2

    actual_sha = file_sha256(target)

    if report.get("schema_version") != SCHEMA_VERSION:
        reasons.append(f"report.schema_version 不是 {SCHEMA_VERSION}")
    if report.get("ruleset_version") != RULESET_VERSION:
        reasons.append(f"report.ruleset_version={report.get('ruleset_version')!r} 不是当前 {RULESET_VERSION!r}（请重跑 validate）")
    got_sha = report.get("target_sha256")
    if not got_sha:
        reasons.append("报告没有 target_sha256（旧版 validate 生成），不能作为发布门禁证据")
    elif got_sha != actual_sha:
        reasons.append("报告指纹与当前 notes.md 不符——报告已过期，请重新 validate")

    sev = report.get("severity") or {}
    bad = ("P0", "P1", "P2") if args.strict else ("P0", "P1")
    counts = {k: int(sev.get(k, 0)) for k in ("P0", "P1", "P2", "P3")}
    recomputed = sum(counts.get(k, 0) for k in bad)
    if recomputed:
        reasons.append(f"严重度未通过{'（--strict）' if args.strict else ''}: " +
                       " ".join(f"{k}={counts[k]}" for k in ("P0", "P1", "P2", "P3")))
    # 报告自己声明的严格级别不影响权威判定；以本次 --strict 为准。

    mp = target.parent / "manifest.json"
    manifest_sha = None
    if mp.is_file():
        try:
            manifest = _load(mp)
            manifest_sha = manifest.get("notes_sha256")
            if manifest.get("schema_version") != SCHEMA_VERSION:
                reasons.append("manifest.schema_version 不匹配")
            if manifest_sha != actual_sha:
                reasons.append("manifest.notes_sha256 与当前 notes.md 不符——成品在装配后被修改，请重新装配")
        except Exception as exc:  # noqa: BLE001
            reasons.append(f"manifest.json 无法解析: {exc}")
    else:
        reasons.append("缺少 manifest.json（先运行 note-kit assemble 再验收）")

    passed = not reasons
    result = {
        "schema_version": SCHEMA_VERSION,
        "ruleset_version": RULESET_VERSION,
        "tool": "note-kit gate",
        "tool_version": TOOL_VERSION,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "target": str(target),
        "target_sha256": actual_sha,
        "report": str(report_path),
        "report_target_sha256": got_sha,
        "manifest_sha256": manifest_sha,
        "strict": bool(args.strict),
        "severity": counts,
        "passed": passed,
        "reasons": reasons,
    }
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(("GATE PASS" if passed else "GATE FAIL") + f"  {target}")
        print(f"  sha256 {actual_sha[:16]}…  strict={bool(args.strict)}  "
              f"P0={counts['P0']} P1={counts['P1']} P2={counts['P2']} P3={counts['P3']}")
        for r in reasons:
            print(f"  - {r}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
