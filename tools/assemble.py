#!/usr/bin/env python3
"""assemble.py — 把审定后的内容合成为成品笔记。

职责边界
--------
本脚本负责**装配与一致性**，不生成教学内容。教学内容由单元重写步骤产出
（`work/rewrite/<unit_id>.md`），本脚本：

1. 按 `outline_report.json` 给出的目标大纲重排单元顺序；
2. 把 `add` 类新单元（缺口补写）插到指定位置；
3. 合并/删除被裁掉的单元；
4. 生成 TOC、图号重排、单元内图引用修正；
5. 输出 `notes.md`（可选 docx/pdf）与 `manifest.json`（供 validate.py 与审计报告引用）。

输入约定
--------
    work/rewrite/<unit_id>.md     单元成品正文（含标题行）；缺省时回退用原始切片
    work/outline_report.json      {"target": [{unit_id, level, title, action, insert_after}]}
    profile.json                  {"title","audience","domain","output_formats":[...]}

图像路径会在装配时统一改写为相对 `figures/` 的引用，并重排图号。

用法
----
    python3 tools/assemble.py work -o notes-v2 [--pdf] [--docx]
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
TOOL_VERSION = "2.0.0"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

CN = "零一二三四五六七八九十"


def cn_num(n: int) -> str:
    if n <= 10:
        return CN[n]
    if n < 20:
        return "十" + (CN[n - 10] if n > 10 else "")
    return str(n)


def collect_rewrites(work: Path, plan: dict) -> dict[str, str]:
    """读取每个单元的成品正文；缺失时回退到切片的正文部分。

    注意：大纲新增的单元（如 u-new-01）不在 chunk_plan 里，
    因此这里必须先把 rewrite/ 目录下所有文件读进来，而不是只遍历 plan。
    """
    out: dict[str, str] = {}
    rw = work / "rewrite"
    if rw.exists():
        for f in sorted(rw.glob("*.md")):
            out[f.stem] = f.read_text(encoding="utf-8").strip()
    for u in plan["units"]:
        uid = u["unit_id"]
        p = rw / f"{uid}.md"
        if p.exists():
            out[uid] = p.read_text(encoding="utf-8").strip()
            continue
        s = work / "slices" / f"{uid}.md"
        if s.exists():
            txt = s.read_text(encoding="utf-8")
            # 去掉切片里的元信息注释
            txt = re.sub(r"^<!-- (?:unit_id: |本单元由 ).*? -->\n?", "", txt, count=2, flags=re.M)
            out[uid] = txt.strip()
    return out


def build_target_order(work: Path, plan: dict) -> list[dict]:
    """优先用 outline_report.json 的目标大纲，否则用原顺序。"""
    rp = work / "outline_report.json"
    if rp.exists():
        rep = json.loads(rp.read_text(encoding="utf-8"))
        target = rep.get("target") or []
        known = {u["unit_id"] for u in plan["units"]}
        seen = set()
        for item in target:
            uid = item["unit_id"]
            if uid in seen:
                raise ValueError(f"大纲重复单元 {uid}")
            seen.add(uid)
            if (uid not in known) != (item.get("action") == "add"):
                raise ValueError(f"检查单元 ID 和 add 动作 {uid}")
        if known - seen:
            raise ValueError(f"大纲遗漏 {sorted(known - seen)}，有意移除请显式标记 delete")
        return target
    return [{"unit_id": u["unit_id"], "level": u["level"], "title": u["title"],
             "action": "keep"} for u in plan["units"]]


def rebase_headings(body: str, unit_level: int) -> str:
    """把单元内部标题降级到 unit_level+1 起，避免与章节标题层级冲突。

    改写稿习惯用 `## 常见坑` 作为单元内小节。若该单元本身是二级章节，
    直接输出就会产生两个并列的 `##`，目录出现重复、层级也错乱。
    这里按「最浅的内部标题 = unit_level+1」整体下移，保持相对层次不变。
    """
    lines = body.split("\n")
    levels = []
    in_fence = False
    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        # 代码块里的 `# 注释` 不是标题，必须排除，否则会算错最浅层级
        if in_fence:
            continue
        m = re.match(r"^(#{1,6})\s+", line)
        if m:
            levels.append(len(m.group(1)))
    if not levels:
        return body
    shift = (unit_level + 1) - min(levels)
    if shift == 0:
        return body
    out = []
    in_code = False
    for line in lines:
        if line.strip().startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if not in_code:
            m = re.match(r"^(#{1,6})(\s+.*)$", line)
            if m:
                lvl = max(1, min(6, len(m.group(1)) + shift))
                out.append("#" * lvl + m.group(2))
                continue
        out.append(line)
    return "\n".join(out)


def renumber_figures(text: str, chapter_no: int, counter: int) -> tuple[str, int]:
    """把图注与正文里的图号统一重排为 `图 章-序`，章内序号连续。

    约定：图片写成 `![alt](figures/xxx.png)`，下一行是 `图 X-Y 说明`。
    两件事都要做：
      1. 图注行的章号/序号按实际位置重排；
      2. 正文中「如图 X-Y」「见图 X-Y」等引用同步改成新号，
         否则会出现"正文说图 5-1、实际是图 8-1"的错位。
    """
    lines = text.split("\n")
    mapping: dict[tuple[str, str], tuple[int, int]] = {}

    for line in lines:
        m = re.match(r"^(\s*)图\s*(\d+)-(\d+)\s*(.*)$", line)
        if m:
            old = (m.group(2), m.group(3))
            counter += 1
            mapping[old] = (chapter_no, counter)

    def replace_ref(match):
        new = mapping.get(match.groups())
        return f"图 {new[0]}-{new[1]}" if new else match[0]

    # 单次替换原始引用，避免图 1-1 误伤图 1-10，或编号互换时串改。
    return re.sub(r"图\s*(\d+)-(\d+)", replace_ref, text), counter


def format_figures(text: str, chapter: int, counter: int) -> tuple[str, int]:
    """临时隔离代码示例，避免图号和图片路径改写示例代码。"""
    saved = []
    def protect(match):
        saved.append(match[0])
        return f"\x00{len(saved) - 1}\x00"

    masked = re.sub(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$",
                    protect, text, flags=re.M | re.S)
    body, counter = renumber_figures(fix_figure_paths(masked), chapter, counter)
    return re.sub(r"\x00(\d+)\x00", lambda m: saved[int(m[1])], body), counter


def fix_figure_paths(text: str) -> str:
    """把图片引用统一指向 figures/，并把切片里的图片占位改写成 markdown 图。

    切片里的占位形如：
        [图片 fig-0003] caption='xxx' alt='' path=extracted/fig-0003.png
    这是给子代理看的描述，不是合法 markdown。装配时必须转成：
        ![alt](figures/fig-0003.png)
    否则成品里会留下不可渲染的占位行。
    """
    def placeholder(m):
        fig_id = m.group(1)
        cap = (m.group(2) or "").strip()
        alt = (m.group(3) or "").strip()
        path = (m.group(4) or "").strip()
        name = Path(path).name if path else f"{fig_id}.png"
        alt_text = alt or cap
        if not path or "MISSING" in path.upper():
            return f"<!-- 图片缺失：{fig_id} -->"
        return f"![{alt_text}](figures/{name})" + (f"\n\n{cap}" if cap else "")

    text = re.sub(
        r"\[图片\s+([\w-]+)\]\s*caption='([^']*)'\s*alt='([^']*)'\s*path='?([^'\s]*)'?",
        placeholder, text)

    def repl(m):
        alt, src = m.group(1), m.group(2)
        if src.startswith(("http", "data:", "figures/")):
            return m.group(0)
        name = Path(src).name
        return f"![{alt}](figures/{name})"
    return re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", repl, text)


def clean_title(t: str) -> str:
    # C++、C#、--force 和带下划线的标识符必须原样保留。
    return t.strip() or "未命名"


def strip_unit_heading(text: str) -> tuple[str, str]:
    """拆出单元标题行与正文，便于按目标大纲重设标题与编号。

    改写稿常在开头自带一个与目标标题同名的标题行（作者习惯），
    装配时会再由大纲生成一次，导致成品出现重复 H2。这里一并剥掉。
    """
    lines = text.split("\n")
    title = ""
    if lines and re.match(r"^#{1,6}\s+", lines[0]):
        t = re.sub(r"^#{1,6}\s+", "", lines[0]).strip()
        if not title:
            title = t
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines = lines[1:]
    return title, "\n".join(lines)


def gh_slug(t: str) -> str:
    """GitHub 标题锚点：小写 → 删标点 → 空格转 -。

    与 validate.py 的 slugify 保持同一套规则，否则目录与校验器会互相打架。
    """
    t = t.strip().lower()
    t = re.sub(r"[^0-9a-z_\-\u3400-\u9fff\uf900-\ufaff\s]+", "", t, flags=re.I)
    t = re.sub(r"\s+", "-", t)
    return re.sub(r"-{2,}", "-", t).strip("-")


def build_toc(items: list[dict], title_map: dict[str, str]) -> str:
    lines = ["## 目录", ""]
    for it in items:
        lvl = it.get("level", 2)
        title = title_map.get(it["unit_id"], it.get("title", ""))
        indent = "  " * max(0, lvl - 2)
        anchor = gh_slug(title)
        lines.append(f"{indent}- [{title}](#{anchor})")
    lines.append("")
    return "\n".join(lines)


def run_pdf(md_path: Path, out_dir: Path) -> Path | None:
    """md -> html -> pdf（Chrome headless）。无 Chrome 时跳过并说明。"""
    chrome = None
    for c in ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/usr/bin/google-chrome", "/usr/bin/chromium"]:
        if Path(c).exists():
            chrome = c
            break
    if not chrome:
        print("  跳过 PDF：未找到 Chrome")
        return None
    html = out_dir / "_print.html"
    html.write_text(md_to_html(md_path.read_text(encoding="utf-8")), encoding="utf-8")
    pdf = out_dir / (md_path.stem + ".pdf")
    subprocess.run([chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    "--print-to-pdf=%s" % pdf, html.as_uri()],
                   capture_output=True, text=True, timeout=180)
    html.unlink(missing_ok=True)
    return pdf if pdf.exists() else None


def inline_md(s: str) -> str:
    """行内 markdown → html：转义后处理 `code` 与 **bold**，避免 PDF 里露出星号。"""
    import html as H
    esc = H.escape(s)
    esc = re.sub(r"`([^`]+)`", r'<code>\1</code>', esc)
    esc = re.sub(r"\*\*([^*]+)\*\*", r'<strong>\1</strong>', esc)
    return esc


def md_to_html(md: str) -> str:
    """极简 md→html，够 Chrome 打印即可（支持标题/段落/列表/代码/图/表/引用）。"""
    import html as H
    lines = md.split("\n")
    out, i, n = [], 0, len(lines)
    in_code = False
    code_buf, code_lang = [], ""

    def flush_code():
        nonlocal code_buf, code_lang
        if code_buf:
            out.append(f'<pre class="code"><code>{H.escape(chr(10).join(code_buf))}</code></pre>')
        code_buf, code_lang = [], ""

    while i < n:
        line = lines[i]

        # <details><summary>…</summary> —— 折叠答案块。
        # Markdown 里靠 HTML 实现折叠（GitHub/Typora/预览器都支持），
        # 但 PDF 是静态的，折叠无意义，这里替成一个带边框的「参考答案」块。
        m_det = re.match(r"^\s*<details>\s*$", line)
        if m_det:
            summary = "参考答案"
            j = i + 1
            if j < n and "<summary>" in lines[j]:
                summary = re.sub(r".*<summary>|</summary>.*", "", lines[j]).strip() or summary
                j += 1
            body: list[str] = []
            while j < n and "</details>" not in lines[j]:
                body.append(lines[j])
                j += 1
            inner = md_to_html("\n".join(body)).replace(
                "<!doctype html>", "").split("<body>")[-1].split("</body>")[0]
            out.append(
                f'<div class="answer"><div class="answer-h">{H.escape(summary)}</div>{inner}</div>')
            i = j + 1
            continue

        if line.strip().startswith("```"):
            if in_code:
                flush_code()
                in_code = False
            else:
                in_code = True
                code_lang = line.strip()[3:].strip()
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{inline_md(m.group(2))}</h{lvl}>")
            i += 1
            continue
        m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", line.strip())
        if m:
            out.append(f'<figure><img src="{H.escape(m.group(2))}" alt="{H.escape(m.group(1))}"></figure>')
            i += 1
            continue
        if re.match(r"^\s*(图|Figure)\s*\d", line):
            out.append(f'<p class="cap">{inline_md(line.strip())}</p>')
            i += 1
            continue
        if line.strip().startswith("|") and i + 1 < n and re.match(r"^\s*\|[\s:|-]+\|", lines[i + 1]):
            rows = []
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 2
            while i < n and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th = "".join(f"<th>{inline_md(c)}</th>" for c in header)
            tb = "".join("<tr>" + "".join(f"<td>{inline_md(c)}</td>" for c in r) + "</tr>" for r in rows)
            out.append(f"<table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table>")
            continue
        if re.match(r"^\s*[-*+]\s+", line):
            items = []
            while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*+]\s+", "", lines[i]))
                i += 1
            out.append("<ul>" + "".join(f"<li>{inline_md(x)}</li>" for x in items) + "</ul>")
            continue
        if line.strip().startswith(">"):
            out.append(f'<blockquote>{inline_md(line.strip("> "))}</blockquote>')
            i += 1
            continue
        if not line.strip():
            i += 1
            continue
        if re.match(r"^\s*</?(details|summary)>", line):
            i += 1
            continue
        out.append(f"<p>{inline_md(line)}</p>")
        i += 1
    flush_code()
    css = """
    @page { size: A4; margin: 18mm 16mm; }
    body { font-family: -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
           font-size: 10.8pt; line-height: 1.75; color:#1f2328; }
    h1 { font-size: 20pt; margin: 0 0 10pt; } h2 { font-size: 15pt; margin: 16pt 0 6pt; }
    h3 { font-size: 12.5pt; margin: 12pt 0 5pt; } h4 { font-size: 11pt; margin: 10pt 0 4pt; }
    p { margin: 0 0 6pt; }
    figure { margin: 8pt 0 3pt; text-align: center; page-break-inside: avoid; }
    img { max-width: 100%; }
    p.cap { text-align: center; font-size: 9pt; color: #59636e; margin: 0 0 10pt; }
    pre.code { background:#f6f8fa; border:1px solid #d8dee4; border-radius:5px;
               padding:7pt 9pt; font-size:9pt; line-height:1.6; overflow-wrap:anywhere;
               white-space:pre-wrap; page-break-inside: avoid; }
    code { font-family: ui-monospace,Menlo,monospace; }
    table { border-collapse: collapse; width: 100%; margin: 6pt 0; font-size: 9.5pt; }
    th, td { border:1px solid #d8dee4; padding: 4pt 6pt; text-align:left; vertical-align: top; }
    th { background:#f6f8fa; }
    blockquote { margin: 6pt 0; padding: 5pt 9pt; background:#f6f8fa;
                 border-left: 2.5pt solid #d0d7de; color:#424a53; }
    h2, h3, h4 { page-break-after: avoid; }
    .answer { border: 1px solid #d8dee4; border-left: 3px solid #8b949e;
              border-radius: 4px; padding: 7pt 10pt; margin: 6pt 0 10pt;
              background: #fafbfc; page-break-inside: avoid; }
    .answer-h { font-size: 9pt; font-weight: 700; color: #59636e;
                letter-spacing: .5pt; margin-bottom: 4pt; }
    .answer p { margin: 0 0 4pt; font-size: 9.8pt; }
    """
    return ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
            f"<style>{css}</style></head><body>" + "\n".join(out) + "</body></html>")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("-o", "--outdir", default="notes-v2")
    ap.add_argument("--title", default=None)
    ap.add_argument("--pdf", action="store_true")
    ap.add_argument("--docx", action="store_true")
    args = ap.parse_args()

    work = Path(args.work).expanduser().resolve()
    final_out = Path(args.outdir).expanduser().resolve()
    final_out.parent.mkdir(parents=True, exist_ok=True)
    # 原子装配：先在同一个磁盘的临时目录里写完整成品，成功后再整体换名。
    # 中途异常不会破坏上一份好产物；上一次的成品保留为 <out>.prev。
    stage = Path(tempfile.mkdtemp(prefix=f".{final_out.name}.stage-", dir=str(final_out.parent)))
    atexit.register(shutil.rmtree, stage, True)
    out = stage

    plan = json.loads((work / "chunk_plan.json").read_text(encoding="utf-8"))
    rewrites = collect_rewrites(work, plan)
    try:
        target = build_target_order(work, plan)
    except ValueError as exc:
        ap.error(str(exc))
    active = [it for it in target if it.get("action") != "delete"]
    if not active:
        ap.error("没有可装配的单元")
    for it in active:
        if not rewrites.get(it["unit_id"]):
            ap.error(f"缺少单元内容 {it['unit_id']}，请检查切片或改写文件")

    # profile
    prof = {}
    pp = work / "profile.json"
    if pp.exists():
        prof = json.loads(pp.read_text(encoding="utf-8"))
    sources = {u["unit_id"]: u for u in plan["units"]}
    parts = {uid: u["split_from"] for uid, u in sources.items() if u.get("split_from")}
    roots = [it for it in active if it.get("level") == 1 and it["unit_id"] not in parts]
    multiple = len(roots) > 1
    root = active[0] if not multiple and active[0].get("level") == 1 else None
    title = args.title or prof.get("title") or (root or {}).get("title") or "学习笔记"

    # 复制图表
    fig_src_dirs = [work / "extracted", work / "figures"]
    fig_dir = out / "figures"
    fig_dir.mkdir(exist_ok=True)
    copied = {}
    for d in fig_src_dirs:
        if not d.exists():
            continue
        for p in d.iterdir():
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"):
                shutil.copy2(p, fig_dir / p.name)
                copied[p.name] = str(p)

    title_map: dict[str, str] = {}
    body_parts: list[str] = []
    chapter = 0
    chapter_counter = [0]
    manifest: list[dict] = []

    body_parts.append(f"# {title}\n")
    for it in active:
        uid = it["unit_id"]
        action = it.get("action", "keep")
        text = rewrites[uid]


        # 标题以目标大纲为准：单元正文自带的标题行丢弃，重新生成，
        # 否则 rename 不生效、编号会与大纲错位。
        orig_title, body = strip_unit_heading(text)
        lvl = it.get("level", 2)
        continuation = uid in parts and action == "keep" and bool(manifest) and (
            manifest[-1]["unit_id"] == parts[uid] or manifest[-1].get("continuation_of") == parts[uid])
        if multiple:
            lvl = min(6, lvl + 1)
        if lvl == 1 and it is not root and not continuation:
            lvl = 2
        title = clean_title(it.get("title") or orig_title or uid)
        body = rebase_headings(body, lvl)

        if lvl == 2 and not continuation:
            chapter += 1
            chapter_counter[0] = 0
        fig_counter = chapter_counter[0]
        body, fig_counter = format_figures(body, chapter, fig_counter)
        chapter_counter[0] = fig_counter

        title_map[uid] = title
        if lvl <= 1 or continuation:
            # 文档标题来自 profile.title；一级单元只贡献正文，避免出现两个 H1
            body_parts.append(body.strip() + "\n")
        else:
            heading = "#" * min(6, lvl) + f" {title}"
            body_parts.append(heading + "\n\n" + body.strip() + "\n")
        manifest.append({"unit_id": uid, "level": lvl, "title": title,
                         "action": action, "chars": len(body),
                         "continuation_of": parts.get(uid) if continuation else None,
                         "note_type": sources.get(uid, {}).get("note_type", "mixed")})

    md = "\n".join(body_parts)
    # 插入 TOC（在第一个二级标题前）
    entries = [it for it in manifest if it["level"] > 1 and not it["continuation_of"]]
    if entries and prof.get("toc", True):
        toc = build_toc(entries, title_map)
        first_section = next((i for i, part in enumerate(body_parts) if part.startswith("## ")), 1)
        body_parts.insert(first_section, toc)
        md = "\n".join(body_parts)

    notes = out / "notes.md"
    notes.write_text(md, encoding="utf-8")
    notes_sha = _sha256(notes)

    result = {"schema_version": SCHEMA_VERSION,
              "tool": "note-kit assemble",
              "tool_version": TOOL_VERSION,
              "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "notes": str(final_out / "notes.md"),
              "notes_sha256": notes_sha,
              "units": len(manifest),
              "chars": len(md), "figures_copied": len(copied),
              "input_hashes": {
                  "chunk_plan_sha256": _sha256(work / "chunk_plan.json"),
                  "outline_report_sha256": _sha256(work / "outline_report.json")
                  if (work / "outline_report.json").exists() else None,
                  "profile_sha256": _sha256(work / "profile.json")
                  if (work / "profile.json").exists() else None,
              },
              "manifest": manifest}
    if args.pdf:
        pdf = run_pdf(notes, out)
        result["pdf"] = str(final_out / pdf.name) if pdf else None
        if pdf:
            print(f"PDF -> {pdf}")
    if args.docx:
        result["docx"] = str(final_out / "notes.docx")
        make_docx(md, out / "notes.docx", fig_dir)

    (out / "manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                       encoding="utf-8")

    # 原子换名：现有成品 -> <out>.prev；stage -> 成品。
    prev = final_out.with_name(final_out.name + ".prev")
    if final_out.exists():
        if prev.exists():
            shutil.rmtree(prev) if prev.is_dir() else prev.unlink()
        final_out.rename(prev)
    stage.rename(final_out)
    print(f"装配 {len(manifest)} 单元 / {len(md)} 字符 / 图 {len(copied)} -> {final_out / 'notes.md'}")
    return 0


def make_docx(md: str, dest: Path, fig_dir: Path) -> str:
    try:
        from docx import Document
        from docx.shared import Pt, Cm
    except ImportError:
        return "skipped (no python-docx)"
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "PingFang SC"
    style.font.size = Pt(10.5)
    lines = md.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            doc.add_heading(m.group(2), level=min(6, len(m.group(1))))
            i += 1
            continue
        m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", line.strip())
        if m:
            p = fig_dir / Path(m.group(2)).name
            if p.exists():
                doc.add_picture(str(p), width=Cm(16))
            i += 1
            continue
        if line.strip():
            doc.add_paragraph(line.strip())
        i += 1
    doc.save(str(dest))
    return str(dest)


if __name__ == "__main__":
    sys.exit(main())
