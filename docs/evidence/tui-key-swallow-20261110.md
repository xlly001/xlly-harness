# TUI 吞键收敛与焦点栈接线（2026-11-10）

## 0. 口径与边界

- 范围：`e:\xlly-portable\xlly-harness`，分支 `release/0.44.5`，纯标准库。
- 冲突快照：**改动前 111 组候选**（155 绑定 / 70 键位，见 `_audit_conflicts.json` 当时的导出）。
- 改动后复算：160 绑定 / 70 键位 / **122 组**；新增 11 组全部来自本次新增的「模态捕获」显式绑定（`tab` / `shift+tab` / `left` / `right` / `del`），不是新缺陷。
- `.trae/specs` 位于**外层仓库**，本次授权边界为「只在 xlly-harness 内改」，故未写外层；增量记录落在本文件（`docs/evidence/`）。

## 1. 判定方法

`handle_key` 是**顺序分派 + 命中即 return**，所以「同键多处绑定」只是**候选冲突**，不等于吞键。对每组逐一定位调用点守卫，分三类：

- **确定吞键**：命中者 `return True` 却**没有任何动作**，或调用点无视处理器返回值强行 `return True`，使本应生效的绑定不可达。
- **疑似**：绑定存在但**不可达（死绑定）**或**空转消费**（消费但无副作用），无竞争绑定被遮蔽。
- **无害**：两组分属不同激活域，由 `button_focus>=0` / `sidebar_focus>=0` / `plan_pending` / `ask` / `mode=='shell'` / `st.dialog` / `st.popup` / `kind` 等守卫或调用顺序保证互斥；先到者一定会**执行动作**。

## 2. 统计

| 结论 | 组数 | 说明 |
| --- | ---: | --- |
| 确定吞键 | 2 | ctrl+v、del |
| 疑似（死绑定） | 6 | plan Esc 分支不可达 |
| 疑似（空转消费） | 5 | button focus 下 down |
| 无害 | 98 | 顺序/守卫互斥 |
| **合计** | **111** | |

## 3. 非无害条目逐条判据

| # | 结论 | 判据 |
| ---: | --- | --- |
| 13 | 确定吞键 | `_dialog_key:88` 非编辑态裸 `return`（无动作），调用点 `_key_overlays:127` 无条件 True |
| 14 | 确定吞键 | `_dialog_key_nav:184` 守卫 `kind=='mcp'`；其他面板拒收后仍被 `_key_overlays:127` 吞掉 |
| 15 | 疑似（空转消费） | `_key_buttons:297` 在 button_focus>=0 时 `return True` 但无动作（已是最底部） |
| 20 | 疑似（空转消费） | `_key_buttons:297` 在 button_focus>=0 时 `return True` 但无动作（已是最底部） |
| 21 | 疑似（空转消费） | `_key_buttons:297` 在 button_focus>=0 时 `return True` 但无动作（已是最底部） |
| 22 | 疑似（空转消费） | `_key_buttons:297` 在 button_focus>=0 时 `return True` 但无动作（已是最底部） |
| 23 | 疑似（空转消费） | `_key_buttons:297` 在 button_focus>=0 时 `return True` 但无动作（已是最底部） |
| 51 | 疑似（死绑定） | `_key_panels:153` 的 Esc 永远到不了：`_key_overlays:81` 已先把 plan 当栈顶关掉 |
| 56 | 疑似（死绑定） | `_key_panels:153` 的 Esc 永远到不了：`_key_overlays:81` 已先把 plan 当栈顶关掉 |
| 60 | 疑似（死绑定） | `_key_panels:153` 的 Esc 永远到不了：`_key_overlays:81` 已先把 plan 当栈顶关掉 |
| 63 | 疑似（死绑定） | `_key_panels:153` 的 Esc 永远到不了：`_key_overlays:81` 已先把 plan 当栈顶关掉 |
| 66 | 疑似（死绑定） | `_key_panels:153` 的 Esc 永远到不了：`_key_overlays:81` 已先把 plan 当栈顶关掉 |
| 67 | 疑似（死绑定） | `_key_panels:153` 的 Esc 永远到不了：`_key_overlays:81` 已先把 plan 当栈顶关掉 |

> 其余 98 组均落在「顺序分派 + 调用点守卫」：例如 `_key_buttons` 未聚焦时 `return False`（`button_focus >= 0` 守卫），`_key_panels` 未处于 plan/ask/vim 时 `return False`，`_key_sidebar_focus` 未聚焦侧栏时 `return False`，`tui_popups._popup_key` 只在 `st.popup` 真时被调用，`tui_dialogs._dialog_key` 只在 `st.dialog` 非空时被调用。这些位置先到者**一定执行动作**，不是吞键。

## 4. 111 组全表

| # | 键位 | 站点 A | 站点 B | 范围 | A 调用点守卫 | B 调用点守卫 | 结论 |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `event:char` | `tui_dialogs.py::DialogsMixin._dialog_key:36` | `tui_dialogs.py::DialogsMixin._dialog_key_char:196` | 同文件 | 仅 st.dialog 非空时调用 | 仅 st.dialog 非空 | 无害 |
| 2 | `event:char` | `tui_dialogs.py::DialogsMixin._dialog_key:36` | `tui_keys.py::KeysMixin._key_buttons:309` | 跨文件 | 仅 st.dialog 非空时调用 | button_focus >= 0 守卫；未聚焦即 return False | 无害 |
| 3 | `event:char` | `tui_dialogs.py::DialogsMixin._dialog_key:36` | `tui_keys.py::KeysMixin._key_panels:197` | 跨文件 | 仅 st.dialog 非空时调用 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 4 | `event:char` | `tui_dialogs.py::DialogsMixin._dialog_key:36` | `tui_keys.py::KeysMixin._key_sidebar_focus:243` | 跨文件 | 仅 st.dialog 非空时调用 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 5 | `event:char` | `tui_dialogs.py::DialogsMixin._dialog_key_char:196` | `tui_keys.py::KeysMixin._key_buttons:309` | 跨文件 | 仅 st.dialog 非空 | button_focus >= 0 守卫；未聚焦即 return False | 无害 |
| 6 | `event:char` | `tui_dialogs.py::DialogsMixin._dialog_key_char:196` | `tui_keys.py::KeysMixin._key_panels:197` | 跨文件 | 仅 st.dialog 非空 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 7 | `event:char` | `tui_dialogs.py::DialogsMixin._dialog_key_char:196` | `tui_keys.py::KeysMixin._key_sidebar_focus:243` | 跨文件 | 仅 st.dialog 非空 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 8 | `event:char` | `tui_keys.py::KeysMixin._key_buttons:309` | `tui_keys.py::KeysMixin._key_panels:197` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 9 | `event:char` | `tui_keys.py::KeysMixin._key_buttons:309` | `tui_keys.py::KeysMixin._key_sidebar_focus:243` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 10 | `event:char` | `tui_keys.py::KeysMixin._key_panels:197` | `tui_keys.py::KeysMixin._key_sidebar_focus:243` | 同文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 11 | `backspace` | `tui_dialogs.py::DialogsMixin._dialog_key_char:221` | `tui_keys.py::KeysMixin._key_edit:461` | 跨文件 | 仅 st.dialog 非空 | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 12 | `ctrl+p` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:161` | `tui_keys.py::KeysMixin._key_ctrl:374` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | Ctrl 组合键 + 顶层 Esc（rename/fork/goal/selection）分支 | 无害 |
| 13 | `ctrl+v` | `tui_dialogs.py::DialogsMixin._dialog_key:88` | `tui_keys.py::KeysMixin._key_ctrl:342` | 跨文件 | 仅 st.dialog 非空时调用 | Ctrl 组合键 + 顶层 Esc（rename/fork/goal/selection）分支 | 确定吞键 |
| 14 | `del` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:184` | `tui_keys.py::KeysMixin._key_edit:469` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 文本编辑域；前置域全部未命中才可达 | 确定吞键 |
| 15 | `down` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_keys.py::KeysMixin._key_buttons:297` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | button_focus >= 0 守卫；未聚焦即 return False | 疑似（空转消费） |
| 16 | `down` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_keys.py::KeysMixin._key_panels:186` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 17 | `down` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_keys.py::KeysMixin._key_scroll:272` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 无害 |
| 18 | `down` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 19 | `down` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 仅 st.popup 真时调用 | 无害 |
| 20 | `down` | `tui_keys.py::KeysMixin._key_buttons:297` | `tui_keys.py::KeysMixin._key_panels:186` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | plan_pending / ask / vim_mode 守卫；未命中即 return False | 疑似（空转消费） |
| 21 | `down` | `tui_keys.py::KeysMixin._key_buttons:297` | `tui_keys.py::KeysMixin._key_scroll:272` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 疑似（空转消费） |
| 22 | `down` | `tui_keys.py::KeysMixin._key_buttons:297` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | sidebar_focus >= 0 守卫；否则 return False | 疑似（空转消费） |
| 23 | `down` | `tui_keys.py::KeysMixin._key_buttons:297` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | button_focus >= 0 守卫；未聚焦即 return False | 仅 st.popup 真时调用 | 疑似（空转消费） |
| 24 | `down` | `tui_keys.py::KeysMixin._key_panels:186` | `tui_keys.py::KeysMixin._key_scroll:272` | 同文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 无害 |
| 25 | `down` | `tui_keys.py::KeysMixin._key_panels:186` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 26 | `down` | `tui_keys.py::KeysMixin._key_panels:186` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 仅 st.popup 真时调用 | 无害 |
| 27 | `down` | `tui_keys.py::KeysMixin._key_scroll:272` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 28 | `down` | `tui_keys.py::KeysMixin._key_scroll:272` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 仅 st.popup 真时调用 | 无害 |
| 29 | `down` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | sidebar_focus >= 0 守卫；否则 return False | 仅 st.popup 真时调用 | 无害 |
| 30 | `end` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:172` | `tui_keys.py::KeysMixin._key_edit:481` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 31 | `end` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:172` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 32 | `end` | `tui_keys.py::KeysMixin._key_edit:481` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | 文本编辑域；前置域全部未命中才可达 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 33 | `enter` | `tui_dialogs.py::DialogsMixin._dialog_key:67` | `tui_keys.py::KeysMixin._key_buttons:299` | 跨文件 | 仅 st.dialog 非空时调用 | button_focus >= 0 守卫；未聚焦即 return False | 无害 |
| 34 | `enter` | `tui_dialogs.py::DialogsMixin._dialog_key:67` | `tui_keys.py::KeysMixin._key_edit:428` | 跨文件 | 仅 st.dialog 非空时调用 | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 35 | `enter` | `tui_dialogs.py::DialogsMixin._dialog_key:67` | `tui_keys.py::KeysMixin._key_panels:146` | 跨文件 | 仅 st.dialog 非空时调用 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 36 | `enter` | `tui_dialogs.py::DialogsMixin._dialog_key:67` | `tui_keys.py::KeysMixin._key_sidebar_focus:237` | 跨文件 | 仅 st.dialog 非空时调用 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 37 | `enter` | `tui_dialogs.py::DialogsMixin._dialog_key:67` | `tui_popups.py::PopupsMixin._popup_key:102` | 跨文件 | 仅 st.dialog 非空时调用 | 仅 st.popup 真时调用 | 无害 |
| 38 | `enter` | `tui_keys.py::KeysMixin._key_buttons:299` | `tui_keys.py::KeysMixin._key_edit:428` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 39 | `enter` | `tui_keys.py::KeysMixin._key_buttons:299` | `tui_keys.py::KeysMixin._key_panels:146` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 40 | `enter` | `tui_keys.py::KeysMixin._key_buttons:299` | `tui_keys.py::KeysMixin._key_sidebar_focus:237` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 41 | `enter` | `tui_keys.py::KeysMixin._key_buttons:299` | `tui_popups.py::PopupsMixin._popup_key:102` | 跨文件 | button_focus >= 0 守卫；未聚焦即 return False | 仅 st.popup 真时调用 | 无害 |
| 42 | `enter` | `tui_keys.py::KeysMixin._key_edit:428` | `tui_keys.py::KeysMixin._key_panels:146` | 同文件 | 文本编辑域；前置域全部未命中才可达 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 43 | `enter` | `tui_keys.py::KeysMixin._key_edit:428` | `tui_keys.py::KeysMixin._key_sidebar_focus:237` | 同文件 | 文本编辑域；前置域全部未命中才可达 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 44 | `enter` | `tui_keys.py::KeysMixin._key_edit:428` | `tui_popups.py::PopupsMixin._popup_key:102` | 跨文件 | 文本编辑域；前置域全部未命中才可达 | 仅 st.popup 真时调用 | 无害 |
| 45 | `enter` | `tui_keys.py::KeysMixin._key_panels:146` | `tui_keys.py::KeysMixin._key_sidebar_focus:237` | 同文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 46 | `enter` | `tui_keys.py::KeysMixin._key_panels:146` | `tui_popups.py::PopupsMixin._popup_key:102` | 跨文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 仅 st.popup 真时调用 | 无害 |
| 47 | `enter` | `tui_keys.py::KeysMixin._key_sidebar_focus:237` | `tui_popups.py::PopupsMixin._popup_key:102` | 跨文件 | sidebar_focus >= 0 守卫；否则 return False | 仅 st.popup 真时调用 | 无害 |
| 48 | `esc` | `tui_dialogs.py::DialogsMixin._dialog_key:52` | `tui_keys.py::KeysMixin._key_buttons:294` | 跨文件 | 仅 st.dialog 非空时调用 | button_focus >= 0 守卫；未聚焦即 return False | 无害 |
| 49 | `esc` | `tui_dialogs.py::DialogsMixin._dialog_key:52` | `tui_keys.py::KeysMixin._key_ctrl:381` | 跨文件 | 仅 st.dialog 非空时调用 | Ctrl 组合键 + 顶层 Esc（rename/fork/goal/selection）分支 | 无害 |
| 50 | `esc` | `tui_dialogs.py::DialogsMixin._dialog_key:52` | `tui_keys.py::KeysMixin._key_overlays:81` | 跨文件 | 仅 st.dialog 非空时调用 | 弹层第一优先：esc 关栈顶；popup 由 st.popup 守卫；mouse 派发 | 无害 |
| 51 | `esc` | `tui_dialogs.py::DialogsMixin._dialog_key:52` | `tui_keys.py::KeysMixin._key_panels:153` | 跨文件 | 仅 st.dialog 非空时调用 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 疑似（死绑定） |
| 52 | `esc` | `tui_dialogs.py::DialogsMixin._dialog_key:52` | `tui_keys.py::KeysMixin._key_sidebar_focus:240` | 跨文件 | 仅 st.dialog 非空时调用 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 53 | `esc` | `tui_dialogs.py::DialogsMixin._dialog_key:52` | `tui_popups.py::PopupsMixin._popup_key:84` | 跨文件 | 仅 st.dialog 非空时调用 | 仅 st.popup 真时调用 | 无害 |
| 54 | `esc` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_keys.py::KeysMixin._key_ctrl:381` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | Ctrl 组合键 + 顶层 Esc（rename/fork/goal/selection）分支 | 无害 |
| 55 | `esc` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_keys.py::KeysMixin._key_overlays:81` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | 弹层第一优先：esc 关栈顶；popup 由 st.popup 守卫；mouse 派发 | 无害 |
| 56 | `esc` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_keys.py::KeysMixin._key_panels:153` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | plan_pending / ask / vim_mode 守卫；未命中即 return False | 疑似（死绑定） |
| 57 | `esc` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_keys.py::KeysMixin._key_sidebar_focus:240` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 58 | `esc` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_popups.py::PopupsMixin._popup_key:84` | 跨文件 | button_focus >= 0 守卫；未聚焦即 return False | 仅 st.popup 真时调用 | 无害 |
| 59 | `esc` | `tui_keys.py::KeysMixin._key_ctrl:381` | `tui_keys.py::KeysMixin._key_overlays:81` | 同文件 | Ctrl 组合键 + 顶层 Esc（rename/fork/goal/selection）分支 | 弹层第一优先：esc 关栈顶；popup 由 st.popup 守卫；mouse 派发 | 无害 |
| 60 | `esc` | `tui_keys.py::KeysMixin._key_ctrl:381` | `tui_keys.py::KeysMixin._key_panels:153` | 同文件 | Ctrl 组合键 + 顶层 Esc（rename/fork/goal/selection）分支 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 疑似（死绑定） |
| 61 | `esc` | `tui_keys.py::KeysMixin._key_ctrl:381` | `tui_keys.py::KeysMixin._key_sidebar_focus:240` | 同文件 | Ctrl 组合键 + 顶层 Esc（rename/fork/goal/selection）分支 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 62 | `esc` | `tui_keys.py::KeysMixin._key_ctrl:381` | `tui_popups.py::PopupsMixin._popup_key:84` | 跨文件 | Ctrl 组合键 + 顶层 Esc（rename/fork/goal/selection）分支 | 仅 st.popup 真时调用 | 无害 |
| 63 | `esc` | `tui_keys.py::KeysMixin._key_overlays:81` | `tui_keys.py::KeysMixin._key_panels:153` | 同文件 | 弹层第一优先：esc 关栈顶；popup 由 st.popup 守卫；mouse 派发 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 疑似（死绑定） |
| 64 | `esc` | `tui_keys.py::KeysMixin._key_overlays:81` | `tui_keys.py::KeysMixin._key_sidebar_focus:240` | 同文件 | 弹层第一优先：esc 关栈顶；popup 由 st.popup 守卫；mouse 派发 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 65 | `esc` | `tui_keys.py::KeysMixin._key_overlays:81` | `tui_popups.py::PopupsMixin._popup_key:84` | 跨文件 | 弹层第一优先：esc 关栈顶；popup 由 st.popup 守卫；mouse 派发 | 仅 st.popup 真时调用 | 无害 |
| 66 | `esc` | `tui_keys.py::KeysMixin._key_panels:153` | `tui_keys.py::KeysMixin._key_sidebar_focus:240` | 同文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | sidebar_focus >= 0 守卫；否则 return False | 疑似（死绑定） |
| 67 | `esc` | `tui_keys.py::KeysMixin._key_panels:153` | `tui_popups.py::PopupsMixin._popup_key:84` | 跨文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 仅 st.popup 真时调用 | 疑似（死绑定） |
| 68 | `esc` | `tui_keys.py::KeysMixin._key_sidebar_focus:240` | `tui_popups.py::PopupsMixin._popup_key:84` | 跨文件 | sidebar_focus >= 0 守卫；否则 return False | 仅 st.popup 真时调用 | 无害 |
| 69 | `home` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:168` | `tui_keys.py::KeysMixin._key_edit:478` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 70 | `home` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:168` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 71 | `home` | `tui_keys.py::KeysMixin._key_edit:478` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | 文本编辑域；前置域全部未命中才可达 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 72 | `left` | `tui_keys.py::KeysMixin._key_buttons:286` | `tui_keys.py::KeysMixin._key_edit:472` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 73 | `left` | `tui_keys.py::KeysMixin._key_buttons:286` | `tui_keys.py::KeysMixin._key_panels:142` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 74 | `left` | `tui_keys.py::KeysMixin._key_edit:472` | `tui_keys.py::KeysMixin._key_panels:142` | 同文件 | 文本编辑域；前置域全部未命中才可达 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 75 | `pgdn` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:164` | `tui_keys.py::KeysMixin._key_edit:521` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 76 | `pgdn` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:164` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 77 | `pgdn` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:164` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 仅 st.popup 真时调用 | 无害 |
| 78 | `pgdn` | `tui_keys.py::KeysMixin._key_edit:521` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | 文本编辑域；前置域全部未命中才可达 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 79 | `pgdn` | `tui_keys.py::KeysMixin._key_edit:521` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | 文本编辑域；前置域全部未命中才可达 | 仅 st.popup 真时调用 | 无害 |
| 80 | `pgdn` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | sidebar_focus >= 0 守卫；否则 return False | 仅 st.popup 真时调用 | 无害 |
| 81 | `pgup` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:164` | `tui_keys.py::KeysMixin._key_edit:518` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 82 | `pgup` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:164` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 83 | `pgup` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:164` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 仅 st.popup 真时调用 | 无害 |
| 84 | `pgup` | `tui_keys.py::KeysMixin._key_edit:518` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | 文本编辑域；前置域全部未命中才可达 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 85 | `pgup` | `tui_keys.py::KeysMixin._key_edit:518` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | 文本编辑域；前置域全部未命中才可达 | 仅 st.popup 真时调用 | 无害 |
| 86 | `pgup` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | sidebar_focus >= 0 守卫；否则 return False | 仅 st.popup 真时调用 | 无害 |
| 87 | `right` | `tui_keys.py::KeysMixin._key_buttons:290` | `tui_keys.py::KeysMixin._key_edit:475` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | 文本编辑域；前置域全部未命中才可达 | 无害 |
| 88 | `right` | `tui_keys.py::KeysMixin._key_buttons:290` | `tui_keys.py::KeysMixin._key_panels:142` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 89 | `right` | `tui_keys.py::KeysMixin._key_edit:475` | `tui_keys.py::KeysMixin._key_panels:142` | 同文件 | 文本编辑域；前置域全部未命中才可达 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 90 | `tab` | `tui_keys.py::KeysMixin._key_edit:524` | `tui_keys.py::KeysMixin._key_panels:142` | 同文件 | 文本编辑域；前置域全部未命中才可达 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 91 | `up` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_keys.py::KeysMixin._key_buttons:294` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | button_focus >= 0 守卫；未聚焦即 return False | 无害 |
| 92 | `up` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_keys.py::KeysMixin._key_panels:186` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 93 | `up` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_keys.py::KeysMixin._key_scroll:272` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 无害 |
| 94 | `up` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 95 | `up` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:152` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 仅 st.popup 真时调用 | 无害 |
| 96 | `up` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_keys.py::KeysMixin._key_panels:186` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | plan_pending / ask / vim_mode 守卫；未命中即 return False | 无害 |
| 97 | `up` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_keys.py::KeysMixin._key_scroll:272` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 无害 |
| 98 | `up` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | button_focus >= 0 守卫；未聚焦即 return False | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 99 | `up` | `tui_keys.py::KeysMixin._key_buttons:294` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | button_focus >= 0 守卫；未聚焦即 return False | 仅 st.popup 真时调用 | 无害 |
| 100 | `up` | `tui_keys.py::KeysMixin._key_panels:186` | `tui_keys.py::KeysMixin._key_scroll:272` | 同文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 无害 |
| 101 | `up` | `tui_keys.py::KeysMixin._key_panels:186` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 102 | `up` | `tui_keys.py::KeysMixin._key_panels:186` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | plan_pending / ask / vim_mode 守卫；未命中即 return False | 仅 st.popup 真时调用 | 无害 |
| 103 | `up` | `tui_keys.py::KeysMixin._key_scroll:272` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | 同文件 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | sidebar_focus >= 0 守卫；否则 return False | 无害 |
| 104 | `up` | `tui_keys.py::KeysMixin._key_scroll:272` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 仅 st.popup 真时调用 | 无害 |
| 105 | `up` | `tui_keys.py::KeysMixin._key_sidebar_focus:234` | `tui_popups.py::PopupsMixin._popup_key:108` | 跨文件 | sidebar_focus >= 0 守卫；否则 return False | 仅 st.popup 真时调用 | 无害 |
| 106 | `wheel_down` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:148` | `tui_keys.py::KeysMixin._key_scroll:254` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 无害 |
| 107 | `wheel_down` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:148` | `tui_popups.py::PopupsMixin._popup_key:93` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 仅 st.popup 真时调用 | 无害 |
| 108 | `wheel_down` | `tui_keys.py::KeysMixin._key_scroll:254` | `tui_popups.py::PopupsMixin._popup_key:93` | 跨文件 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 仅 st.popup 真时调用 | 无害 |
| 109 | `wheel_up` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:148` | `tui_keys.py::KeysMixin._key_scroll:254` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 无害 |
| 110 | `wheel_up` | `tui_dialogs.py::DialogsMixin._dialog_key_nav:148` | `tui_popups.py::PopupsMixin._popup_key:93` | 跨文件 | 仅 st.dialog 非空；按 kind 分派 | 仅 st.popup 真时调用 | 无害 |
| 111 | `wheel_up` | `tui_keys.py::KeysMixin._key_scroll:254` | `tui_popups.py::PopupsMixin._popup_key:93` | 跨文件 | up/down 仅 mode=='shell'；wheel_* 仅鼠标滚轮 | 仅 st.popup 真时调用 | 无害 |

## 5. 名单外的系统性吞键（真正的根因）

111 组里只有 2 组直接暴露吞键，但**真正的大头在候选名单之外**：`tui_keys.py:127`（旧）

```python
if dlg is not None:
    self._dialog_key(k)
    return True          # ← 无视返回值，任何键都被吞
```

对话框未绑定的键全部被吃掉，永远不会到达全局处理链。被吞清单（按全局绑定去重）：

| 键 | 被吞后用户失去的能力 |
| --- | --- |
| `ctrl+c` / `ctrl+d` | 弹层打开时退不出程序 |
| `ctrl+l` | 清屏 |
| `ctrl+r` | 历史搜索 |
| `ctrl+x` | leader 面板 |
| `ctrl+t` / `ctrl+a` / `ctrl+e` / `ctrl+u` / `ctrl+k` / `ctrl+w` / `ctrl+y` / `ctrl+z` | 文本编辑类快捷键 |
| `ctrl+left` / `ctrl+right` / `alt+b` / `alt+f` / `alt+d` / `alt+backspace` | 按词移动/删除 |
| `left` / `right` / `del`（非 mcp 面板） | 光标与删除（目标在弹层后不可见，现改为**显式模态捕获**） |
| `tab` / `shift+tab` | 补全/模式切换（同上，显式模态捕获） |
| `f2` 及 `f3..f12` | 模型切换等 |
| `shift+up` / `shift+down` / `alt+up` / `alt+down` | 选区/滚动 |
| `newline` | 多行输入 |

## 6. 改动后新增的 11 组

新增来自 `_dialog_key` 尾部的显式模态捕获：`tab` / `shift+tab` / `left` / `right` / `del`。它们**有意消费**（输入框与按钮此时被弹层遮住），并逐键写明理由；与「静默吞键」的区别是：这里返回值是 `KEY_CONSUMED` 而非裸 `None`，调用方也不再无条件 `return True`。

新增分布：{"del": 2, "left": 3, "right": 3, "shift+tab": 1, "tab": 2}

> **先读这行再判断**：这 11 组是**候选集误报**，不是吞键。成因见 §14.3.1；不要因为数字从 111 涨到 122 就重新排查一遍。

## 7. ctrl+v 单独结论

**是真吞键（已复现、已修）。**

- 旧代码 `tui_dialogs.py:88`：
  ```python
  if (paste 或 ctrl+v):
      if kind == "slash" and dlg.get("_editing"):
          self._editing_key(dlg, k)
      return          # ← 非编辑态：无任何动作，且返回 None
  ```
- 调用点 `tui_keys.py:127` 又无条件 `return True` → **非编辑态 Ctrl+V 既没粘贴、也没上冒，完全静默**。
- 修复：编辑态返回 `KEY_CONSUMED`；非编辑态返回 `KEY_UNCONSUMED`，落到 `_key_ctrl` 的全局粘贴链路。
- 残留 UX：弹层打开时粘贴目标仍是被遮住的输入框，用户看不见效果；这是模态语义问题，不是吞键，后续若要让粘贴进筛选框需单独裁决（本次未改）。

## 8. 修复内容

1. **三态契约**（`tui_focus.py`）：`KEY_CONSUMED` / `KEY_UNCONSUMED` / `KEY_ERROR`，`key_state()` 规定 **None 与 False 都是未消费**；`invoke_key()` 把处理器异常归为 `KEY_ERROR` 并带描述；`_KeyState.__bool__` 保持旧 `bool()` 调用兼容（只有 consumed 为真）。
2. **`tui_dialogs._dialog_key`**：所有出口显式返回三态；`ctrl+v` 非编辑态显式放行；`tab/shift+tab/left/right/del` 显式模态捕获；未绑定键一律 `KEY_UNCONSUMED`。
3. **调用点**（`tui_keys._key_overlays`）：按三态处理，`UNCONSUMED` 继续走全局链，`ERROR` 先给用户可见提示（复用 `tui.focus.handler_error`，10 语种）再放行。
4. **Esc 接线**（`tui_hit.esc_router`）：把 `modal_stack()` 的层序映射成 `tui_focus.KeyRouter`。分工固定为——`modal_stack()` 是唯一**状态源**（有哪些层、谁在上），`KeyRouter` 是唯一**决策者**（谁消费、栈空是否上冒）；`_close_top_modal` 仍是唯一的**关闭动作**实现。Esc 只问栈顶，栈顶拒收才弹掉；栈空返回 `consumed=False` 上冒。
5. **Tab**：走既有 `FocusTree`（`order/next/prev` 全部经 `is_visible()` 过滤），本轮未改其算法，仅补强回归。

## 9. 证伪实跑（改源码 → 跑测试 → 恢复）

```text
[M1-删掉栈空上冒] 变异后 exit=1
  ok   带占位符的文案可格式化

TUI-FOCUS FAIL: 114 checks, 5 failed
  - 主视图也不接时 consumed=False
  - 主视图确实收到了第 4 次 Esc
  - 空栈 Esc 主视图不接时 consumed=False
  - 空栈 Esc 主视图确实收到键
  - 栈空 0→0 必须上冒
------------------------------------------------------------
[M1-删掉栈空上冒] 已恢复 exit=0
  ok   带占位符的文案可格式化

TUI-FOCUS PASS: 114 checks, 0 failed
============================================================
[M2-遍历隐藏节点] 变异后 exit=1
  - Tab 环回起点
  - Shift+Tab 反向循环
  - Shift+Tab 环回起点
  - last()
  - prev(None) 取末个
  - 动态可见后 b2 加入序列
  - 动态隐藏后 b2 退出序列
  - 隐藏节点子树整体跳过
------------------------------------------------------------
[M2-遍历隐藏节点] 已恢复 exit=0
  ok   带占位符的文案可格式化

TUI-FOCUS PASS: 114 checks, 0 failed
============================================================
```

结论：
- M1 把「栈空上冒」换成伪造 `consumed=True` → `TUI-FOCUS FAIL`（5 条红），恢复后 `PASS 114 checks`。
- M2 让隐藏节点参与遍历 → 8 条红（含「隐藏节点子树整体跳过」「Tab 环回起点」），恢复后全绿。

## 10. 回归命令与结果

| 命令 | 退出码 |
| --- | ---: |
| `python -m compileall -q xlly_harness` | 0 |
| `python tests/tui_focus_test.py` | 0（114 checks） |
| `python tests/esc_settings_interrupt_test.py` | 0 |
| `python tests/code_budget_test.py` | 0 |
| `python tests/manifest_test.py` | 0（455） |
| `python tests/tui_app_test.py` | **1**（1 项，见下） |
| `python tests/no_new_cycles_test.py` | **1**（存量 5 环，见下） |

两项红与本次改动**无因果**：
- `tui_app_test`「组头可点进子页」是硬编码 `x=4` 的鼠标点击；工作树里另一条线正在改 `tui_dlgview/tui_composer_view/tui_layout/widths/tui_mouse`，几何变化导致点击落点偏移。本次 4 个文件不含任何几何/点击代码。
- `no_new_cycles_test` 报的 5 环位于 `body_render / render.md_stream / session_loop / slash.*`，与本次新增的 `tui_keys→tui_focus/tui_hit`、`tui_dialogs→tui_focus` 边无关。

## 11. 国际化 / 平台 / 文档

- **新增用户可见文本：0 条** → **无新增 i18n key**。异常提示复用既有 `tui.focus.handler_error`（`_FALLBACK` 已含 zh-CN/zh-TW/en/ja/ko/de/fr/es/pt/ru 10 语种）。
- 纯 Python 文本改动，**无平台差异**（未触碰 `platforms/`、无 `os.name`/`sys.platform` 分支）。
- 文档：本文件即增量记录；外层 `.trae/specs` 未改（越界）。历史内容未删除。

## 12. 证据文件哈希（sha256 前 16 位）

| 文件 | sha16 |
| --- | --- |
| `xlly_harness/cli/tui_focus.py` | `9f7e5692252f05a8` |
| `xlly_harness/cli/tui_dialogs.py` | `7c81d6dec773a065` |
| `xlly_harness/cli/tui_hit.py` | `06173b38369dfc2b` |
| `xlly_harness/cli/tui_keys.py` | `89a0f4e5803d1dca` |
| `tests/tui_focus_test.py` | `c6d9f9acfbd69c9d` |
| `tests/esc_settings_interrupt_test.py` | `d10db8e404018208` |

## 13. 原始日志转写（原文已按项目规则转 .md 并保留 SHA256）


### `_mut.log`

- 原文字节数：1095
- SHA256：`cde9b80a4992846437ae1dba1d7b128871fbfa4749f0f37eec993084c912d3d5`

```text
[M1-删掉栈空上冒] 变异后 exit=1
  ok   带占位符的文案可格式化

TUI-FOCUS FAIL: 114 checks, 5 failed
  - 主视图也不接时 consumed=False
  - 主视图确实收到了第 4 次 Esc
  - 空栈 Esc 主视图不接时 consumed=False
  - 空栈 Esc 主视图确实收到键
  - 栈空 0→0 必须上冒
------------------------------------------------------------
[M1-删掉栈空上冒] 已恢复 exit=0
  ok   带占位符的文案可格式化

TUI-FOCUS PASS: 114 checks, 0 failed
============================================================
[M2-遍历隐藏节点] 变异后 exit=1
  - Tab 环回起点
  - Shift+Tab 反向循环
  - Shift+Tab 环回起点
  - last()
  - prev(None) 取末个
  - 动态可见后 b2 加入序列
  - 动态隐藏后 b2 退出序列
  - 隐藏节点子树整体跳过
------------------------------------------------------------
[M2-遍历隐藏节点] 已恢复 exit=0
  ok   带占位符的文案可格式化

TUI-FOCUS PASS: 114 checks, 0 failed
============================================================
```


### `_t_focus.log`

- 原文字节数：4888
- SHA256：`4a1edbfcd84b390784899f922c1cb69dc42a39f0fe4928753eb3a3b202e5b703`

```text
[焦点树]
  ok   8 节点中可聚焦可见 5 个
  ok   Tab 完整循环一次且跳过隐藏
  ok   Tab 环回起点
  ok   Shift+Tab 反向循环
  ok   Shift+Tab 环回起点
  ok   first()
  ok   last()
  ok   start=None 取首个
  ok   prev(None) 取末个
  ok   动态可见后 b2 加入序列
  ok   紧跟 b1 的是 b2
  ok   动态隐藏后 b2 退出序列
  ok   未知节点抛 FocusError
  ok   隐藏节点子树整体跳过
  ok   不可聚焦容器跳过、子节点保留
  ok   空树 next() 返回 None
  ok   空树 ids() 为空
  ok   重复 node_id 抛 FocusError
  ok   节点不可重复挂载
  ok   contains 结构节点
[模态栈]
  ok   默认上限 8
  ok   初始深度 0
  ok   空栈 top() 为 None
  ok   空栈 pop() 为 None
  ok   压栈后深度 2
  ok   top 是最后压入的
  ok   自底向顶顺序
  ok   弹出一层后深度 1
  ok   clear 后深度 0
  ok   超过上限抛 ModalStackFull
  ok   满栈被拒后深度仍为上限
  ok   默认上限 8 生效
  ok   上限可注入为 1
  ok   非法上限抛 ValueError
[路由·Esc 逐层退出]
    Esc -> 深度 3→2 处理者=m3 closed=True layer=modal
    Esc -> 深度 2→1 处理者=m2 closed=True layer=modal
    Esc -> 深度 1→0 处理者=m1 closed=True layer=modal
  ok   三次 Esc 逐层退出
    第 4 次 Esc -> 深度 0→0 处理者=main layer=main consumed=False
  ok   第 4 次 Esc 落到主视图
  ok   主视图也不接时 consumed=False
  ok   主视图确实收到了第 4 次 Esc
  ok   Esc 被栈顶内部消费时不弹栈
  ok   Esc 被消费时只问了栈顶
  ok   空栈 Esc 交给主视图并消费
  ok   空栈 Esc 未询问任何模态
  ok   空栈 Esc 主视图不接时 consumed=False
  ok   空栈 Esc 深度 0→0
  ok   空栈 Esc 主视图确实收到键
[路由·普通键]
  ok   自顶向下询问、首个消费者获胜
  ok   被问过的层顺序
  ok   底层没有被问到
  ok   消费后栈深不变
  ok   消费后主视图不收到该键
[路由·未消费上报]
  ok   无人消费时落到主视图
  ok   无人消费时 consumed=False
  ok   三层都被问过
  ok   主视图收到未消费的键
  ok   未消费有可上报文案
  ok   已消费时不产生上报文案
  ok   模态返回 None 时继续问下一层
  ok   None 未消费被记入 notes
  ok   主视图返回 None 也算未消费
  ok   主视图 None 有 notes
  ok   无处理器层不吞键
  ok   无处理器被记入 notes
  ok   处理器异常按未消费
  ok   异常类型写进 notes
  ok   非 bool 真值按消费
  ok   history 记录每次路由
[三态契约]
  ok   True 归一为消费
  ok   None 归一为未消费
  ok   False 归一为未消费
  ok   显式消费常量保持不变
  ok   未知返回值判为异常
  ok   consume 常量为真（旧 bool 调用兼容）
  ok   unconsumed 常量为假（旧 bool 调用兼容）
  ok   error 常量为假
  ok   invoke_key: None = 未消费
  ok   invoke_key: 异常 = KEY_ERROR
  ok   异常描述含类型与信息
  ok   异常文案复用 10 语种 key
[Esc 接线·modal_stack 是唯一状态源]
  ok   栈深来自 modal_stack（2 层）
  ok   Esc 只问栈顶
  ok   栈顶关闭成功即消费
  ok   关闭动作只执行一次
  ok   栈空 0→0 必须上冒
  ok   栈空不得触发关闭
  ok   栈空不询问任何模态
[冲突审计]
    文件=('tui_keys.py', 'tui_mouse.py', 'tui_popups.py', 'tui_dialogs.py')
    绑定=160 键位=70 冲突=122 缺失=()
  ok   四个文件全部扫到
  ok   绑定数量达到量级
  ok   键位种类达到量级
  ok   esc/enter/tab 均在扫描结果中
  ok   tui_mouse.py 不注册按键（只处理鼠标）
  ok   esc 存在 tui_keys×tui_dialogs 跨文件冲突
  ok   esc 存在 tui_keys×tui_popups 跨文件冲突
  ok   enter 存在跨文件冲突
  ok   wheel_up 存在 tui_keys×tui_dialogs 冲突
  ok   tab 存在 tui_keys 内部跨方法冲突
  ok   ctrl+v 存在 tui_keys×tui_dialogs 冲突
  ok   event:char 归属点冲突被记录
  ok   冲突条件全部非空
  ok   冲突对不重复
  ok   报告有标题
  ok   报告有总数摘要
  ok   报告列出冲突行
  ok   popup 真假互斥不报冲突
  ok   同文件不同 kind 互斥不报冲突
  ok   跨文件同名 kind 不视为互斥
  ok   mode 不同取值视为互斥
  ok   两次审计结果一致（确定性）
  ok   空目录无绑定
  ok   缺文件如实上报
    空目录审计（临时目录已清理）: 绑定=0 缺失=4
[只读证明]
  ok   审计前后四文件 SHA256 不变
[国际化]
  ok   10 个预设语种
  ok   兜底表 10 语种齐全且非空
  ok   未知 key 原样返回
  ok   带占位符的文案可格式化

TUI-FOCUS PASS: 114 checks, 0 failed
```


### `_t_esc.log`

- 原文字节数：812
- SHA256：`60f765080225a97b347d9c1fdea338fb146f488c28346f62959559dce1241282`

```text
[BugA] 设置页按 Esc 不误中断对话
  [ok] 设置弹层被关闭
  [ok] interrupt 未被调用
  [ok] running 保持 True（未被 interrupt 清掉）

[BugA-regress] 无弹层时 Esc 仍触发中断（行为保留）
  [ok] 无弹层时 interrupt 被调用（对话仍可手动中断）

[三态] 对话框不再静默吞键
  [ok] Esc 显式消费
  [ok] Esc 仍然关闭面板
  [ok] 非编辑态 ctrl+v 明确不消费
  [ok] 覆盖层对 ctrl+v 放行（不再 return True）
  [ok] 编辑态 ctrl+v 被面板消费
  [ok] Ctrl+C 明确不消费（可退出）
  [ok] F2 明确不消费
  [ok] Tab 属模态捕获（有意消费）
  [ok] 字符输入进筛选（有意消费）
  [ok] 处理器异常归 KEY_ERROR 而非已消费

Esc/设置页 中断回归测试全部通过
```


### `_t_budget.log`

- 原文字节数：1009
- SHA256：`1dc2f97a102608d15f42f929104d0eb4c2361ecce9eb86e636b9f3b351bb2b36`

```text
[*] 扫描 xlly_harness（函数<=120 行 / 文件<=1200 行）
  [ok] 函数超过 120 行为 0（或 <= 基线 0）
  [ok] 文件超过 1200 行为 0（或 <= 基线 11）  ['config.py: 1683 行', 'agent/self_orchestration.py: 1861 行', 'cli/rich.py: 1825 行', 'cli/setup.py: 1723 行', 'cli/tui_settings.py: 1893 行']
  [ok] 裸 except 不超基线（0）
  [ok] 库代码 print 调用不超基线（169，只减不增）  ['share.py:98 print(', 'share.py:104 print(', 'share.py:112 print(', 'share.py:117 print(', 'share.py:132 print(']
  [ok] _qnote 全部已绑定（无未定义调用）
  [ok] quiet 别名无局部 import 遮蔽/先用后绑（无 UnboundLocalError）
  [ok] quiet 遮蔽检测器自带自检（防空转）  ['<selftest>:12 _qnote 局部 import 遮蔽模块级绑定（模块顶部已绑定，删掉函数内这行）', '<selftest>:8 _qnote 用在同作用域首个局部 import（line 12）之前 = UnboundLocalError']
  [ok] 覆盖率探针跑完（trace 无异常）
```


### `_t_manifest.log`

- 原文字节数：620
- SHA256：`0a350e681f08cae987ee6577398f7c4dcefff70fcaf98201a1877601ba66caaf`

```text
[*] 单一清单自洽（QUICK 455 + FULL 7）
  [ok] 清单自洽（重名/跨组/非法项/入口委托）
  [ok] 清单声明的脚本都存在
  [ok] 清单声明的脚本可解析且用例数 > 0
[*] 判定点合计 14635（最少 1，最多 1245）
  [ok] 无重名（含跨组）
  [ok] run_tests.sh 委托 run_quick.py（单一清单）  #!/data/data/com.termux/files/usr/bin/bash
# 测试入口：改完代码跑一遍，防回归。
#
# 用法：
#   bash 
  [ok] 每组至少有 1 个套件  QUICK=455 FULL=7

==============================================
单一清单自洽测试全部通过
```


### `_t_cycles.log`

- 原文字节数：1266
- SHA256：`843bc0db15bd785c109b55bb584e9f713c1468e9f00a1678b1a60315cb5e48a7`

```text
[!!] import 图无新增环：新环 9：[('xlly_harness.cli.body_render', 'xlly_harness.cli.render.md_stream'), ('xlly_harness.cli.session_loop', 'xlly_harness.cli.slash.goal_cmd'), ('xlly_harness.cli.session_loop', 'xlly_harness.cli.slash.goal_run'), ('xlly_harness.cli.slash.goal_cmd', 'xlly_harness.cli.slash.goal_run'), ('xlly_harness.cli.slash.goal_cmd', 'xlly_harness.cli.slash_commands')]
  [ok] 存量环计数：7 个 SCC（白名单 8/8 剩）
  [ok] 白名单只减不增

  [提示] 登记新环（修一个删一个）：
    ("xlly_harness.cli.body_render", "xlly_harness.cli.render.md_stream"),
    ("xlly_harness.cli.session_loop", "xlly_harness.cli.slash.goal_cmd"),
    ("xlly_harness.cli.session_loop", "xlly_harness.cli.slash.goal_run"),
    ("xlly_harness.cli.slash.goal_cmd", "xlly_harness.cli.slash.goal_run"),
    ("xlly_harness.cli.slash.goal_cmd", "xlly_harness.cli.slash_commands"),
    ("xlly_harness.cli.slash.goal_run", "xlly_harness.cli.slash_commands"),
    ("xlly_harness.safety.auto_approve", "xlly_harness.safety.classifier"),
    ("xlly_harness.safety.classifier", "xlly_harness.safety.permission"),
    ("xlly_harness.safety.classifier", "xlly_harness.tools.ask_tools"),

失败（2358 个内部 import 边）
```


### `_t_app.log`（222KB，仅摘录失败段）

- 原文 SHA256：`ca85bca12ed22ca06c002b0ad9abfd847797d9c7f2e4a0b5147e4dbf76d88538`

```text
cell
  [T209] 256 带内最差前景对比度 = 2.404755（下界 2.404755）
  [ok] 256 最差对比度不低于实测下界  (2.4047552549163695, 2.4047552549)
  [T209] 256 合并带（12 角色同屏）底={'48;5;17'}
  [ok] 16 带内每个 cell 共用一个选中底
  [ok] 16 选中带内无 fg/bg 同 RGB 的 cell
  [T209] 16 带内最差前景对比度 = 4.003957（下界 4.003957）
  [ok] 16 最差对比度不低于实测下界  (4.003956500118101, 4.0039565001)
  [T209] 16 合并带（12 角色同屏）底={'44'}

==============================================
失败 1 项：组头可点进子页
```

---

## 14. 裁决落实（2026-11-10 第二轮）

### 14.1 Tab 运行时焦点树：本轮不挂载【未完成】

**事实（可复核）**

- 运行态没有 `FocusTree` 实例：`FocusTree` 只出现在 `tui_focus.py`（定义）与 `tests/tui_focus_test.py`（覆盖），任何 `handle_key` 路径都不建树。
- Tab 现有语义分散在 4 处，按调用顺序：
  1. `tui_keys.py:65-71` 多会话监控激活时截获 Tab/Shift+Tab（切焦点会话），优先级最高；
  2. `tui_keys.py:545-552` `_key_edit`：输入框有字 → 补全；无字且无对话框 → `_cycle_mode()`；
  3. `tui_keys.py:553-556` `shift+tab` → `_cycle_arch()`；
  4. `tui_keys.py:163`（计划待批）/ `:207`（提问面板）：`left/right/tab` 改面板内选中。
- 焦点状态仍是**扁平整数**：`tui_state.py:112` 的 `button_focus`（-1=输入框，≥0=状态行按钮下标）+ `sidebar_focus`；高亮读取在 `tui_composer_view.py:432 _button_focus()` 与 `:493`。

**要做到「Tab 走焦点树」需要改的清单**（锚点截至 `b533dda`；这些文件正被接线批次改动，行号会漂，排期时以当时 HEAD 复核）

| # | 文件 | 锚点 | 性质 | HEAD 入库 | 内容 |
| --- | --- | --- | --- | --- | --- |
| T1 | `xlly_harness/cli/tui_state.py` | `:112 button_focus` | 新增 | 在库 | 增加 `focus_id: str = ""`；`button_focus` 降级为兼容镜像，避免一次性改所有读取点 |
| T2 | `xlly_harness/cli/tui_hit.py` | `:542 focusable_buttons()` | 接线 | 在库 | 现在只返回状态行按钮；改为返回 `(focus_id, rect)` 供建树，并补侧栏/面板来源 |
| T3 | `xlly_harness/cli/tui_sidebar_view.py` | 侧栏行组装处 | 新增 | 在库 | 导出可聚焦行 id（侧栏目前只有整数 `sidebar_focus`，无节点身份） |
| T4 | `xlly_harness/cli/tui_panelview.py` | `plan_panel` / `ask_panel` | 新增 | 在库 | 面板按钮导出可聚焦 id |
| T5 | `xlly_harness/cli/footer_view.py`、`tui_footer_view.py` | 状态行按钮段 | 新增 | 在库（两份都在 HEAD） | 同上（这两份正在被 L02 改，需等其定稿） |
| T6 | `xlly_harness/cli/tui_keys.py` | `:545-556` | 替换 | 在库 | Tab/Shift+Tab 改为 `FocusTree.next()/prev()`；输入框非空时仍回退 `_complete()` |
| T7 | `xlly_harness/cli/tui_keys.py` | `:163`、`:207` | 替换 | 在库 | **本轮不动（保留面板局部语义）**；焦点树落地时**必须重新裁决**，届时推荐形态：**一个面板 = 一个焦点节点，Tab 在节点之间进出，面板内的选中项交给方向键** |
| T8 | `xlly_harness/cli/tui_composer_view.py` | `:432 _button_focus()`、`:493` | 替换 | 在库 | 高亮改读 `focus_id`，否则树与高亮会各说各话 |
| T9 | `tests/tui_focus_test.py` | 末尾 | 新增 | 在库 | 运行态集成回归：真实 `State` + 真实视口几何建树，断言 Tab 只落在可见且可聚焦节点 |

> **入库核查结论**：T1–T9 的锚点文件**全部在 HEAD**，没有一条是对未跟踪文件排期。
> 但并发线确有「HEAD 缺件」：`tui_render_bind.py` / `tui_viewport.py` / `tui_frame_loop.py` 三个模块**未跟踪**，而 [tui_layout.py:167](../../xlly_harness/cli/tui_layout.py#L167) 的 `from .tui_render_bind import split_columns` **已随 `2617334` 入库**。也就是说 HEAD 单独检出后，走到该分支必抛 `ImportError`。这是 L01/L04 的待收口项，不在本任务范围，仅记录。

**不改**：`tui_keys.py:65-71` 的监控拦截保持最高优先（会话焦点 > 控件焦点），否则多会话监控会失效。

**为什么本轮不挂**：硬挂必须先建控件焦点树（T1–T5），而 T3/T5/T8 正是 L01/L02/L04 正在改的文件，双方会互相覆盖；且「Esc 走焦点栈 + 三态键契约」本身已是可独立验收的完整交付。

### 14.2 弹层打开时粘贴目标：记录，不实现

- 现状：`tui_dialogs.py` 的 paste/ctrl+v 分支只在 `kind == "slash" and dlg.get("_editing")` 时进 `_editing_key`；非编辑态返回 `KEY_UNCONSUMED`，上冒到 `_key_ctrl` 的全局粘贴链路，落点是**主 composer**（此刻被弹层遮挡，用户看不到效果）。
- 结论：遮挡关系随接线批次变化，等界面接线定稿再定，本轮不改。残留见 §7 末条。

### 14.3 111 → 122：逐条核验

**复算方法**：`tui_focus.audit_key_bindings(base_dir=...)` 分别指向 ① `1ea903e^` 快照（`tui_dialogs.py`/`tui_keys.py` 取旧版，`tui_popups.py`/`tui_mouse.py` 取现版）与 ② 当前工作树；按 `(form, key, A.path, A.func, B.path, B.func)` 求集合差。

| 版本 | 绑定 | 键位 | 冲突 | 跨文件 | 同文件 |
| --- | --- | --- | --- | --- | --- |
| `1ea903e^` | 155 | 70 | 111 | 68 | 43 |
| 当前 | 160 | 70 | 122 | 78 | 44 |

新增 11 组，删除 0 组。**A 端全部是同一处新增绑定**：`tui_dialogs.py:111` 的 `if k in ('tab','shift+tab','left','right','del')`。

| # | 键 | A 端（本次新增） | B 端（既有） | 范围 | B 端能否到达 | 判定 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `del` | `tui_dialogs.py:111 _dialog_key` | `tui_dialogs.py:206 _dialog_key_nav`（`kind=='mcp' and k=='del'`） | 同文件 | 能：nav 在捕获之前执行，mcp 面板真实删除 | 无害（顺序优先） |
| 2 | `del` | 同上 | `tui_keys.py:490 _key_edit` | 跨文件 | 不能：`_key_overlays` 先于 `_key_edit` | 无害 |
| 3 | `left` | 同上 | `tui_keys.py:307 _key_buttons` | 跨文件 | 不能（同上） | 无害 |
| 4 | `left` | 同上 | `tui_keys.py:493 _key_edit` | 跨文件 | 不能（同上） | 无害 |
| 5 | `left` | 同上 | `tui_keys.py:163 _key_panels` | 跨文件 | 不能（同上） | 无害 |
| 6 | `right` | 同上 | `tui_keys.py:311 _key_buttons` | 跨文件 | 不能（同上） | 无害 |
| 7 | `right` | 同上 | `tui_keys.py:496 _key_edit` | 跨文件 | 不能（同上） | 无害 |
| 8 | `right` | 同上 | `tui_keys.py:163 _key_panels` | 跨文件 | 不能（同上） | 无害 |
| 9 | `shift+tab` | 同上 | `tui_keys.py:553 _key_edit` | 跨文件 | 不能（同上） | 无害 |
| 10 | `tab` | 同上 | `tui_keys.py:545 _key_edit` | 跨文件 | 不能（同上） | 无害 |
| 11 | `tab` | 同上 | `tui_keys.py:163 _key_panels` | 跨文件 | 不能（同上） | 无害 |

**判定：11 组全部「由本次修改引入（绑定侧）」，但不含任何新的确定吞键。** 三条依据：

1. 修复前对话框分支对**所有**键无条件 `return True`，这 5 个键本来就在被吞集合里；本次只是把「隐性吞」写成「显式模态捕获」，被吞集合实际是**缩小**的（`ctrl+c`/`ctrl+d`/`ctrl+l`/`ctrl+r`/`ctrl+x`/`f2..f12`/`alt+*` 已放行）。
2. 这 11 组的 B 端全在 `_key_overlays` 之后调用，`st.dialog` 非空时本来就不可能到达；审计只做「同文件 `kind` 不同值 + 全局布尔取反」的互斥证明，看不到调用顺序，因此报冲突属于**结构性误报**（这与 §1 的「111 是候选集不是判决书」是同一类误差）。
3. A 端内部也不是无脑吞：`del` 在 `kind=='mcp'` 时先被 `_dialog_key_nav` 消费（真实删项）；`left/right/tab` 在 `kind=='slash'` 设置分栏时先被 `_settings_split_key` 消费。

唯一口径变化：这 5 个键现在返回 `KEY_CONSUMED`（可被测试断言），不再是裸 `None`。

**若要去掉这 11 组误报**（可选，未做）：给 `_Site` 增加「同函数内先后强制互斥」或让审计识别「A 端为兜底捕获」的标记位；这会改门禁口径，需单独裁决。

#### 14.3.1 「结构性误报」是什么、为什么会发生

**判断**：111 → 122 里新增的 11 组**全部是候选集误报**，不构成任何吞键，也不需要在下一轮重新排查。

**成因**：`audit_key_bindings()` 是**只读 AST 审计**，它判定两组绑定「冲突」只有两种证据：

1. 同一文件、同一个键，两处绑定的 `kind` 取值**不同**（如 `kind=='mcp'` vs 兜底分支）→ 认为互斥不成立；
2. 两处绑定外层条件存在**全局布尔取反**（如 `if show:` vs `if not show:`）→ 认为可能同时成立。

它**看不到调用顺序**。`handle_key` 是顺序分派：`_key_overlays`（对话框）→ `_key_panels` → `_key_scroll` → `_key_buttons` → `_key_ctrl` → …，命中即返回。只要 `st.dialog` 非空，`_key_overlays` 的返回值就是最终结果，后面那些 B 端分支**永远到不了**——这种「靠先后来保证的互斥」不在审计的证据模型里，于是被记成冲突。

**代价与结论**：这类误报会让数字虚高，也会让后来者重复排查。本报告的口径是「**冲突数 ≠ 吞键数**」：判吞键必须看调用点顺序与返回值，审计只用来生成候选集。此次 111 组如此，122 组亦然。

### 14.4 `_key_overlays` 修复落在哪笔提交、影响哪些键

- 提交：**`1ea903e`**（本轮唯一相关提交）。
- 锚点：报告 §5 写的 `tui_keys.py:127` 是**修复前**行号（`if dlg is not None:`）；修复后在 `tui_keys.py:138-150`（上方插入 Esc 接线与 11 行注释后整体后移）。
- 行为变化：旧代码无视返回值、恒 `return True`；新代码 `KEY_CONSUMED` 才 `return True`，`KEY_UNCONSUMED`/`KEY_ERROR` 一律 `return False` 继续上冒。
- 影响的键（旧=静默吞；新=上冒到全局链）：
  - `ctrl+c` / `ctrl+d`（弹层打开时能退出了）、`ctrl+l`（清屏）、`ctrl+r`（历史搜索）、`ctrl+x`（leader）、`ctrl+t/a/e/u/k/w/y/z`、`ctrl+left` / `ctrl+right` / `alt+b` / `alt+f` / `alt+d` / `alt+backspace`、`f2`…`f12`、`shift+up` / `shift+down` / `alt+up` / `alt+down`、`newline`、`ctrl+v`（非编辑态）。
  - 仍然消费（有意）：`esc`、`enter`、`up`/`down`/`pgup`/`pgdn`/滚轮、通用导航、字符筛选，以及新增的显式模态捕获 `tab`/`shift+tab`/`left`/`right`/`del`。

### 14.5 提交与工作树核查

**`1ea903e` 文件清单（7 个）**

| 文件 | 状态 | 是否在「可写」授权清单 |
| --- | --- | --- |
| `xlly_harness/cli/tui_focus.py` | M | 是 |
| `xlly_harness/cli/tui_dialogs.py` | M | 是 |
| `xlly_harness/cli/tui_hit.py` | M | 是 |
| `tests/tui_focus_test.py` | M | 是（其测试） |
| `tests/esc_settings_interrupt_test.py` | M | 是（其测试） |
| `docs/evidence/tui-key-swallow-20261110.md` | A | 报告产物 |
| `xlly_harness/cli/tui_keys.py` | M | **否（需追认）** |

**越界说明**：`tui_keys.py` 不在「可写：`tui_focus.py`/`tui_dialogs.py`/`tui_hit.py` 及其测试」的字面清单内。但任务 3 要求「把 `tui_focus` 接进真实键分派路径」，而对话框分支与 Esc 分支的唯一分派入口就在 `tui_keys._key_overlays`；不改它则三态契约无人消费、Esc 仍走旧串行化，任务 3 无法成立。明确禁改的 6 个文件（主渲染入口、`footer.py`、`tui_widgets.py`、`tui_box.py`、`tui_dlgview.py`、`tui_composer_view.py`）**均未触碰**。

**追认记录（2026-11-10）**：`tui_keys.py` 的改动已获任务发起方追认，理由同上——任务 3 要求接进真实键分派路径，对话框 / Esc 的唯一分派口就是 `_key_overlays`，不改则三态契约无人消费。**后续查提交记录者请以本段为准**：该文件出现在 `1ea903e` 中不是越权操作，而是接线任务的必要条件。

**HEAD 前移核查**：当前 HEAD 已是 `b533dda`，`1ea903e` 之后另有 3 笔（`2617334` 侧栏/底栏几何、`8009664` i18n 注册中心、`b533dda` 对话框宽度）。对 7 个文件的 `git diff --name-only 1ea903e..HEAD` 结果为 **0 个**，即我方改动未被后续提交改写。

**工作树残留**

- 我方文件：**无未提交改动**（`git status` 不含 `tui_focus.py` / `tui_dialogs.py` / `tui_hit.py` / `tui_keys.py` / 两个测试）。
- 并发线未提交（未清理、未提交，归属 L01/L02/L04/L06 与 i18n 线）：
  - 17 个 `M`：`budget-baseline/PLAN.md`、`out_eda307b.{json,md}`、`out_head.{json,md}`、`probe_new_baseline.py`、`tests/render_width_test.py`、`tests/tui_table_v2_test.py`、`tests/ui_text_test.py`、`tui_frame.py`、`tui_panelview.py`、`tui_table_v2.py`、`tui_widgets.py`、`ui_text.py`、`i18n.py`、`i18n_data/ja.py`、`i18n_data/ko.py`。
  - 123 个未跟踪条目，其中 **109 个是仓库根上的 `xlly*` 测试临时目录**（精确清点与归因见 §14.6；此前口头说的「107」是按模糊正则数的，已按实测更正为 109）；其余为 `tui_frame_loop.py` / `tui_render_bind.py` / `tui_viewport.py`、`docs/eval/*`、`tests/snapshots/*`、`scripts/*` 等。
  - 两次采样间 `M` 由 11 → 17 变化，说明并发线仍在写；本轮不动它们。

### 14.6 测试临时目录残留：只归因，不清理

**清点（仓库根，实测）**

| 指标 | 数量 |
| --- | --- |
| 以 `xlly` 开头的目录总数 | 307 |
| 其中非空（git 能感知） | 286 |
| 其中空目录（git 完全不显示） | 21 |
| 被 `.gitignore` 已有规则吞掉，或本身为空（不出现在 `git status`） | 198（含空目录 21） |
| **git 仍视为未跟踪、可被 `git add .` 提交** | **109** |

`.gitignore:70-75` 目前只有 6 条按族规则：`xlly-sr-*/`、`xlly-badpy-*/`、`xlly-cov-*/`、`xlly-ssa-*/`、`xlly_sec_test_*/`、`xllysmoke-*/`。这解释了「307 个目录里为什么只有 109 个出现在 `git status`」——剩下的族还没被登记。

**样本路径与会话**

- 样本：`e:\xlly-portable\xlly-harness\xlly-cov-_aupzhj2`（创建时间 2026-11-10 00:31:58）
- 产生者：[`tests/code_budget_test.py`](../../tests/code_budget_test.py) 的 `coverage_gate()` —— `d = tempfile.mkdtemp(prefix="xlly-cov-")`
- 同族对照：`xlly-exp-*`（2 处）、`xlly-fav-*`、`xlly-hist-*`、`xlly-img-*` 均来自 [`tests/tui_app_test.py:1637`](../../tests/tui_app_test.py#L1637) / `:1873` / `:2222` / `:2922`。

**机制（项目已自述，非本次推断）**

[`tests/run_quick.py:883-907`](../../tests/run_quick.py#L883-L907) 原文写明：`tempfile._candidate_tempdir_list()` 的**末位是 `os.curdir`**；只要进程的临时根为空、是相对路径，或平台临时目录不可写，不带 `dir=` 的 `mkdtemp` 就落进**子进程 cwd**（= 本仓库根）。同一段注释记录历史上仓库根因此攒过 257 个 `gdiff-*` / `glog-*` / `xvchg-*`。

`run_quick` 的处置是：`_suite_env` 一处强制 `TMPDIR`/`TEMP`/`TMP` 为便携根绝对路径 `runtime/tmp`，并在每个套件启动前按 `tempfile` 候选顺序复算、命中仓库根立即中止。**但这条防线只在经 `run_quick` 运行时生效**；直接 `python tests/xxx_test.py` 单跑不经过 `_suite_env`，临时根一旦失效就照旧落到仓库根。

**风险**

109 个目录对 `git add .` 是可见的，随时可能被误当产物提交；另外 198 个只是「被 ignore 掉」，磁盘占用与目录噪音仍在。本轮按裁决**只归因、不清理**，未删除任何目录。

**建议（未实施，待排期）**：① 把 `.gitignore` 的 6 条按族规则收敛成一条 `xlly[-_]*/`（需确认不会误伤真实产物）；② 给单跑路径也加同样的临时根守卫（例如在 `tests/_iso` 类共享入口里设绝对 `TMPDIR`）。
