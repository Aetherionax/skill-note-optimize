# Git 学习笔记

这份笔记假设你已经会打开终端、有一个本地 Git 仓库。读完后，你应当能查看当前改动、暂存一个文件并提交，然后用日志确认结果。

## 1. 查看当前状态

在仓库根目录运行：

```bash
git status
```

输出会分别列出「Changes to be committed」和「Changes not staged for commit」。前者是已经暂存的改动，后者是还没暂存的改动。

## 2. 暂存一个文件

先确认 `notes.md` 已经修改，再运行：

```bash
git add -- notes.md
git diff --cached -- notes.md
```

第二条命令显示即将进入下一次提交的差异。如果只想提交其中一部分，先不要执行 `git add`，改用 `git add -p -- notes.md` 逐段选择。

## 3. 提交并确认

```bash
git commit -m "补充 Git 学习笔记"
git log --oneline -1
```

`git log --oneline -1` 应该显示刚创建的提交。若看不到，先用 `git status` 确认文件是否已暂存。

## 4. 如果想撤销刚才的暂存

```bash
git restore --staged notes.md
```

这只会取消暂存，工作区文件保持不变。

## 自测

不看上面的命令，说出怎样确认 `notes.md` 的改动是否已经暂存。

<details>
<summary>参考答案</summary>

运行 `git diff --cached -- notes.md`；有输出就是已暂存，没有输出就检查 `git diff -- notes.md` 是否显示未暂存内容。

</details>
