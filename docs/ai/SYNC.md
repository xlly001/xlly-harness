# 三端同步（U盘/本机 ↔ 手机 ↔ 云）

> 三端 = 本机便携数据根、Termux 手机、云主机（`~/.ssh/config` 的 `cloud`）。
> 代码事实来自 `scripts/xlly_sync_all.py` 及其调用的四个子脚本；旧同步文档仅作历史参考。

## 一键顺序

```bash
python scripts/xlly_sync_all.py                  # 预演（默认不写）
python scripts/xlly_sync_all.py --go             # 真执行
python scripts/xlly_sync_all.py --go --with-db   # 云端数据连 SQLite 一起
python scripts/xlly_sync_all.py --list           # 只看四阶段
python scripts/xlly_sync_all.py --go --no-phone  # 只做本机 ↔ 云
python scripts/xlly_sync_all.py --go --no-cloud  # 只做本机 ↔ 手机
```

阶段顺序（故意先手机后云）：

1. **代码：本机 ↔ 手机** — `xlly_adb_sync.py --both`，union 合并，手机先备份，绝不删除手机文件。
2. **数据：本机 ↔ 手机** — `xlly_data_sync.py`，双向合并，冲突留 `.conflict-*`；机器专属文件不同步。
3. **代码：本机 → 云** — `xlly_deploy_cloud.py`，手机独有代码已先合入本机；云上代码是部署副本。
4. **数据：本机 ↔ 云** — `xlly_cloud_data_sync.py --both`；默认不碰 SQLite，`--with-db` 才停云服务做行级并库。

## 安全边界

- 默认预演；`--go` 才写；缺 adb/ssh 时真执行返回非零，不假装三端完成。
- 绝不同步：`config.toml`、`secrets.toml`、`agents_lang.json`、`tls/`、日志/会话/备份/锁文件。
- 冲突、旧一侧都留档；云数据写入前先备份，SQLite 先做一致快照。
- 本工具不替你 commit/revert；工作区有未提交改动会提示。
- 手机代码同步成功后，xlly_adb_sync.py 会在 Termux $PREFIX/bin/xlly 安装启动器；之后手机直接输入 xlly 进行式 CLI，xlly tui 进全屏 TUI。

## SSH 参数从哪来（2026-11-10 起）

云端两步（部署 / 云数据同步）与隧道**共用** `scripts/xlly_ssh.py` 的 argv 构造，
不再各自拼 `["ssh", HOST, ...]`：

| 选项 | 值 | 为什么 |
|---|---|---|
| `-o BatchMode=yes` | **仅非交互时加**（见下） | 缺口令/缺 agent 时**立刻失败**，而不是在无 pty 的子进程里无限挂起 |
| `-o ConnectTimeout` | 默认 10，**只在 `xlly_ssh.CONNECT_TIMEOUT` 定义一处**；隧道用常量 `TUNNEL_CONNECT_TIMEOUT="15"` 作为参数传入 | 建连上限，与"等口令"区分开；两种交互模式**都加** |
| `-o IdentityAgent` | **不注入**（2026-11-15 起；原为 Windows 注入 `\\.\pipe\openssh-ssh-agent`） | 见下方「IdentityAgent 撤除」；系统 ssh 默认就用该命名管道，用户 ssh_config 里的值也原样生效 |
| ssh 可执行文件 | Windows 优先 `%SystemRoot%\System32\OpenSSH\ssh.exe`（存在才用），否则 `which`；POSIX 一律 `which` | 系统 OpenSSH 认命名管道，Git/MSYS2 的 `ssh` 不认 |

### 交互与否怎么判（三档）

`BatchMode` 的取舍标准是「这台机器上有没有人能回答口令提示」，不是"越严越好"：

| 场景 | 判定 | `BatchMode` | 结果 |
|---|---|---|---|
| agent / 服务 / GUI / 管道启动（stdin 不是 tty） | `is_interactive()` → False | 加 | 缺口令时立刻报错，不再挂住 |
| 人在终端里手跑脚本（stdin 是 tty） | `is_interactive()` → True | **不加** | 保留 ssh 口令提示，与改造前一致 |
| 显式逃生阀 | 环境变量优先 | 按变量 | `XLLY_SSH_BATCHMODE=1` 强制开（非 tty 也能快速失败）、`=0` 强制关（临时看口令提示）；也认 `true/false`、`yes/no`、`on/off` |

实现约定：`is_interactive()` 只在**入口**调用一次，结果作为 `interactive=` 传给
`ssh_argv/scp_argv`；argv 构造本身不读 `sys.stdin`，仍是纯函数，可离线测三档。
`ConnectTimeout` 不受这三档影响，恒定注入。

事故背景：`cloud` 的私钥带 passphrase，用户手敲 ssh 由 Windows ssh-agent 代签所以"能连"，
而 agent 侧子进程拿不到口令时 ssh 不退出（实测挂 14 分钟+）。诊断存档见
`2026-11-10/cloud-conn-diagnosis/`。改动验收：`python tests/ssh_argv_test.py`。

### IdentityAgent 撤除（2026-11-15）

症状：agent 内报 `Permission denied (publickey)`，终端手 ssh 正常。

实测（Windows OpenSSH 9.5p2，`ssh -vvv`）：

1. `-o IdentityAgent=\\.\pipe\openssh-ssh-agent` 的值被再转义一次，运行期解析为
   `\\.\\pipe\\openssh-ssh-agent`，报 `unable to connect to pipe ..., error: 3`；
2. agent 不可达 → ssh 改用磁盘私钥签名；该钥带口令，`BatchMode=yes` 不许询问；
3. 服务端其实**已接受**该公钥（`Server accepts key`），失败发生在本地签名，
   但 ssh 最终只打印 `Permission denied (publickey)`，看起来像服务端拒绝；
4. 去掉该选项后同机同命令 10/10 成功；`ssh -G` 显示系统默认值本就是同一条管道。

处置：`ssh_opts()` 不再注入 `IdentityAgent`，完全复用系统 ssh 与 ssh_config。
新增 `classify_failure(rc, stderr)` 输出稳定诊断码（`publickey` / `keyfile` /
`agent` / `hostkey` / `dns` / `network` / `unknown`），部署与云数据同步失败时打印，
不再用一句"查口令"覆盖所有失败。回归红灯见 `tests/ssh_argv_test.py` 第 9/10 节。

复现与验收证据：`workspaces/2026-11-15/cloud-agent-ssh-connect/outputs/`。

## 相关子脚本

| 范围 | 脚本 |
|---|---|
| 代码/根级规则 | `scripts/xlly_adb_sync.py` |
| 本机↔手机数据 | `scripts/xlly_data_sync.py` |
| 云数据双向 | `scripts/xlly_cloud_data_sync.py` |
| 云端代码部署 | `scripts/xlly_deploy_cloud.py` |
| SQLite 行级并库 | `scripts/xlly_sqlite_merge.py` |