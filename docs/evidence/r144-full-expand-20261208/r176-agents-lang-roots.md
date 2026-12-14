# R176 agents_lang 临时根与 arch_cli 串行化 · 验证记录（2026-12-12）

> 当前 Windows 共享工作树，非锁定提交树。harness HEAD `455dd3a0`，根仓 HEAD
> `360cb39`；两者都有大量并行未提交改动。本批只修改
> `tests/agents_lang_caps_test.py`、`tests/agents_lang_reliable_test.py`、
> `tests/audit_tmp_cleanup_test.py` 及本批文档/证据，未提交、push、tag、
> 改写历史或删除版本。

## 1. 候选与预检

R176 从 agents_lang 小族开始，而不是把 AST 粗筛的 130 个候选直接判红。

- `agents_lang_caps_test.py`：模块根 `xlly-lang-caps-*`，`__main__` 另建设备
  根 `xlly-lang-caps-dev-*`；假设备使用固定端口 18791。
- `agents_lang_reliable_test.py`：模块根 `xlly-lang-rel-*`。
- `handoff_security_test.py`：模块根 `xlly-handoffsec-*` 与 `case-*` 实际位于
  `<便携根>/runtime/tmp/handoff-security`，不在审计沙箱的系统 TMP 下。

`r176-preprobe.log` 记录：caps 与 reliable 均 rc=0 后留下对应目录；
handoff_security 的系统 TMP 扫描为 `ok=true / leftovers=[]`、本体 8 项 OK，
但这个结果**没有扫描其真实固定根**，所以未把它登记成“便携根已清理”的 case，
也不计入模块根覆盖数。

## 2. 有效 RED：3/63

新增 caps（prefix 元组同时检查模块根与 dev 根）和 reliable 两个 case 后，
完整清理回归首次结果为 **3/63 失败**：

```text
FAIL arch_cli_data ... rc=1 ... prefixes=('xlly_arch_cli_',) leftovers=[] stderr=
FAIL agents_lang_caps_data_and_dev ... rc=0 ... leftovers=[xlly-lang-caps-*, xlly-lang-caps-dev-*]
FAIL agents_lang_reliable_data ... rc=0 ... leftovers=[xlly-lang-rel-*]
```

日志 `r176-data-roots-red.log`，4194 B，SHA256：

```text
382C5DA9D21DDEFF7E18E3EEA626C11318CAEA635BB994054BC2486843225BB8
```

两个 agents_lang 失败是“功能 rc=0、目录仍在”。`arch_cli_data` 则是
**rc=1、无残留、stderr 为空**，不是临时目录泄漏；单独运行
`python tests/arch_cli_test.py` 通过，日志 `r176-arch-cli-rerun.log`，
7479 B，SHA256
`EA0192B6FC30F52F11D01F2E35F5D1DA436D17EFBBD648EB0B3B2F03F92C017B`。
结合其本地服务、复核线程和其他 case 并发运行的背景，本批把它移入
`SERIAL_CASES`。这是有实测支持的资源竞争处置，但**没有证明首次 rc=1 的唯一
根因**，也没有把它改写成目录清理失败。

## 3. 最小修复

- caps：导入 `atexit` 与 `_tmpclean.close_quiet/rmtree_report`；模块根先注册
  删除、后注册连接/日志关闭；`__main__` 的 dev 根创建后立即注册删除。
- reliable：同样只增加模块根退出清理，不改 A-01..14 的协议、路由、重试或
  断言。
- 清理回归：caps 与 arch_cli 加入 `SERIAL_CASES`；前者避免固定端口竞争，
  后者避免与并发 case 的本地服务/复核线程相互干扰。并行度、每例独立沙箱、
  240s 驱动超时、残留判据与输出顺序均未放宽。

没有修改产品运行时代码，也没有通过 skip、mock 掉清理断言或提高 120s
QUICK 套件超时取得绿色。

## 4. GREEN 与套件本体

完整清理回归两次均为 **63/63 通过、rc=0**：

- `r176-data-roots-green1.log`
- `r176-data-roots-green2.log`

两份均为 3165 B，SHA256 相同：

```text
14814822B915608489BC9EC8AABF14F2275E212660942F8E5AD4956C23A7B9DA
```

caps 套件本体 EXIT=0，末行 `agents_lang_caps（B-01..05）全部通过`；
日志 `r176-caps-full.log`，5625 B，SHA256：

```text
F60307A5990976DDFFCD1C09DAD823EF700366DDDF60A225CD61498B5015C50B
```

reliable 套件本体 EXIT=0，末行 `agents_lang_reliable（A-01..14）全部通过`；
日志 `r176-reliable-full.log`，12203 B，SHA256：

```text
0131729C9E0DA9FCD8AC503EB3C469793896941D6EF2318F10B4465FA35F5AB9
```

按当前 `CASES` 与既有分类：累计修复模块根 **52 个**，另有 3 个经真实
unittest 路径验证的既有 teardown，故已覆盖模块根 **55 个**；清理回归
**63 case** = 55 个模块根 case + 3 个审计/覆盖探针 + lesson + cost +
git_diff_route + atomic_ 局部目录 + zone_ 局部目录。

## 5. 最终 QUICK：577/577

最终测试字节状态运行：

```powershell
python tests/run_quick.py --json *> docs/evidence/r144-full-expand-20261208/r176-quick577.log
```

`R176_QUICK_EXIT=0`。独立 JSON/控制台对账（允许既有的“含 skip 标记”
说明后缀）结果：

```text
bytes 181016
sha256 E81C459FA8A7EDB7DCCBF6775ECE9307DDE7EAD708969D579853EC2B02FE779C
ok True total 577
suites 577 unique 577 bad 0
console_rows 577 json_rows 577 order_and_rc_same True
suffix_rows 4 [server_asgi, import_all_modules, run_single_test, quality_gate]
```

完整解析输出见 `r176-quick577-parse.log`。重点读数：

| 套件 | 结果 |
|---|---|
| `audit_tmp_cleanup_test.py` | 84.2s，rc=0 |
| `agents_lang_caps_test.py` | 2.0s，rc=0 |
| `agents_lang_reliable_test.py` | 6.4s，rc=0 |
| `agents_lang_discovery_test.py` | 10.7s，rc=0；观察器仍报告两个新目录，留 R177 |
| `agents_lang_task_result_test.py` | 0.3s，rc=0；观察器仍报告模块根，留 R177 |
| `handoff_security_test.py` | 0.9s，rc=0；固定便携根尚未纳入有效扫描 |
| `test_superagent_runtime.py` | 9.6s，rc=0 |
| `static_scan_guard_test.py` | 84.4s，rc=0 |
| `audit_cli_test.py` | 70.3s，rc=0 |
| `wal_checkpoint_test.py` | 1.1s，rc=0 |
| `server_asgi_test.py` | 0.4s，rc=0，含既有 skip 标记 |

首次严格正则只匹配 573 行，是因为另外 4 行带“含 skip 标记”后缀；JSON
本身 577/577。修正解析后缀后 577 行逐行一致，没有把该解析器问题写成测试
红点。

## 6. 边界与后续

- 未覆盖强杀、`__main__` 外异常、所有文件句柄竞争、其他操作系统或安装包。
- `handoff_security` 的真实固定根需要沙箱内重定向后单独核实；系统 TMP 绿
  不能替代。
- `agents_lang_discovery` 与 `agents_lang_task_result` 已有本 QUICK 观察器
  的新增目录线索，下一批按“真实进程外残留 → 最小清理 → GREEN”处理。
- 清理回归在本轮共享机器 QUICK 中 84.2s，虽低于 120s，但余量较紧；继续
  观察，不靠提高超时或弱化判据掩盖性能问题。
- 无产品 API、数据库 schema、用户可见文案、i18n key、第三方依赖或平台
  分支变化；无需因此重建可执行程序，但正式发布前仍须完成四端代码核对、
  打包与干净环境验收。
