#!/usr/bin/env python3
"""figure_metrics.py — 确定性图检：几何、内容密度、重复、图文引用一致性。

为什么这一层必须确定性
----------------------
"图是否有问题"里有一部分完全不需要看懂图就能判定：分辨率过低、空白图、极端长宽比、
同一张图在多个章节重复使用、有图无 caption/alt、正文没引用这张图、图其实是代码截图。
像素统计只能提供线索，涉及语义和实际可读性时必须再看图。

判定结论（verdict）取值
----------------------
- `keep`            确定性指标全绿，不做改动
- `relabel`         图本身没问题，只缺 caption/alt 或正文没引用
- `rebuild-code`    结构化关系/流程被画歪或画成截图 → 用 HTML/CSS 重画
- `manual-review`   确定性指标无法判断（需要看图语义）→ 交给视觉复核或人工
- `drop`            图与内容无关（如通用架构图挂在无关章节）

用法
----
    python3 tools/figure_metrics.py work/ -o work/figure_verdicts.json
    python3 tools/figure_metrics.py work/ --verbose
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 阈值

MIN_WIDTH = 480          # 低于此宽度时复核实际显示尺寸
MIN_HEIGHT = 120
MAX_ASPECT = 8.0         # 极端长条
MIN_INK = 0.008          # 低于此视为接近空白
MAX_INK = 0.72           # 高于此疑似纯色块或整屏截图
CODE_SCREENSHOT_INK = 0.30   # 代码截图常见区间
SCREENSHOT_LIKELY_RATIO = 0.55  # 深色背景占比高 → 疑似终端/IDE 截图


def dhash(path: Path, size: int = 8) -> str:
    """感知哈希：用于发现"同一张图换个文件名又贴一遍"。"""
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("L").resize((size + 1, size), Image.LANCZOS)
            px = list(im.convert("L").tobytes())
            bits = []
            for r in range(size):
                for c in range(size):
                    bits.append("1" if px[r * (size + 1) + c] > px[r * (size + 1) + c + 1] else "0")
            return f"{int(''.join(bits), 2):016x}"
    except Exception:
        return ""


def metrics(path: Path) -> dict:
    out = {"path": str(path), "exists": path.exists()}
    if not path.exists():
        out["error"] = "文件不存在"
        return out
    try:
        from PIL import Image
    except ImportError:
        out["error"] = "缺少 Pillow"
        return out
    data = path.read_bytes()
    out["bytes"] = len(data)
    out["sha256"] = hashlib.sha256(data).hexdigest()[:16]
    out["dhash"] = dhash(path)
    if path.suffix.lower() == ".svg":
        txt = data.decode("utf-8", "replace")
        m = re.search(r'viewBox="([\d.\s-]+)"', txt)
        if m:
            parts = [float(x) for x in m.group(1).split()]
            if len(parts) == 4:
                out.update({"w": int(parts[2]), "h": int(parts[3])})
        out["kind"] = "vector"
        out["ink_ratio"] = None
        out["dark_ratio"] = None
        return out
    with Image.open(path) as im:
        im.load()
        w, h = im.size
        out.update({"w": w, "h": h, "mode": im.mode, "kind": "raster"})
        g = im.convert("L")
        hist = g.histogram()
        total = w * h
        out["ink_ratio"] = round(sum(hist[:240]) / total, 5) if total else 0.0
        out["dark_ratio"] = round(sum(hist[:80]) / total, 5) if total else 0.0
        out["near_white_ratio"] = round(sum(hist[250:]) / total, 5) if total else 0.0
    out["aspect"] = round(out["w"] / out["h"], 3) if out.get("h") else None
    return out


def load_ir(outdir: Path) -> tuple[list[dict], dict]:
    blocks = []
    p = outdir / "notes.ir.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                blocks.append(json.loads(line))
    man = {}
    mp = outdir / "figure_manifest.json"
    if mp.exists():
        man = json.loads(mp.read_text(encoding="utf-8"))
    return blocks, man


def judge(fig: dict, m: dict, blocks: list[dict], fig_blocks: dict) -> dict:
    """确定性判定。返回 verdict + 命中的规则列表。"""
    rules: list[dict] = []
    verdict = "keep"

    def add(rule_id, sev, msg, fix, new_verdict=None):
        nonlocal verdict
        rules.append({"rule": rule_id, "severity": sev, "problem": msg, "fix": fix})
        if new_verdict and (verdict == "keep" or sev == "P0" or
                            (verdict == "relabel" and new_verdict == "manual-review") or
                            (verdict != "rebuild-code" and new_verdict == "rebuild-code")):
            verdict = new_verdict

    if fig.get("remote"):
        add("F-REMOTE", "P2", "远程或内嵌图未检查", "在目标环境核对可见性和图文一致性", "manual-review")
        return {"verdict": verdict, "rules": rules, "metrics": m}

    if not m.get("exists"):
        add("F-MISSING", "P0", "图片文件缺失，引用已断",
            "补回原图，或删除该引用并改写为文字/新图", "rebuild-code")
        return {"verdict": verdict, "rules": rules, "metrics": m}

    if m.get("error"):
        add("F-UNREADABLE", "P1", f"无法读取图片：{m['error']}", "转为 PNG 后重新插入", "manual-review")
        return {"verdict": verdict, "rules": rules, "metrics": m}

    w, h = m.get("w") or 0, m.get("h") or 0
    if w and w < MIN_WIDTH:
        add("F-SMALL", "P2", f"宽度仅 {w}px，低于 {MIN_WIDTH}px，需按实际展示尺寸检查",
            "查看成品，文字难以辨认时再重画", "manual-review")
    if h and h < MIN_HEIGHT:
        add("F-SHORT", "P2", f"高度仅 {h}px，可能是被压扁的图", "检查原始比例并重画", "manual-review")
    if m.get("aspect") and m["aspect"] > MAX_ASPECT:
        add("F-ASPECT", "P2", f"长宽比 {m['aspect']}，极端长条不利于阅读",
            "拆成两张图或改为表格", "manual-review")

    ink = m.get("ink_ratio")
    dark = m.get("dark_ratio")
    # 先判"代码/终端截图"：深色大面积 + 高密度，这类图的问题不是密度而是媒介选错
    code_shot = (m.get("kind") == "raster" and ink is not None and dark is not None
                 and ink > CODE_SCREENSHOT_INK and dark > SCREENSHOT_LIKELY_RATIO)
    if code_shot:
        add("F-CODE-SHOT", "P2",
            f"疑似终端/IDE 截图（深色占比 {dark}，密度 {ink}）",
            "命令与输出改成可复制的代码块，只有『视觉效果本身是信息』时才留截图", "manual-review")
    elif ink is not None and m.get("kind") == "raster":
        if ink < MIN_INK:
            add("F-BLANK", "P0", f"非白像素占比仅 {ink}，近乎空白图",
                "重画；若原意是留白示意，改为文字说明", "manual-review")
        elif ink > MAX_INK:
            add("F-DENSE", "P2", f"非白像素占比 {ink}，过高，疑似纯色块或整屏截图",
                "裁掉窗口边框，只保留信息区；或改为可复制文本", "manual-review")

    # caption / alt
    cap = (fig.get("caption") or "").strip()
    alt = (fig.get("alt") or "").strip()
    if not cap:
        add("F-NO-CAPTION", "P2", "缺图注（caption），读者无法只看图就知道在讲什么",
            "补一行图注：『图 X-Y <这张图说明了什么>』", "relabel")
    if not alt:
        add("F-NO-ALT", "P2", "缺替代文本（alt），无障碍与导出会丢失信息",
            "补 alt：描述图中元素与关系，不写『图片』二字", "relabel")

    # 正文是否引用
    if fig.get("referenced_in_text") is False:
        add("F-UNREFERENCED", "P2", "正文没有任何『如下图/见图』的引用，图是孤立的",
            "在图前加一句引导语说明该图要回答什么问题", "relabel")

    # 重复图
    if fig.get("duplicate_of"):
        add("F-DUPLICATE", "P2",
            f"与 {fig['duplicate_of']} 字节完全相同却出现在另一章节",
            "核对是否有意复用相同示例，保留有效引用", "manual-review")

    # 疑似代码截图：高密度 + 深色占比高
    dark = m.get("dark_ratio")
    if m.get("kind") == "raster" and ink is not None and dark is not None and not code_shot:
        if ink > 0.18 and (m.get("near_white_ratio") or 0) < 0.45:
            add("F-LIKELY-SHOT", "P2",
                "疑似界面/文档截图，信息密度高且无法选中文字",
                "若承载关键信息，改为结构化图或表格；仅作氛围展示时缩小并加说明", "manual-review")

    # 与所在章节文本的相关性（粗判：图所在单元有没有提到图相关关键词）
    unit_id = fig.get("unit_id")
    if unit_id and fig_blocks.get(unit_id):
        unit_text = " ".join(
            (b.get("text") or " ".join(b.get("items") or []))
            for b in fig_blocks[unit_id]
        )
        tokens = set(re.findall(r"[A-Za-z][A-Za-z0-9_.-]{2,}", unit_text))
        cap_tokens = set(re.findall(r"[A-Za-z][A-Za-z0-9_.-]{2,}", cap + " " + alt))
        if cap_tokens and tokens and not (cap_tokens & tokens):
            add("F-CAPTION-DRIFT", "P2",
                f"图注里的术语 {sorted(cap_tokens)[:4]} 在本节正文中一次都没出现，图可能不属于这里",
                "核对图与章节是否匹配；不匹配则移到正确章节或按本节重画", "manual-review")

    return {"verdict": verdict, "rules": rules, "metrics": m}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir", help="extract.py 的输出目录")
    ap.add_argument("-o", "--out", default=None, help="结论文件路径")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    outdir = Path(args.outdir).expanduser().resolve()
    blocks, man = load_ir(outdir)
    figs = man.get("figures") or []

    # 按 unit 归档块文本，用于相关性粗判
    fig_blocks: dict[str, list[dict]] = {}
    for b in blocks:
        fig_blocks.setdefault(b.get("unit_id") or "", []).append(b)

    results = []
    for fig in figs:
        rel = fig.get("path")
        path = (outdir / rel) if rel else None
        m = metrics(path) if path else {"exists": False, "error": "无路径"}
        verdict = judge(fig, m, blocks, fig_blocks)
        results.append({
            "fig_id": fig.get("fig_id"),
            "unit_id": fig.get("unit_id"),
            "block": fig.get("block"),
            "path": rel,
            "caption": fig.get("caption") or "",
            "alt": fig.get("alt") or "",
            "referenced_in_text": fig.get("referenced_in_text"),
            "duplicate_of": fig.get("duplicate_of"),
            **verdict,
        })

    summary = {"total": len(results)}
    for v in ("keep", "relabel", "rebuild-code", "manual-review", "drop"):
        summary[v] = sum(1 for r in results if r["verdict"] == v)
    sev = {"P0": 0, "P1": 0, "P2": 0}
    for r in results:
        for rule in r["rules"]:
            sev[rule["severity"]] = sev.get(rule["severity"], 0) + 1

    payload = {"schema_version": 1, "summary": summary, "severity": sev, "figures": results,
               "thresholds": {"MIN_WIDTH": MIN_WIDTH, "MIN_INK": MIN_INK,
                              "MAX_INK": MAX_INK, "MAX_ASPECT": MAX_ASPECT}}
    out = Path(args.out) if args.out else outdir / "figure_verdicts.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"图检 {summary['total']} 张：keep {summary['keep']} / relabel {summary['relabel']} "
          f"/ rebuild {summary['rebuild-code']} / 待复核 {summary['manual-review']} "
          f"/ drop {summary['drop']}")
    print(f"缺陷 P0={sev['P0']} P1={sev['P1']} P2={sev['P2']}  -> {out}")
    if args.verbose:
        for r in results:
            if r["rules"]:
                print(f"\n[{r['fig_id']}] {r['unit_id']} {r['verdict']}")
                for rule in r["rules"]:
                    print(f"  {rule['severity']} {rule['rule']}: {rule['problem']}")
                    print(f"     fix: {rule['fix']}")
    return 0 if sev["P0"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
