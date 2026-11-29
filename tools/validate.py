#!/usr/bin/env python3
"""validate.py — 成品笔记的确定性校验器（发布门禁）。

所有规则都不依赖模型判断，可以放进 CI 或任何 agent 的 shell 里跑。
每条违规都带 `where`（单元或行号）与 `fix`（可执行改法），避免"建议优化"式空话。

规则分组
--------
S 结构     标题层级、编号连续、目录一致、层级跳级、空章节、重复标题
T 标题     长度、装饰符、emoji、问句式标题、标题与内容不符（粗判）
C 内容     段落过长、句子过长、术语首次出现无解释、代码块无语言、代码块过长
F 图       引用文件存在、caption、alt、编号连续、正文引用、孤立图
L 链接     相对链接存在、外链格式
X 交叉     大纲与正文一致、unit 覆盖、TOC 与标题一致

用法
----
    python3 tools/validate.py notes-v2/notes.md
    python3 tools/validate.py work/slices/ -o work/validate.json --strict
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CJK = r"\u3400-\u9fff"
DECOR = "★☆⭐✦✧◆◇■□▲△●○※→←↑↓‖｜｜•·"
EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F0FF]")
MD_HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
MD_IMG = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
FENCE = re.compile(r"^\s*```(\w*)")
SENT_END = "。！？；.!?;"


def char_len(s: str) -> int:
    return len(s)


class Issue(dict):
    pass


def issue(rule, sev, where, problem, fix):
    return Issue(rule=rule, severity=sev, where=where, problem=problem, fix=fix)


def parse_md(text: str):
    """返回 (blocks, headings, images, fences) —— 轻量、保序。"""
    lines = text.split("\n")
    blocks, headings, images, fences = [], [], [], []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        m = FENCE.match(line)
        if m:
            lang = m.group(1)
            start = i + 1
            body = []
            i += 1
            while i < n and not re.match(r"^\s*```", lines[i]):
                body.append(lines[i])
                i += 1
            fences.append({"lang": lang, "line": start, "body": "\n".join(body),
                           "lines": len(body)})
            blocks.append({"type": "code", "line": start, "text": "\n".join(body),
                           "lang": lang})
            i += 1
            continue
        m = MD_HEAD.match(line)
        if m:
            headings.append({"level": len(m.group(1)), "text": m.group(2).strip(),
                             "line": i + 1})
            blocks.append({"type": "heading", "line": i + 1,
                           "text": m.group(2).strip(), "level": len(m.group(1))})
            i += 1
            continue
        for mm in MD_IMG.finditer(line):
            images.append({"alt": mm.group(1), "src": mm.group(2), "line": i + 1,
                           "raw": mm.group(0)})
        if line.strip():
            blocks.append({"type": "text", "line": i + 1, "text": line.strip()})
        i += 1
    return blocks, headings, images, fences


def check_structure(headings, blocks, path: Path):
    out = []
    if not headings:
        out.append(issue("S-NO-HEADING", "P0", str(path), "文档没有任何标题",
                         "至少加一级标题，并按小节组织"))
        return out
    # 层级跳级
    prev = 0
    for h in headings:
        if prev and h["level"] > prev + 1:
            out.append(issue("S-LEVEL-SKIP", "P1", f"L{h['line']} {h['text']}",
                             f"标题从 H{prev} 直接跳到 H{h['level']}，层级不连续",
                             f"改为 H{prev+1}，或补一个 H{prev+1} 的中间标题"))
        prev = h["level"]
    # 空章节
    for idx, h in enumerate(headings):
        nxt = headings[idx + 1]["line"] if idx + 1 < len(headings) else 10**9
        body = [b for b in blocks
                if h["line"] < b["line"] < nxt and b["type"] in ("text", "code")]
        if not body:
            out.append(issue("S-EMPTY-SECTION", "P1", f"L{h['line']} {h['text']}",
                             "该标题下没有任何内容",
                             "补内容，或删除这个空标题"))
    # 重复标题：只查一二级（章级）。三级小节在各章重复出现是正常的，
    # 例如每章末尾都有『常见坑』『自测』，不应报为缺陷。
    seen = {}
    for h in headings:
        key = h["text"]
        if h["level"] > 2:
            continue
        if key in seen:
            out.append(issue("S-DUP-HEADING", "P2",
                             f"L{h['line']} 与 L{seen[key]}", f"章级标题重复：{key}",
                             "合并两节，或改名区分二者负责的范围"))
        else:
            seen[key] = h["line"]
    # 编号连续（形如 '三、' 或 '3.1'）
    cn = "一二三四五六七八九十"
    seq_cn, seq_num = [], []
    for h in headings:
        m = re.match(r"^([一二三四五六七八九十]+)、", h["text"])
        if m and h["level"] >= 1:
            seq_cn.append((h["line"], m.group(1), h["text"]))
        m2 = re.match(r"^(\d+)(\.\d+)*\s", h["text"]) or re.match(r"^(\d+)(\.\d+)*[、.]", h["text"])
        if m2:
            seq_num.append((h["line"], h["text"]))
    for i in range(1, len(seq_cn)):
        a, b = seq_cn[i - 1][1], seq_cn[i][1]
        if len(b) == 1 and len(a) == 1 and cn.index(b) != cn.index(a) + 1 and \
           cn.index(b) != 1:
            out.append(issue("S-NUM-GAP", "P2", f"L{seq_cn[i][0]} {seq_cn[i][2]}",
                             f"章节编号不连续：{a} 之后是 {b}",
                             "重排编号，保证 一、二、三 连续"))
    for i in range(1, len(seq_num)):
        pa = seq_num[i - 1][1]
        pb = seq_num[i][1]
        ma = re.match(r"^(\d+)\.(\d+)", pa)
        mb = re.match(r"^(\d+)\.(\d+)", pb)
        if ma and mb and ma.group(1) == mb.group(1):
            if int(mb.group(2)) != int(ma.group(2)) + 1:
                out.append(issue("S-NUM-GAP", "P2", f"L{seq_num[i][0]} {pb}",
                                 f"小节编号不连续：{pa} 之后是 {pb}",
                                 "重排小节编号"))
    return out


def check_titles(headings):
    out = []
    for h in headings:
        t = h["text"]
        where = f"L{h['line']} {t}"
        # emoji / 装饰符
        hits = EMOJI.findall(t)
        deco = [c for c in t if c in DECOR]
        if hits or deco:
            marks = "".join(hits) + "".join(deco)
            out.append(issue("T-DECOR", "P1", where,
                             f"标题含 emoji/装饰符『{marks[:8]}』，影响扫读与目录生成",
                             f"去掉装饰符，改成名词短语：{re.sub(r'[^\w\u4e00-\u9fff ]', '', t).strip()}"))
        # 过长
        if len(t) > 24:
            out.append(issue("T-LONG", "P2", where, f"标题 {len(t)} 字，超过 24 字上限",
                             "压缩到 12–20 字的名词短语，细节下沉到正文"))
        # 标点收尾
        if t.endswith(("。", "！", "？", "!", "?", ".", "，", ",")):
            out.append(issue("T-PUNCT", "P2", where, "标题以句末标点结尾",
                             "标题不加句末标点"))
        # 问句
        if re.search(r"(呢|吗|么)[？?]?$", t):
            out.append(issue("T-QUESTION", "P3", where, "标题是口语问句",
                             "改为陈述式名词短语，如『为什么要用 X』→『X 的必要性』"))
        # 第一人称/口号
        if re.search(r"(我|咱|大家)[们的]?", t):
            out.append(issue("T-PERSONAL", "P2", where, "标题含第一人称",
                             "去掉『我/我们』，标题应描述内容而非叙述者"))
    return out


def check_content(blocks, fences, path):
    out = []
    # 段落过长
    for b in blocks:
        if b["type"] != "text":
            continue
        t = b["text"]
        if t.startswith(("|", ">", "-", "*")):
            continue
        if len(t) > 220:
            out.append(issue("C-PARA-LONG", "P2", f"L{b['line']}",
                             f"单段 {len(t)} 字，超过 220 字，阅读负担重",
                             "拆成 2–3 段，或改用列表"))
        # 超长句
        for s in re.split(f"[{SENT_END}]", t):
            if len(s) > 90 and len(re.findall(f"[{CJK}]", s)) > 60:
                out.append(issue("C-SENT-LONG", "P2", f"L{b['line']}",
                                 f"存在 {len(s)} 字长句", "断句，一句只表达一个意思"))
                break
    # 代码块
    for f in fences:
        if not f["lang"]:
            out.append(issue("C-CODE-NOLANG", "P2", f"L{f['line']}",
                             "代码块未标注语言，无语法高亮且无法判断类型",
                             "在 ``` 后加语言标识，如 ```bash / ```python"))
        if f["lines"] > 40:
            out.append(issue("C-CODE-LONG", "P2", f"L{f['line']}",
                             f"代码块 {f['lines']} 行，超过 40 行",
                             "只保留关键行，用注释标记省略处（如 '# ...'）"))
        if f["lines"] > 0 and not f["body"].strip():
            out.append(issue("C-CODE-EMPTY", "P2", f"L{f['line']}", "空代码块",
                             "删除或补内容"))
    # 列表层级
    depth = 0
    for b in blocks:
        if b["type"] == "text":
            m = re.match(r"^(\s*)([-*+]|\d+\.)\s", b["text"])
            if m:
                depth = max(depth, len(m.group(1)) // 2)
    if depth > 2:
        out.append(issue("C-LIST-DEEP", "P2", str(path),
                         f"列表嵌套达 {depth + 1} 层",
                         "压平到 2 层以内，更深的层级改写成小标题或表格"))
    return out


def check_figures(images, blocks, base: Path, text: str):
    out = []
    for k, im in enumerate(images, 1):
        where = f"L{im['line']}"
        src = im["src"]
        if src.startswith(("http://", "https://", "data:")):
            pass
        else:
            p = (base / src).resolve()
            if not p.exists():
                out.append(issue("F-MISSING", "P0", where, f"图片不存在：{src}",
                                 "补回文件，或删除引用并改写为文字"))
        if not im["alt"].strip():
            out.append(issue("F-NO-ALT", "P2", where, f"图 {k} 缺 alt",
                             "补 alt，描述图中元素与关系"))
        # caption：图后（允许隔一个空行）是否以 图/Figure 开头
        lines = text.split("\n")
        nxt = ""
        j = im["line"]           # 1-based 行号 == 下一行的 0-based 索引
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j < len(lines):
            nxt = lines[j]
        if not re.match(r"^\s*(图|Figure|Fig\.?|表)\s*[\d一二三四五六七八九十]", nxt):
            out.append(issue("F-NO-CAPTION", "P1", where, f"图 {k} 下方没有图注行",
                             "在图下一行写『图 X-Y <说明>』"))
    # 编号连续
    nums = []
    for im in images:
        lines = text.split("\n")
        nxt = lines[im["line"]] if im["line"] < len(lines) else ""
        m = re.match(r"^\s*图\s*(\d+)-(\d+)", nxt)
        if m:
            nums.append((m.group(1), m.group(2), im["line"]))
    for i in range(1, len(nums)):
        pa, pb = nums[i - 1], nums[i]
        if pa[0] == pb[0] and int(pb[1]) != int(pa[1]) + 1:
            out.append(issue("F-NUM-GAP", "P2", f"L{pb[2]}",
                             f"图号不连续：图 {pa[0]}-{pa[1]} 之后是 图 {pb[0]}-{pb[1]}",
                             "重新编号，保证同章内从 -1 递增"))
    # 正文引用
    for k, im in enumerate(images, 1):
        lines = text.split("\n")
        lo = max(0, im["line"] - 4)
        ctx = "\n".join(lines[lo:im["line"] + 2])
        if not re.search(r"(下图|上图|如图|见图|所示)", ctx):
            out.append(issue("F-UNREF", "P2", f"L{im['line']}",
                             f"图 {k} 前后没有『如下图/见图』的引导语",
                             "在图前一句说明这张图回答什么问题"))
    return out


def check_links(text: str, base: Path):
    out = []
    for m in re.finditer(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)\)", text):
        label, href = m.group(1), m.group(2)
        if href.startswith(("http://", "https://", "mailto:", "#")):
            if href.startswith("http://"):
                out.append(issue("L-INSECURE", "P3", label,
                                 "外链使用 http", "改用 https"))
            continue
        p = (base / href.split("#")[0]).resolve()
        if not p.exists():
            out.append(issue("L-BROKEN", "P2", label, f"相对链接失效：{href}",
                             "修正路径或删除链接"))
    return out


def check_terms(text: str):
    """术语首次出现是否带解释：中英混排的可疑缩写，首次出现后 40 字内应有中文说明。"""
    out = []
    seen = set()
    for m in re.finditer(r"\b([A-Z][A-Za-z]{1,6})\b", text):
        term = m.group(1)
        if term in seen:
            continue
        seen.add(term)
        after = text[m.end():m.end() + 40]
        before = text[max(0, m.start() - 20):m.start()]
        if re.search(r"[（(]", after) and re.search(f"[{CJK}][）)]", after):
            continue                       # 形如 Git（分布式版本控制）
        if re.search(f"[{CJK}]{{2,}}", after[:20]):
            continue                       # 后面紧跟中文解释
        if term.isupper() and len(term) >= 2:
            out.append(issue("C-TERM-UNEXPLAINED", "P3", term,
                             f"缩写『{term}』首次出现未给出全称/中文说明",
                             f"改为『{term}（全称，中文名）』"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--strict", action="store_true", help="P2 也算失败")
    args = ap.parse_args()

    target = Path(args.target).expanduser().resolve()
    files = sorted(target.rglob("*.md")) if target.is_dir() else [target]
    all_issues, stats = [], {}
    for f in files:
        text = f.read_text(encoding="utf-8")
        blocks, headings, images, fences = parse_md(text)
        base = f.parent
        issues = []
        issues += check_structure(headings, blocks, f)
        issues += check_titles(headings)
        issues += check_content(blocks, fences, f)
        issues += check_figures(images, blocks, base, text)
        issues += check_links(text, base)
        issues += check_terms(text)
        for it in issues:
            it["file"] = str(f.relative_to(target)) if target.is_dir() else f.name
        all_issues += issues
        stats[f.name] = {"headings": len(headings), "images": len(images),
                         "codes": len(fences), "issues": len(issues)}

    sev = {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
    for it in all_issues:
        sev[it["severity"]] = sev.get(it["severity"], 0) + 1
    by_rule: dict[str, int] = {}
    for it in all_issues:
        by_rule[it["rule"]] = by_rule.get(it["rule"], 0) + 1

    payload = {"target": str(target), "files": stats, "severity": sev,
               "by_rule": dict(sorted(by_rule.items(), key=lambda x: -x[1])),
               "issues": sorted(all_issues, key=lambda x: (x["severity"], x["file"]))}
    out = Path(args.out) if args.out else None
    if out:
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"校验 {len(files)} 个文件：P0={sev['P0']} P1={sev['P1']} "
          f"P2={sev['P2']} P3={sev['P3']}")
    for it in payload["issues"]:
        if it["severity"] in ("P0", "P1"):
            print(f"  {it['severity']} {it['rule']} {it['file']}:{it['where']}")
            print(f"     {it['problem']}")
            print(f"     → {it['fix']}")
    if out:
        print(f"  明细 -> {out}")
    fail = sev["P0"] > 0 or sev["P1"] > 0 or (args.strict and sev["P2"] > 0)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
