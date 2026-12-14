# 0.34 验收实测（逐条对账）

> 目的：回答「0.34 到底做了多少」。
> 口径：**只认 `docs/ai/NEXT-PHASE.md` §1.2/§1.3 自己列的验收标准**，
> 能跑命令的都当场跑了，跑不了写明原因。不引用 HANDOFF / RELEASE 的自我描述。
> 实测时间 2026-10-20，基线 HEAD `41aa86184`，版本 `0.34.0`。

## 汇总

| 结论 | 数量 | 占比 |
|---|---|---|
| 真过（有自动化或命令级证据） | **6** | 40% |
| 半成品（机制在、验收要求未覆盖） | **3** | 20% |
| 未做 | **6** | 40% |

一句话：**0.34 实际交付 = A 的索引层 + B.1 的 device_id + CI 门禁。**
安全侧只做到「不再新增泄露」，存量泄露（历史 + 未轮换的密钥）一个字没动；
分布式加固（B.2/B.3/C/D）基本没开始。

---

## 逐条对账

### A. 安全仓库收口

| # | 验收标准 | 实测 | 结论 |
|---|---|---|---|
| A1 | `git ls-files` 中 `data/`+`runtime/` 为空、`__pycache__`=0、`data/backups/` 不入库 | `0 / 0 / 0` | **过** |
| A2 | 轮换所有曾进入 `data/secrets.toml` 的密钥 | `git show 81f5ada2a:data/secrets.toml` 与当前 `data/secrets.toml` **逐字节相同**（`diff` 无输出） | **未做** |
| A3 | `git log --all -- data/secrets.toml` 无输出 | 仍有 **2 条**（`81f5ada2a` 写入、`8bdec9bde` 删除） | **未做** |
| A4 | Windows 增加 ACL 收口 | 原：全仓只有 `os.chmod`，Windows 上是空操作。**本次已补** `secure_file()` + `_apply_mode()` + `tests/secret_perm_test.py`；NTFS 上实测无继承项，但**仓库所在 `E:` 是 FAT32**，该卷物理上没有文件权限 | **半成品**（代码可用，介质不支持） |

> A2 那条是本节最硬的证据：**密钥从 0.30.0 入库到现在一次都没换过**，
> 同一个字符串同时存在于 git 历史、工作区、以及三端副本里。

### B. 设备身份 / per-peer secret / TLS 指纹

| # | 验收标准 | 实测 | 结论 |
|---|---|---|---|
| B1 | 同数据根重启 `device_id` 一致；删根重生成不重复 | `tests/device_id_test.py`、`tests/agents_lang_identity_test.py` 通过 | **过** |
| B2 | per-peer secret 有「生成 / 轮换 / 吊销」命令 | `grep -n "rotate\|revoke" xlly_harness/agents_lang/` 无命中 | **未做** |
| B2' | 握手失败区分「口令不匹配」与「不在名册」 | 已按 **400/401/403** 分档（`routes_agents_lang.py:10`）；但没有面向人的「口令不匹配」文案，也没有配套的生成/吊销入口 | **半成品** |
| B3 | TLS SPKI SHA-256 指纹可算可展示、错指纹 fail-closed | `grep -i "spki\|fingerprint"` 在 `transport.py` 无命中 | **未做** |
| B4 | 审计默认关；正文只存 sha1 前 8 位 + 长度 | `guard.py:167` `text_sha1 = sha1(...)[:8]` | **过** |

### C. 发现 / 编队 / caps 路由 / pull 队列 / handoff

| # | 验收标准 | 实测 | 结论 |
|---|---|---|---|
| C1 | `discovery=off` 时无监听端口 | 默认 `off`（`config.py:523`）；`Listener()` 只在 `cli/slash_commands.py:1407` 显式创建，不会自启 | **过（但属于"本来就没起"，不是修好的）** |
| C2 | `ARCH_FLEET_PEERS=""` 时明确报「编队不可用」 | `arch/fleet.py:92` `"ARCH_FLEET_PEERS 为空（空=架构不可用）"` | **过** |
| C3 | `rank_peers` 接进派活建议，但目标必须显式指定 | `arch/union.py:242` 用 `rank_peers` 校验后定 assignee；**派活前展示排名未做** | **半成品** |
| C4 | pull 队列健康指标（过期/重投/failed）进 `/fleet` 与 CLI | `registry.py` 有租约回收与 failed 状态；`routes_agents_lang.py:76` 的 fleet 视图只有 `device_id` 等，**无队列计数** | **未做** |
| C5 | handoff 包体上限硬校验、接收默认独立分支 | `handoff.py:20-24`（40 条 / 2000 字 / 128KB） | **过** |

### D. 跨系统测试矩阵

| # | 验收标准 | 实测 | 结论 |
|---|---|---|---|
| D | 能力 × 系统矩阵每格标 real/simulated 并有证据路径 | `docs/` 与 `docs/ai/` 下无矩阵文档；CI 只有 ubuntu+windows 自动化 | **未做** |

---

## 三个「看起来做了、其实是空的」案例

这三个比缺口本身更值得记，因为都是**验收会假绿**的那类：

### 1. 密钥轮换：文档说"按曾入库即泄露处理"，实际一次没换

`RELEASE-0.34.0.md` 里我写了"必须轮换"，但实测当前 `data/secrets.toml` 与 0.30.0 入库那份
**逐字节相同**。写"应轮换"和"已轮换"是两件事，前者不能当后者。

### 2. Windows ACL：`chmod 600` 在 Windows 上从来是空操作

全仓 6 处 `os.chmod(..., 0o600)`，在 Windows 上只动只读位。
更麻烦的是**修好也没用**：仓库在 FAT32 的 U 盘上，`icacls` 返回成功但文件变成
「无 DACL，所有用户完全控制」——比继承权限还糟。所以这项真正的结论是
**「便携版把数据根放 U 盘」与「密钥只有本人可读」在设计上冲突**，要选一条路。

### 3. `discovery=off` 的"通过"是虚的

验收标准是"off 时无监听端口"，确实成立——因为代码里根本没有自动启动发现的路径，
只有用户手敲 `/` 命令才会 `Listener()`。这不是"关闭做得干净"，是"功能没接上"。
把这种通过计入完成度会高估进度。

---

## 建议的补齐顺序（按「阻塞程度 × 代价」）

| 顺序 | 项 | 为什么排这里 | 代价 |
|---|---|---|---|
| 1 | A3 历史重写 + A2 密钥轮换 | 存量泄露，无法靠后续功能弥补 | 有工具（`scripts/history_scrub.py`，合成仓库 7/7 验过）；改哈希，三端要重克隆 |
| 2 | B2 secret 生成/轮换/吊销 | 没有它，轮换只能手改 toml，等于不可运维 | 纯代码，可离线测 |
| 3 | B3 TLS SPKI 固定 | 现在只认 CA 文件，指纹对不上会静默走明文风险判断 | 需要极小 DER 解析（零依赖可行） |
| 4 | C4 队列健康指标 + D 矩阵 | 让分布式从"能跑"变"可观测、可复现" | 偏文档 + 少量聚合代码 |

0.35/0.36/0.37 在这些之前不该启动——这是 NEXT-PHASE 自己写的门槛，不是加的。

---

## 复核命令

```bash
cd C:/xlly/xlly-portable/xlly-harness
git ls-files | grep -cE '^(data/|runtime/)'          # A1 -> 0
git ls-files | grep -c __pycache__                   # A1 -> 0
git show 81f5ada2a:data/secrets.toml | diff - data/secrets.toml && echo "未轮换"   # A2 -> 未轮换
git log --all --oneline -- data/secrets.toml         # A3 -> 2 条
python tests/secret_perm_test.py                     # A4 -> 通过（含 FAT 卷如实失败）
python tests/device_id_test.py                       # B1 -> 通过
python tests/agents_lang_identity_test.py            # B1 -> 通过
grep -rn "rotate\|revoke" xlly_harness/agents_lang/  # B2 -> 空
grep -rni "spki\|fingerprint" xlly_harness/agents_lang/transport.py   # B3 -> 空
grep -n "text_sha1" xlly_harness/agents_lang/guard.py                 # B4 -> 命中
ls docs/ai | grep -i matrix                          # D -> 空
```
