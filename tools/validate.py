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
N 噪声     元信息（面向谁/约定/读法）、说话式开场、空壳小节、骨架均匀、目录性指引、
           自测无答案（读者无法自证学会）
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
        # 文档标题（唯一的 H1）本来就只承载书名，后面紧跟目录，不算空章节
        if h["level"] == 1 and sum(1 for x in headings if x["level"] == 1) == 1:
            continue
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


# ---------------------------------------------------------------- 噪声检测
# 这一组规则针对的不是"句子写得差"，而是"读者不关心、且占用了版面"的内容。
# 判定依据：这类内容不描述主题本身，只描述"这份笔记怎么读、怎么约定、怎么组织"。

META_PATTERNS = [
    # (规则名, 正则, 为什么是噪声)
    ("N-META-AUDIENCE", r"\*\*面向谁\*\*|^>\s*面向[：:]|目标读者是|读者应为|适合[^。\n]{0,10}阅读",
     "交代读者画像。读者自己知道是谁，不需要被告知"),
    ("N-META-CONVENTION", r"\*\*约定[一二三四五六]\*\*|^约定[一二三四五六]|全文用 `?\w+`? 作|本文统一使用",
     "约定与命名规范。可在首次出现处直接说明，不必单列"),
    ("N-META-READING", r"不要跳读|边读边(在)?终端|读三遍|答不出来就回到|建议先读|按顺序死磕",
     "读法建议。属元指令，不提供主题信息"),
    ("N-META-SELFREF", r"这份(笔记|教程|文档|材料)|本(笔记|教程|文档|文)将|本文用|本节的(目标|目的)是",
     "笔记自指。读者要的是知识本身，不是这份材料的自我介绍"),
    ("N-META-VERSION", r"命令与输出基于 ?Git ?2\.\d+|本文基于 ?\d+\.\d+|老版本.{0,20}没有",
     "版本免责。具体命令处标注版本要求即可，不必前置声明"),
]

# 说话式开场：只抓"纯过渡"，不抓"有指代内容的引导"。
# "下面这张表列出三种状态"是有用的（告诉读者下面是什么），
# "下面我们来看一下"是废话（没告诉任何信息）。
SPEECHY_OPEN = re.compile(
    r"^(?:(?:下面|接下来|那么|好了|OK[，,]?)\s*)?"
    r"(?:我们(?:来看|来学|来讲|一起)|让我们|本节我们|现在我们来|大家(?:都)?知道|"
    r"如你所见|不难发现|显而易见)"
)
EMPTY_HEADINGS = {"延伸", "小结", "本章小结", "总结", "写在最后", "参考资料"}
SKELETON_LABELS = {"为什么需要", "定义与边界", "最小可运行", "常用操作", "怎么用",
                   "常见坑", "自测", "延伸", "小结", "是什么"}


def check_noise(text: str, path: Path, headers: list[dict]):
    """检测元信息、说话式开场、空壳小节、骨架均匀、目录性指引。"""
    out = []
    total = max(1, len(text))

    # 1) 元信息：开篇集中出现的"关于这份笔记"的内容
    for rule, pat, why in META_PATTERNS:
        for m in re.finditer(pat, text, re.M):
            line_no = text[:m.start()].count("\n") + 1
            # 只看前 40%：后半段出现多半是具体说明，不算噪声
            if m.start() / total < 0.4:
                out.append(issue(rule, "P1", f"L{line_no}",
                                 f"元信息：{m.group(0)[:30]}",
                                 f"删掉。{why}；如确需说明，压成一行放代码块注释里"))

    # 2) 说话式开场：每节第一句以"下面我们…"起头
    for m in re.finditer(r"^(?:#{2,6}\s+[^\n]+)\n\n((?:>\s*[^\n]+\n\n)?)([^\n]{6,})", text, re.M):
        first = m.group(2).strip()
        if SPEECHY_OPEN.match(first):
            line_no = text[:m.start()].count("\n") + 1
            out.append(issue("N-SPEECHY-OPEN", "P2", f"L{line_no}",
                             f"说话式开场：{first[:24]}",
                             "直接开始讲内容。'下面我们来看'不含信息，删掉后句子依然成立"))

    # 3) 空壳小节：标题有、内容少于 40 字
    for h in headers:
        if h.get("level", 0) < 3:
            continue
        nxt = text.find("\n#", h["pos"] + 1)
        body = text[h["pos"]: nxt if nxt > 0 else len(text)]
        b = re.sub(r"^#+ .*$", "", body, flags=re.M).strip()
        if h["text"].strip() in EMPTY_HEADINGS and len(b) < 40:
            out.append(issue("N-EMPTY-SECTION", "P1", f"L{h['line']} {h['text']}",
                             f"『{h['text']}』内容仅 {len(b)} 字，等于什么都没说",
                             "删掉该小节；真有补充材料就写成一句可执行的下一步"))
        elif len(b) < 20 and h["text"].strip() not in ("自测",):
            out.append(issue("N-EMPTY-SECTION", "P2", f"L{h['line']} {h['text']}",
                             f"『{h['text']}』内容仅 {len(b)} 字",
                             "删除或合并进上一节"))

    # 4) 骨架偏厚：单元体量撑不起这么多小节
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
            out.append(issue("N-SKELETON-DENSE", "P1", f"L{h['line']} {h['text']}",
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
            out.append(issue("N-SKELETON-UNIFORM", "P2", "全局",
                             f"同一套小标题（{'/'.join(seq[:3])}…）用在体量差 3 倍以上的 {len(sizes)} 个单元上",
                             "体量大的单元可以分节，体量小的应压成连续段落。骨架跟着内容走"))

    # 5) 目录性指引：正文里写"见 x.y 节"
    refs = re.findall(r"见\s?\d+\.\d+\s?节|参见\s?\d+\.\d+|下一节会|上一节讲", text)
    if len(refs) > 10:
        out.append(issue("N-XREF-HEAVY", "P2", "全局",
                         f"目录性指引 {len(refs)} 处（'见 x.y 节'/'下一节会'）",
                         "目录已经承担导航职责；正文里改用一句话直接给出内容，"
                         "或删掉这句过渡"))

    # 6) 一句话前缀泛滥
    n_one = text.count("> 一句话：")
    if n_one >= 10:
        out.append(issue("N-ONE-LINER-PREFIX", "P2", "全局",
                         f"『> 一句话：』前缀出现 {n_one} 次",
                         "结论直接写成正文第一句，不加标签前缀；"
                         "标签本身占版面且每节重复一次"))

    # 7) 成品元信息：版本号 / 视角声明 / 迭代次数
    #    这三类最隐蔽——它们描述"这份材料本身"，与知识无关。
    # 版本号只在"自称"时才是元信息。正文里"改到第五版想退回第二版"是知识点，必须放过。
    # 因此要求版本号前面有自指词或在开篇位置。
    EDITION = re.compile(
        r"((?:本文|本笔记|本教程|本稿|文档|这份)[^。，\n]{0,6}第\s*[0-9一二三四五六七八九十]+\s*版|"
        r"第\s*[0-9一二三四五六七八九十]+\s*版[，,、]?\s*(?:修订|更新|校订)|"
        r"v\d+\.\d+\s*(?:版|发布)|修订版|"
        r"本(?:文|书|稿)为第|updated?\s+to\s+v\d)", re.I)
    PERSPECTIVE = re.compile(
        r"(站在[^。，\n]{0,8}角度|以[^。，\n]{0,8}(?:视角|角度)|从[^。，\n]{0,6}角度(?:出发|编写)|"
        r"(?<!读)小白(?:角度|视角)|初学者(?:角度|视角)|面向[^。，\n]{0,6}(?:编写|而写))")
    ITERATION = re.compile(
        r"(迭代[^。，\n]{0,6}[0-9一二三四五六七八九十]+\s*[次轮]|"
        r"(?:优化|打磨|修改|审校)了?\s*[0-9一二三四五六七八九十]+\s*[次轮]|"
        r"经过\s*[0-9一二三四五六七八九十]+\s*(?:轮|次))")

    for rule, pat, why in [
        ("N-META-EDITION", EDITION, "版本号只对作者有意义，读者不关心这是第几版"),
        ("N-META-PERSPECTIVE", PERSPECTIVE, "声明写作视角不提供任何知识；读者自己会判断深浅"),
        ("N-META-ITERATION", ITERATION, "迭代次数是过程记录，与内容无关"),
    ]:
        for m in pat.finditer(text):
            line_no = text[:m.start()].count("\n") + 1
            if m.start() / total < 0.45:   # 只看前部，正文里的"第一版方案"是知识点
                out.append(issue(rule, "P1", f"L{line_no}",
                                 f"成品元信息：{m.group(0)[:24]}",
                                 f"删掉。{why}"))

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
                out.append(issue("N-DUP-SENTENCE", "P1", f"L{h['line']} {h['text']}",
                                 f"单元内同一句/近义句出现两次：「{dup_of[:24]}…」与「{sen[:24]}…」",
                                 "删掉信息少的那句；若两处在不同小节，考虑合并这两节"))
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
            out.append(issue("N-REDUNDANT-PARA", "P2", "全局",
                             f"相邻两段实词重合 {len(a & b) / min(len(a), len(b)) * 100:.0f}%："
                             f"{paras[i + 1][:30]}…",
                             "两段说的是同一件事，合并成一段或删掉信息少的那段"))

    # 10) 结论不前置：单元首段直接进表格/代码
    for h in units:
        nxt = next((x["pos"] for x in units if x["pos"] > h["pos"]), len(text))
        seg = text[h["pos"]:nxt]
        body = [l for l in seg.split("\n")[1:] if l.strip()]
        if body and re.match(r"^(\||```|!\[)", body[0].strip()):
            out.append(issue("N-NO-LEAD", "P1", f"L{h['line']} {h['text']}",
                             "单元打开就是表格/代码，读者不知道这张表解决什么问题",
                             "在表格或代码前加一行文字：这张表/这段代码是给什么时候用的"))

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
    t = re.sub(r"[^0-9a-z_\-㐀-鿿豈-﫿]+", "", t, flags=re.I)
    t = re.sub(r"\s+", "-", t)
    # 上面的字符类已删空格，这里兜底处理原始空格
    t = re.sub(r"-{2,}", "-", t).strip("-")
    return t


def check_selftest(text: str):
    """每个「自测」小节必须紧跟可核对的答案，且答案不能被搬到别处。

    读者做完题却不知道对错，自测就退化成装饰。把答案放在全书末尾同样是问题——
    读者来回跳会断掉阅读，而且多数人根本不会翻。

    接受两种形态：
      A. <details><summary>参考答案</summary>…</details> 紧跟题目之后（可折叠，保留"先做题"的体验）
      B. 紧接的 #### 参考答案 / **答案** 小节
    """
    out = []
    # 找每个自测块：从 ### 自测 / #### 自测 起，到下一个同级或更高级标题止
    for m in re.finditer(r"^(#{2,6})\s*(自测|练习|检验)\s*$", text, re.M):
        lvl = len(m.group(1))
        start = m.end()
        # 向下找到同级或更高级标题作为边界
        nxt = re.search(rf"^#{{1,{lvl}}}\s+", text[start:], re.M)
        end = start + (nxt.start() if nxt else len(text) - start)
        block = text[start:end]

        # 统计题目数
        qs = len(re.findall(r"^\s*(?:\d+[.)]|[-*])\s+\S", block, re.M))
        if qs == 0:
            continue

        has_details = "<details>" in block and ("参考答案" in block or "答案" in block)
        has_section = bool(re.search(r"^(?:\*\*)?参考答案(?:\*\*)?\s*$|^#{1,6}\s*参考答案", block, re.M))
        if not (has_details or has_section):
            line_no = text[:m.start()].count("\n") + 1
            out.append(issue(
                "N-SELFTEST-NO-ANSWER", "P1", f"L{line_no} {m.group(2)}",
                f"本节有 {qs} 道题但没给答案，读者无法判断自己是否答对",
                "在题目下方紧跟一个折叠答案块：\n"
                "<details>\n<summary>参考答案</summary>\n\n1. 要点…\n2. 要点…\n\n</details>\n"
                "动手题写清「怎么算过」（预期输出/成功判据）"))
            continue

        # 答案离题目太远（中间隔着别的小节内容）→ 也算不连贯
        if has_section and not has_details:
            ans_pos = min([x.start() for x in re.finditer(r"参考答案", block)] or [0])
            q_end = max([x.end() for x in re.finditer(r"^\s*(?:\d+[.)])\s+\S.*$", block, re.M)] or [0])
            if q_end and ans_pos and ans_pos - q_end > 400:
                line_no = text[:m.start()].count("\n") + 1
                out.append(issue("N-SELFTEST-FAR-ANSWER", "P2", f"L{line_no} {m.group(2)}",
                                 f"答案在题目之后 {ans_pos - q_end} 字处，读者要翻很久",
                                 "把答案紧贴在题目下方（用 <details> 折叠即可，不占版面）"))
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
        # 噪声规则需要标题的字符位置，parse_md 目前只给了行号，这里补一遍带 pos 的标题表
        hdr_pos = []
        for m2 in re.finditer(r"^(#{1,6})\s+(.*?)\s*$", text, re.M):
            hdr_pos.append({"level": len(m2.group(1)), "text": m2.group(2),
                            "line": text[:m2.start()].count("\n") + 1,
                            "pos": m2.start()})
        issues += check_noise(text, f, hdr_pos)
        issues += check_toc(text)
        issues += check_selftest(text)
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
