---
name: note-figure
description: 审核学习笔记里图片与文字是否一致、图能否正确表达知识点、是否需要优化或重构图片；用 HTML/CSS 代码出图（而非图片生成模型）重构概念图、流程图、对比图，并做裁切/空白/溢出/文字模糊的门禁检查。当笔记里存在图与正文不符、图模糊、图缺说明、图是截图、图多章节重复、图版式差或需要新增示意图时使用。
whenToUse: 需要判断一张图该保留还是重画时；需要用代码生成干净的示意图时；需要核对图文一致性时；需要把终端截图换成可复制代码时。
---

# 图文审核与图片重构

## 一、先做确定性检测（成本零，别跳过）

> **命令怎么调**：本节所有命令用工具包启动器 `note-kit`。它自动定位工具包与 Python，
> 可以在任意目录执行。若 `note-kit` 不在 PATH 里，用绝对路径调用：
> `<KIT>/tools/note-kit`（`<KIT>` = 本工具包根目录，即含 `tools/` 的那一层）
> 先确认环境：`note-kit where`（会检查 Pillow / python-docx / Chrome）。
> 也可以把 `<KIT>/tools` 加入 PATH，之后直接用 `note-kit`。

```bash
note-kit figures work --verbose
```

这一步不需要看懂图，就能定下面这些：

| 规则 | 触发条件 | 含义 |
|---|---|---|
| `F-MISSING` | 引用的文件不存在 | 引用已断，P0 |
| `F-BLANK` | 非白像素占比 < 0.008 | 图是空的，P0 |
| `F-SMALL` | 宽 < 480px | 文档里必然糊，P1 |
| `F-ASPECT` | 长宽比 > 8 | 极端长条，难读，P2 |
| `F-DUPLICATE` | 字节完全相同却在另一章 | 图错位，P1 |
| `F-CODE-SHOT` | 深色占比 > 0.55 且密度 > 0.30 | 终端/IDE 截图，P1 |
| `F-DENSE` | 非白像素 > 0.72 | 疑似整屏截图，P1 |
| `F-NO-CAPTION` | 无图注 | P1 |
| `F-NO-ALT` | 无 alt | P2 |
| `F-UNREF` | 正文没提"如下图" | P2 |
| `F-CAPTION-DRIFT` | 图注术语在本节正文未出现 | 图可能不属于这里，P2 |

## 二、再看语义（只在必要时）

只有 `manual-review` 时才 `read_image`。看图时同时看三样：
图本身、图前后各一段正文、图的 caption。判断：

1. 图里出现的术语/命令/顺序，与正文是否**完全一致**（不是"差不多"）
2. 图是否回答了正文提出的那个问题（而不是通用示意图）
3. 去掉这张图，读者是否会看不懂 → 会，则图必要；不会，则图多余

**能力探针**：先用一张图试读。若当前路由读不到图，立刻降级为"只用确定性检测 + 依据正文重建"，
并在报告里写明"图语义未由模型核对，仅结构与元数据审计"。

## 三、媒介选择（比画得好不好更重要）

| 信息类型 | 正确媒介 | 常见错误 |
|---|---|---|
| 组成、层级、包含 | concept.css：`.stack` / `.parts` | 写成一段文字 |
| 有先后的步骤、数据流 | flow.css：`.flow-h` / `.flow-v` | 画成并列卡片 |
| 方案取舍、命令对比、改前改后 | compare.css：`.cmp` / `.beforeafter` | 拆成两张图各说一半 |
| 参数、排错对照 | 表格 | 画成图 |
| 命令与输出 | 代码块 | **截图** |
| 纯概念 | 文字 + 类比 | 装饰性配图 |

判断口径：**这个信息用什么媒介，读者拿到它的速度最快。**

## 四、重画（默认用代码，不用图生成模型）

### 为什么不用图片生成模型

章节图承载的是**结构化事实**：术语、顺序、箭头方向必须与正文逐字一致。
生成式模型无法保证文字正确与拓扑正确，返工成本高于手写 HTML；且结果不可 diff、不可复现。
本机已实测 Chrome 158 headless 中文渲染正常，这条链路完全可用。

图生成模型只在一种情况下用：**需要写实插画/氛围图**且信息不需要精确。
没有该 provider 时直接回退代码出图，并在报告记录"未使用图生成"。

### 步骤

```bash
# 1. 在 work/html/ 写 HTML，外链主题（相对路径必须保留，渲染时不要移动文件）
#    work/html/fig-xxx.html
#    <link rel="stylesheet" href="../themes/base.css">
#    <link rel="stylesheet" href="../themes/flow.css">

# 2. 渲染：自适应高度 + 2x
note-kit render work/html/fig-xxx.html -o work/figures --width 1200

# 3. 看门禁结果：clipped / blank / text_overflow 必须全 false
```

### HTML 骨架（照抄即可）

```html
<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<link rel="stylesheet" href="../themes/base.css">
<link rel="stylesheet" href="../themes/flow.css">
</head><body><div class="fig">
  <h1 class="fig-title">这张图回答的唯一问题</h1>
  <p class="fig-sub">可选：一句前提</p>

  <div class="flow-h">
    <div class="node"><div class="n"><span class="idx">1</span>工作区</div>
      <div class="d">改文件</div></div>
    <div class="arrow">→</div>
    <div class="node accent"><div class="n"><span class="idx">2</span>暂存区</div>
      <div class="d"><code>git add</code></div></div>
  </div>

  <div class="fig-takeaway">一句话结论，读者只看这里也能拿到要点。</div>
</div></body></html>
```

### 出图硬约束

| 项 | 要求 |
|---|---|
| 宽度 | 1200px（`--width 1200`），2x 输出 = 2400px 实际像素 |
| 高度 | 自适应，**不要写死**（写死会裁切或留白） |
| 标题 | 一张图一个 `.fig-title`，说清"回答什么问题" |
| 结论 | 一张 `.fig-takeaway`，一句话 |
| 术语 | 与正文逐字一致，大小写、连字符都不能差 |
| 编号 | 步骤用 `.idx` 序号，与正文步骤号一致 |
| 代码 | 用 `<code>`；成段命令用 `.node.terminal` |
| 危险操作 | `.node.danger` 或 `.tag.bad` 显式标注 |
| 禁止 | 装饰性渐变、无关图标、多种字体混排、超过 6 个并列步骤（改两行或分组） |

### 门禁（不合格必须重画，最多 3 轮）

| 指标 | 合格 |
|---|---|
| `clipped` | false（内容高度 > 视口即为裁切） |
| `blank` | false（ink_ratio ≥ 0.004） |
| `text_overflow` | false（无元素横向溢出） |
| `ink_ratio` | 0.02 – 0.55 |
| 旧缺陷规则 | 全部消除 |

3 轮不过 → 保留原图 + 报告标"需人工重画"，不要无限重试。

## 五、常见病与改法

| 病症 | 改法 |
|---|---|
| 通用架构图挂在 Git 章节 | 删除，改画"工作区/暂存区/仓库"关系 |
| 手机拍的笔记照片 | 删图，内容转文字；确需保留则裁边 + 转灰度 + 提对比 |
| 终端截图 | 转 ` ```bash ` 代码块；只在"看输出样式"时保留极短截图 |
| 一张图塞三个概念 | 拆成三张，或改表格 |
| 图注写"图 3-1 流程图" | 改为"图 3-1 `git push` 把本地提交送到远程分支" |
| 同一张图出现在两章 | 删掉错位的一张，按本章内容重画 |
| 白底细线在深色模式下消失 | 图统一白底输出（PNG 不透明），避免透明背景 |

## 六、回填

- Markdown：`![alt](figures/fig-xxx.png)` + 下一行 `图 X-Y 说明`
- docx：`python-docx` 原位替换（保留段落顺序，见 `tools/assemble.py`）
- 每张重构图保留同名 `.html` 源与 `.render.json`，便于复现与手改
