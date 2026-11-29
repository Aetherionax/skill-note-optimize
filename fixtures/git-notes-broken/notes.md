# 🚀 Git 学习笔记 ⭐⭐⭐

> 这份笔记记录了我学 Git 的所有内容，加油！！

## 二、分支管理

分支是 Git 里非常重要的功能，一定要掌握。

### 2.1 创建与切换

用 `git branch dev` 创建，用 `git checkout dev` 切换。现在已经推荐用 `git switch`。

### 2.2 合并

`git merge` 合并分支，遇到冲突就手动改完再 `git add` 和 `git commit`。

## 一、Git 是什么

Git 是一个分布式版本控制系统。它很快。

![](img/arch-generic.png)

### 1.1 安装

Windows 去官网下载安装包，macOS 用 `brew install git`，Linux 用 `apt install git`。
装完用 `git --version` 验证。

## 三、基本操作

### 3.1 添加到暂存区

`git add .` 把所有改动加到暂存区。

### 3.2 提交

`git commit -m "xxx"` 提交。

### 3.3 回滚

出错了直接用 `git reset --hard HEAD~1` 回滚到上一个版本，非常安全方便。

![](img/reset-flow.png)

图 3-1 回滚流程

## 四、暂存区详解

![](img/staging-blurry.png)

暂存区（也叫索引）是介于工作区和仓库之间的区域。

## 五、远程仓库

远程仓库就是把代码放到 GitHub 上。

![](img/staging-blurry.png)

### 5.1 提交到远程

`git push` 推上去。

### 5.2 拉取

`git pull` 拉下来。

## 六、总结

多用就熟了。

![](img/screenshot-code.png)
