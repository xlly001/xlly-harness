# XLLY 0.30.0 —— 可用版本说明

> 本次迭代把 **agent's lang v2** 做完并收束：从「设备互喊」升级成
> 「可编排、可靠、可见、可续用」的分布式协作体。逐条设计见
> `docs/agents_lang_v2_design.md`（M1–M7 全部 ✅），逐条工程证据（为什么 /
> 怎么修 / 怎么验 / 还剩什么）见 `HANDOFF.md` §73–§79。
> 全部新能力 **opt-in、默认关**；默认行为与上一版**逐字节一致**。

---

## 一、怎么启动（各平台）

盘根规矩不变：**四个系统的启动脚本 + 配置，没有第五个入口**（Windows 用
`启动-Windows.bat`，Linux 用 `启动-Linux.sh`，Termux 用 `启动-Termux.sh`，
macOS 用 `启动-macOS.command`；细节见 `PORTABLE.md`）。

Windows `check` 自检（本版实测，全部就位）：

```
[自检] 盘根     : C:\xlly\xlly-portable
[自检] 数据目录 : C:\xlly\xlly-portable\data
[自检] 临时目录 : C:\xlly\xlly-portable\runtime\tmp
[自检] 解释器   : C:\xlly\xlly-portable\runtime\winpython\python.exe
[自检] 网关     : C:\xlly\xlly-portable\xlly-saas\gateway\xlly-gateway.exe
[自检] 前端产物 : 有
[自检] 端口     : agent 8765 网关 8780（下面两行是 HTTP 探活）
         8780 healthz -> 000
         8765 status  -> 000
[自检] 完整启动 : 启动-Windows.bat web
```

（未启动时健康检查 000 是正常的；`启动-Windows.bat web` 起控制台 +
agent + 网关。零依赖：agent 本体只用 Python 标准库。）

---

## 二、可用状态（本次验证结论）

| 项 | 结果 |
|---|---|
| 全量回归 | **108 套件：106 绿 / 2 红**（两个红都是「本机没装 adb」，环境问题、与本版无关；A/B 见 `HANDOFF.md` §79.3） |
| 内置自检 `/audit` | **16 项全部在基线内**（零红线） |
| CLI 可发现命令 | **89** 个（补全清单与帮助一致） |
| 版本 | `0.30.0`（**三处同步**：`pyproject.toml` / `__init__.py` / `_BAK_TAG`；`pyproject` 原滞后在 0.28.7 一并修正） |
| 编译 | 全包 `compileall` 干净 |
| v2 真机清单（§8.2） | 做成**本机环回替代**逐项真跑（`tests/_lang_manual_checklist.py`，真 HTTP + 真独立进程）；真机项 4 类如实标「未验证」（见 §五） |

---

## 三、本次新增的能力（agent's lang v2，全部 opt-in）

- **可靠投递**：pull 任务租约回收（进程被杀不丢活：`attempts=1` 过期重取成
  `attempts=2`，桩完成计数=1 不双跑）；幂等 done 存档（重投命中缓存不重执行）；
  防重放（600s 时间窗 + 已见 id，`ts=0` 旧端豁免）；限流与审计各一个开关
  （默认关；审计只记指纹/长度，**密钥与正文不落盘**）。
- **进度与取消**：`want_progress` 节流上报（主侧 outbox 滚动出 progress 行）；
  合作式取消（未开工直接判 `cancelled` 不执行；跑中按间隔轮询、步骤间停）。
- **per-peer 子口令**（`/agents secret`）：一台泄漏只影响那一对；没配的对行为
  与旧版逐字节一致；配错对明确 `401`（实测）。
- **能力清单与路由**：`peer_caps` 拿对端真清单（**不触发**工具面加载，启动链
  红线不破）；`peer_route` 给可解释的排序建议（标签/新鲜/忙闲/版本漂移）。
- **编队观测**：`/fleet` 一屏（在线/离线/队列计数/版本漂移 `(!)`）；
  `/fleet trace <task_id>` 本机+远端轨迹按时间线合并（取不到如实标注）；
  `fleet_health` 事件动作（opt-in）。
- **分布式编排**：union **ASSIGN**（按 caps+路由学术派，远端不可达回退本机并
  如实记 evidence）+ 新架构 **fleet**（扇出共识，不足份数如实降级）——
  全离线假件验证；真机 A/B 待预算（§五）。
- **续用**：会话接力包（`/agents handoff` / `resume`，独立分支不覆盖）；
  记忆增量 `lessons` 交换（experimental，默认关）；目标模式远程步骤
  （`GOAL_REMOTE_STEPS=0` 默认关，验证永远本地做）。
- **发现与延迟**：UDP 广播信标（同网段自动发现，默认关；ttl 60s 只清自动条目）
  + 来源 IP 自动更新（只填空地址/自动条目，手填永不覆盖）；fetch **long-poll**
  （实测 0.8s 入队 → **1.06s** 取回；对比旧版「等一个轮询周期」）。
- **新增 6 个测试套件**（`reliable` / `caps` / `fleet_view` / `arch_fleet` /
  `handoff` / `discovery`，双处登记）+ 1 个手工环回清单夹具。

---

## 四、本次修好的真缺陷（挑重点，都带实测证据）

1. **`config.py` 五个新旋钮漏登 global 名单**：`apply()` 赋值静默变局部变量，
   模块默认值一直生效 → 服务端 `max_wait` 钳制失效（真设备实测 wait=8 未被钳，
   8.01s）→ 补登后 **5.02s**。已把「新旋钮五处登记」写进口径
   （常量 / global 名单 / apply / DEFAULTS / 设置面板）。
2. **控制请求 `ts=0`**：v1 的 `transport._control` 把时间戳填 0 → 新鲜度校验对
   控制口（fetch/result）失效。v2 发送真实时间戳；接收端把 `ts=0` 视为旧端
   端点（只跳过时间窗，**不跳过验签**）。
3. **测试夹具与真服务端不一致**：夹具 `/peers` 没把签名头传进路由（真服务端
   是传的）→ 表现为「谁调都 401」（M3 的 E-02 逮住）→ 夹具补齐。
4. **v1 三大缺口正式修复**（原设计稿 G1/G2/G3）：pull「取走即丢」→ 租约回收；
   重复投递双跑 → 幂等存档；worker「已接手」后异步结果不回传 → done 先落盘
   + best-effort 回连 + `task_status` 拉取三条路。

---

## 五、已知限制与**待你决定**的事

1. **真机未验证项（如实标注，不冒充验过）**：真 U盘↔云 handoff、真机长跑
   pull、跨网段 broadcast 发现、手机（Termux）侧 —— 本机环回替代已把清单
   [1][2][4]–[11] 跑出真实输出（HANDOFF §79.2），真机四类**未验证**。
   要跑真机时说一声（需要第二台真设备/云主机 + `XLLY_LANG_TEST=1` 桩执行器，
   零模型花费）。
2. **花钱项待预算**：分布式 union / fleet 架构的真机 A/B（云+U盘真模型）——
   先 `scripts/xlly_arch_menu.py` 估倍数，预算到位再跑；跑完在 RELEASE 报真数。
3. **发现信标只对同一网段有意义**：云主机/跨网段 UDP 广播不可用（如实局限）；
   Windows 首次监听会弹防火墙授权（可用 `/settings` 关掉 discovery）。
4. **对称口令**：per-peer 子口令已实现，但协议层仍是共享密钥 HMAC——
   不做逐台公私钥/端到端加密（非目标）；不做中继/多跳（v1 口径）。
5. **对端 usage 拿不到就 null**（pull 路径不带 usage 是已知边界）；不估算。
6. **证书轮换仍要手工重放** `tls/xlly-cloud.pem`（自签 + 固定指纹口径不变）。

---

## 六、30 秒验收

```bat
启动-Windows.bat check            :: 只看环境自检（不启动任何东西）
xlly-harness\run_tests.bat        :: 全量回归：期望 108 套，本机没装 adb 时
                                  :: health/quickstart 两条会红
```

进 CLI 之后：

```
/fleet            期望：本机一行 + 名册逐台一行（离线如实标原因）
/agents discover  期望：发现模式 off ｜ 端口 8766 ｜ 周期 15s ｜ TTL 60s
/audit            期望：16 项全部 ✓，「—— 全部在基线内」
```

Linux / macOS / Termux 用对应的 `启动-*` 脚本，语义一致。

---

## 七、留档

- 逐轮工程记录（每轮的「为什么/怎么修/怎么验/还剩什么」）：
  `xlly-harness/HANDOFF.md` §73–§79（v2 M1–M7）。
- 设计稿：`docs/agents_lang_v2_design.md`（§9 进度，M1–M7 ✅）；
  v1 行为说明书与 v2 后仍成立的口径：`docs/agents_lang_design.md` §8。
- 真机清单的本机环回替代夹具：`tests/_lang_manual_checklist.py`
  （手工跑，约 20 秒，不入回归）。
- 改动前的备份：`*.bak-20261017-m7-release`（8 件，含两份设计稿与 HANDOFF）。

---

## 八、Windows CLI 绿色包（2026-10-17 补）

用户口径是「要 CLI，不要网页」，因此单独出 **Windows CLI 发行包**（0.30.0）：

```
python scripts/build_win_package.py            # 完整包（自带运行时 + py-libs）
python scripts/build_win_package.py --no-net   # 运行时已在盘上
python scripts/build_win_package.py --thin     # 只带源码
```

产物：

- `dist_win/`：与盘根同布局，可直接双击
  `启动-CLI-Windows.bat`（或 `launchers\xlly.cmd`）进 CLI；
- `dist/xlly-win-cli-0.30.0-<时间>.zip` + `.sha256`（约 72 MB）。

包内 `data\` 是干净目录：**不含** `secrets.toml`、会话、历史、记忆；
`config.toml` 的 `api_key` / `[agents] token` 已清空。首次用 `/setup` 配 Key，
或手工只复制原盘 `data\secrets.toml`。本包不含 `xlly-saas` 网页与 Go 网关。

验收（本机实测）：包内 `/audit` 16 项全部在基线内；横幅 117 个工具；
从 zip 解压后同样可用。细节与四处真缺陷（运行时落点、审计顺序、
`xlly.bat` 混用 CRLF/LF 导致启动 stderr 噪声、v2 测试污染真实数据）
见 `HANDOFF.md` §80。
