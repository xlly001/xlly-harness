# TUI 设置逐项排查报告（2026-10-26）

用户反馈：「几乎所有设置都是空壳」。本文是**逐项排查**的结论与证据链，
不是要你相信结论，而是给出可复跑的判定方法。

## 一、结论速览

| 检查层 | 口径 | 结果 |
|---|---|---|
| L1 动作绑定 | 每个叶子项回车有没有分发目标 | **202 项，0 无绑定** |
| L2 能开页 | 按下是否真的打开独立页/弹层 | **0 项打不开** |
| L3 写入落地 | 真的改一次，`/v1/web/config/set` 是否收到该键 | **0 项未写入** |
| L4 有消费者 | 该键在 `xlly_harness` 里是否被真实读取（排除设置定义处） | **0 项零消费者** |
| L5 界面可见 | DEFAULTS 里的键是否都能在界面里改 | 修正前 **11 项无入口**，修正后 **7 项** |

L5 修正后的 7 项全部是 `model_meta.*`（id/provider/name/ctx/out/vision/source）——
这些是**切模型时自动记录的缓存**，供反查「当前到底是哪家哪款」，本就不该由用户手填。

## 二、发现的真问题：4 个「界面在说谎」的死键

`config_loader.DEFAULTS` 里登记、但**全仓零消费者**的 4 个开关。2026-10-05 因
「拨了没有任何效果」被从设置界面摘掉，注释写着「接上实现后再放回界面」。本轮补上：

| 键 | 语义（本轮定下的） | 接线点 |
|---|---|---|
| `notify.on_done` | 回合**正常完成**时是否也提醒（出错/提问不受影响） | `cli/tui_status.notify_on_done()` + `_ring(done=True)` |
| `perception.auto_copy_code` | 收到验证码时是否自动复制到剪贴板 | `perception/notify_watch._handle_one` |
| `perception.auto_vibrate` | 收到验证码时是否震动（Termux） | 同上 |
| `vault.auto_prompt` | 保险库已启用但未解锁时，启动是否提示 | `server/app.py` 启动段 |

四个键**已放回设置界面**（`cli/setup._ALL_SETTINGS`）：
- `notify.on_done` → 「事件与通知」组
- `perception.auto_*` → 「预算与感知」组
- `vault.auto_prompt` → 「MCP 外部工具」组

缺省值全部保持原行为（复制/震动/提示都默认开），老 `config.toml` 不受影响。

## 三、可复跑的判定方法

### L3 写入落地（202 项逐项真写）
构造 App 替身 → 遍历 `_slash_groups` 的 `iter_leaf_items` → 对每项调用
`_dialog_select` 打开页面 → 按该项**真实范围**（`tui_setting_pages.RANGES`）输入
合法值 → 断言 `FakeClient.req_payloads` 里出现 `/v1/web/config/set` 且含该键。

> 踩坑：第一版对 `model_params.max_context_chars` 输入 `7`，被 `min=1000` 正确
> 拦下，误报成「写入未落地」。**用例必须按每个键自己的范围取值**，否则会把
> 正常校验当成缺陷。

### L4 有消费者（静态引用搜索）
在 `xlly_harness/**/*.py` 里搜 `"<key>"`，**排除** `cli/setup.py` /
`cli/tui_settings.py` / `cli/tui_setting_pages.py`（定义处）和
`config_loader.py`（登记处）。命中为 0 即零消费者。
`ui.*` 与 `tui.*` 由 TUI 客户端自读，不算缺口。

### L5 界面可见
`config_loader.DEFAULTS` 展开成点分路径，减去 `_ALL_SETTINGS` 里出现的路径，
差集就是「有默认值但用户改不了」的键。

## 四、守卫测试

- `tests/settings_wired_toggles_test.py`（新增，已挂 `run_quick`）：
  拨动 4 个开关后**行为真的改变**——`on_done=False` 时完成不提醒但出错照提醒；
  关掉 `auto_copy_code` 不写剪贴板但仍震动；关掉 `auto_vibrate` 仍复制；
  配置缺省时回落历史行为；并反向守卫 4 个键不许再变成零消费者。
- `tests/preset_audit_test.py`：`RESERVED_UNWIRED` 清空，并新增「已接线键必须
  既在界面上、又不在死键集合里」——界面上的每个键都必须有真实消费者。

## 五、遗留与边界

- `model_meta.*` 刻意不给界面入口（自动缓存，非用户设置）。
- `perception.auto_vibrate` 只在 Termux 有 `termux-vibrate` 时才有效果；
  其他平台是空操作（`_vibrate` 内已判 `shutil.which`），这属于平台降级，不是死键。
- 真机建议手测：设置 →「预算与感知」→ 关掉「验证码自动复制」→ 收到验证码时
  确认剪贴板不再被改写。
