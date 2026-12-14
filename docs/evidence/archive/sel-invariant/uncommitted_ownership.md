# 改动归属溯源：`tui_widgets.py` / `tui_frame.py`

- 溯源时间：2026-11-10（Asia/Shanghai）
- 目的：本线（R136.99 选中态不变量）的改动是**被别人提交带走**的。
  不留账，三个月后 `git blame` 只能看到别人的 commit，说不清某一行是谁、
  为什么加。本文逐文件记录：被哪个 commit 带走、带走前后 sha16、
  内容未被二次修改的判定依据。
- 结论先行：两文件的 hunk 均由 **`3b6c852`** 带走，不是 `d4b1880`。
  `d4b1880` 是 `tui_widgets.py` 的**创建**提交。此前「`tui_widgets.py`
  被 `d4b1880` 带走」的说法是把「文件首次出现」误当成「本线 hunk 随该提交
  入库」，**已更正**；两者不矛盾，是两个不同事件。
- 第二次带走（2026-11-10 第五阶段）：`f4a8670`（颜色接线默认回 0）又带走了本线
  `analyze.py` 与测试的改动，见第 6 节。这是同一模式第二次发生，方法不变。
- 归属约定：**本线 hunk 的意图以本记录为准**；同一提交里他人的 hunk
  见第 3 节，不得混为一谈。

## 1. 逐文件溯源

### 1.1 `xlly_harness/cli/tui_widgets.py`

| 项 | 值 |
|---|---|
| 创建提交 | `d4b1880`（新增 637 行；提交说明「R136.89 …」） |
| 本线 hunk 的带走提交 | `3b6c852`（numstat `+17 -6`） |
| 带走前 sha16（`d4b1880:` 路径内容） | `28bc5d5d333f5de6` |
| 带走后 sha16（`3b6c852:` 路径内容） | `890cba9a1627cbfb` |
| 当前工作树 sha16 | `890cba9a1627cbfb`（一致） |

**内容未被修改的判定依据**（三条同时成立）：

1. `git diff 3b6c852 -- xlly_harness/cli/tui_widgets.py` 输出为空——
   自带走以来没有任何后续改动；
2. 当前文件 sha16 == `3b6c852` 内该路径的 blob sha16（上表）；
3. `git status --porcelain` 对该路径无输出（无暂存 / 未暂存改动）。

**提交说明自证**：`3b6c852` 的 message 含
「Button/List/Dialog 选中态只改背景（并行线 R136.99 同文件改动一并带入）」，
即提交人明确声明把本线 hunk 一并带入，不是本线自行提交。

### 1.2 `xlly_harness/cli/tui_frame.py`

| 项 | 值 |
|---|---|
| 本线 hunk 的带走提交 | `3b6c852`（numstat `+23 -5`） |
| 带走前 sha16（`3b6c852~1:` 路径内容） | `2bde12a8f827b041` |
| 带走后 sha16（`3b6c852:` 路径内容） | `f36c560f6530db92` |
| 当前工作树 sha16 | `f36c560f6530db92`（一致） |

**内容未被修改的判定依据**：同上三条——`git diff 3b6c852 -- <该路径>`
为空、sha16 与提交内 blob 一致、`git status` 无该路径。

⚠ 该提交的 `+23 -5` **不全是本线的**：本线只改了 288–296 的注释，
其余是「渲染接线」线的 `_bind` 接线；逐 hunk 边界见第 2、3 节。

## 2. 本会话 hunk 清单（只认领这些）

### `tui_widgets.py`

| 当前行区间 | 意图 |
|---|---|
| 42 | 新增 `from .tui_roles import focus as _focus`，为三处选中态提供统一出口 |
| 259–260 | Button 按下态：`fg.on_sel` + bold + `bg.sel` → `_focus(self._paint(..., "fg"))`，**只叠底、不改前景** |
| 406–407 | List 选中行：同上，前景与非选中行同一表达式 `"fg"` |
| 501–502 | Dialog 按钮选中态：同上；用 `role=role` 保留语义角色 |
| 504 | Dialog 非选中分支：`"fg"` → `self.button_fg`，与选中分支同源 |

⚠ 依赖关系：501–502 / 504 依赖**他人**在同一文件新增的 `button_fg` 参数
（430–431、440–443）。若该参数被撤销，本线 3 行需回退为 `"fg"`，语义不变。

### `tui_frame.py`

| 当前行区间 | 意图 |
|---|---|
| 288–296 | **仅注释**：`_SEL_TC_DARK` 上方说明改为「候选不预设优先级，按带内最差前景对比度取最大，同分才靠前」；深橙行注明「曾要求优先，现仅作候选」。**无逻辑改动** |

## 3. 他人 hunk（本会话不认领）

- `tui_widgets.py`：430–431（`Dialog.__init__` 新增 `width` / `button_fg`）、
  440–443（`force_width` / `button_fg` 赋值）、447–448（`_width` 强制宽度）、
  499（`role = self.tokens.get(self.button_fg) or "fg"`）。
- `tui_frame.py`：15（`import tui_render_bind as _bind`）、320–323（high-contrast
  候选复用 dark 一套）、331–340（未登记主题按明暗回退，防 KeyError）、
  744–746（帧入口 `_bind.bind_theme` 接线）。

## 4. 第三条线 / 重复提交核查

- `git log --all --oneline -- xlly_harness/cli/tui_widgets.py` 只返回两个提交：
  `3b6c852`（带走）与 `d4b1880`（创建）。**没有第三条线在同一文件重复提交。**
- `git log --all --oneline -- xlly_harness/cli/tui_frame.py` 中 `3b6c852`
  为最后一次改动；其后无提交。
- 因此「`3b6c852` 含 4 个代码文件（含 `tui_widgets`）」与「`tui_widgets.py`
  曾由 `d4b1880` 出现」两句话可以同时为真：前者说 hunk 归属，后者说文件来源。

## 5. 复算命令（在 `xlly-harness` 下）

```powershell
git show --stat --oneline 3b6c852
git show --numstat --format="%h %s" 3b6c852
git log --all --oneline -- xlly_harness/cli/tui_widgets.py
git diff --stat 3b6c852 -- xlly_harness/cli/tui_widgets.py xlly_harness/cli/tui_frame.py
Get-FileHash -Algorithm SHA256 xlly_harness\cli\tui_widgets.py, xlly_harness\cli\tui_frame.py
```

> sha16 = SHA-256 十六进制前 16 位（项目报告哈希口径）；`git show <c>:<path>`
> 的字节流可直接复算。

## 6. 第二次带走：`f4a8670`（2026-11-10 09:26:07）

第五阶段的 `analyze.py` 重写（双路径并列 + C1–C5 约束）与测试改口径，被
`feat(tui): 颜色接线默认回 0，开关拆成 COLOR/GEOM 两半` 一并提交。提交说明
只讲颜色开关，**没有声明带入本线改动**——这比第一次更需要留账。

### 6.1 `outputs/sel-invariant/analyze.py`

| 项 | 值 |
|---|---|
| 带走提交 | `f4a8670`（numstat `+304 -140`） |
| 带走前 sha16（`f4a8670^:` 路径内容） | `7183d2225c98e69c` |
| 带走后 sha16（`f4a8670:` 路径内容） | `b432ac255453547b` |
| 当前工作树 sha16 | `b432ac255453547b`（一致） |

### 6.2 `tests/tui_selection_invariant_test.py`

| 项 | 值 |
|---|---|
| 带走提交 | `f4a8670`（numstat `+43 -34`） |
| 带走前 sha16（`f4a8670^:` 路径内容） | `5ab646bd50b00a90` |
| 带走后 sha16（`f4a8670:` 路径内容） | `03711852b1a27c14` |
| 当前工作树 sha16 | `03711852b1a27c14`（一致） |

### 6.3 内容未被修改的判定依据（三条同时成立）

1. `git diff f4a8670 -- <path>` 输出为空——自带走以来没有任何后续改动；
2. 当前工作树 sha16 == `f4a8670` 内该路径的 blob sha16（上表）；
3. `git status --porcelain` 对该路径无输出。

### 6.4 本线仍自行提交的产物

`report.md` / `stats.json` 是带走后重新生成的，仍显示为 `M`，由本线单独提交；
不得因此把 `analyze.py` / 测试的归属也算到本线头上。

### 6.5 复算命令

```powershell
git diff --stat f4a8670 -- outputs/sel-invariant/analyze.py tests/tui_selection_invariant_test.py
git show f4a8670 --numstat --format="%h %ci %s"
```

> 判定口径与第 1 节完全一致，不因第二次发生而改方法。
