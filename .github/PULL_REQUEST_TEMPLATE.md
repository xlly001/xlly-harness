# Pull Request 模板（D7.5）

> main 分支受保护：直接 push 被拒；所有变更经 PR 合入，至少 1 人评审
> （GitHub 仓库需管理员开启 branch protection，0.35.5 本地文档先行，如实）。

## 变更类型
- [ ] fix（缺陷修复，行为修正）
- [ ] feature（新功能）
- [ ] refactor（结构重构，行为不变）
- [ ] docs（仅文档）
- [ ] chore（工程/构建/依赖）
- [ ] release（发版）

## 摘要
<!-- 一句话说清改了什么、为什么 -->

## 关联
- 计划条目：D?_._（满分开发计划-2026-10-22.md）
- ADR：ADR-000x（如需记录决策）
- 证据：docs/evidence/D?-*.md

## 验证（勾选全部已执行，缺一不可）
- [ ] `python scripts/ci.sh`（或五阶段逐一）通过
- [ ] 涉及测试：对应 `tests/*_test.py` 全绿（含新增）
- [ ] `python scripts/check_version.py`（若动版本）
- [ ] `python scripts/check_docs.py`（若动文档）
- [ ] `python tests/layering_test.py` + `tests/no_new_cycles_test.py`（若动分层/依赖）
- [ ] `python scripts/secret_scan.py`（若动配置/凭据相关）
- [ ] 无 demo 壳：功能全链路可用，非只有界面（AGENTS.md 硬约束）

## 回归清单（涉及影响面时勾选）
- [ ] 快组 `python tests/run_quick.py --strict --offline`
- [ ] `permission_gate_test` / `files_boundary_test` / `egress_policy_test`（若动工具/权限）
- [ ] `upgrade_test.py` / `cold_start_test.py`（若动存储/入口）
- [ ] `static_scan_guard_test.py`（孤儿/吞异常/空结果棘轮）

## 已知缺口（如适用，如实填写，禁止伪装完成）
<!-- 未覆盖场景、未执行的外部验证、pending 的他人重构区文件 -->

## 评审人确认
- [ ] 评审通过（签名/日期）
