# R167 git_diff_route 静默删除治理 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只改测试清理与进程外 case；
> 未改 `/v1/git/diff` 路由、快照恢复或产品 Git 逻辑。未提交/push/tag。

## 1. RED：1/43

`git_diff_route_test.py` 已有：

```python
finally:
    ...还原 GIT_CEILING_DIRECTORIES...
    shutil.rmtree(base, ignore_errors=True)
```

但“写了 finally”不等于“目录已删净”。新增 `git_diff_route_dirs` case，
扫描 `xlly-gitdiff-` 后实测：

```text
FAIL git_diff_route_dirs ... rc=0
  leftovers=[...\xlly-gitdiff-3rvfpn9z]

1/43 项失败
R167_RED_EXIT=1
```

日志 `r167-git-diff-route-red.log`，2374 B，SHA256：

```text
3BDB31B79BDF32FF2DB90FB3B1F6567DCCE76AC2B132C2C7500C0EC15555E43E
```

残留仓库中只有 3 个文件，全部是 `.git/objects` 下的
**ReadOnly, Archive** 对象，与 R165 的 Windows 只读位根因一致。

## 2. 最小修复与 GREEN

仅修改：

```diff
+from _tmpclean import rmtree_report
...
-        shutil.rmtree(base, ignore_errors=True)
+        rmtree_report(base)
```

`GIT_CEILING_DIRECTORIES` 的还原代码与顺序保持不变；`shutil.which("git")`
仍需要 `shutil`，因此没有删除该导入。统一助手会处理只读 Git 对象，其他
OSError 会写到 stderr，不再被 `ignore_errors` 静默吞掉。

```text
ok git_diff_route_dirs 临时目录已删净

审计探针临时目录清理：43/43 通过
R167_GREEN_EXIT=0
```

日志 `r167-git-diff-route-green.log`，2124 B，SHA256：

```text
9024F256633F66C5B167F1A5E0E0CE4D5F269C27EBF800C1485179B6E65553BD
```

套件本体 EXIT=0，路由只读检查、越界拒绝、快照 dry-run/恢复断言均通过。
日志 `r167-git_diff_route_test.py.log`，3933 B，SHA256：

```text
E5C78622EF9582525C95D7E89E0E9462C343DA23ECDB28792DE2889E046A175C
```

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
R167_QUICK_EXIT=0
```

日志 `r167-quick577.log`，184814 B，SHA256：

```text
0570EC733263D6184B66D7C1558CE79EECDC87FBCC705144A6FF313052CD6CDE
```

重点读数：清理回归 68.3s、git_diff_route 1.7s、audit_cli 57.8s、
static 78.8s、code_budget 6.8s，均 rc=0；未提高 120s 套件超时。

## 4. 记账与边界

- 模块数据根仍为 **37 个**；本批只新增一个函数内局部目录 case。
- 清理回归 **43 case**：3 个审计/覆盖探针 + 37 个模块根 + lesson + cost +
  5 个 Git CLI 合并 case + git_diff_route。
- 只验证正常 `main()` 路径的 `try/finally`；没有注入中断、`main()` 外异常
  或解释器强杀，不能宣称覆盖所有异常/退出路径。
- 未操作真实仓库远程或历史；无产品运行时/API/UI/i18n/依赖变化；
  未做三平台真机/安装包、FULL、干净提交树。
