#!/usr/bin/env python3
"""prompt_audit.py — 提示词预算与结构审计（对应 ppt-master 的 prompt_audit）。

检查：
  * 每个 prompt 文件的估算 token 是否超过 docs/prompt-budget.json 的 budget；
  * Markdown 相对链接是否指向存在的文件；
  * 跨文件的重复长行（≥24 字符，非表格/代码）；
  * 加载集（load_sets）里列出的文件是否都存在；预算表是否覆盖所有 prompt 文件。

无第三方依赖。估算器：汉字 1 字 ≈ 1 token，英文/数字词 ≈ 1 token，其余符号 //4。
它不是 tokenizer，只适合监控相对膨胀。

用法：
    note-kit audit
    note-kit audit --json -o docs/prompt-audit.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCHEMA_VERSION = 1
DEFAULT_ROOT = Path(__file__).resolve().parent.parent
PROMPT_GLOBS = [
    ".agents/skills/note-optimize/SKILL.md",
    ".agents/skills/note-optimize/references/*.md",
    "prompts/*.md",
    "rubric/gate.md",
    "rubric/domains/*.md",
    "templates/*.md",
]
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
WORD_RE = re.compile(r"[A-Za-z0-9_]+")
OTHER_RE = re.compile(r"[^\s\u4e00-\u9fffA-Za-z0-9_]")


def estimate_tokens(text: str) -> int:
    return len(CJK_RE.findall(text)) + len(WORD_RE.findall(text)) + len(OTHER_RE.findall(text)) // 4


def collect_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for g in PROMPT_GLOBS:
        out.extend(root.glob(g))
    return sorted({p.resolve() for p in out if p.is_file()})


def local_links(path: Path, text: str) -> list[tuple[str, bool]]:
    """只检查本地相对链接（跳过 URL、锚点、模板变量、代码块/行内代码）。"""
    out = []
    # 去掉 fenced code 与 inline code，避免把示例里的 `![alt](figures/x.png)` 当链接
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"~~~.*?~~~", "", text, flags=re.S)
    text = re.sub(r"`[^`\n]+`", "", text)
    for m in LINK_RE.finditer(text):
        tgt = m.group(1).strip().split(" ")[0].strip("<>")
        if not tgt or tgt.startswith(("#", "http:", "https:", "mailto:", "data:")):
            continue
        if "{{" in tgt or "}}" in tgt:
            continue
        t = tgt.split("#")[0]
        if not t:
            continue
        p = (path.parent / t).resolve()
        out.append((tgt, p.exists()))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("-o", "--out", default=None)
    args = ap.parse_args()
    root = Path(args.root).resolve()
    budget_path = root / "docs/prompt-budget.json"
    cfg = json.loads(budget_path.read_text(encoding="utf-8")) if budget_path.exists() else {}
    budgets = cfg.get("budgets", {})
    files = collect_files(root)

    issues: list[str] = []
    warns: list[str] = []
    rows = []
    seen: dict[str, list[str]] = {}
    for p in files:
        rel = str(p.relative_to(root)).replace("\\", "/")
        text = p.read_text(encoding="utf-8")
        toks = estimate_tokens(text)
        budget = budgets.get(rel)
        if budget is not None and toks > budget:
            issues.append(f"{rel}: 估算 token {toks} > budget {budget}")
        if budget is None:
            warns.append(f"{rel}: 没有预算条目")
        for tgt, ok in local_links(p, text):
            if not ok:
                issues.append(f"{rel}: 断链 -> {tgt}")
        rows.append({"path": rel, "bytes": len(text.encode()), "lines": text.count("\n") + 1,
                     "est_tokens": toks, "budget": budget})
        for i, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if len(s) < 24 or s.startswith(("#", "|", "```", "<!--")):
                continue
            seen.setdefault(s, []).append(f"{rel}:{i}")
    for line, where in seen.items():
        if len(where) > 1:
            warns.append(f"重复长行 ×{len(where)}: {line[:70]}… @ {', '.join(where[:4])}")

    load_sets = cfg.get("load_sets", {})
    for name, paths in load_sets.items():
        for x in paths:
            if not (root / x).exists():
                issues.append(f"load_set {name}: 缺文件 {x}")

    total = sum(r["est_tokens"] for r in rows)
    payload = {"schema_version": SCHEMA_VERSION, "tool": "note-kit audit",
               "files": len(rows), "total_est_tokens": total,
               "issues": issues, "warnings": warns, "rows": rows}
    if args.out:
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"提示词审计：{len(rows)} 个文件 / 估算 {total} tokens / budget 条目 {len(budgets)}")
        for r in sorted(rows, key=lambda x: -x["est_tokens"])[:12]:
            print(f"  {r['est_tokens']:>6}  (budget {r['budget']})  {r['path']}")
        for i in issues:
            print(f"  ERROR {i}")
        for w in warns[:20]:
            print(f"  WARN  {w}")
        if len(warns) > 20:
            print(f"  ... 另有 {len(warns)-20} 条 warning")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
