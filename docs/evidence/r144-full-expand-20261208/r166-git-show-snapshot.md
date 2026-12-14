# R166 git_show / git_snapshot 临时目录 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只修改两个 Git 测试的临时目录
> 生命周期与进程外 case；未改 show/snapshot 产品代码。未提交/push/tag。

## 1. RED：2/42

新增两个多前缀 case：

| case | 模块根前缀 | 局部目录前缀 |
|---|---|---|
| `git_show_data_and_repos` | `xlly-gshow-` | `gshow-`（含 empty/plain） |
| `git_snapshot_data_and_repos` | `xlly-gsnap-` | `gsnap-`（含 plain） |

原 40 项全绿，新两项 rc=0 但留下目录：

```text
FAIL git_show_data_and_repos ... leftovers=[...\gshow-plain-..., ...]
FAIL git_snapshot_data_and_repos ... leftovers=[...\gsnap-..., ...]

2/42 项失败
R166_RED_EXIT=1
```

日志 `r166-git-show-snapshot-red.log`，3129 B，SHA256：

```text
2C59D8BA6154BA2FE27D29FB7411070001AA1441B18B8740BECDCB957AE9648A
```

## 2. 修复与 GREEN

两文件均：

- 导入 `atexit`；
- 模块根注册 `rmtree_report + close_quiet`；
- 新增 `_temp_dir(prefix)`，每次 `mkdtemp` 后立即注册；
- `_repo()`、show 的 empty/plain、snapshot 的 plain 全部改用 `_temp_dir`。

没有改 Git 命令、选项注入检查、路径越界检查、快照字段或任何业务断言。
R165 的只读 Git 对象重试已在共享 `_tmpclean` 中，本批没有新增 EACCES。

```text
ok git_show_data_and_repos
ok git_snapshot_data_and_repos

审计探针临时目录清理：42/42 通过
R166_GREEN_EXIT=0
```

日志 `r166-git-show-snapshot-green.log`，2076 B，SHA256：

```text
D73EAF906988D5CB5C6C695D06730AEC6003A0BD0E2C83B307380BC54F4061AC
```

两套件本体均 EXIT=0：

| 套件 | 日志大小 | SHA256 |
|---|---:|---|
| `git_show_test.py` | 820 B | `6B08A93B9F0041C66EE42FB7B02FAB50EADA37DBA7AD1412C6CC49FAAFEEB10F` |
| `git_snapshot_test.py` | 863 B | `5AB43B12FE00769DFB7A54DFAC18478EA298494D80696E99529B7488B008CA9D` |

`py_compile` 与 CRLF 感知 `git diff --check` 均 EXIT=0。

## 3. 完整 QUICK

```text
ok True
total 577
suites 577
unique 577
bad 0
console_rows 577
console_unique 577
sequence True
all_rc0 True
R166_QUICK_EXIT=0
```

日志 `r166-quick577.log`，184968 B，SHA256：

```text
3C84932458D8B7056FF9CE7F78CCBE005F25ACBEFF7051CD469CB6DBB00F395F
```

重点读数：清理回归 71.2s、git_show 4.2s、git_snapshot 4.0s、
audit_cli 64.0s、static 90.4s、code_budget 7.2s，均 rc=0；未提高
120s 套件超时。清理回归耗时继续上升，已作为性能观察保留，未在本批优化。

## 4. 记账与边界

- 模块级私有数据根累计 **37 个**（35 + gshow/gsnap）。
- 清理回归 **42 case**：3 个审计/覆盖探针 + 37 个模块根 + lesson + cost +
  5 个 Git 合并 case。
- `git_diff_route_test.py` 另有函数内 `xlly-gitdiff-*`，其 `finally` 使用
  `ignore_errors=True`，属于“静默删除可能被只读/占用绕过”的后续候选，
  不计入本批模块根，也未宣称已修复。
- 未在真实仓库创建提交、快照或版本节点；未操作远程或改写历史。
- 无产品运行时/API/UI/i18n/依赖变化；未做三平台真机/安装包、FULL、干净树。
