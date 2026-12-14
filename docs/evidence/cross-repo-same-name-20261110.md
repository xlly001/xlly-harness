# 跨仓「同名不同物」取证台账（2026-11-10）

- 性质：只读取证 + 台账登记。未改任何实现文件；本文件提交由中央线发令牌后执行。
- 适用纪律：「凡『某文件已入库/未入库』『某数=某值』的断言，必须附命令原文」
  与「跨仓断言必须先写清在哪个仓库跑的」。
- 共同形状：**「0 命中」与「确实没有」长得一模一样**，中间只隔一句没说出口的
  「在哪个仓库问的」。

## 0. 两个仓库的身份（一切断言的前提）

```text
$ git -C e:\xlly-portable rev-parse --show-toplevel
C:/xlly/xlly-portable
$ git -C e:\xlly-portable\xlly-harness rev-parse --show-toplevel
C:/xlly/xlly-portable/xlly-harness
```

两者是**独立仓库**（根仓与子仓），不是同一个 index、不是同一个 `scripts/`。

## 1. 例一：`scripts/` 不是同一套

```text
$ Test-Path e:\xlly-portable\scripts\commit.sh
True
$ Test-Path e:\xlly-portable\xlly-harness\scripts\commit.sh
False
```

后果：拿子仓路径去根仓查 `scripts/commit.sh`，或反过来，都会得到「不存在」。
这个「不存在」与「文件被删了」在输出上完全一致，只有先 `rev-parse --show-toplevel`
才能区分。**提交入口只有根仓这一份**（`e:\xlly-portable\scripts\commit.sh`）。

## 2. 例二：`AGENTS.md` 有两份，名字一样、内容各管一段

```text
$ Test-Path e:\xlly-portable\AGENTS.md
True
$ Test-Path e:\xlly-portable\xlly-harness\AGENTS.md
True
```

| 文件 | 管什么 | 「9 条提交纪律」在不在 |
|---|---|---|
| 根仓 `AGENTS.md` | 提交纪律、排查与文档纪律 | **在**（§提交纪律，第 1–9 条） |
| 子仓 `AGENTS.md` | 项目硬规则、三界面、四平台 | **不在**（从未写过这段） |

### 2.1 现场：`6d649d4b` 是否把第 9 条带回旧版本

`6d649d4b` 是**子仓**提交（`docs(agents): 事实性更正，非规则变更——唯一 @tool 名 546 → 604`）。
按在该 sha 上跑（**未读 HEAD**）：

```text
$ git show 6d649d4b:AGENTS.md | grep -c "合成 blob 必须保留原文件行尾"
0        # rc=1
$ git show 6d649d4b:AGENTS.md | grep -c "4–9"
0        # rc=1
$ git show 6d649d4b:AGENTS.md | grep -c "三条纪律"
0        # rc=1
```

这三个 0 **不是倒退**，两次结构性反驳：

1. 父提交同为 0 —— 若真倒退，父提交应当是 1：

   ```text
   $ git show 6d649d4b^:AGENTS.md | grep -c "合成 blob 必须保留原文件行尾"
   0        # rc=1
   ```

2. `--numstat` 只有 1 增 1 删 —— 整段被退回不可能只删 1 行：

   ```text
   $ git show --numstat --oneline 6d649d4b -- AGENTS.md
   6d649d4b docs(agents): 事实性更正，非规则变更——唯一 @tool 名 546 → 604
   1       1       AGENTS.md
   ```

   前后 blob：`884a1b02c9c185c25d788d0c1d1a25ecd04af51d` → `bc6f9e991f4901623e9cd64e6feb263f70350907`。
   改动就是「546 → 604」那一行。

### 2.2 真正的风险点在根仓，也验了

```text
$ git show HEAD:AGENTS.md | grep -c "合成 blob 必须保留原文件行尾"
1        # rc=0
$ git show HEAD:AGENTS.md | grep -c "4–9"
1        # rc=0
$ git show HEAD:AGENTS.md | grep -c "三条纪律"
1        # rc=0
```

历史三点：`20364ea` 1/1/1、`cee03a7`（补第 9 条那笔）1/1/1、
`6b7f6f0`（第 9 条之前）0/0/1 —— 与「那时还没加」自洽。

## 3. 判据：blob 相等，不是目测

「看起来一样」不构成证据。判等只用两种：

- 提交树 blob 相等：`git rev-parse <rev>:<path>` 两边一致；
- 逐字节比较：`git cat-file blob <rev>:<path>` 与工作树文件比对（**不要**用
  `git hash-object` 代替，它会按 eol 过滤器归一化，CRLF/LF 漂移会被掩盖）。

## 4. 固定动作（写进流程）

1. 任何跨仓断言，命令前先写 `git -C <repo> rev-parse --show-toplevel`；
2. 名字相同先确认「是哪个仓的哪个文件」，再 grep；
3. grep 得到 0 时，先证明文件身份，再谈「有没有」；
4. 提交里出现 `AGENTS.md` / `scripts/**`，必须点名验一次内容，不留「已落库」当结论。

## 5. 原始证据

- `2026-11-10/gate-audit-round2/work/55-agents-check.sh` / `55-agents-check.log`（子仓三点）
- `2026-11-10/gate-audit-round2/work/56-root-agents-check.sh` / `56-root-agents-check.log`（根仓四点）
