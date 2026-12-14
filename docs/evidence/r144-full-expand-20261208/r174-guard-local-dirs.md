# R174 atomic_/zone_ 局部目录有效性 · 验证记录（2026-12-12）

> 只新增两个进程外清理 case 与文档；未修改两个守卫套件、产品代码或依赖。
> 当前 Windows 共享工作树，未提交/push/tag。

## 1. 真实预检：已有 finally 在本环境有效

- `atomic_write_guard_test.py`：`atomic_*` 行为目录在 `finally` 中
  `shutil.rmtree(d, ignore_errors=True)`；
- `json_read_guard_test.py`：`zone_*` 目录同样在 `finally` 删除，并恢复
  `CZ.ZONE_DIR` 与 `_guess_session_path`。

独立 TMP 沙箱以真实 `__main__` 运行，两者均 rc=0、`leftovers=[]`。
因此没有制造 RED，也没有为增加“修复数”修改已有清理。预检日志
`r174-guard-local-preprobe.log`。

## 2. 登记与 GREEN

`CASES` 新增：

- `atomic_write_guard_local_dir` → prefix `atomic_`；
- `json_read_guard_local_dir` → prefix `zone_`。

完整 `python -u tests/audit_tmp_cleanup_test.py`：

```text
ok atomic_write_guard_local_dir 临时目录已删净
ok json_read_guard_local_dir 临时目录已删净
审计探针临时目录清理：61/61 通过
R174_GREEN1_EXIT=0
```

日志 `r174-guard-local-green1.log`。这两个 case 默认进入普通并行组；
各自拥有独立 TMP/XLLY_DATA 与子进程，zone 的模块属性修改不跨进程。

## 3. 扫描负例与边界

在临时沙箱分别创建 `atomic_synthetic-leak`、`zone_synthetic-leak`，
`_dirs_with_prefix` 均准确检出。该负例证明扫描器能识别对应前缀残留，
但**不是**“逐行删除两个套件的 rmtree 后套件必红”的完整变异证明；
本次未做逐行删除变异，不夸大覆盖强度。

`py_compile` 与 CRLF 感知 `diff-check` 均 EXIT=0。

## 4. 记账

- 清理回归由 59 增至 **61 case**；
- 模块根累计修复仍 **50 个**、已覆盖仍 **53 个**；
- 新增两项是“已有局部清理有效”，不计入模块根修复数；
- `ignore_errors=True` 在只读文件、句柄占用、强杀或其他平台仍可能静默
  失败，有效性只由当前真实进程外结果支持，不外推所有环境。

## 5. 完整 QUICK：577/577

R174 最新字节状态完整 QUICK **577/577 rc=0**：`ok=true / total=577 /
unique=577 / bad=0`，控制台 577 行与 JSON 顺序一致。日志
`r174-quick577.log`，181469 B，SHA256：

```text
6A2ED9039685A4117CA64C8F367D98253F4E4B575F5B3750E7EF75562C426643
```

清理回归 **72.0s**、superagent 10.8s、static 98.7s、audit_cli 79.8s，
均 rc=0。R173 的 577/577 是前一版 CASES（59 case）的历史证据，不替代
本次 R174（61 case）最终状态。
