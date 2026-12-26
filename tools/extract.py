#!/usr/bin/env python3
"""extract.py — 把任意格式的学习笔记转换成统一 IR（notes.ir.jsonl）。

设计约束
--------
1. 只做**确定性**解析，不调用任何 LLM。这样才能保证零上下文成本、可复现。
2. 输出保持**原文块顺序**：标题 / 段落 / 列表 / 代码 / 表格 / 引用 / 图片 交错出现的真实顺序。
3. `unit_id` 只由标题层级路径决定，因此同一份内容的 md / docx / pptx 会得到**相同**的 unit_id 序列
   （同名同层级），这是跨格式一致性测试的依据。
4. 图片一律落地到 `<out>/extracted/`，并在 figure_manifest.json 里记录几何与哈希。

用法
----
    python3 tools/extract.py INPUT [-o OUTDIR] [--doc-id ID]

    INPUT 可以是单个文件（.md/.markdown/.html/.htm/.docx/.pptx/.pdf/.txt），
    也可以是一个目录（按文件名排序逐个处理，合成一份文档）。

输出
----
    OUTDIR/notes.ir.jsonl        每行一个块
    OUTDIR/outline.json          标题树 + 单元摘要
    OUTDIR/figure_manifest.json  图片清单
    OUTDIR/extracted/*           抽出的图片
    OUTDIR/intake.json           本次解析的元数据与限制声明
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- 基础类型

BLOCK_TYPES = ("heading", "para", "list", "code", "table", "quote", "image")


@dataclass
class Block:
    doc: str
    doc_index: int
    block: int
    type: str
    text: str = ""
    level: int = 0            # heading 的层级
    lang: str = ""            # code 语言
    items: list[str] = field(default_factory=list)   # list 项
    rows: list[list[str]] = field(default_factory=list)  # table
    media: dict | None = None
    line: int = 0
    char_start: int = 0
    char_end: int = 0
    offset_source: str = "synthetic"

    def length(self) -> int:
        if self.type == "image":
            return 0
        if self.type == "list":
            return sum(len(i) for i in self.items)
        if self.type == "table":
            return sum(len(c) for r in self.rows for c in r)
        return len(self.text)


@dataclass
class Doc:
    doc_id: str
    src: str
    src_kind: str
    blocks: list[Block] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 工具函数

CJK = r"\u3400-\u9fff\u3000-\u303f\uff00-\uffef"


def char_count(s: str) -> int:
    """汉字按 1、ASCII 按 0.5 计，用于预算估算。"""
    n = 0.0
    for ch in s:
        n += 1.0 if re.match(f"[{CJK}]", ch) else 0.5
    return int(n)


def norm_space(s: str) -> str:
    return re.sub(r"[ \t\u00a0]+", " ", s.replace("\r\n", "\n")).strip()


def open_utf8(p: Path) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return p.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return p.read_text(encoding="utf-8", errors="replace")


def load_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 图片落地

class ImageStore:
    """把图片字节写进 extracted/，返回 media 描述。"""

    def __init__(self, outdir: Path):
        self.dir = outdir / "extracted"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.count = 0
        self.by_hash: dict[str, dict] = {}

    def add(self, data: bytes, fmt: str, caption: str = "", alt: str = "",
            src_ref: str = "", w: int = 0, h: int = 0) -> dict:
        sha = hashlib.sha256(data).hexdigest()[:16]
        if sha in self.by_hash:
            m = dict(self.by_hash[sha])
            m["duplicate_of"] = m["fig_id"]
            m["fig_id"] = f"fig-{self.count + 1:04d}"
            self.count += 1
            m["path"] = self.by_hash[sha]["path"]
            m.update({"caption": caption, "alt": alt, "src_ref": src_ref})
            return m
        self.count += 1
        fig_id = f"fig-{self.count:04d}"
        ext = fmt if fmt in ("png", "jpg", "jpeg", "gif", "webp", "svg", "bmp") else "png"
        name = f"{fig_id}.{ext}"
        (self.dir / name).write_bytes(data)
        gw, gh = w, h
        if not (gw and gh) and ext != "svg":
            try:
                from PIL import Image  # noqa
                import io
                with Image.open(io.BytesIO(data)) as im:
                    gw, gh = im.size
            except Exception:
                gw, gh = 0, 0
        m = {
            "fig_id": fig_id,
            "path": f"extracted/{name}",
            "bytes": len(data),
            "sha256": sha,
            "w": gw,
            "h": gh,
            "caption": caption,
            "alt": alt,
            "src_ref": src_ref,
        }
        self.by_hash[sha] = dict(m)
        return m


# ---------------------------------------------------------------- Markdown

MD_FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*([\w+#.-]*)\s*$")
MD_HEAD = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
MD_IMG = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)")
MD_LINK = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)\)")
MD_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
MD_TABLE_SEP = re.compile(r"^\s*\|?[\s:|-]+\|[\s:|-]*$")
MD_QUOTE = re.compile(r"^\s*>\s?(.*)$")


def parse_md(text: str, doc: Doc, store: ImageStore, base: Path) -> None:
    lines = text.split("\n")
    starts, acc = [], 0
    for ln in lines:
        starts.append(acc)
        acc += len(ln) + 1

    idx = 0
    n = len(lines)

    def push(blk: Block):
        blk.line = blk.line or 0
        doc.blocks.append(blk)

    while idx < n:
        raw = lines[idx]
        line = raw.rstrip()
        stripped = line.strip()

        # 代码围栏
        m = MD_FENCE.match(line)
        if m:
            indent, fence, lang = m.group(2), None, m.group(3) or ""
            indent, fence = m.group(1), m.group(2)
            start_line = idx + 1
            body = []
            idx += 1
            while idx < n:
                if lines[idx].strip().startswith(fence[0] * len(fence)) and \
                   lines[idx].strip().rstrip(fence[0]) == "":
                    idx += 1
                    break
                body.append(lines[idx])
                idx += 1
            b = Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks), type="code",
                      text="\n".join(body), lang=lang, line=start_line)
            push(b)
            continue

        # 标题
        m = MD_HEAD.match(line)
        if m:
            push(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks), type="heading",
                       text=norm_space(m.group(2)), level=len(m.group(1)), line=idx + 1))
            idx += 1
            continue

        # 表格
        if "|" in line and idx + 1 < n and MD_TABLE_SEP.match(lines[idx + 1]):
            rows = []
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            rows.append(header)
            idx += 2
            while idx < n and "|" in lines[idx] and lines[idx].strip():
                rows.append([c.strip() for c in lines[idx].strip().strip("|").split("|")])
                idx += 1
            push(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks), type="table",
                       rows=rows, line=idx))
            continue

        # 引用
        m = MD_QUOTE.match(line)
        if m:
            buf = [m.group(1)]
            start_line = idx + 1
            idx += 1
            while idx < n:
                mm = MD_QUOTE.match(lines[idx])
                if not mm:
                    break
                buf.append(mm.group(1))
                idx += 1
            push(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks), type="quote",
                       text="\n".join(lines[start_line - 1:idx]), line=start_line))
            continue

        # 列表
        m = MD_LIST.match(line)
        if m:
            items, start_line = [], idx + 1
            indent0 = len(m.group(1))
            while idx < n:
                mm = MD_LIST.match(lines[idx])
                if not mm or len(mm.group(1)) != indent0:
                    if mm and len(mm.group(1)) > indent0:
                        items[-1] = items[-1] + " " + mm.group(3).strip()
                        idx += 1
                        continue
                    break
                items.append(norm_space(mm.group(3)))
                idx += 1
            push(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks), type="list",
                       text="\n".join(lines[start_line - 1:idx]), items=items, line=start_line))
            continue

        if not stripped:
            idx += 1
            continue

        # 普通段落：按图片引用切成有序片段
        start_line = idx + 1
        buf = [line]
        idx += 1
        while idx < n:
            nxt = lines[idx]
            if not nxt.strip():
                break
            if MD_HEAD.match(nxt) or MD_FENCE.match(nxt) or MD_LIST.match(nxt) \
               or MD_QUOTE.match(nxt):
                break
            if "|" in nxt and idx + 1 < n and MD_TABLE_SEP.match(lines[idx + 1]):
                break
            buf.append(nxt)
            idx += 1
        para = "\n".join(buf)
        emit_para_with_images(para, start_line, doc, store, base, "md")


def emit_para_with_images(para: str, line: int, doc: Doc, store: ImageStore,
                          base: Path, kind: str) -> None:
    """段落内的图片按出现位置拆成 text / image 序列，保证顺序正确。"""
    pos = 0
    for m in MD_IMG.finditer(para):
        pre = para[pos:m.start()]
        if pre.strip():
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="para", text=norm_space(pre), line=line))
        alt, src, title = m.group(1), m.group(2), m.group(3)
        doc.blocks.append(make_image_block(doc, store, src, base, alt, title or "", line))
        pos = m.end()
    rest = para[pos:]
    if rest.strip():
        doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                type="para", text=norm_space(rest), line=line))


def make_image_block(doc: Doc, store: ImageStore, src: str, base: Path,
                     alt: str, caption: str, line: int) -> Block:
    ref = src
    data, fmt = None, "png"
    if src.startswith(("http://", "https://", "data:")):
        doc.limitations.append(f"远程图片未下载：{src}")
        return Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks), type="image",
                     media={"fig_id": None, "path": None, "src_ref": ref,
                            "caption": caption, "alt": alt, "remote": True},
                     line=line)
    p = (base / src).resolve() if not os.path.isabs(src) else Path(src)
    if p.exists():
        data = p.read_bytes()
        fmt = p.suffix.lstrip(".").lower()
    else:
        doc.limitations.append(f"图片文件缺失：{src}")
    if data is None:
        return Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks), type="image",
                     media={"fig_id": None, "path": None, "src_ref": ref,
                            "caption": caption, "alt": alt, "missing": True}, line=line)
    media = store.add(data, fmt, caption=caption, alt=alt, src_ref=ref)
    return Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks), type="image",
                 media=media, line=line)


# ---------------------------------------------------------------- HTML

class HtmlBlocks:
    def __init__(self):
        self.stack: list[tuple[str, dict]] = []
        self.out: list[tuple[str, str, dict]] = []   # (type, text, attrs)
        self.buf: list[str] = []
        self.cur: tuple[str, dict] | None = None

    HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
    SKIP = {"script", "style", "nav", "footer", "head"}

    def feed_start(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SKIP:
            self.stack.append((tag, a))
            return
        if tag in self.HEADINGS:
            self.flush()
            self.cur = ("heading", {"level": self.HEADINGS[tag]})
            self.buf = []
            self.stack.append((tag, a))
        elif tag in ("p", "li", "blockquote"):
            self.flush()
            self.cur = ("list" if tag == "li" else ("quote" if tag == "blockquote" else "para"), {})
            self.buf = []
            self.stack.append((tag, a))
        elif tag == "pre":
            self.flush()
            self.cur = ("code", {"lang": ""})
            self.buf = []
            self.stack.append((tag, a))
        elif tag == "img":
            self.flush()
            self.out.append(("image", "", {"src": a.get("src", ""), "alt": a.get("alt", ""),
                                           "title": a.get("title", "")}))
        elif tag in ("br",):
            self.buf.append("\n")
        elif tag == "table":
            self.flush()
            self.cur = ("table_rows", {})
            self.buf = []
            self.stack.append((tag, a))
        elif tag in ("tr",):
            self.buf.append("\x00")
            self.stack.append((tag, a))
        elif tag in ("td", "th"):
            self.stack.append((tag, a))
        else:
            self.stack.append((tag, a))

    def feed_end(self, tag):
        if tag in self.SKIP:
            if self.stack and self.stack[-1][0] == tag:
                self.stack.pop()
            return
        if tag in self.HEADINGS or tag in ("p", "li", "blockquote", "pre"):
            if self.cur:
                kind, meta = self.cur
                txt = norm_space("".join(self.buf))
                if kind == "list":
                    self.out.append(("list", txt, {}))
                elif txt:
                    self.out.append((kind, txt, meta))
            self.cur = None
            self.buf = []
            if self.stack and self.stack[-1][0] == tag:
                self.stack.pop()
        elif tag == "table":
            if self.cur and self.cur[0] == "table_rows":
                raw = "".join(self.buf)
                rows = []
                for r in raw.split("\x00"):
                    cells = [norm_space(c) for c in r.split("\x01") if c.strip()]
                    if cells:
                        rows.append(cells)
                if rows:
                    self.out.append(("table", "", {"rows": rows}))
            self.cur = None
            self.buf = []
            if self.stack and self.stack[-1][0] == tag:
                self.stack.pop()
        elif tag in ("td", "th"):
            self.buf.append("\x01")
            if self.stack and self.stack[-1][0] == tag:
                self.stack.pop()
        else:
            if self.stack and self.stack[-1][0] == tag:
                self.stack.pop()

    def feed_data(self, data):
        if self.stack and self.stack[-1][0] in self.SKIP:
            return
        self.buf.append(data)

    def flush(self):
        if self.cur and self.buf:
            kind, meta = self.cur
            txt = norm_space("".join(self.buf))
            if txt:
                self.out.append(("list" if kind == "list" else kind, txt, meta))
        self.cur = None
        self.buf = []


def parse_html(text: str, doc: Doc, store: ImageStore, base: Path) -> None:
    from html.parser import HTMLParser

    hb = HtmlBlocks()

    class H(HTMLParser):
        def handle_starttag(self, tag, attrs):
            hb.feed_start(tag.lower(), attrs)

        def handle_startendtag(self, tag, attrs):
            hb.feed_start(tag.lower(), attrs)
            hb.feed_end(tag.lower())

        def handle_endtag(self, tag):
            hb.feed_end(tag.lower())

        def handle_data(self, data):
            hb.feed_data(data)

    H(convert_charrefs=True).feed(text)
    hb.flush()

    for kind, txt, meta in hb.out:
        if kind == "heading":
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="heading", text=txt, level=meta.get("level", 1)))
        elif kind == "image":
            src = html.unescape(meta.get("src", ""))
            doc.blocks.append(make_image_block(doc, store, src, base,
                                              meta.get("alt", ""), meta.get("title", ""), 0))
        elif kind == "table":
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="table", rows=meta["rows"]))
        elif kind == "list":
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="list", items=[txt]))
        elif kind == "code":
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="code", text=txt))
        elif txt:
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="para", text=txt))


# ---------------------------------------------------------------- DOCX

def parse_docx(path: Path, doc: Doc, store: ImageStore) -> None:
    try:
        from docx import Document
        from docx.oxml.ns import qn
    except ImportError:
        doc.limitations.append("缺少 python-docx，无法解析 docx")
        return

    d = Document(str(path))
    rel_map = {}
    for rel in d.part.rels.values():
        if "image" in rel.reltype:
            rel_map[rel.rId] = rel

    def add_heading_or_para(text, style, has_img_rid):
        text = norm_space(text)
        st = (style or "")
        lvl = 0
        m = re.match(r"(?:Heading|标题)\s*(\d)", st, re.I)
        if m:
            lvl = int(m.group(1))
        elif st.lower() in ("title", "标题"):
            lvl = 1
        if text:
            if lvl:
                doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                        type="heading", text=text, level=lvl))
            else:
                doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                        type="para", text=text))

    body = d.element.body
    for el in body.iterchildren():
        tag = el.tag.split("}")[-1]
        if tag == "p":
            # run 级别遍历，保留 文本-图片 的真实顺序
            style = ""
            pPr = el.find(qn("w:pPr"))
            if pPr is not None:
                ps = pPr.find(qn("w:pStyle"))
                if ps is not None:
                    style = ps.get(qn("w:val")) or ""
            buf = []
            for r in el.iter(qn("w:r")):
                for node in r:
                    ntag = node.tag.split("}")[-1]
                    if ntag == "t":
                        buf.append(node.text or "")
                    elif ntag == "tab":
                        buf.append("\t")
                    elif ntag == "br":
                        buf.append("\n")
                    elif ntag == "drawing" or ntag == "pict":
                        txt = norm_space("".join(buf))
                        if txt:
                            add_heading_or_para(txt, style, None)
                        buf = []
                        for blip in node.iter(qn("a:blip")):
                            rid = blip.get(qn("r:embed")) or blip.get(qn("r:link"))
                            emit_docx_image(rid, rel_map, doc, store)
            txt = norm_space("".join(buf))
            if txt:
                add_heading_or_para(txt, style, None)
        elif tag == "tbl":
            rows = []
            for tr in el.iter(qn("w:tr")):
                cells = []
                for tc in tr.findall(qn("w:tc")):
                    cells.append(norm_space("".join(t.text or "" for t in tc.iter(qn("w:t")))))
                if cells:
                    rows.append(cells)
            if rows:
                doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                        type="table", rows=rows))


def emit_docx_image(rid, rel_map, doc: Doc, store: ImageStore):
    rel = rel_map.get(rid)
    if rel is None:
        doc.limitations.append(f"docx 图片关系缺失：{rid}")
        return
    try:
        blob = rel.target_part.blob
    except Exception as exc:
        doc.limitations.append(f"docx 图片读取失败：{rid} ({exc})")
        return
    ext = Path(str(rel.target_ref)).suffix.lstrip(".").lower() or "png"
    media = store.add(blob, ext, src_ref=str(rel.target_ref))
    doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                            type="image", media=media))


# ---------------------------------------------------------------- PPTX

def parse_pptx(path: Path, doc: Doc, store: ImageStore) -> None:
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
    except ImportError:
        doc.limitations.append("缺少 python-pptx，无法解析 pptx")
        return

    prs = Presentation(str(path))
    for si, slide in enumerate(prs.slides, 1):
        title_shape = slide.shapes.title
        if title_shape is not None and (title_shape.text or "").strip():
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="heading", text=norm_space(title_shape.text),
                                    level=2))
        for sh in slide.shapes:
            if title_shape is not None and sh.shape_id == title_shape.shape_id:
                continue
            try:
                st = sh.shape_type
            except Exception:
                st = None
            if st == MSO_SHAPE_TYPE.PICTURE:
                try:
                    blob = sh.image.blob
                    ext = (sh.image.ext or "png").lower()
                    media = store.add(blob, ext, src_ref=f"slide{si}")
                    doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                            type="image", media=media))
                except Exception as exc:
                    doc.limitations.append(f"pptx 图片读取失败 slide{si}: {exc}")
                continue
            if getattr(sh, "has_text_frame", False) and (sh.text or "").strip():
                txt = norm_space(sh.text)
                if not txt:
                    continue
                lines = [l for l in txt.split("\n") if l.strip()]
                if len(lines) > 1:
                    doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                            type="list", items=[norm_space(l) for l in lines]))
                else:
                    doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                            type="para", text=txt))
            elif getattr(sh, "has_table", False):
                rows = [[norm_space(c.text) for c in r.cells] for r in sh.table.rows]
                if rows:
                    doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                            type="table", rows=rows))
        doc.limitations.append(f"slide {si} 的备注（notes）未解析") if si == 1 else None


# ---------------------------------------------------------------- PDF

JXA_PDF = r'''
ObjC.import("Quartz");
var p = $.NSProcessInfo.processInfo.environment.objectForKey("PDF_PATH").js;
var u = $.NSURL.fileURLWithPath(p);
var d = $.PDFDocument.alloc.initWithURL(u);
var out = {pages: d.pageCount, texts: []};
for (var i = 0; i < d.pageCount; i++) {
  var pg = d.pageAtIndex(i);
  out.texts.push(ObjC.unwrap(pg.string) || "");
}
JSON.stringify(out);
'''


def parse_pdf(path: Path, doc: Doc, store: ImageStore, outdir: Path) -> None:
    if sys.platform != "darwin":
        doc.limitations.append("非 macOS，PDF 文本层解析不可用")
        return
    env = dict(os.environ, PDF_PATH=str(path))
    try:
        res = subprocess.run(["osascript", "-l", "JavaScript", "-e", JXA_PDF],
                             capture_output=True, text=True, env=env, timeout=120)
        data = json.loads(res.stdout.strip() or "{}")
    except Exception as exc:
        doc.limitations.append(f"PDF 文本提取失败：{exc}")
        return
    texts = data.get("texts") or []
    doc.limitations.append(
        f"PDF 内嵌图片未自动提取（共 {data.get('pages', 0)} 页），仅保留文本层；"
        "如需图检请提供原始 md/docx 或手工导出图片")
    for pi, t in enumerate(texts, 1):
        t = t.replace("\r", "")
        if not t.strip():
            continue
        doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                type="heading", text=f"第 {pi} 页", level=2))
        for para in re.split(r"\n\s*\n", t):
            para = norm_space(para)
            if para:
                doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                        type="para", text=para))
    # 首页缩略图，便于图检阶段人工/视觉复核
    tmp = Path(tempfile.mkdtemp())
    r = subprocess.run(["qlmanage", "-t", "-s", "1400", "-o", str(tmp), str(path)],
                       capture_output=True, text=True)
    thumbs = list(tmp.glob("*.png"))
    if thumbs:
        media = store.add(thumbs[0].read_bytes(), "png",
                          src_ref=f"{path.name}#page1-thumbnail")
        doc.blocks.insert(0, Block(doc=doc.doc_id, doc_index=0, block=0, type="image",
                                   media=media))
    shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 纯文本

def parse_txt(text: str, doc: Doc, store: ImageStore, base: Path) -> None:
    for raw in text.split("\n"):
        line = norm_space(raw)
        if not line:
            continue
        m = re.match(r"^(第[一二三四五六七八九十百零\d]+[章节部分]|[一二三四五六七八九十]+[、.）)]|\d+(\.\d+)*[、.\s])", line)
        if m and len(line) <= 40:
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="heading", text=line, level=2))
        elif line.startswith(("- ", "* ", "• ")):
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="list", items=[line[2:].strip()]))
        else:
            doc.blocks.append(Block(doc=doc.doc_id, doc_index=0, block=len(doc.blocks),
                                    type="para", text=line))


# ---------------------------------------------------------------- 后处理

def assign_units(docs: list[Doc]) -> list[dict]:
    """按标题层级路径生成 unit_id，并标注每块所属单元。"""
    units: list[dict] = []
    counters: dict[int, int] = {}
    cur_path: list[str] = []
    cur_ids: list[int] = []

    for doc in docs:
        for blk in doc.blocks:
            if blk.type == "heading":
                lvl = max(1, min(6, blk.level))
                counters[lvl] = counters.get(lvl, 0) + 1
                for deeper in [k for k in counters if k > lvl]:
                    counters.pop(deeper)
                cur_ids = cur_ids[:lvl - 1] + [counters[lvl]]
                cur_path = cur_path[:lvl - 1] + [blk.text]
                uid = "u-" + "-".join(f"{i:02d}" for i in cur_ids)
                blk.unit_id = uid
                units.append({
                    "unit_id": uid,
                    "level": lvl,
                    "title": blk.text,
                    "path": list(cur_path),
                    "doc": doc.doc_id,
                    "start_block": blk.block,
                    "blocks": [],
                    "chars": 0,
                    "figures": [],
                })
            else:
                if units:
                    units[-1]["blocks"].append(blk.block)
                    units[-1]["chars"] += char_count(blk.text or "")
                if units and blk.type == "image" and blk.media and blk.media.get("fig_id"):
                    units[-1]["figures"].append(blk.media["fig_id"])
    return units


def attach_captions(blocks: list[Block]) -> None:
    """把紧跟图片的以『图/Figure/表』开头的短段落识别为 caption。"""
    for i, blk in enumerate(blocks):
        if blk.type != "image" or not blk.media:
            continue
        if blk.media.get("caption"):
            continue
        for j in (i + 1, i - 1):
            if 0 <= j < len(blocks):
                nb = blocks[j]
                if nb.type in ("para", "quote") and 0 < len(nb.text) <= 60:
                    if re.match(r"^(图|Figure|Fig\.?|插图|示意图|表)\s*[\d一二三四五六七八九十]", nb.text, re.I):
                        blk.media["caption"] = nb.text
                        blk.media["caption_block"] = nb.block
                        break
        if not blk.media.get("caption"):
            blk.media["caption"] = ""
        # 正文是否引用了这张图
        ctx = ""
        for k in range(max(0, i - 3), min(len(blocks), i + 4)):
            if k != i and blocks[k].type in ("para", "list"):
                ctx += (blocks[k].text or " ".join(blocks[k].items)) + " "
        pat = r"(如下图|下图|见图|如图所示|如图|上图|下图所示|下图所示)"
        blk.media["referenced_in_text"] = bool(re.search(pat, ctx))
        blk.media["context"] = ctx.strip()[:300]


def compute_offsets(docs: list[Doc]) -> None:
    acc = 0
    for doc in docs:
        for blk in doc.blocks:
            if blk.offset_source != "synthetic":
                continue
            blk.char_start = acc
            blk.char_end = acc + blk.length()
            acc = blk.char_end + 1


def abstract_of(blocks: list[Block], unit_blocks: list[int], limit: int = 60) -> str:
    for bi in unit_blocks:
        b = blocks[bi]
        if b.type in ("para", "list", "quote"):
            t = b.text or " ".join(b.items)
            t = re.sub(r"\s+", " ", t).strip()
            return (t[:limit] + "…") if len(t) > limit else t
    return ""


# ---------------------------------------------------------------- 主流程

SUPPORTED = {".md": "md", ".markdown": "md", ".html": "html", ".htm": "html",
             ".docx": "docx", ".pptx": "pptx", ".pdf": "pdf", ".txt": "txt", ".text": "txt"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}


def collect_inputs(inp: Path) -> list[Path]:
    if inp.is_file():
        return [inp]
    out = []
    for p in sorted(inp.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED:
            out.append(p)
    img_only = [p for p in sorted(inp.rglob("*")) if p.is_file() and p.suffix.lower() in IMAGE_EXT]
    return out or img_only


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("-o", "--outdir", default="work")
    ap.add_argument("--doc-id", default=None)
    args = ap.parse_args()

    inp = Path(args.input).expanduser().resolve()
    outdir = Path(args.outdir).expanduser().resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    store = ImageStore(outdir)

    if not inp.exists():
        print(f"输入不存在：{inp}", file=sys.stderr)
        return 2

    files = collect_inputs(inp)
    docs: list[Doc] = []
    kinds: dict[str, int] = {}

    for fi, path in enumerate(files):
        ext = path.suffix.lower()
        kind = SUPPORTED.get(ext)
        did = args.doc_id if (args.doc_id and len(files) == 1) else path.stem
        if kind is None and ext in IMAGE_EXT:
            doc = Doc(doc_id=did, src=str(path), src_kind="image")
            media = store.add(path.read_bytes(), ext.lstrip("."), src_ref=str(path.name))
            doc.blocks.append(Block(doc=did, doc_index=fi, block=0, type="image", media=media))
            doc.limitations.append("纯图片输入：仅能做结构与图片审计，无法审计文字内容")
            docs.append(doc)
            kinds["image"] = kinds.get("image", 0) + 1
            continue
        if kind is None:
            print(f"跳过不支持的文件：{path}", file=sys.stderr)
            continue
        doc = Doc(doc_id=did, src=str(path), src_kind=kind)
        for b in doc.blocks:
            b.doc_index = fi
        if kind == "md":
            text = open_utf8(path)
            parse_md(text, doc, store, path.parent)
            # md 用真实字符偏移
            starts, acc = [], 0
            for ln in text.split("\n"):
                starts.append(acc)
                acc += len(ln) + 1
            for blk in doc.blocks:
                i = max(0, min(len(starts) - 1, blk.line - 1))
                blk.char_start = starts[i]
                blk.char_end = starts[i] + len(blk.text or "")
                blk.offset_source = "source"
        elif kind == "html":
            parse_html(open_utf8(path), doc, store, path.parent)
        elif kind == "docx":
            parse_docx(path, doc, store)
        elif kind == "pptx":
            parse_pptx(path, doc, store)
        elif kind == "pdf":
            parse_pdf(path, doc, store, outdir)
        elif kind == "txt":
            parse_txt(open_utf8(path), doc, store, path.parent)
        for b in doc.blocks:
            b.doc_index = fi
        docs.append(doc)
        kinds[kind] = kinds.get(kind, 0) + 1

    if not docs:
        print("没有可解析的内容", file=sys.stderr)
        return 3

    all_blocks: list[Block] = []
    for doc in docs:
        # 无标题的速查表和标题前的环境说明也需要独立归属。
        if doc.blocks and (doc.blocks[0].type != "heading" or doc.blocks[0].level > 1):
            doc.blocks.insert(0, Block(doc=doc.doc_id, doc_index=doc.blocks[0].doc_index,
                                       block=0, type="heading", text=doc.doc_id, level=1))
        all_blocks.extend(doc.blocks)

    # 重新编号 block，保证全局唯一
    for i, b in enumerate(all_blocks):
        b.block = i

    for doc in docs:
        attach_captions(doc.blocks)
    units = assign_units(docs)
    compute_offsets(docs)

    # 回填 unit 归属，并给每块加 unit_id
    blk_unit: dict[int, str] = {}
    for u in units:
        for bi in u["blocks"]:
            blk_unit[bi] = u["unit_id"]
        blk_unit[u["start_block"]] = u["unit_id"]
    for b in all_blocks:
        b.unit_id = blk_unit.get(b.block, units[0]["unit_id"] if units else "")

    # 图片挂到 unit + 摘要
    by_id = {u["unit_id"]: u for u in units}
    for u in units:
        u["abstract"] = abstract_of(all_blocks, u["blocks"], 60)
        u["figures"] = sorted(set(u["figures"]))
        u["char_count"] = char_count(" ".join(
            (all_blocks[bi].text or " ".join(all_blocks[bi].items)) for bi in u["blocks"]))

    # 写 IR
    ir_path = outdir / "notes.ir.jsonl"
    with ir_path.open("w", encoding="utf-8") as f:
        for b in all_blocks:
            rec = {
                "doc": b.doc,
                "doc_index": b.doc_index,
                "block": b.block,
                "unit_id": b.unit_id,
                "type": b.type,
                "text": b.text,
                "level": b.level or None,
                "lang": b.lang or None,
                "items": b.items or None,
                "rows": b.rows or None,
                "media": b.media,
                "line": b.line or None,
                "char_range": [b.char_start, b.char_end],
                "char_range_source": b.offset_source,
                "chars": char_count(b.text or " ".join(b.items)),
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # 写 figure_manifest
    figs = []
    for b in all_blocks:
        if b.type == "image" and b.media:
            m = dict(b.media)
            m["block"] = b.block
            m["unit_id"] = b.unit_id
            m["doc"] = b.doc
            figs.append(m)
    (outdir / "figure_manifest.json").write_text(
        json.dumps({"schema_version": 1, "figures": figs, "count": len(figs)}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    # 写 outline
    outline = {
        "schema_version": 1,
        "documents": [{"doc": d.doc_id, "src": d.src, "kind": d.src_kind,
                       "blocks": len(d.blocks), "limitations": d.limitations} for d in docs],
        "source_kinds": kinds,
        "stats": {
            "blocks": len(all_blocks),
            "units": len(units),
            "headings": sum(1 for b in all_blocks if b.type == "heading"),
            "chars": sum(char_count(b.text or " ".join(b.items)) for b in all_blocks),
            "figures": len(figs),
            "codes": sum(1 for b in all_blocks if b.type == "code"),
            "tables": sum(1 for b in all_blocks if b.type == "table"),
        },
        "units": [
            {"unit_id": u["unit_id"], "level": u["level"], "title": u["title"],
             "path": u["path"], "chars": u["char_count"], "abstract": u["abstract"],
             "figures": u["figures"], "blocks": len(u["blocks"])}
            for u in units
        ],
    }
    (outdir / "outline.json").write_text(
        json.dumps(outline, ensure_ascii=False, indent=2), encoding="utf-8")

    (outdir / "intake.json").write_text(json.dumps({
        "schema_version": 1,
        "input": str(inp),
        "outdir": str(outdir),
        "files": [str(p) for p in files],
        "kinds": kinds,
        "limitations": [l for d in docs for l in d.limitations],
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    st = outline["stats"]
    print(f"OK  单元 {st['units']} / 块 {st['blocks']} / 图 {st['figures']} / "
          f"字符 {st['chars']} / 代码块 {st['codes']} / 表格 {st['tables']}")
    print(f"    {ir_path}")
    print(f"    {outdir / 'outline.json'}")
    if outline["documents"]:
        lims = [l for d in outline["documents"] for l in d["limitations"]]
        if lims:
            print(f"    限制 {len(lims)} 条，见 intake.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
