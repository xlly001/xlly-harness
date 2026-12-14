# RELEASE 0.46.0 — 开发中草稿（未发布）

> 版本单一源：`pyproject.toml` = 0.46.0。
> **状态：开发基线，不是正式发布。** 本文件为满足版本一致性门禁而建立，
> 只记录已核实的当前工作树事实；没有 tag、没有正式产物、没有发布验收结论。
> 上一正式版：[0.45.2](RELEASE-0.45.2.md)。

## 1. 本草稿覆盖范围

本版自 0.45.2 以来包含多条并行开发线。本文件**不是完整的累计变更清单**；
完整需求/任务/验收以便携根 `.trae/specs/spec.md`、`tasks.md`、`checklist.md`
与本仓 `CHANGELOG.md` 为准。此处只登记 2026-12-08 已由本会话实测的 R144–R148：

- TUI 实时与历史工具详情接入 bounded `full`，保留 preview 折叠、旧事件回退、
  控制字符清洗与缓存失效；
- SaaS / 旧 ChatView 保存并优先展示 `full`，历史 tool content 保存最多 8000 字符；
- 修正工作区文件/二进制预览静态对账的中文措辞误报，补契约负向自测；
- 修复空/残缺 openai、ollama provider 配置导致 `config.apply` KeyError；
- goal 配置绑定测试在空数据根使用内存最小 agent fixture，不再静默跳过；
- 根文档版本指针统一到 0.46.0 开发基线；修复启动器 README 标题解析与
  `if exist` 可选解释器候选的致命缺失误报。

## 2. 已执行验证（当前工作树，非锁定提交树）

| 范围 | 实测结果 | 限制 |
|---|---|---|
| TUI 工具刷屏/展开 | 36 项断言 EXIT=0；`tui_app_test` 等相关套件通过 | 未做真实 pty/三平台真机 |
| SaaS | `chat-tool-full` 4/4；工作区契约正负自测 9/9；`web-alignment` 285/285；`vue-tsc` EXIT=0 | R156 前历史读数；后续 run-all 已增至 14/14 |
| provider / goal | `config_provider_empty` 13 项；goal 空根与真实根均 19/19；配置与 CLI 相关回归通过 | 不证明真实模型远端可用 |
| Python 门禁 | manifest / ai_docs / code_budget / layering / platform_concentration / no_new_deps / static_scan_guard EXIT=0 | 均为当前工作树读数 |
| QUICK 576（R147 后、R148 前） | 574 过 / 2 红：版本漂移与 append_file 旧断言 | 历史读数，已被 R148 后复验取代 |
| QUICK 576（R148 后） | **575 过 / 1 红**；当时唯一红为 `tool_scheduler` append_file 旧事实断言 | 历史读数；R152 已按 R143-L1 规格迁移该过时登记事实，未改风险等级 |
| **QUICK 577（R155，R153/R154 后）** | **577/577 rc=0**；`audit_tmp_cleanup` 6.2s，六个已修数据根在聚合观察器中无对应新增目录 | 历史基线；R157 后完整结果以 R157 证据为准 |
| **QUICK 577（R157）** | **577/577 rc=0**，JSON 与控制台逐套件一致；清理回归 17.8s、`audit_cli` 63.2s；WAL **15/15**；真实 `_serve_shutdown` 冒烟 WAL 消失 | 历史 R157 读数；随后 R158 又改了测试退出清理 |
| **QUICK 577（R158）** | **577/577 rc=0**，JSON 与控制台 577 行一致；清理回归 **17/17**、18.5s，`audit_cli` 54.4s、static 71.0s | 历史 R158 读数；随后 R159 又扩充清理 case |
| **QUICK 577（R159）** | **577/577 rc=0**，JSON 与控制台 577 行一致；清理回归 **21/21**、20.4s，`audit_cli` 53.0s、static 72.2s | 历史 R159 读数；随后 R160 增加 arch 棘轮与 2 case |
| **QUICK 577（R160）** | **577/577 rc=0**；清理回归 **23/23 + arch 14/14 棘轮**、22.9s；static 80.7s、budget 5.6s、layering 2.9s | 历史 R160 读数；随后 R161 增加 3 个非 arch case |
| **QUICK 577（R161）** | **577/577 rc=0**；清理回归 **26/26**、26.4s；wal 15/15；`audit_cli` 73.2s、static 88.6s、budget 6.0s | 历史 R161 读数；随后 R162 增加 4 个非 arch case |
| **QUICK 577（R162）** | **577/577 rc=0**，JSON 与控制台各 577、顺序一致；清理回归 **30/30**、34.1s；`audit_cli` 65.4s、static 83.8s、budget 5.6s | 历史 R162 读数；随后 R163 增加 5 个非 arch case |
| **QUICK 577（R163）** | **577/577 rc=0**，JSON 与控制台各 577、顺序一致；清理回归 **35/35**、41.5s；`sqlite_conn` 17/17；`audit_cli` 53.5s、static 83.4s、budget 5.6s | 历史 R163 读数；随后 R164 增加 lesson/cost 两个 case 与扫描根能力 |
| **QUICK 577（R164）** | **577/577 rc=0**，JSON 与控制台各 577、顺序一致；清理回归 **37/37**、44.8s；lesson 1.1s、cost 3.9s；`audit_cli` 55.6s、static 75.0s | 历史 R164 读数；随后 R165 增加 3 个 Git case 与只读重试 |
| **QUICK 577（R165）** | **577/577 rc=0**，JSON 与控制台各 577、顺序一致；清理回归 **40/40**、61.0s；git_log/blame/diff 6.5/3.5/3.7s；`audit_cli` 49.4s、static 69.3s | 历史 R165 读数；随后 R166 增加 show/snapshot 两个 case |
| **QUICK 577（R166）** | **577/577 rc=0**，JSON 与控制台各 577、顺序一致；清理回归 **42/42**、71.2s；show/snapshot 4.2/4.0s；`audit_cli` 64.0s、static 90.4s | 历史 R166 读数；随后 R167 增加 git_diff_route 局部目录 case |
| **QUICK 577（R167）** | **577/577 rc=0**，JSON 与控制台各 577、顺序一致；清理回归 **43/43**、68.3s；route 1.7s；`audit_cli` 57.8s、static 78.8s | 历史 R167 读数；随后 R168 增加 3 个守卫模块根 case |
| **QUICK 577（R168）** | **577/577 rc=0**，JSON 与控制台各 577、顺序一致；清理回归 **46/46**、77.0s；atomic/config/json 3.6/0.9/4.0s；`audit_cli` 53.1s、static 78.8s | 历史 R168 读数；随后 R169 增加 event/checkpoint 两个 case |
| **QUICK 577（R169）** | 首跑 **576/577、1 红**（superagent HITL 固定窗口断言），其余 576 项 rc=0；独立整套 3/3、单例 15/15 后，R170 编辑前完整复验 **577/577 rc=0**，清理回归 **48/48** | 首跑红不抹去；复验不是 R170 最终字节状态证明，采样修复见 R170 |
| **QUICK 577（R170）** | R170+R171 合并 **577/577 rc=0**，JSON 与控制台各 577、顺序一致；superagent 8.2s，无 HITL 失败；日志 SHA256 `F5B3B241CE786326477420E41485052B540B4D26039EA9F2A108269D3AAB3B9F` | 不把启动于编辑前的 R169 retry2 当作 R170 证明；首跑红点仍保留 |
| **QUICK 577（R171）** | 同一最终字节状态 **577/577 rc=0**；清理回归 **53/53**、94.6s，相关 12 套件 EXIT=0；模块根修复 45、覆盖 47 | 历史读数；随后 R172 增加四个修复 case 与一个已有 teardown case |
| **QUICK 577（R172 首跑）** | **576/577、1 红**：清理套件 >120s rc=124，其余 576 项 rc=0；单独串行 107.71s 通过 | 历史红点；随后以 4 worker 有界并发治理，未抬高超时 |
| **QUICK 577（R172 复验，历史）** | 表面 **577/577 rc=0**、清理 57.4s；后发现并行调度串行分支假绿，handoff/lesson/ssa/badpy/cov 结果被 `ok=name` 覆盖 | **不得作为全部 case 有效证据**；由 R173 修复调度后重跑。首跑 >120s 红点与独立套件证据保留 |
| **QUICK 577（R173）** | **577/577 rc=0**，JSON/控制台各 577、顺序一致；清理 **75.7s**、superagent 10.7s、static 111.7s、audit_cli 92.4s；日志 SHA256 `C563C350744BD612019B3060E2569D5DE69503B6120171F5EB5C71C172B52385`；同版本三次独立清理 59/59 与并行/串行失败注入通过 | R174 又增加两个局部目录 case，故 R173 不是最新 CASES 字节状态的最终证明 |
| **QUICK 577（R174）** | **577/577 rc=0**，JSON/控制台各 577、顺序一致；清理 **72.0s**、superagent 10.8s、static 98.7s、audit_cli 79.8s；日志 SHA256 `6A2ED9039685A4117CA64C8F367D98253F4E4B575F5B3750E7EF75562C426643` | 历史基线；R175 又改了 history/app/asgi 与 WAL/ASGI 测试 |
| **QUICK 577（R175）** | **577/577 rc=0**，JSON/控制台各 577、顺序一致；WAL 0.7s（23/23）、ASGI 0.4s、清理 64.5s、superagent 8.9s；日志 SHA256 `3E0F492FCF09264DA8A4D1B4EF3763D10F5887B7A8893B0ED148BF3CA018942B` | 历史基线；R176 又改了 agents_lang 两套件与清理 case |
| **QUICK 577（R176）** | **577/577 rc=0**，JSON/控制台各 577、顺序及 rc 一致；清理 **63/63、84.2s**，caps 2.0s、reliable 6.4s、superagent 9.6s；日志 181016 B、SHA256 `E81C459FA8A7EDB7DCCBF6775ECE9307DDE7EAD708969D579853EC2B02FE779C`；累计修复模块根 52、覆盖 55 | 当前 Windows 共享工作树；`handoff_security` 固定便携根未有效扫描，discovery/task_result/T823、cot、uvicorn E2E、真实 kill、三平台/安装包、FULL、干净树未完成 |
| SaaS / 网关（R156） | run-all **14/14**；route-coverage strict 死调用 **0**；路由契约自测 **12/12**；Go test/vet EXIT=0；隔离 Vite build EXIT=0 | 未做真实浏览器 DSH 启停；未替换并行线 `gateway/public` 产物 |
| R148 启动器/版本 | `check_launchers_test` **10/10 OK**；根仓与 harness `check_version.py` 均 **EXIT=0**；真实仓 `_analyze` problems=[] | 不等于三平台真机启动验收 |

原始日志、SHA256 与翻车记录见
[`docs/evidence/r144-full-expand-20261208/README.md`](../evidence/r144-full-expand-20261208/README.md)
及 [`docs/evidence/r144-full-expand-20261208/r147-quick576-2red.md`](../evidence/r144-full-expand-20261208/r147-quick576-2red.md)。
0.46.0 证据入口见 [`docs/evidence/0.46.0/README.md`](../evidence/0.46.0/README.md)。

## 3. 发布前仍必须完成

1. 在**锁定的干净提交树**重跑完整 QUICK / 发布门禁。【2026-12-09 R152/R155 更新】
   `append_file` 冲突已核对 R143-L1/T786 的既定补表结论并完成测试事实迁移：
   auto/manual 仍审批、full 仍串行，真正未登记工具的 critical 反例保留；
   当前共享工作树 QUICK 已达 577/577，但**干净提交树重跑仍未完成**。
2. 补齐自 0.45.2 以来所有并行线的正式 release notes，不能只保留本会话摘要。
3. 核对根 README、QUALITY、CHANGELOG、工具清单与实际提交内容；QUALITY 维度分
   仍是 0.44.2 快照，发布前需决定是否重新评分。
4. Windows / Linux / macOS / Termux 四端代码与安装包按项目流程重建、反算哈希、
   校验包内内容并做干净环境冒烟；当前**没有** 0.46.0 正式产物。
5. 未执行 git push、tag、历史改写或任何版本删除。

## 4. 升级与兼容

- `Msg.full` 追加在 TUI 消息 dataclass 末尾，旧位置参数不变；旧服务端/历史消息
  缺 `full` 时回退 preview。
- 事件 `full` 在非 `FULL_TOOL_OUTPUT` 时最多 8000 字符；历史回放的 full 也限
  8000 字符，且 history 内容本身可能已被截断，**不是原始工具全文**。
- provider 缺段时使用既有默认值；未新增配置键、第三方依赖或平台分支。
- R157 起服务正常关停会额外关闭 `user_model.store` 的独立 SQLite 连接，使该库
  在退出前完成 WAL checkpoint；`close()` 幂等，之后仍可重新打开。未改库结构或
  学习/注入语义。
- 本会话新增界面文本为零，无新增 i18n key。
