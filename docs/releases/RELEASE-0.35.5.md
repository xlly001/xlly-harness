# XLLY 0.35.5 发布说明

> 2026-10-22 · 云数据同步的 SQLite 完整性加固

## 问题

`scripts/xlly_cloud_data_sync.py --both --with-db` 连续两次把本机 `episodic.db`
写坏（`*** in database main *** 2nd reference to page 58`），每次都只能从
`data/_merge-inbox/cloud-sync-*/episodic.db` 备份恢复。根因是合并链路上
**没有对中间快照/合并结果做完整性校验**：坏快照或坏输出会直接覆盖本机库。

## 修复

- `dbsnap()`：backup 出快照后立刻 `PRAGMA integrity_check`，坏快照直接抛错，
  不再进入合并；
- 合并结果 `out` 写回本机前同样 `integrity_check`，**坏输出绝不覆盖本地库**；
- 本机替换改为 `lpath + ".newdb"` + `os.replace()` 原子替换（先备份旧库）；
- 新增 `_sqlite_ok(path)` 统一校验入口。

## 验证

- 恢复 `episodic.db`（138 episodes，quick_check ok）后重跑：
  4/4 库成功，本机/云端 `episodic.db` 均为 237568 B、quick_check ok；
- 本机与云端 memory/episodic/history/vectors/rag 全部 integrity ok；
- 代码/手机同步无回归。