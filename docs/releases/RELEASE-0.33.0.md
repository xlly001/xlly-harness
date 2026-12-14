# XLLY 0.33.0 —— 手机 Web 控制台 + 三端同步收口

> 本版不新增架构能力，主线两件事：
> **① 把 0.32.0（21:37）之后真正落盘、但没上三端的改动补齐；**
> **② 用哈希清单三遍比对（身份 / 代码 / 数据），先确认“哪端落后、落后在哪几个文件”，
> 再按双向 union 合并——手机侧的手机适配改动一律保留、冲突留档，不做单向覆盖。**

## 一、手机 Web 控制台（`xlly_harness/web/static/index.html`）

内置 Web 控制台从桌面版（210 行）整体重写为**移动优先**（550 行）：

- 单列消息流 + 固定输入栏（`textarea` 自适应行高），`viewport-fit=cover` 适配刘海屏；
- 会话抽屉（左上 `☰`，可新建/切换），顶栏连接指示灯 + 会话名 + 状态位；
- 触屏优化（`-webkit-tap-highlight-color: transparent`、`overscroll-behavior: contain`）；
- 前端直接走 `/v1` 接口（`fetch` + 流式），不再依赖已退役的旧静态资源。

## 二、`xlly-saas` Web 控制台修复

- 鉴权失败/后端未连接：右上角「未连接 · 去设置」入口（commit `fa6b6944`）；
- 流式失败路径收敛，Markdown 渲染补 XSS 用例；
- 前端闸门：`vue-tsc` 类型检查（能看进 `.vue` 内部）+ 10 个用例
  （设计令牌 / 命令索引 / 密度 / 导航 / 轮询 / SW / 流式失败 / 分段加载 / 路由覆盖 / Markdown XSS）；
- 网关：配置解析与 `/ws/terminal` 修复，新增 `pure_test.go`；补 `build-all.cmd` / `start.sh`；
  `gateway/dist/`（跨平台二进制 26MB）不入库。

## 三、三端同步（本版的实际动作与实测结果）

比对口径：排除 `.git / runtime / data / __pycache__ / *.bak-*` 后按 **MD5 清单**逐文件比；
数据根按“只在一侧 / 同名不同”分类，绝不按 mtime 一把梭。

### 第 1 遍：身份/版本指纹

| 端 | 版本 | 位置 |
|---|---|---|
| U 盘 | 0.32.0 → **0.33.0** | `C:\xlly\xlly-portable\xlly-harness`（HEAD `dbf495c8` → `5d5c7ba8`） |
| 云 | 0.32.0 → **0.33.0** | `/opt/xlly/xlly-ubuntu-20261019-*.xllypkg`（取 `/opt/xlly` 下最新包；每次重打包密文指纹都会变） |
| 手机 | 0.32.0 → **0.33.0** | `~/xlly-agent`（`__version__` / `tui_app.VERSION` 实测一致） |

### 第 2 遍：代码哈希清单

- **U 盘 ↔ 手机**：同步前 1293 vs 1292 文件，同名不同 5（全是本次版本位文件，手机是 0.32.0 旧值）；
  同步后 1051 vs 1051，**同名不同 0**（排除 `.pre-0284` 等旧备份与 .git 元数据）。
- **U 盘 ↔ 云**：同步前仅 `web/static/index.html` 不同（云端旧）；本版随包部署后**一致**。

### 第 3 遍：数据根

- **手机**：仅在手机 949 个文件（回捞 985 个含冲突侧）、仅在 U 盘 256 个（推送 266 个）、
  同名不同 36 个（U 盘较新 10 / 手机较新 26，旧侧全部留 `.conflict-*`）；
  **手机侧 949 个独有文件全部回捞到 U 盘 `data/`（含手机专属适配），一个都没删。**
- **云**：推送/补齐 21 项（skills 9、goals 3、goal_states 3、tasks 1、safety_state、goal_state、DB 快照）；
  **5 个 SQLite 行级并库**：`history.db` messages **10956**（+B 1398）、`memory.db` 93、`vectors.db` 83。
- **云端坏库修复**：`episodic.db`（malformed，打不开）与 `user_model.db`（page 引用损坏）
  在 10-18 起就是坏的，云端无法自行读出；本版用 U 盘已合并的健康库替换
  （episodes 128 / context_snap 40），替换后 `pragma integrity_check` 全部 **ok**。
  旧版留档：`/root/xlly-sync-20261019-222320.tar.gz`（11 项）。
- **待办（需手停手机 agent）**：手机侧 SQLite 写回。手机 agent 正由你的 `xlly` 会话持有
  （port 8922），运行时覆盖库会坏库，所以这次只做了「手机→U 盘」单向行级并库。
  关掉手机 agent 后一条命令补齐：
  `python scripts/xlly_sqlite_merge.py --from-current --go --adb <adb>`。

命令：

- 代码：`python scripts/xlly_adb_sync.py --both --go --verify`
- 手机数据：`python scripts/xlly_data_sync.py --skip-db --go`
- 云端：`python scripts/xlly_deploy_cloud.py`（打包+部署+重启+自证）
- 云端数据：`python scripts/xlly_cloud_data_sync.py --both --with-db --go`
- 修脚本盘符：`scripts/xlly_sqlite_merge.py` 原来写死 `L:\xlly-portable`，换 E: 盘后不可用；
  现按“便携根 = `xlly-harness` 上一级”推导，`XLLY_DATA_DIR` 可覆盖。

## 四、版本同步位置

`0.33.0` 共四处：`pyproject.toml` / `xlly_harness/__init__.py` / `xlly_harness/cli/tui_app.py`（VERSION）
/ `xlly_harness/tools/files.py`（`_BAK_TAG`）；打包清单加入本文件。

## 五、验证

- 三端 `xlly_harness.__version__` 均为 `0.33.0`；本地 `:8765/v1/status`、云端 `:443/health` 均 ok；
- 云服务 `xlly-lang` active；云端 7 个库 `integrity_check` 全 ok（episodic 128 / history 10956）；
- 手机侧 `compileall` + 关键套件随 `--verify` 跑；手机 `RELEASE-0.33.0.md` 已到位。