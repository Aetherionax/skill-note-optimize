#!/usr/bin/env python3
"""validate.py — 成品笔记的确定性校验器（发布门禁）。

所有规则都不依赖模型判断，可以放进 CI 或任何 agent 的 shell 里跑。
每条违规都带 `where`（单元或行号）与 `fix`（可执行改法），避免"建议优化"式空话。

仅检查可观察的 Markdown 信号。事实、操作风险与读者理解须另行核验。

用法
----
    python3 tools/validate.py notes-v2/notes.md
    python3 tools/validate.py notes-v2/notes.md -o work/validate.json --strict
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
RULESET_VERSION = "2026-12-27.3"
TOOL_VERSION = "2.0.0"

CJK = r"\u3400-\u9fff"
DECOR = "★☆⭐✦✧◆◇■□▲△●○※→←↑↓‖｜｜•·"
EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F0FF]")
MD_HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
MD_IMG = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([^\s]*)")
SENT_END = "。！？；.!?;"


def char_len(s: str) -> int:
    return len(s)


class Issue(dict):
    pass


def issue(rule, sev, where, problem, fix):
    return Issue(rule=rule, severity=sev, where=where, problem=problem, fix=fix)


def mask_inline_code(line: str) -> str:
    """仅在解析链接和图片时屏蔽行内代码，风险检查仍读取行内命令。"""
    return re.sub(r"(?<!`)(`+)(?!`)[^\n]*?(?<!`)\1(?!`)", "CODE", line)


def parse_md(text: str):
    """返回 (blocks, headings, images, fences) —— 轻量、保序。"""
    lines = text.split("\n")
    blocks, headings, images, fences = [], [], [], []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        m = FENCE.match(line)
        if m:
            marker, lang = m.groups()
            closing = re.compile(r"^\s*" + marker[0] + "{%d,}" % len(marker) + r"\s*$")
            start = i + 1
            body = []
            i += 1
            while i < n and not closing.match(lines[i]):
                body.append(lines[i])
                i += 1
            fences.append({"lang": lang, "line": start, "body": "\n".join(body),
                           "lines": len(body), "closed": i < n})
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
        for mm in MD_IMG.finditer(mask_inline_code(line)):
            images.append({"alt": mm.group(1), "src": mm.group(2), "line": i + 1,
                           "raw": mm.group(0)})
        if line.strip():
            blocks.append({"type": "text", "line": i + 1, "text": line.strip()})
        i += 1
    return blocks, headings, images, fences


def check_structure(headings, blocks, path: Path):
    out = []
    if not any(b["type"] != "heading" and b["text"].strip() for b in blocks):
        return [issue("S-EMPTY", "P0", str(path), "没有正文", "检查输入和提取结果")]
    if not headings:
        out.append(issue("S-NO-HEADING", "P3", str(path), "文档没有任何标题",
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
        # 文档标题（唯一的 H1）本来就只承载书名，后面紧跟目录，不算空章节
        if h["level"] == 1 and sum(1 for x in headings if x["level"] == 1) == 1:
            continue
        nxt = headings[idx + 1]["line"] if idx + 1 < len(headings) else 10**9
        body = [b for b in blocks
                if h["line"] < b["line"] < nxt and b["type"] in ("text", "code")]
        if not body and (idx + 1 == len(headings) or headings[idx + 1]["level"] <= h["level"]):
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
    # 父章节编号与直接子节编号应一致（如“二、安装”下用 2.1，而不是 3.1）。
    def chapter_num(title: str):
        cn = "一二三四五六七八九十"
        m = re.match(r"^([一二三四五六七八九十]+)、", title)
        if m:
            s = m.group(1)
            if "十" in s:
                left, right = s.split("十", 1)
                return (cn.index(left) + 1 if left else 1) * 10 + (cn.index(right) + 1 if right else 0)
            return cn.index(s) + 1 if len(s) == 1 else None
        m = re.match(r"^(\d+)\s*[.、]", title)
        return int(m.group(1)) if m else None

    for idx, h in enumerate(headings):
        children = []
        for nxt in headings[idx + 1:]:
            if nxt["level"] <= h["level"]:
                break
            if nxt["level"] == h["level"] + 1:
                children.append(nxt)
        if not children:
            continue
        parent_no = chapter_num(h["text"])
        child_nos = []
        for child in children:
            m = re.match(r"^(\d+)\.(\d+)", child["text"])
            if m:
                child_nos.append((int(m.group(1)), child))
        if not child_nos:
            continue
        if parent_no is not None and all(no != parent_no for no, _ in child_nos):
            bad_heads = "、".join(child["text"] for no, child in child_nos if no != parent_no)
            out.append(issue("S-NUM-PARENT", "P2", f"L{h['line']} {h['text']}",
                             f"父章节编号与子节编号不一致：{h['text']} 下有 {bad_heads}",
                             "按父章节号重排直接子节的 x.1、x.2…，并同步目录和跨章引用"))
        first = child_nos[0][1]
        region = [b for b in blocks if h["line"] < b["line"] < first["line"]]
        steps = 0
        codes = 0
        for b in region:
            if b["type"] == "code":
                codes += 1
            elif b["type"] == "text":
                steps += sum(1 for line in b["text"].splitlines()
                             if re.match(r"^\d+[.)、]\s+", line.strip()))
        text_chars = sum(len(b["text"]) for b in region if b["type"] == "text")
        if steps >= 2 and codes >= 1:
            out.append(issue("S-NUM-PREAMBLE", "P2", f"L{h['line']} {h['text']}",
                             f"章标题到首个编号子节「{first['text']}」之间有 {steps} 个操作步骤和 {codes} 个代码块，"
                             f"正文约 {text_chars} 字，可能漏了 x.1 编号",
                             "把这段主要操作补成 x.1 标题并顺延后续编号；若只是导语，缩短为不含操作步骤的说明并记录理由"))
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
            out.append(issue("T-DECOR", "P3", where,
                             f"标题含 emoji/装饰符『{marks[:8]}』，影响扫读与目录生成",
                             "确认装饰符有助于检索，保留技术符号"))
        # 过长
        if len(t) > 24:
            out.append(issue("T-LONG", "P3", where, f"标题 {len(t)} 字，可检查扫读体验",
                             "保留检索关键词，按需缩短"))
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
            out.append(issue("C-PARA-LONG", "P3", f"L{b['line']}",
                             f"单段 {len(t)} 字，超过 220 字，阅读负担重",
                             "拆成 2–3 段，或改用列表"))
        # 超长句
        for s in re.split(f"[{SENT_END}]", t):
            if len(s) > 90 and len(re.findall(f"[{CJK}]", s)) > 60:
                out.append(issue("C-SENT-LONG", "P3", f"L{b['line']}",
                                 f"存在 {len(s)} 字长句", "断句，一句只表达一个意思"))
                break
    # 代码块
    for f in fences:
        if not f["closed"]:
            out.append(issue("C-UNCLOSED", "P1", f"L{f['line']}", "代码围栏未闭合", "补齐同类结束围栏"))
        if not f["lang"]:
            out.append(issue("C-CODE-NOLANG", "P2", f"L{f['line']}",
                             "代码块未标注语言，无语法高亮且无法判断类型",
                             "在 ``` 后加语言标识，如 ```bash / ```python"))
        if f["lines"] > 40:
            out.append(issue("C-CODE-LONG", "P3", f"L{f['line']}",
                             f"代码块 {f['lines']} 行，超过 40 行",
                             "保留完整可运行代码，必要时加导览"))
        if not f["body"].strip():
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
        out.append(issue("C-LIST-DEEP", "P3", str(path),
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
            out.append(issue("F-NO-CAPTION", "P2", where, f"图 {k} 下方没有图注行",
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
            out.append(issue("L-BROKEN", "P1", label, f"相对链接失效：{href}",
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


# ---------------------------------------------------------------- 代码块可读性提示
# 只从显式的配置/命令行代码块提取候选，绝不扫描普通源码。命中的候选如果在
# 围栏外的正文（含行内代码、表格）里完全没有出现，就提示人工确认。它不能
# 判断正文解释得对不对，因此是 P3 提示，不是“小白可读性通过”的证据。
_CONFIG_LANGS = {
    "yaml", "yml", "json", "jsonc", "json5", "toml", "ini", "cfg", "conf",
    "properties", "env", "dotenv", "dockerfile", "containerfile", "hcl", "tf",
    "terraform",
}
_CLI_LANGS = {
    "bash", "sh", "shell", "zsh", "console", "shellsession", "fish",
    "powershell", "ps1", "cmd", "bat",
}
_YAML_LANGS = {"yaml", "yml"}
_JSON_LANGS = {"json", "jsonc", "json5"}
_TOML_LANGS = {"toml"}
_INI_LANGS = {"ini", "cfg", "conf", "properties", "env", "dotenv"}
_DOCKERFILE_LANGS = {"dockerfile", "containerfile"}
_HCL_LANGS = {"hcl", "tf", "terraform"}
_YAML_SCALAR_LITERALS = {
    "true", "false", "null", "yes", "no", "on", "off", "~", "default",
}
_ENV_UPPER_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9]*_[A-Z0-9_]+(?![A-Za-z0-9_])")
_SPECIAL_DSL_RE = re.compile(r"\$\$|\$\{[^{}\n]+\}|\{\{[^{}\n]+\}\}")


def _strip_code_comment(line: str) -> str:
    """去掉行首/行尾的 # 注释（简单引号感知），保留 # 在引号里的情况。"""
    in_single = in_double = escaped = False
    for i, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and not in_single:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def _add_candidate(out: list[str], seen: set[str], token: str) -> None:
    token = token.strip().strip("`'\"")
    if len(token) < 2 or token in seen:
        return
    seen.add(token)
    out.append(token)


def _simple_scalar(token: str) -> str | None:
    token = token.strip().strip("`'\"")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]+", token):
        return None
    if token.lower() in _YAML_SCALAR_LITERALS:
        return None
    # 只为像枚举/DSL 值的记号提示，避免把项目名、口令等普通字符串当术语。
    if "_" not in token and "-" not in token:
        return None
    if not (token.islower() or token.isupper()):
        return None
    return token


def _extract_config_candidates(lang: str, body: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in body.splitlines():
        line = _strip_code_comment(raw)
        if not line.strip():
            continue
        # 各配置方言的键/字段。
        if lang in _YAML_LANGS:
            m = re.match(
                r"^\s*(?:-\s+)?[\"']?([A-Za-z_][A-Za-z0-9_.-]*)[\"']?\s*:(?:\s+|$)(.*?)\s*$",
                line,
            )
            if m:
                _add_candidate(out, seen, m.group(1))
                value = m.group(2).strip()
                if value.startswith("[") and value.endswith("]"):
                    for part in value[1:-1].split(","):
                        tok = _simple_scalar(part)
                        if tok:
                            _add_candidate(out, seen, tok)
                else:
                    tok = _simple_scalar(value)
                    if tok:
                        _add_candidate(out, seen, tok)
            # `environment` 的列表写法：- KEY=value。
            m2 = re.match(r"^\s*-\s+([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
            if m2:
                _add_candidate(out, seen, m2.group(1))
        elif lang in _JSON_LANGS:
            for m in re.finditer(r'"([^"\n]{1,80})"\s*:\s*(?:"([^"\n]*)"|([^,\n}\]]+))', line):
                key, sval, rawval = m.groups()
                _add_candidate(out, seen, key)
                tok = _simple_scalar(sval if sval is not None else rawval)
                if tok:
                    _add_candidate(out, seen, tok)
        elif lang in _TOML_LANGS:
            m = re.match(r"^\s*\[([^\]\s]+)\]\s*$", line)
            if m:
                _add_candidate(out, seen, m.group(1))
            m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*=\s*(.*?)\s*$", line)
            if m:
                _add_candidate(out, seen, m.group(1))
                tok = _simple_scalar(m.group(2))
                if tok:
                    _add_candidate(out, seen, tok)
        elif lang in _INI_LANGS:
            m = re.match(r"^\s*\[([^\]\s]+)\]\s*$", line)
            if m:
                _add_candidate(out, seen, m.group(1))
            m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*[:=]\s*(.*?)\s*$", line)
            if m:
                _add_candidate(out, seen, m.group(1))
                tok = _simple_scalar(m.group(2))
                if tok:
                    _add_candidate(out, seen, tok)
        elif lang in _DOCKERFILE_LANGS:
            # Dockerfile 指令是行首全大写记号；忽略注释和续行。
            m = re.match(r"^\s*([A-Z][A-Z0-9-]*)(?=\s|$)", line)
            if m:
                _add_candidate(out, seen, m.group(1))
        elif lang in _HCL_LANGS:
            m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*(?:=|:)\s*(.*?)\s*$", line)
            if m:
                _add_candidate(out, seen, m.group(1))
                tok = _simple_scalar(m.group(2))
                if tok:
                    _add_candidate(out, seen, tok)
        # 配置值/列表里出现的领域变量名（如镜像环境变量）。
        for m in _ENV_UPPER_RE.finditer(line):
            _add_candidate(out, seen, m.group(0))
        for m in _SPECIAL_DSL_RE.finditer(line):
            _add_candidate(out, seen, m.group(0))
    return out


def _extract_cli_candidates(body: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in body.splitlines():
        line = _strip_code_comment(raw)
        if not line.strip():
            continue
        for m in re.finditer(r"(?<![\w-])--[A-Za-z][A-Za-z0-9-]*", line):
            _add_candidate(out, seen, m.group(0))
        for m in re.finditer(r"(?<![\w-])-[A-Za-z][A-Za-z0-9]*(?=$|[\s=,])", line):
            _add_candidate(out, seen, m.group(0))
        for m in re.finditer(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}|\$[A-Za-z_][A-Za-z0-9_]*", line):
            _add_candidate(out, seen, m.group(0))
        for m in re.finditer(r"(?:^|\s)(?:export\s+)?([A-Z][A-Z0-9_]{1,})=", line):
            _add_candidate(out, seen, m.group(1))
        for m in _ENV_UPPER_RE.finditer(line):
            _add_candidate(out, seen, m.group(0))
        for m in _SPECIAL_DSL_RE.finditer(line):
            _add_candidate(out, seen, m.group(0))
    return out


def _candidate_in_prose(token: str, prose: str) -> bool:
    pattern = r"(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])"
    return re.search(pattern, prose) is not None


def check_code_terms(fences, text: str):
    """提示可能是未解释的配置键、命令行选项、变量和 DSL 枚举。

    只在有显式语言标记的配置/命令行代码块中提取；Java/Python 等源码不扫描。
    候选若在围栏外正文（含行内代码、表格）完全没出现，则列为待人工确认。
    这是可复核的提示：正文解释质量、同一词语的首次出现位置与是否正确，仍由
    `prompts/04-novice-test.md` 的零基础逐页审查核验。
    """
    out = []
    lines = text.split("\n")
    for fence in fences:
        start = fence["line"] - 1
        for i in range(start, min(len(lines), start + fence["lines"] + 2)):
            lines[i] = ""
    prose = "\n".join(lines)
    for fence in fences:
        lang = (fence.get("lang") or "").strip().lower().lstrip(".")
        if not lang:
            continue
        if lang in _CONFIG_LANGS:
            candidates = _extract_config_candidates(lang, fence["body"])
        elif lang in _CLI_LANGS:
            candidates = _extract_cli_candidates(fence["body"])
        else:
            continue
        missing = [c for c in candidates if not _candidate_in_prose(c, prose)]
        if not missing:
            continue
        shown = "、".join(f"`{c}`" for c in missing[:24])
        more = f" 等共 {len(missing)} 个" if len(missing) > 24 else ""
        out.append(issue(
            "C-CODE-TERM-REVIEW", "P3", f"L{fence['line']}",
            f"代码块中的配置键/命令选项/变量未在正文出现：{shown}{more}",
            "逐项确认首次出现是否有就地白话解释（含义、谁读取、如何取值/对应）；"
            "逐行注释不能替代读者能看懂的说明，也不能单凭本提示判为未解释",
        ))
    return out


# ---------------------------------------------------------------- 噪声检测
# 说话式开场：只抓"纯过渡"，不抓"有指代内容的引导"。
# "下面这张表列出三种状态"是有用的（告诉读者下面是什么），
# "下面我们来看一下"是废话（没告诉任何信息）。
SPEECHY_OPEN = re.compile(
    r"^(?:(?:下面|接下来|那么|好了|OK[，,]?)\s*)?"
    r"(?:我们(?:来看|来学|来讲|一起)|让我们|本节我们|现在我们来|大家(?:都)?知道|"
    r"如你所见|不难发现|显而易见)"
)
SKELETON_LABELS = {"为什么需要", "定义与边界", "最小可运行", "常用操作", "怎么用",
                   "常见坑", "自测", "延伸", "小结", "是什么"}


def check_noise(text: str, path: Path, headers: list[dict]):
    out = []
    # 说话式开场：每节第一句以"下面我们…"起头
    for m in re.finditer(r"^(?:#{2,6}\s+[^\n]+)\n\n((?:>\s*[^\n]+\n\n)?)([^\n]{6,})", text, re.M):
        first = m.group(2).strip()
        if SPEECHY_OPEN.match(first):
            line_no = text[:m.start()].count("\n") + 1
            out.append(issue("N-SPEECHY-OPEN", "P3", f"L{line_no}",
                             f"说话式开场：{first[:24]}",
                             "直接开始讲内容。'下面我们来看'不含信息，删掉后句子依然成立"))

    # 骨架偏厚：单元体量撑不起这么多小节
    #    关键：不能只看"同一套序列用了多少次"。5000 字的单元用 7 节是合理的，
    #    1500 字也用 7 节才是灌水。所以按"平均每节多少字"判。
    units = [h for h in headers if h.get("level", 0) <= 3]
    for idx, h in enumerate(units):
        nxt = units[idx + 1]["pos"] if idx + 1 < len(units) else len(text)
        seg = text[h["pos"]:nxt]
        subs = len(re.findall(r"^####\s+", seg, re.M))
        if subs < 4:
            continue
        body = re.sub(r"^#{1,6}\s+.*$", "", seg, flags=re.M).strip()
        per = len(body) / subs
        if per < 260:
            out.append(issue("N-SKELETON-DENSE", "P3", f"L{h['line']} {h['text']}",
                             f"本单元 {len(body)} 字却分了 {subs} 个小节，平均每节仅 {per:.0f} 字",
                             "合并『为什么需要』与『定义与边界』为一段开头，"
                             "或去掉『延伸/小结』；小单元读到标题比读内容还费劲"))

    # 4b) 同一套序列跨"体量悬殊"的单元复用，才说明没有按内容裁剪
    seq_size: dict[tuple, list[int]] = {}
    cur: list[str] = []
    cur_size = 0
    for h in headers:
        if h.get("level", 0) >= 4:
            cur.append(h["text"].strip())
        else:
            if cur:
                seq_size.setdefault(tuple(cur), []).append(cur_size)
            cur, cur_size = [], 0
            cur_size = 0
        if cur:
            cur_size = len(text[h["pos"]:h["pos"] + 400])
    if cur:
        seq_size.setdefault(tuple(cur), []).append(cur_size)
    for seq, sizes in seq_size.items():
        if len(seq) >= 5 and len(sizes) >= 8 and max(sizes) > 0 and min(sizes) * 3 < max(sizes):
            out.append(issue("N-SKELETON-UNIFORM", "P3", "全局",
                             f"同一套小标题（{'/'.join(seq[:3])}…）用在体量差 3 倍以上的 {len(sizes)} 个单元上",
                             "体量大的单元可以分节，体量小的应压成连续段落。骨架跟着内容走"))

    # 5) 目录性指引：正文里写"见 x.y 节"
    refs = re.findall(r"见\s?\d+\.\d+\s?节|参见\s?\d+\.\d+|下一节会|上一节讲", text)
    if len(refs) > 10:
        out.append(issue("N-XREF-HEAVY", "P3", "全局",
                         f"目录性指引 {len(refs)} 处（'见 x.y 节'/'下一节会'）",
                         "目录已经承担导航职责；正文里改用一句话直接给出内容，"
                         "或删掉这句过渡"))

    # 6) 一句话前缀泛滥
    n_one = text.count("> 一句话：")
    if n_one >= 10:
        out.append(issue("N-ONE-LINER-PREFIX", "P3", "全局",
                         f"『> 一句话：』前缀出现 {n_one} 次",
                         "结论直接写成正文第一句，不加标签前缀；"
                         "标签本身占版面且每节重复一次"))

    # 8) 单元内自我重复
    #    两个层次：
    #      a) 完全相同（去掉空白后一致）—— 直接重复
    #      b) 高度相似（共同前缀 ≥18 字 且 整句 Jaccard ≥0.6）—— 换个说法说同一件事
    #    只比前 14 字会把「`git diff --cached` 比较…」和「`git diff --cached` 只出现…」
    #    误判成重复，这两句讲的是不同的事。
    units = [h for h in headers if h.get("level", 0) <= 3]
    for idx, h in enumerate(units):
        nxt = units[idx + 1]["pos"] if idx + 1 < len(units) else len(text)
        seg = text[h["pos"]:nxt]
        sents = [x.strip() for x in re.findall(r"[^\n。；]{14,}[。；]", seg)]
        seen: list[str] = []
        reported = False
        for sen in sents:
            norm = re.sub(r"\s+", "", sen)
            dup_of = None
            for prev in seen:
                pn = re.sub(r"\s+", "", prev)
                if norm == pn:
                    dup_of = prev; break
                # 前缀足够长 + 整体相似
                common = 0
                for a, b in zip(norm, pn):
                    if a != b: break
                    common += 1
                if common >= 18:
                    sa = set(re.findall(r"[\u4e00-\u9fff]{2}", sen))
                    sb = set(re.findall(r"[\u4e00-\u9fff]{2}", prev))
                    if sa and sb and len(sa & sb) / len(sa | sb) >= 0.6:
                        dup_of = prev; break
            if dup_of and not reported:
                out.append(issue("N-DUP-SENTENCE", "P3", f"L{h['line']} {h['text']}",
                                 f"单元内同一句/近义句出现两次：「{dup_of[:24]}…」与「{sen[:24]}…」",
                                 "核对条件差异，保留必要的复习与风险提醒"))
                reported = True
                break
            seen.append(sen)

    # 9) 相邻段落实词高度重叠（同义反复）
    paras = [x.strip() for x in re.split(r"\n\s*\n", text)
             if x.strip() and not x.lstrip().startswith(("#", "|", "```", "<", "!", "-", "*"))
             and not re.match(r"^\d+[.)]", x.strip())]
    def words(s: str) -> set:
        return set(re.findall(r"[\u4e00-\u9fff]{2}", s))
    for i in range(len(paras) - 1):
        a, b = words(paras[i]), words(paras[i + 1])
        if len(a) >= 8 and len(b) >= 8 and len(a & b) / min(len(a), len(b)) > 0.7:
            out.append(issue("N-REDUNDANT-PARA", "P3", "全局",
                             f"相邻两段实词重合 {len(a & b) / min(len(a), len(b)) * 100:.0f}%："
                             f"{paras[i + 1][:30]}…",
                             "核对新增信息后再决定是否合并"))

    return out


# ---------------------------------------------------------------- 卷首目标重复
OVERVIEW_CUES = re.compile(r"目标|目的|定位|学完|读完|你将|收获|能做什么|学到什么|预期成果|学习成果")
OVERVIEW_STOP = {
    "目标", "目的", "定位", "学完", "读完", "能做什么", "学到什么", "学习", "学会",
    "你将", "收获", "预期", "成果", "可以", "需要", "工作", "常用", "简单", "基础",
    "进行", "使用", "掌握", "了解", "不追求", "深度",
}


def _overview_tokens(s: str) -> set[str]:
    """卷首重复检测只比内容关键词：中文二元词 + 英文标识符。"""
    s = re.sub(r"`[^`]*`", "", s).lower()
    zh = re.findall(r"[\u4e00-\u9fff]", s)
    bigrams = {"".join(zh[i:i + 2]) for i in range(len(zh) - 1)}
    words = set(re.findall(r"[a-z][a-z0-9+#._-]{1,}", s))
    return (bigrams | words) - OVERVIEW_STOP


def check_overview_duplicates(text: str):
    """检查卷首『目标/目的』与『学完能做什么』等两套清单是否换词重复。"""
    lines = text.splitlines()
    # 卷首范围：从开头到第一个非目录、非目标/成果类的 H2 之前。
    front_end = len(lines)
    for idx, line in enumerate(lines):
        m = re.match(r"^##\s+(.*?)\s*$", line)
        if not m:
            continue
        title = m.group(1).strip()
        if title in {"目录", "Contents"}:
            front_end = idx
            break
        if not OVERVIEW_CUES.search(title):
            front_end = idx
            break

    blocks = []
    i = 0
    while i < front_end:
        st = lines[i].strip()
        if not st or st.startswith("```") or st.startswith("~~~"):
            i += 1
            continue
        label = None
        if re.match(r"^#{1,6}\s+", st):
            label = re.sub(r"^#{1,6}\s+", "", st)
        elif st.startswith(">"):
            label = re.sub(r"^>\s?", "", st)
        else:
            m = re.fullmatch(r"\*\*([^*\n]{1,32})\*\*[：:]?", st)
            if m:
                label = m.group(1)
            elif len(st) <= 32 and st.endswith(("：", ":")):
                label = st
        if not label or not OVERVIEW_CUES.search(label):
            i += 1
            continue

        start_line = i + 1
        body = []
        if st.startswith(">"):
            j = i
            while j < front_end and lines[j].strip().startswith(">"):
                body.append(lines[j].strip().lstrip(">").strip())
                j += 1
        elif re.match(r"^#{1,6}\s+", st):
            body.append(label)
            j = i + 1
            while j < front_end:
                t = lines[j].strip()
                if re.match(r"^#{1,6}\s+", t) or re.fullmatch(r"\*\*[^*\n]{1,32}\*\*[：:]?", t):
                    break
                if t:
                    body.append(t)
                j += 1
        else:
            body.append(label)
            j = i + 1
            while j < front_end and not lines[j].strip():
                j += 1
            if j < front_end and re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", lines[j]):
                while j < front_end and lines[j].strip():
                    if not (re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", lines[j]) or lines[j].startswith(("  ", "\t"))):
                        break
                    body.append(lines[j].strip())
                    j += 1
            else:
                while j < front_end and lines[j].strip():
                    t = lines[j].strip()
                    if re.match(r"^#{1,6}\s+", t) or re.fullmatch(r"\*\*[^*\n]{1,32}\*\*[：:]?", t):
                        break
                    body.append(t)
                    j += 1
        toks = _overview_tokens("\n".join(body))
        if len(toks) >= 3:
            blocks.append((start_line, label, toks))
        i = j

    out = []
    for a in range(len(blocks)):
        for b in range(a + 1, len(blocks)):
            _, lab_a, ta = blocks[a]
            lb, lab_b, tb = blocks[b]
            shared = ta & tb
            coverage = len(shared) / min(len(ta), len(tb))
            if len(shared) >= 3 and coverage >= 0.15:
                words = "、".join(sorted(shared, key=lambda x: (-len(x), x))[:6])
                out.append(issue(
                    "N-DUP-OVERVIEW", "P2", f"L{lb}",
                    f"卷首「{lab_a[:20]}」与「{lab_b[:20]}」重复声明同一组内容"
                    f"（共同关键词：{words}；重合覆盖 {coverage * 100:.0f}%）",
                    "合并为一处：范围/前置放“读前须知”，学习成果只列一次；"
                    "若保留目标块，就删掉“学完能做什么”清单或改写为不重复的边界信息",
                ))
    return out


# ---------------------------------------------------------------- 目录一致性
def slugify(t: str) -> str:
    """GitHub 风格锚点。

    规则：转小写 → **删除**标点（不是转成连字符）→ 空格转 - → 压缩连续连字符。
    容易写错的地方：`1. Git 与版本管理` 的锚点是 `1-git-与版本管理`
    （点被删掉后剩下 "1 git…"），不是 `1.-git-…`。
    """
    t = t.strip().lower()
    # 保留：字母数字、下划线、连字符、CJK；其余（含点、括号、引号、中文标点）一律删除
    t = re.sub(r"[^0-9a-z_\-㐀-鿿豈-﫿\s]+", "", t, flags=re.I)
    t = re.sub(r"\s+", "-", t)
    t = re.sub(r"-{2,}", "-", t).strip("-")
    return t


def check_risk(text: str):
    """狭义检查同句内的肯定性安全承诺，其他风险仍需人工核实。"""
    risky = re.compile(r"\bgit\s+(?:reset\s+--hard|push\s+(?:-f|--force)|clean\s+-(?:fd|df))(?=[\s`，。,.]|$)")
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for sentence in re.split(r"[。！？；!?;]", line):
            command = risky.search(sentence)
            if not command or re.search(r"错误示例|反例|误区|不要|不能|并非|不安全|并不|不是|有风险|危险|切勿", sentence):
                continue
            if re.search(r"(?:非常|绝对|完全|一定|百分百)安全|零风险|没有任何风险|放心执行", sentence):
                out.append(issue("R-UNSAFE-CLAIM", "P0", f"L{n}",
                                 f"{command[0]} 附近出现无条件安全承诺",
                                 "核对语境，说明可能丢失的内容、检查步骤和可行替代"))
    return out


def check_selftest(text: str):
    """只对明确标出的练习提示核对方式，题量和答案位置不限。"""
    out = []
    for m in re.finditer(r"^(#{1,6})[ \t]+(自测|练习|检验)[ \t]*$", text, re.M):
        tail = text[m.end():]
        boundary = re.search(rf"^#{{1,{len(m[1])}}}[ \t]+(?!参考答案|答案|验收标准)", tail, re.M)
        block = tail[:boundary.start()] if boundary else tail
        if block.strip() and not re.search(
                r"(?:参考答案|答案|验收标准|成功判据|评分标准|预期结果)(?:[：:]|[ \t]*\n|</summary>|\*\*|\]\()", block):
            line = text.count("\n", 0, m.start()) + 1
            out.append(issue("N-SELFTEST-NO-ANSWER", "P2", f"L{line}",
                             "未识别到核对方式", "核对答案链接、评价标准或可观察的结果"))
    return out


def check_toc(text: str):
    """目录里的每条链接都必须指向真实存在的标题。

    这件事在删噪声章之后特别容易坏：删掉「0. 阅读路线」，
    目录里那一行就成了失效锚点，读者点了跳不过去。
    """
    out = []
    links = re.findall(r"^\s*[-*]\s+\[([^\]]+)\]\(#([^)]+)\)\s*$", text, re.M)
    if not links:
        return out

    heads = {}
    for m in re.finditer(r"^(#{1,6})\s+(.*?)\s*$", text, re.M):
        heads.setdefault(slugify(m.group(2)), 0)
        heads[slugify(m.group(2))] += 1
        # 标题带行内代码时，锚点按原始文本算，这里补一个去代码的版本
        plain = re.sub(r"`([^`]+)`", r"\1", m.group(2))
        heads.setdefault(slugify(plain), 0)
        heads[slugify(plain)] += 1

    # 不同 Markdown 渲染器对锚点里的标点处理不一致（GitHub 删点，VS Code 保留），
    # 因此比较时两边都去掉一切非字母数字与 CJK 的字符，只比"实质文字"。
    def coarse(x: str) -> str:
        return re.sub(r"[^0-9a-z\u3400-\u9fff\uf900-\ufaff]+", "", x.lower())

    head_keys = {coarse(k) for k in heads}

    for label, anchor in links:
        if coarse(anchor) not in head_keys:
            out.append(issue("X-TOC-BROKEN", "P1", label,
                             f"目录项指向不存在的标题：#{anchor}",
                             "删掉这条目录项，或补回对应标题"))
    return out


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_sha256(files: list[Path], root: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(files, key=lambda x: str(x.relative_to(root))):
        rel = str(f.relative_to(root)).replace("\\", "/")
        h.update(rel.encode("utf-8")); h.update(b"\0")
        h.update(file_sha256(f).encode("ascii")); h.update(b"\n")
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--strict", action="store_true", help="P2 也算失败")
    ap.add_argument("--no-fingerprint", action="store_true",
                    help="诊断用：不写入 target_sha256 等发布字段（不用于 release gate）")
    args = ap.parse_args()

    target = Path(args.target).expanduser().resolve()
    files = sorted(target.rglob("*.md")) if target.is_dir() else [target]
    if not files or not target.exists():
        ap.error("没有找到可校验的文件")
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
        issues += check_code_terms(fences, text)
        # 保持行号，避免把示例中的链接、标题和自测识别为正文。
        lines = text.split("\n")
        for fence in fences:
            start = fence["line"] - 1
            for i in range(start, min(len(lines), start + fence["lines"] + 2)):
                lines[i] = ""
        text = "\n".join(lines)
        issues += check_links(mask_inline_code(text), base)
        issues += check_terms(text)
        issues += check_risk(text)
        # 噪声规则需要标题的字符位置，parse_md 目前只给了行号，这里补一遍带 pos 的标题表
        hdr_pos = []
        for m2 in re.finditer(r"^(#{1,6})\s+(.*?)\s*$", text, re.M):
            hdr_pos.append({"level": len(m2.group(1)), "text": m2.group(2),
                            "line": text[:m2.start()].count("\n") + 1,
                            "pos": m2.start()})
        issues += check_noise(text, f, hdr_pos)
        issues += check_overview_duplicates(text)
        issues += check_toc(text)
        issues += check_selftest(text)
        for it in issues:
            it["file"] = str(f.relative_to(target)) if target.is_dir() else f.name
        all_issues += issues
        stats[str(f.relative_to(target)) if target.is_dir() else f.name] = {"headings": len(headings), "images": len(images),
                         "codes": len(fences), "issues": len(issues)}

    sev = {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
    for it in all_issues:
        sev[it["severity"]] = sev.get(it["severity"], 0) + 1
    by_rule: dict[str, int] = {}
    for it in all_issues:
        by_rule[it["rule"]] = by_rule.get(it["rule"], 0) + 1

    payload = {"schema_version": SCHEMA_VERSION,
               "ruleset_version": RULESET_VERSION,
               "tool": "note-kit validate",
               "tool_version": TOOL_VERSION,
               "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "strict": bool(args.strict),
               "target": str(target), "files": stats, "severity": sev,
               "by_rule": dict(sorted(by_rule.items(), key=lambda x: -x[1])),
               "issues": sorted(all_issues, key=lambda x: (x["severity"], x["file"]))}
    if not args.no_fingerprint:
        payload["target_sha256"] = tree_sha256(files, target) if target.is_dir() else file_sha256(target)
        payload["file_sha256"] = {
            (str(f.relative_to(target)) if target.is_dir() else f.name): file_sha256(f)
            for f in files
        }
        mp = (target.parent if target.is_file() else target) / "manifest.json"
        if mp.exists():
            payload["manifest_sha256"] = file_sha256(mp)
            payload["manifest_notes_sha256"] = (json.loads(mp.read_text(encoding="utf-8"))
                                                 .get("notes_sha256"))
    out = Path(args.out) if args.out else None
    if out:
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"校验 {len(files)} 个文件：P0={sev['P0']} P1={sev['P1']} "
          f"P2={sev['P2']} P3={sev['P3']}")
    for it in payload["issues"]:
        if it["severity"] in ("P0", "P1") or (args.strict and it["severity"] == "P2"):
            print(f"  {it['severity']} {it['rule']} {it['file']}:{it['where']}")
            print(f"     {it['problem']}")
            print(f"     → {it['fix']}")
    if out:
        print(f"  明细 -> {out}")
    fail = sev["P0"] > 0 or sev["P1"] > 0 or (args.strict and sev["P2"] > 0)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
