#!/usr/bin/env python3
"""chunk.py — 把 IR 切成"可独立审阅的单元"，并给出预算与波次。

切分原则（这条是整套流程能扛住大笔记的根本）
--------------------------------------------
1. **单元 = 一个标题节点**，范围到下一个标题之前。这与人的阅读单位一致，
   也让 unit_id 天然稳定（同一内容不同格式得到相同 unit_id）。
2. 单元超过 `--max-chars`（默认 3000 汉字当量）时按完整块切子单元，
   **永不切断代码块、表格、图片**（这三类一旦被切开就不可读）。
3. 子单元编号 `u-01-02-part2`，`split_from` 指回父单元，保证报告可追溯。
4. 每个单元带上「邻居摘要」（前一个/后一个单元各一句），让子代理知道上下文但不看全文。

输出 chunk_plan.json
--------------------
    {
      "budget": {"max_chars": 3000, "est_tokens_per_unit": 4500},
      "stats": {...},
      "waves": [["u-01","u-02"], ["u-03"]],   # 每波并发单元数 <= --concurrency
      "units": [{unit_id, level, title, path, chars, est_tokens, needs_split,
                 split_from, abstract, prev_abstract, next_abstract,
                 figures:[], blocks:[], slice_file}]
    }

同时为每个单元写一个切片文件 `slices/<unit_id>.md`（纯文本，供子代理直接读取，
不要求子代理解析 JSONL）。

用法
----
    python3 tools/chunk.py work/ [-o work/] [--max-chars 3000] [--concurrency 8]
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

# 汉字当量估算：1 汉字 ≈ 1.5 token，1 ASCII 单词 ≈ 1.3 token
CJK_RE = re.compile(r"[\u3400-\u9fff]")


def est_tokens(s: str) -> int:
    cjk = len(CJK_RE.findall(s))
    other = max(0, len(s) - cjk)
    return int(cjk * 1.5 + other * 0.35)


def block_text(b: dict) -> str:
    if b["type"] == "list":
        return b.get("text") or "\n".join("- " + i for i in (b.get("items") or []))
    if b["type"] == "table":
        rows = b.get("rows") or []
        if not rows:
            return ""
        out = ["| " + " | ".join(rows[0]) + " |",
               "|" + "|".join("---" for _ in rows[0]) + "|"]
        for r in rows[1:]:
            out.append("| " + " | ".join(r) + " |")
        return "\n".join(out)
    if b["type"] == "code":
        lang = b.get("lang") or ""
        return f"```{lang}\n{b.get('text','')}\n```"
    if b["type"] == "image":
        m = b.get("media") or {}
        cap = m.get("caption") or ""
        alt = m.get("alt") or ""
        # 直接给出可渲染引用，缺失的本地图仍须能被校验器发现。
        src = m.get("path") or m.get("src_ref") or "MISSING"
        return f"![{alt}]({src})" + (f"\n\n{cap}" if cap else "")
    return b.get("text") or ""


def render_slice(unit: dict, blocks: list[dict], meta: dict) -> str:
    lines = []
    depth = unit["level"] - 1
    lines.append("#" * max(1, min(6, unit["level"])) + " " + unit["title"])
    lines.append("")
    lines.append(f"<!-- unit_id: {unit['unit_id']} | level: {unit['level']} | "
                 f"chars: {unit['chars']} | blocks: {len(unit['blocks'])} -->")
    if unit.get("split_from"):
        lines.append(f"<!-- 本单元由 {unit['split_from']} 过长拆分而来 -->")
    lines.append("")
    for bi in unit["blocks"]:
        b = blocks[bi]
        txt = block_text(b)
        if txt.strip():
            lines.append(txt)
            lines.append("")
    return "\n".join(lines)


def split_unit(unit: dict, blocks: list[dict], max_chars: int) -> list[dict]:
    """超长单元按 h4 → 空行 → 句末 切分；不切断 code/table/image。"""
    from extract import char_count  # 同目录

    total = sum(char_count(block_text(blocks[bi])) for bi in unit["blocks"])
    if total <= max_chars:
        return [unit]

    # 一级：内部 h4 及更深标题
    cuts: list[int] = []
    for pos, bi in enumerate(unit["blocks"]):
        b = blocks[bi]
        if b["type"] == "heading" and (b.get("level") or 0) >= 4:
            cuts.append(pos)

    def split_by_idxs(idxs: list[int]) -> list[dict]:
        parts, start, n = [], 0, 1
        bounds = idxs + [len(unit["blocks"])]
        for cut in bounds:
            seg = unit["blocks"][start:cut]
            if not seg:
                start = cut
                continue
            chars = sum(char_count(block_text(blocks[bi])) for bi in seg)
            parts.append({
                **{k: v for k, v in unit.items() if k != "blocks"},
                "unit_id": unit["unit_id"] if n == 1 else f"{unit['unit_id']}-part{n}",
                "split_from": unit["unit_id"] if n > 1 else None,
                "blocks": seg,
                "chars": chars,
                "needs_split": chars > max_chars,
            })
            start, n = cut, n + 1
        return parts

    if cuts:
        parts = split_by_idxs(cuts)
        if all(p["chars"] <= max_chars for p in parts):
            return parts

    # 二级：按"空行分段"（相邻文本块合并到接近上限）
    parts, seg, acc = [], [], 0
    for bi in unit["blocks"]:
        c = char_count(block_text(blocks[bi]))
        if acc + c > max_chars and seg:
            parts.append(seg)
            seg, acc = [], 0
        seg.append(bi)
        acc += c
    if seg:
        parts.append(seg)
    if len(parts) > 1:
        return [{
            **{k: v for k, v in unit.items() if k != "blocks"},
            "unit_id": unit["unit_id"] if i == 0 else f"{unit['unit_id']}-part{i+1}",
            "split_from": unit["unit_id"] if i > 0 else None,
            "blocks": seg,
            "chars": sum(char_count(block_text(blocks[bi])) for bi in seg),
            "needs_split": True,
        } for i, seg in enumerate(parts)]

    # 三级：句末切（仅针对纯文本块）
    out, n = [], 1
    cur: list[int] = []
    cur_chars = 0
    for bi in unit["blocks"]:
        b = blocks[bi]
        t = block_text(b)
        if cur_chars + char_count(t) <= max_chars or not cur:
            cur.append(bi)
            cur_chars += char_count(t)
            continue
        out.append(cur)
        cur, cur_chars = [bi], char_count(t)
    if cur:
        out.append(cur)
    return [{
        **{k: v for k, v in unit.items() if k != "blocks"},
        "unit_id": unit["unit_id"] if i == 0 else f"{unit['unit_id']}-part{i+1}",
        "split_from": unit["unit_id"] if i > 0 else None,
        "blocks": seg,
        "chars": sum(char_count(block_text(blocks[bi])) for bi in seg),
        "needs_split": True,
    } for i, seg in enumerate(out)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--max-chars", type=int, default=3000)
    ap.add_argument("--concurrency", type=int, default=8)
    types = ("mixed", "concept", "howto", "theory", "compare",
                                       "troubleshoot", "reference", "project", "retrospective")
    ap.add_argument("--type", choices=types, help="默认笔记类型，单元可按实际用途覆盖")
    args = ap.parse_args()
    if args.max_chars <= 0 or args.concurrency <= 0:
        ap.error("切片预算和并发数必须为正数")

    sys.path.insert(0, str(Path(__file__).parent))
    outdir = Path(args.outdir).expanduser().resolve()
    profile_file = outdir / "profile.json"
    profile = json.loads(profile_file.read_text(encoding="utf-8")) if profile_file.exists() else {}
    note_type = args.type or profile.get("type", "mixed")
    overrides = profile.get("unit_types", {})
    if not isinstance(overrides, dict) or any(t not in types for t in [note_type, *overrides.values()]):
        ap.error("检查 profile.json 的 type 与 unit_types，支持 " + ", ".join(types))
    blocks = [json.loads(l) for l in (outdir / "notes.ir.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    outline = json.loads((outdir / "outline.json").read_text(encoding="utf-8"))

    # 从 outline 重建单元 -> block 区间
    units = []
    order = outline["units"]
    starts = {}
    for u in order:
        starts[u["unit_id"]] = None

    # 用 IR 的 unit_id 归属重建 blocks（比 outline 更可靠，含拆分前信息）
    # 被识别为某张图 caption 的段落不再单独渲染（已经写进图片行）
    caption_blocks = set()
    for b in blocks:
        m = b.get("media") or {}
        if b["type"] == "image" and m.get("caption_block") is not None:
            caption_blocks.add(m["caption_block"])

    by_unit: dict[str, list[int]] = {}
    for b in blocks:
        # 标题块的 unit_id 指向它自己开启的单元，而该标题已在切片里作为标题行渲染，
        # 若再计入正文就会重复一次。因此标题块不进入单元正文。
        if b["type"] == "heading":
            continue
        if b["block"] in caption_blocks:
            continue
        by_unit.setdefault(b["unit_id"], []).append(b["block"])

    for u in order:
        u2 = dict(u)
        u2["blocks"] = by_unit.get(u["unit_id"], [])
        units.append(u2)

    expanded: list[dict] = []
    for u in units:
        expanded.extend(split_unit(u, blocks, args.max_chars))

    # 体量分档只描述处理成本（见 prompts/02-unit-rewrite.md）
    # 用**原始字符数**，不用汉字当量：中文笔记里代码/表格占比大，
    # 当量算法会把 2000 字符的单元算成 800，档位全落进 light。
    for u in expanded:
        raw = sum(len(block_text(blocks[bi])) for bi in u["blocks"])
        u["note_type"] = overrides.get(u["unit_id"], overrides.get(u.get("split_from"), note_type))
        u["raw_chars"] = raw
        u["tier"] = "light" if raw < 600 else ("standard" if raw <= 2000 else "deep")

    unknown = set(overrides) - {u["unit_id"] for u in expanded}
    if unknown:
        ap.error(f"unit_types 引用了未知单元 {sorted(unknown)}")

    # 邻居摘要
    for i, u in enumerate(expanded):
        u["prev_abstract"] = expanded[i - 1]["abstract"] if i > 0 else ""
        u["next_abstract"] = expanded[i + 1]["abstract"] if i + 1 < len(expanded) else ""

    # 切片文件
    slice_dir = outdir / "slices"
    slice_dir.mkdir(exist_ok=True)
    for u in expanded:
        text = render_slice(u, blocks, {})
        p = slice_dir / f"{u['unit_id']}.md"
        p.write_text(text, encoding="utf-8")
        u["slice_file"] = str(p.relative_to(outdir))
        u["est_tokens"] = est_tokens(text)

    # 波次：把估算 token 较大的先排，避免最后一批全是重单元
    ordered = sorted(expanded, key=lambda u: -u["est_tokens"])
    waves = [ordered[i:i + args.concurrency] for i in range(0, len(ordered), args.concurrency)]
    for w in waves:
        w.sort(key=lambda u: u["unit_id"])

    for u in expanded:
        u.pop("blocks", None)

    plan = {
        "schema_version": 1,
        "budget": {
            "max_chars": args.max_chars,
            "concurrency": args.concurrency,
            "est_tokens_per_unit": round(sum(u["est_tokens"] for u in expanded)
                                         / max(1, len(expanded))),
            "total_est_tokens": sum(u["est_tokens"] for u in expanded),
        },
        "stats": {
            "units": len(expanded),
            "split_units": sum(1 for u in expanded if u.get("split_from")),
            "waves": len(waves),
            "oversize": [u["unit_id"] for u in expanded if u["chars"] > args.max_chars],
            "tiers": {t: sum(1 for u in expanded if u.get("tier") == t)
                      for t in ("light", "standard", "deep")},
        },
        "waves": [[u["unit_id"] for u in w] for w in waves],
        "units": expanded,
    }
    out = Path(args.out) if args.out else outdir / "chunk_plan.json"
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    st = plan["stats"]
    tiers = st["tiers"]
    print(f"计划 {st['units']} 单元 / {st['waves']} 波 / 拆分 {st['split_units']} 个"
          f" / 估算 {plan['budget']['total_est_tokens']} tokens")
    print(f"  分档：light {tiers['light']} / standard {tiers['standard']} / deep {tiers['deep']}")
    if st["oversize"]:
        print(f"  仍超预算：{st['oversize']}")
    print(f"  {out}")
    print(f"  切片目录 {slice_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
