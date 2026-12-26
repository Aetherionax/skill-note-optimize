#!/usr/bin/env python3
"""render_figure.py — 用 headless Chrome 把 HTML/SVG 渲染成 2x PNG。

为什么用代码出图而不是图生成模型
--------------------------------
- 章节图是**结构化信息**（流程/层级/对比/时序），要求术语、顺序、箭头方向与正文严格一致；
  生成式模型无法保证文字与拓扑正确，返工成本高于手写 HTML。
- HTML/CSS 源可 diff、可复用主题、可被 validate.py 检查，出图结果确定。
- 本机已实测 Chrome 158 headless 中文渲染正常（无豆腐块）。

关键实现点
----------
1. **自适应高度**：先用 `--dump-dom` + 注入的测量脚本读真实 `scrollHeight/scrollWidth`
   （实测可用），再按该高度截图，避免裁切或大片留白。
2. **2x 输出**：`--force-device-scale-factor=2`，保证在 Retina 与文档缩放后仍清晰。
3. **溢出检测**：测量脚本同时检查是否有元素 `scrollWidth > clientWidth + 1`，
   作为版式门禁的一部分返回。
4. **不改原文**：所有渲染在临时副本上进行，源文件原样保留。

用法
----
    python3 tools/render_figure.py init            # 写一个示例 HTML 并渲染
    python3 tools/render_figure.py html/fig-01.html -o figures/
    python3 tools/render_figure.py --dir html -o figures --width 1200

输出同名 `.png` 与 `<name>.render.json`（含测量值、门禁结论、耗时）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]

MEASURE_JS = r"""
<script>
(function(){
  function run(){
    var b = document.body;
    var contentH = 0, contentW = 0, maxBottom = 0, maxRight = 0;
    var nodes = document.querySelectorAll('body, body *');
    for (var i = 0; i < nodes.length; i++) {
      var e = nodes[i];
      var r = e.getBoundingClientRect();
      if (r.width > 0 || r.height > 0) {
        maxBottom = Math.max(maxBottom, r.bottom + window.scrollY);
        maxRight = Math.max(maxRight, r.right + window.scrollX);
      }
    }
    // 关键：documentElement.scrollHeight 至少等于视口高度，单独使用会把内容撑到视口大小。
    // 真实内容高度取「元素最大底边」；只有当 body 有显式背景/边框需要撑满时才参考 body.scrollHeight。
    contentH = maxBottom;
    contentW = maxRight;
    if (b) {
      var cs = getComputedStyle(b);
      if (cs.minHeight && cs.minHeight !== '0px') {
        contentH = Math.max(contentH, b.offsetHeight);
      }
    }
    var overflow = [];
    for (var j = 0; j < nodes.length; j++) {
      var e2 = nodes[j];
      // html/body 是画布本身，其滚动宽度随视口变化，不参与溢出判定
      if (e2 === b || e2 === document.documentElement) continue;
      if (e2.clientWidth > 0 && e2.scrollWidth > e2.clientWidth + 1) {
        var cs2 = getComputedStyle(e2);
        if (cs2.overflowX !== 'auto' && cs2.overflowX !== 'scroll') {
          overflow.push((e2.tagName || '') + '.' + (e2.className || '').toString().slice(0, 40));
        }
      }
    }
    document.title = 'MEASURE H=' + Math.ceil(contentH) + ' W=' + Math.ceil(contentW)
      + ' OVERFLOW=' + overflow.length + ' FIRST=' + (overflow[0] || '');
  }
  if (document.readyState === 'complete') { run(); }
  else { window.addEventListener('load', run); }
})();
</script>
"""


def find_chrome() -> str:
    env = os.environ.get("DSH_CHROME")
    if env and Path(env).exists():
        return env
    for c in CHROME_CANDIDATES:
        if Path(c).exists():
            return c
    found = shutil.which("google-chrome") or shutil.which("chromium")
    if found:
        return found
    raise SystemExit("找不到 Chrome/Chromium，可用 DSH_CHROME=<path> 指定")


def chrome_run(chrome: str, args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    base = ["--headless", "--disable-gpu", "--hide-scrollbars",
            "--no-sandbox", "--disable-dev-shm-usage",
            "--default-background-color=FFFFFFFF", "--virtual-time-budget=3000"]
    return subprocess.run([chrome] + base + args, capture_output=True, text=True,
                          timeout=timeout)


def measure(chrome: str, html: Path, width: int) -> dict:
    """返回 {h, w, overflow, first_overflow}

    探针文件必须与源文件**同目录**：图里常用 `<link rel=stylesheet href="../themes/x.css">`
    这类相对引用，放到临时目录会全部 404，测量与截图都拿不到样式。
    """
    src = html.read_text(encoding="utf-8")
    probe = html.parent / (".probe-" + html.stem + ".html")
    try:
        if "</body>" in src:
            probe.write_text(src.replace("</body>", MEASURE_JS + "</body>"), encoding="utf-8")
        else:
            probe.write_text(src + MEASURE_JS, encoding="utf-8")
        res = chrome_run(chrome, ["--window-size=%d,1200" % width,
                                  "--dump-dom", probe.as_uri()])
        m = re.search(r"MEASURE H=(\d+) W=(\d+) OVERFLOW=(\d+)(?: FIRST=([^<\"]*))?",
                      res.stdout or "")
        if not m:
            return {"ok": False, "error": "测量失败（未取到 MEASURE 标记）",
                    "stderr": (res.stderr or "")[-400:]}
        return {"ok": True, "h": int(m.group(1)), "w": int(m.group(2)),
                "overflow": int(m.group(3)),
                "first_overflow": (m.group(4) or "").strip()}
    finally:
        probe.unlink(missing_ok=True)


def render_one(chrome: str, html: Path, outdir: Path, width: int,
               height: int | None, scale: int, pad: int) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    png = outdir / (html.stem + ".png")
    t0 = time.time()
    meas = measure(chrome, html, width)
    if not meas.get("ok"):
        return {"file": str(html), "ok": False, "error": meas.get("error"),
                "stderr": meas.get("stderr")}

    # 让内容宽度不小于声明的 width，避免窄卡片图被裁
    h = height or max(meas["h"] + pad, 1)
    w = max(meas["w"], width)
    # 直接在源目录渲染，保证相对 CSS/图片/font 都能解析
    res = chrome_run(chrome, [
        "--force-device-scale-factor=%d" % scale,
        "--window-size=%d,%d" % (w, h),
        "--screenshot=%s" % png,
        html.as_uri(),
    ])
    if not png.exists():
        return {"file": str(html), "ok": False,
                "error": "截图未生成", "stderr": (res.stderr or "")[-400:]}

    from PIL import Image
    import hashlib
    with Image.open(png) as im:
        iw, ih = im.size
        im = im.convert("L")
        # ink ratio：非白像素占比，用来发现"空白图/几乎无内容"
        hist = im.histogram()
        total = iw * ih
        dark = sum(hist[:240])
        ink = round(dark / total, 5) if total else 0.0
    data = png.read_bytes()
    rec = {
        "schema_version": 1,
        "file": str(html),
        "png": str(png),
        "ok": True,
        "measured": {"h": meas["h"], "w": meas["w"],
                     "overflow": meas["overflow"], "first_overflow": meas["first_overflow"]},
        "viewport": {"w": w, "h": h, "scale": scale},
        "png_size": [iw, ih],
        "ink_ratio": ink,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest()[:16],
        "clipped": meas["h"] > h + 2,
        "blank": ink < 0.004,
        "text_overflow": meas["overflow"] > 0,
        "ms": int((time.time() - t0) * 1000),
    }
    (outdir / (html.stem + ".render.json")).write_text(
        json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


DEMO = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>示例图</title><style>
body{margin:0;font:15px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
     background:#fff;color:#1f2328}
.wrap{width:880px;padding:24px}
h2{font-size:19px;margin:0 0 6px}
.sub{font-size:13px;color:#59636e;margin:0 0 18px}
.flow{display:flex;align-items:stretch;gap:0}
.step{flex:1;background:#f6f8fa;border:1px solid #d0d7de;border-radius:8px;padding:12px}
.step b{display:block;font-size:14px;margin-bottom:4px}
.step code{font:12px ui-monospace,Menlo,monospace;background:#eef1f4;border-radius:4px;padding:1px 5px}
.arrow{width:34px;display:flex;align-items:center;justify-content:center;color:#8b949e;font-size:18px}
.note{margin-top:14px;font-size:12.5px;color:#59636e;border-left:3px solid #d0d7de;padding-left:10px}
</style></head><body><div class="wrap">
<h2>git commit 把暂存区固化成一次提交</h2>
<p class="sub">这是 render_figure.py 的自检示例，展示自适应高度与 2x 输出。</p>
<div class="flow">
  <div class="step"><b>工作区</b><code>git add</code></div>
  <div class="arrow">→</div>
  <div class="step"><b>暂存区</b>snapshot 待提交</div>
  <div class="arrow">→</div>
  <div class="step"><b>本地仓库</b><code>git commit</code></div>
</div>
<div class="note">要点：提交只包含暂存区里已有的内容，改完不 add 就不会进提交。</div>
</div></body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target", nargs="?", help="HTML 文件、目录，或 init")
    ap.add_argument("-o", "--outdir", default="figures")
    ap.add_argument("--dir", dest="dir_mode", action="store_true", help="target 是目录")
    ap.add_argument("--width", type=int, default=1200)
    ap.add_argument("--height", type=int, default=None, help="固定高度（默认自适应）")
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--pad", type=int, default=16, help="自适应高度额外留白像素（防止文字下缘贴边）")
    ap.add_argument("--check", action="store_true", help="只测量不截图")
    args = ap.parse_args()

    chrome = find_chrome()
    outdir = Path(args.outdir).expanduser().resolve()

    if not args.target or args.target == "init":
        html_dir = Path("templates/html").resolve()
        html_dir.mkdir(parents=True, exist_ok=True)
        demo = html_dir / "example-flow.html"
        demo.write_text(DEMO, encoding="utf-8")
        print(f"示例已写入 {demo}")
        if args.check:
            print(json.dumps(measure(chrome, demo, args.width), ensure_ascii=False))
            return 0
        rec = render_one(chrome, demo, outdir, args.width, args.height, args.scale, args.pad)
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0 if rec.get("ok") else 1

    target = Path(args.target).expanduser().resolve()
    files: list[Path] = []
    if args.dir_mode or target.is_dir():
        files = sorted([p for p in target.rglob("*.html") if p.is_file()])
    else:
        files = [target]

    if args.check:
        out = [dict(file=str(f), **measure(chrome, f, args.width)) for f in files]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if all(o.get("ok") for o in out) else 1

    results = []
    for f in files:
        rec = render_one(chrome, f, outdir, args.width, args.height, args.scale, args.pad)
        results.append(rec)
        if rec.get("ok"):
            flags = []
            if rec["clipped"]:
                flags.append("CLIPPED")
            if rec["blank"]:
                flags.append("BLANK")
            if rec["text_overflow"]:
                flags.append("OVERFLOW")
            print(f"OK   {f.name} -> {rec['png_size'][0]}x{rec['png_size'][1]} "
                  f"ink={rec['ink_ratio']} {' '.join(flags) or 'clean'} ({rec['ms']}ms)")
        else:
            print(f"FAIL {f.name}: {rec.get('error')}")

    ok = [r for r in results if r.get("ok")]
    (outdir / "render-summary.json").write_text(
        json.dumps({"chrome": chrome, "count": len(results),
                    "ok": len(ok), "results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    bad = [r for r in ok if r["clipped"] or r["blank"] or r["text_overflow"]]
    print(f"\n{len(ok)}/{len(results)} 渲染成功，{len(bad)} 张触发门禁")
    return 0 if len(ok) == len(results) and not bad else 1


if __name__ == "__main__":
    sys.exit(main())
