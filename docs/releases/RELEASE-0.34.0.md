# XLLY 0.34.0 —— 可信基线 + 稳定设备身份 + CI 双系统门禁

> 本版只做一件事：把仓库从「在本机能跑」变成「可以交给别人验证」。
> 三条主线：**① 敏感/运行态文件停止进版本库；② 每台设备一个不随主机名/IP 变化的 `device_id`；
> ③ CI 从「只在 Ubuntu 跑 eval + smoke」扩到「Ubuntu + Windows 跑五道门」。**
>
> 口径：本文所有数字来自 `C:\xlly\xlly-portable\xlly-harness` 的实际命令输出，不使用旧 HANDOFF/README 的说法。
> 审计基线：`pyproject.toml` = `0.34.0`，分支 `feature/uia-recording`，HEAD `41aa86184`（2026-10-20）。

---

## 一、仓库可信基线（0.34 P0-1，索引层已完成）

### 1.1 实测改了什么

| 项 | 出库前（`8bdec9bde^`） | 出库后（HEAD） |
|---|---|---|
| Git 跟踪文件数 | **4474** | **1378** |
| 停止跟踪 | — | **3096** 个（`data/`、`runtime/`、`mode_jobs/`、`bugscan/`、`.selftest/`、`__pycache__/`） |
| 该提交本身 | — | 3120 files changed, **+340 / -479,189** |

**注意：这是「出库」不是「删文件」**——工作区里的 `data/`、`runtime/`、`bugscan/` 全部原地保留，
只是不再进版本库。所以 `-479,189` 行不代表代码被删。

### 1.2 `.gitignore` 新增（2026-10-20，明确标注为 0.34 P0）

```text
data/
mode_jobs/
bugscan/
.selftest/
*.db
*.db-shm
*.db-wal
secrets.toml
.env
```

关键点：旧 `.gitignore` 只对**未跟踪**文件生效，对已被跟踪的 4474 项**完全无效**；
`data/` 此前压根没有规则。所以「加忽略」和「`git rm --cached`」必须同时做，缺一条都不算修好。

### 1.3 验收（三条命令，可当场重跑）

```bash
git ls-files | grep -cE '^(data/|runtime/)'   # -> 0
git ls-files | grep -c __pycache__            # -> 0
git ls-files data/secrets.toml                # -> 空输出
```

实测全部满足。

### 1.4 [!!] 本项**没有**做完的部分（必须如实记）

| 遗留 | 实测证据 | 后果 |
|---|---|---|
| **密钥仍在 git 历史里** | `git log --all -- data/secrets.toml` 仍返回 2 条：`81f5ada2a`（0.30.0 基线首次写入）、`8bdec9bde`（本次删除） | 任何人 clone 后 `git show 81f5ada2a:data/secrets.toml` 就能取回原文。**索引干净 != 泄露已止** |
| 历史重写未做 | 无 `git filter-repo` 痕迹，`git log --all` 仍有那条 | NEXT-PHASE 0.34 A.3 的「二选一」尚未执行 |
| 密钥轮换未验证 | 轮换是仓库外动作 | 本文**不主张**已轮换。按「曾入库即视为泄露」的口径，仍应轮换 |
| Windows ACL 未做 | `config_loader` 仍是 POSIX `chmod 600`，Windows 空操作 | Windows 上密钥文件权限靠默认继承 |

> 结论：0.34 的 P0 只完成了「不再新增泄露」，**「存量泄露」还在**。下一版第一优先级仍是重写历史 + 轮换。

---

## 二、稳定设备身份 `device_id`（0.34 B.1，已完成）

### 2.1 为什么需要

`agents_lang` 此前认设备靠主机名/IP，DHCP 换地址或改主机名后对端就认不出来了；
而 `secrets` 又不能当身份（换机器要重发口令）。所以需要一个**持久、独立、不敏感**的身份文件。

### 2.2 实现（`xlly_harness/agents_lang/identity.py`，新增）

- 位置：`<data_root>/device_id`，走 `config.ROOT_DIR`，跟随 `XLLY_DATA` / 便携 `data/`，不写死路径；
- 格式：`^[A-Za-z0-9._-]{8,64}$`，非法值直接拒用并重生成；
- 写入：`tmp + fsync + os.replace`（原子替换，断电不会留半截文件）；
- 语义：**同一数据根重启不变**；**换数据根重新生成**（不同设备天然不同）；
- **不是 secrets**：只做识别，不做认证；口令仍走 HMAC + per-peer secret。

### 2.3 对外暴露

| 位置 | 内容 |
|---|---|
| `agents_lang/service.py:47` | `status` / `hello` 回包的 `extra.device_id` |
| `server/routes_agents_lang.py:76` | `/v1/agents/lang/fleet` 侧的 `device_id` |
| `docs/ai/DISTRIBUTED.md` | 协议约定补充 |

### 2.4 测试

| 套件 | 钉住什么 |
|---|---|
| `tests/device_id_test.py` | 同根两次启动一致；换根重生成且不重复；非法值被拒；原子写不留 tmp |
| `tests/agents_lang_identity_test.py` | `hello` / `status` / fleet 三处都带 `device_id`，且与文件内容一致 |

---

## 三、CI 从单系统扩到双系统 + 五道门

| | 0.33.0 | **0.34.0** |
|---|---|---|
| 系统矩阵 | `ubuntu-latest` × py3.11 | **`ubuntu-latest` + `windows-latest`** × py3.11 |
| 超时 | 无 | **30 分钟**（`timeout-minutes: 30`，防挂起吞满额度） |
| 检查项 | eval 静态层 + smoke | **五道门**（见下） |

五道门（`.github/workflows/ci.yml`）：

1. `python tests/eval/run_eval.py` —— 静态基准层
2. `python tests/smoke_test.py` —— 冒烟
3. `python tests/run_quick.py --strict` —— **快组 184 项，清单漂移即失败**
4. `python scripts/gen_ai_docs.py --check` —— 文档事实/契约漂移即失败
5. **仓库卫生** —— 敏感/运行态路径重新入索引即失败

> 第 3、4、5 条是本版新增的「不许退化」闸门：以前数字靠人记得住，现在靠 CI 红。

### 3.1 契约测试补齐

| 新增/强化 | 作用 |
|---|---|
| `tests/repo_hygiene_test.py` | 断言 `data/`、`runtime/`、`__pycache__`、`secrets.toml` 不在索引；把第 5 道门做成可本地复跑 |
| `tests/sync_contract_test.py` | 三端同步契约（清单口径、排除项、冲突留档） |
| `tests/agents_lang_identity_test.py`、`tests/device_id_test.py` | 见 §2.4 |

### 3.2 套件总数

`tests/run_quick.py` 模块级实测：**QUICK 185 + FULL 5 = 190**（本版补了 `secret_perm_test.py`，见 §6.1）。
（旧文档常写 182/185/189，均过期；本版起以 `docs/ai/FACTS.md` 为准，该文件由脚本生成。）

---

## 四、同批带出的功能（0.33.0 -> 0.34.0 共 102 个提交）

本版**不新增架构能力**，但 0.33 之后积累的改动随版本一起落地，主体是 TUI：

| 方向 | 代表改动 |
|---|---|
| TUI 交互 | opencode 风格键位与命令别名（`/help` 面板、`/themes`、`/tree`、`/mcp`、`/doctor`、`/export`、`/resume N`、`/switch name`）、空输入 `Tab` 循环架构、`Ctrl+Z/Y` 输入撤销重做、`/undo` 可选回滚文件 |
| TUI 呈现 | 工具块折叠态露出摘要（编辑显示 `+N/-N`）、代码修改红删绿增、输出块颜色族、窄屏 footer 只留三按钮、自动压缩只进 footer 不刷屏 |
| TUI 设置持久化 | 主题/鼠标/光标样式、时间戳/思考/工具详情、侧栏开关、滚动速度与加速、leader 等待时间、attention 响铃与 OSC 9 桌面通知（默认关） |
| 会话 | 从**第一条用户消息**自动命名会话，CLI/TUI/WebUI 三界面显示 `title`；文件名仍稳定不变 |
| 三端同步 | 新增 U 盘/本机 <-> 手机 <-> 云 的编排；云端并库补齐 7 库并比较快照；adb 同步后自动安装 Termux 的 `xlly` 命令 |
| 修复 | `xlly tui` 子命令与 `XLLY_UI=tui` 真正启动 TUI v2；手机触摸滚动不再把半截 SGR 序列灌进输入框；设置菜单瘦身、切模式静默、修配置 404 |

---

## 五、版本位

0.34.0 共四处（本版补齐第四处）：

| 文件 | 行 | 本版动作 |
|---|---|---|
| `pyproject.toml` | 7 | `0.33.0` -> `0.34.0` |
| `xlly_harness/__init__.py` | 1 | `0.33.0` -> `0.34.0` |
| `xlly_harness/cli/tui_app.py` | 47 | `VERSION = "0.34.0"` |
| `xlly_harness/tools/files.py` | 40 | `_BAK_TAG` **`0.33.0` -> `0.34.0`**（发布时漏改，本次补；只影响备份文件名后缀 `<name>.bak-0.34.0-1`） |

---

## 六、验证

| 项 | 命令 | 结果 |
|---|---|---|
| 版本位三处一致 | grep 三个文件 | [ok] 均 `0.34.0` |
| 索引卫生 | `git ls-files` 三条 grep | [ok] `0` / `0` / 空 |
| 套件计数 | 模块级加载 `run_quick` | [ok] 185 + 5 = 190 |
| CI 矩阵 | 读 `.github/workflows/ci.yml` | [ok] ubuntu + windows，30 分钟超时 |
| device_id 落点 | grep `identity.py` / `service.py` / `routes_agents_lang.py` | [ok] 三处齐 |
| 历史泄露 | `git log --all -- data/secrets.toml` | **[!!] 仍 2 条，未清理（见 §1.4）** |

### 6.1 补充：A.4 密钥权限收口（本版补做）

原发布里 A.4「Windows 增加 ACL 收口」是**完全没做**的：全仓只有 POSIX `chmod 600`，
而 `os.chmod` 在 Windows 只动只读位，600 等于没设。本版补上：

| 位置 | 改动 |
|---|---|
| `platforms/base.py` | 新增 `secure_file(path) -> (ok, detail)`：POSIX 走 `chmod 600` |
| `platforms/win/adapter.py` | 覆盖为 `icacls /inheritance:r /grant:r <用户>:F SYSTEM:F Administrators:F`，并**回读 ACL 复核** |
| `config_loader.py` | 新增 `_apply_mode()`；`_write_file(..., chmod=0o600)` 与 `_ensure_secrets_file()` 都改走它 |
| `tests/secret_perm_test.py` | 新增，已登记进 QUICK（185） |

为什么要回读复核：`icacls` 在**不支持 ACL 的卷上照样返回 0**。实测仓库所在 `E:` 是 **FAT32**
（卷序列号 `1EED-2B43`，就是那块 OTG U 盘），设完仍是
「未设置任何权限。所有用户都具有完全控制权限。」——即**无 DACL，任何本地账户可读**。
只看返回码会把这种情况报成"已收口"。所以 `secure_file()` 现在把这种卷**如实报失败**，
测试里也钉住了「结论必须与卷的真实能力一致」。

> **硬限制（设计级，不是 bug）**：便携版把数据根放在 U 盘上，而 FAT32/exFAT 没有文件级
> 权限。也就是说**「密钥文件只有本人可读」在 U 盘上物理上做不到**。要成立只有三条路：
> ① 桌面端把数据根放 NTFS（`XLLY_DATA` 指本地盘）；② 密钥文件加密存盘；③ 明确接受并写进文档。
> 这条需要拍板，本版先做到「不再假绿」。

---

## 七、0.34 还剩什么（按 NEXT-PHASE 原定验收标准，本版**尚未达成**）

`docs/ai/NEXT-PHASE.md` 的 0.34 有 A/B/C/D 四块，本版只完成 **A（索引层）+ B.1 + CI 门禁**：

| 项 | 状态 |
|---|---|
| A. 仓库收口 | 部分：索引已干净；**历史重写、密钥轮换未做**；Windows ACL **本版已补**（NTFS 生效，U 盘 FAT32 上物理不可能，见 §6.1） |
| B.1 `device_id` | 完成 |
| B.2 per-peer secret 生成/轮换/吊销命令 | **未做**（`agents_lang/` 下无 `rotate`/`revoke` 实现） |
| B.3 TLS SPKI 指纹固定 | **未做**（全仓无 `spki` 相关代码） |
| C. 发现/编队/caps 路由/pull 队列/handoff 加固 | **未做**（`discovery=off`、`ARCH_FLEET_PEERS=""` 默认值原样） |
| D. 「能力 × 系统」测试矩阵 real/simulated | **未做**（只有 CI 的 ubuntu+windows 自动化，Termux/macOS 无真机清单） |

> 所以严格按原定验收标准，0.34 **不可宣告完成**；本版是「0.34 第一步」。
> 0.35/0.36/0.37 按原路线图**不启动**，先把 A 的存量泄露和 B.2/B.3 补齐。

---

## 八、复核命令

```bash
cd C:/xlly/xlly-portable/xlly-harness
python -c "import xlly_harness; print(xlly_harness.__version__)"
git rev-parse --abbrev-ref HEAD; git log -1 --format='%h %ad %s' --date=short
git ls-files | grep -cE '^(data/|runtime/)'; git ls-files | grep -c __pycache__
git log --all --oneline -- data/secrets.toml      # 预期 2 条（存量泄露证据）
python tests/repo_hygiene_test.py
python tests/device_id_test.py
python tests/agents_lang_identity_test.py
python tests/run_quick.py --strict
```
