# 提交归属对账（2026-11-10）

> 结论：两笔提交混入了别的开发线已 `git add` 的文件，原因都是**并发共享索引**。
> 按纪律**不改写历史**（不 amend / rebase / reset），只在此记录归属，供后续追溯与
> 发布说明引用。本文件本身是一笔独立提交，说明写「记录归属，不改写历史」。

## 1. 成因

多会话并行开发共用同一个 `xlly-harness` 工作树时，`.git/index` 只有一份。A 线
`git add` 了自己的文件但尚未提交，B 线随后 `git add` 自己的文件并执行裸 `git commit`，
B 的提交会把**整个索引**（含 A 已暂存的文件）一起带走。

同样的口子还有 `git commit -- <pathspec>`：它会为这些路径临时重建索引，此前所有
选择性暂存作废。两条都属「提交范围在 `git add` 阶段决定」的同一类问题，所以固定动作是
`git add <文件名>` 之后先跑 `git diff --cached --name-only`，出现非本笔文件就不 commit。

## 2. `6d649d4b`（子仓）

提交说明：`docs(agents): 事实性更正，非规则变更——唯一 @tool 名 546 → 604`

| 文件 | 归属线 | 说明 |
|---|---|---|
| `AGENTS.md` | 文档一致性线（本线） | 唯一改动是源码地图里「唯一 546 个 @tool 名」→「604 个」，规则正文未动 |
| `scripts/orphan_audit.py` | 切片05 | 本线全程未编辑；由切片05 预先 `git add`，被裸提交带走 |
| `tests/static_scan_guard_test.py` | 切片05 | 同上 |

## 3. `5da90f14`（子仓）

提交说明：`fix(core): dict 结果按四态收紧 ok 契约，缺键/非真 bool 一律判 failed`

| 文件 | 归属线 | 说明 |
|---|---|---|
| `xlly_harness/core/session_manager.py` | 切片01 | 提交主题对应的实现改动 |
| `tests/test_session_manager.py` | 切片01 | 提交主题对应的测试 |
| `budget-baseline/PLAN.md` | 切片06 | 本线未参与；由切片06 预先 `git add`，被切片01 的裸提交带走 |

## 4. 「内容未丢未改」的核实方式

方法：逐个文件比较**工作树 blob 哈希**与**提交内 blob 哈希**
（`git hash-object <path>` 对 `git rev-parse <commit>:<path>`）。两者相等即字节完全一致，
比 `diff` 更直接，也不受行尾转换影响。命令在 `xlly-harness` 子仓执行，2026-11-10 记录时点：

| 提交 | 文件 | blob 哈希（两侧相等） |
|---|---|---|
| `6d649d4b` | `AGENTS.md` | `bc6f9e991f4901623e9cd64e6feb263f70350907` |
| `6d649d4b` | `scripts/orphan_audit.py` | `b8e7912dadde3d5dfd430ca76ba9c5dc941db23e` |
| `6d649d4b` | `tests/static_scan_guard_test.py` | `0744dc7ad2d5a0a8bfc4a0a6acbfab70def3d79c` |
| `5da90f14` | `xlly_harness/core/session_manager.py` | `12864f15509a62edec32d2f0be3cb7e358ace2ac` |
| `5da90f14` | `tests/test_session_manager.py` | `48fe4ec7dde870f0b08b662dd968ce02488262bc` |
| `5da90f14` | `budget-baseline/PLAN.md` | `db7482c0ed816c3bd7d3cccadbde9da019fabb28` |

说明：`budget-baseline/PLAN.md` 的哈希是**本对账记录时点**的值。随后本线按裸行号纪律
另有一笔只改引用写法的提交（§5），那笔是**有意变更**，不影响本节「内容未丢未改」的判定。

## 5. 随手收口：切片06 那两处裸行号

`budget-baseline/PLAN.md` 引用 `cli/tui_render_bind.py` 的两处裸行号，已按纪律改成
`文件::符号 (@<短提交>:行号)`：

- 正确锚点取自提交 `15e424ff`：`cli/tui_render_bind.py::contrast_at` 在该提交的第 244 行
  （`git show 15e424ff:xlly_harness/cli/tui_render_bind.py` 第 244 行内容为
  `def contrast_at(theme, role) -> float:`）。
- **没有**给该文件加 `<!-- allow-bare-lines -->` 豁免：这条线本轮正好有一笔
  「注释写 208、同提交实际在 244」的行号漂移记录，给已犯过漂移的线发豁免等于给复发上保险。
- 改绑后裸行号总数由 1395 回落到基线 1393，`scripts/check_docs.py --bare-lines` 退出码 0。

## 6. 以后固定动作

1. `git add <文件名>`（禁用 `git add -A`、`git add <目录>`、`git commit -a`）。
2. `git diff --cached --name-only` 核对文件集合；出现不属于本笔的文件就**不 commit**，
   等归属线提交或找负责人裁定。
3. `git commit -- <pathspec>` 一律不用（它重建索引，废掉选择性暂存）。
4. 提交一律裸 `git commit`；只本地提交，不 push、不改写历史、不删版本。

## 7. 附：本次收口期间又撞了一次（反方向）

2026-11-10 收口第一笔（`budget-baseline/PLAN.md` + `docs/README.md`）在 `git add` 之后、
`git commit` 之前被执行 `5996ee96`（切片06 的台账提交）带走。方向与 §2/§3 相反：
这次是**本笔被别人带走**，不是本笔带走别人。

- `5996ee96` 的实际文件：`budget-baseline/PLAN.md`、`docs/README.md`；
- 归属：这两个文件的内容都是本线这次收口（裸行号改绑 + 扫描范围说明），提交主题却属切片06；
- 核实（`git show 5996ee96:<path>`）：
  - `budget-baseline/PLAN.md` 中本线写入的
    `cli/tui_render_bind.py::contrast_at (@15e424ff:244)` 原样在库，未见删改；
  - `docs/README.md` 中本线写入的扫描范围三条原样在库，未见删改；
- 因此这一笔不需要另做补救，也不重新提交同样内容（内容已在库里）。

同一天还出现了更坏的变体：`8ed77e09`（同步线）把两个文件的暂存快照回退成**更早的中间态**。
两种情况要分开定性，不能笼统写成「丢内容」：

- `docs/README.md`：**不是丢内容**。`git show 8ed77e09 -- docs/README.md` 只有一个 hunk
  （`@@ -227,9 +227,6 @@`），删掉的 3 行正是本线自己加、刚在 `5996ee96` 入库的扫描范围说明。
  也就是说本线的改动被卷进别人的提交后又被回退，没有动到任何别的线的已提交内容。
- `budget-baseline/PLAN.md`：**这才是被倒退的那份**。`8ed77e09` 把它整份退回到
  `5da90f14` 的 blob，删掉了切片06 在 `5996ee96` 入库的三段内容（「拆分队列（2026-11-10
  纠正）」、`@f0b53d4a:70/:73` 等绑定写法、「撤条款 ≠ 收紧代码」），并把绑提交写法退回裸行号。

blob 相等证据（`xlly-harness` 子仓，2026-11-10 复核）：

```text
$ git rev-parse 5996ee96:budget-baseline/PLAN.md 8ed77e09:budget-baseline/PLAN.md 5da90f14:budget-baseline/PLAN.md
1900f96318a83efa14233a8bc50f681678fbd867
db7482c0ed816c3bd7d3cccadbde9da019fabb28
db7482c0ed816c3bd7d3cccadbde9da019fabb28
```

`8ed77e09` 与 `5da90f14` 字节相同、`5996ee96` 不同，说明它不是「有人按新内容又改了一遍」，
而是**整份退回旧快照**。内容在工作树里都还在，但**同一段文字在两个提交里被加了又删**，
这比单纯的归属混淆更难追。

处置口径是 **fix-forward**：历史不动、不 revert、不 amend，由本线在下一次正常提交里把
`docs/README.md` 覆盖回目标内容；`budget-baseline/PLAN.md` 属切片06，由该线按同一口径覆盖
（本线当前工作树里的版本已含切片06 的最新内容，提交时整份带上即可恢复）。

结论：`git diff --cached --name-only` 只能挡住「别人被本笔带走」；**挡不住「本笔被别人
带走」，也挡不住「本笔被别人覆盖」**——那取决于对方 `git add` 与 `git commit` 之间本线是否
刚好完成暂存。

还要补一句因果，否则下一个人会误以为「有人手动把文件改回去了」：那个「中间态 blob」
**就是共享索引里的旧快照**。机制已由渲染线的对照实验定位——`GIT_INDEX_FILE` 只在设置它的
那条命令内生效，**不跨 Shell 调用存活**；变量一丢，`git commit` 就落回共享索引
`.git/index`，而共享索引里躺着的往往是**更旧的一份**（本线重新 `git add` 之前的版本）。
所以 `8ed77e09` 提交的既不是 `HEAD~1`、也不是当前工作树，而是索引里那份过期快照；
这与「有人手工改回旧版」在提交里长得一样，只有 blob 比对能区分。

真正根治只有两条：并行期同一工作树**串行提交**，或每次提交用独立临时索引
（`GIT_INDEX_FILE`，且必须与 `commit` 写在**同一条命令**里）。后者要改固定动作，属规则变更，
本次不动，先记录事实。

## 8. 根仓 `de4e143`（冻结令之前完成）

根仓 `e:\xlly-portable` 这一笔在冻结令之前就已落地，同样只含本线文件：

```text
$ git -C e:\xlly-portable show --name-only --oneline de4e143
de4e143 fix(check_docs): 裸行号扫描明确排除整个日期工作区，基线补口径说明
docs/spec-ledger/bare-lines-baseline.json
scripts/check_docs.py
```

两个文件都是文档一致性线自己的改动（`check_docs.py` 的排除口径 + 由其
`--write-bare-baseline` 重写的基线文件），未夹带别线文件。

## 9. 本线待提交清单（fix-forward 三笔，等令牌）

`docs/README.md` 被 `8ed77e09` 回退后，需按 fix-forward 覆盖回目标内容；`budget-baseline/PLAN.md`
已划归切片06，不由本线提交。本线剩余三笔：

| 笔次 | 文件 | 说明 |
|---|---|---|
| ① | `docs/README.md` | fix-forward：把扫描范围那 3 行覆盖回目标内容 |
| ② | `scripts/gen_ai_docs.py` + `docs/ai/FACTS.md` | 生成器补「数字对应生成时点」，FACTS 由 `--write` 重生成 |
| ③ | `docs/evidence/commit-attribution-20261110.md` | 本对账文件，说明写「记录归属，不改写历史」 |

每笔执行顺序固定：`git add <文件名>` → `git diff --cached --name-only` 必须精确等于本笔清单
→ 裸 `git commit` → `git show --name-only` 复核。多一个文件就停下，等归属线或找负责人裁定。

## 10. `46c15fb2`（子仓）——文本对、字节不对的畸形节点

`46c15fb2` 改 9 个文件，其中 `xlly_harness/cli/tui_msgview.py` 的 blob 行尾与工作树不一致：
**单独 checkout 该节点，这个文件是 967 个 CRLF + 4 个裸 LF**（971 行、44139 字节）；
紧随其后的 `77b11d5c` 把这 4 行改回 CRLF（971/971、44143 字节），两笔只差 4 字节。

取证在子仓执行（`git rev-parse --show-toplevel` → `C:/xlly/xlly-portable/xlly-harness`），
读数取自 `git show <rev>:<path>` 的字节：

```text
46c15fb2 crlf=967 lf=971 bare=4 bytes=44139
77b11d5c crlf=971 lf=971 bare=0 bytes=44143
289f7141 crlf=971 lf=971 bare=0 bytes=44143
worktree crlf=1104 lf=1104 bare=0 bytes=50485   ← 当前未提交态，勿引用
```

- `46c15fb2^` = `2547d953`（本文件上一笔）；`77b11d5c` 只改这一个文件。
- 成因：hunk 级提交的改动块由脚本合成 blob，合成时按文本模式往返，4 行 CRLF 被归一成 LF，
  其余 967 行原样保留；行数、文本 diff 都不报错，只有按字节数 CRLF 才看得出来。
- 修复：`77b11d5c` 一笔 fix-forward，不改写历史。对应根仓 `AGENTS.md` 提交纪律第 9 条。

## 11. `cee03a7` 的取证缺口与私有索引窗口

### 11.1 根仓那笔的完整调用原文

根仓 `cee03a7`（`AGENTS.md` 第 9 条那笔）的调用原文如下，未做删改。`[y/N]` 由
`printf "y\n" |` 回答；stdout **未重定向**，全部交给 PowerShell 捕获：

```text
& 'C:\Program Files\Git\usr\bin\sh.exe' -c 'IDX="$(git rev-parse --absolute-git-dir)/xlly-idx-agents.tmp"; rm -f "$IDX"; GIT_INDEX_FILE="$IDX" git read-tree HEAD; GIT_INDEX_FILE="$IDX" git add -- AGENTS.md; echo "=== 提交前清单（私有索引 git diff --cached --name-only）==="; GIT_INDEX_FILE="$IDX" git diff --cached --name-only; echo "=== commit.sh 开始 ==="; printf "y\n" | GIT_INDEX_FILE="$IDX" /usr/bin/sh scripts/commit.sh -F "C:/Users/<user>/AppData/Local/Temp/xlly-agents-msg.txt" --expect AGENTS.md; echo "RC=$?"'
```

实际回收到的只有五行，且首尾都被削掉：

```text
AGENTS.md
暂存文件 1 个：
  AGENTS.md                                      hunk=3  （2026-11-10 实测：`sh scripts/commit.sh` 因内层 `sh` 不在 PATH 而 rc=127，脚本未执行、
[specs-guard] blame 兜底：未触发（本次无待兜底 hunk）
[ok] specs 归属守卫：工作树暂存区 无 `.trae/specs` hunk
Command failed with exit code 1
```

缺失的是：两条 `=== … ===` 分隔行、`确认执行裸 git commit（不带 pathspec）？[y/N]`、
`[<branch> <sha>]` 摘要行、`[ok] 提交后断言通过`、`RC=…`。提交本身已发生
（`cee03a7` 只含 `AGENTS.md`，7+/1-），后置断言没有留下可读结论。

判定实验：同一结构的最小命令，不含 `commit.sh`。变体 1 直接捕获：

```text
& 'C:\Program Files\Git\usr\bin\sh.exe' -c 'echo "=== 变体1 直接捕获（无重定向，与原命令同构）==="; printf "y\n" | /usr/bin/sh -c "printf \"确认执行？[y/N]\n\"; read -r a; echo got=\$a"; echo "RC=$?"'
→ 零输出，Command failed with exit code 1
```

变体 2 同一命令重定向到文件：

```text
（命令同上，末尾加 > "…/pscap2.log" 2>&1）
EXIT=0
=== 变体2 同一命令重定向到文件 ===
确认执行？[y/N]
got=y
RC=0
```

结论：**丢失发生在 PowerShell 的 native stdout 捕获层，不是 `commit.sh` 把 stdout 交出去**。
`rc=1` 是该层给出的退出码，不在脚本的 `{0,2,3,4,5}` 语义里。入口侧由脚本线另修；本线固定动作是
**提交命令一律 `> 日志 2>&1`，再读日志**，不让 PowerShell 直接捕获。

reflog 只作时间线线索，**不作归属证据**：并发提交会顶掉 `HEAD@{0}`。归属只认
`git show --name-only <sha>` 与 blob 比对。

### 11.2 私有索引的窗口：commit 与逐路径 restore 必须紧邻

私有索引提交成功那一刻，共享索引里 `AGENTS.md` 仍指旧 blob（`0769929`），新 HEAD 已是
`2c81a61`。从「提交完成」到「`git restore --staged -- AGENTS.md`」之间，共享索引停在旧树：

- 这窗口里任何邻居的裸 `git commit` 都会把旧 blob 一起带走，形状与 `8ed77e09` 相同
  （内容倒退、文件数只多不少）；
- 事后 `git restore --staged` 读的是**被顶过的 HEAD**，会把那一格重写成倒退后的版本，
  不能自救，只能再补一笔 fix-forward。

这次没出事，是两个条件同时成立：窗口里没有邻居提交；随后 `git restore --staged -- AGENTS.md`
从当时的 HEAD 重写了那一格。两个条件都不是纪律，只是运气。

固定动作：**`git commit` 与 `git restore --staged -- <本笔路径>` 写在同一条 shell 命令里**
（`… git commit … && git restore --staged -- <本笔路径>`），中间不插任何命令、不换终端、
不先跑 `git status` / `git log` 之类的核对。做不到同一条命令时，下一条命令必须就是 restore。

