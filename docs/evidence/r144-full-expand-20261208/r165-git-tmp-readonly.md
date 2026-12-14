# R165 Git 测试临时根与只读对象 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只修改三个 Git 测试的临时目录
> 生命周期、测试清理助手与进程外回归；未改 Git 工具产品代码、真实仓库、
> 远程配置或历史。未提交/push/tag。

## 1. case 与有效 RED：3/40

`git_log` / `git_blame` / `git_diff` 同时有两类目录：

1. 模块级 `XLLY_DATA`：`xlly-glog-` / `xlly-gblame-` / `xlly-gdiff-`；
2. 测试函数创建的局部工作树与 empty/plain 目录：
   `glog-*` / `gblame-*` / `gdiff-*`。

`audit_tmp_cleanup_test.py` 的 prefix 现支持字符串或元组；一个脚本只启动
一次，同时检查两类前缀。修复前原 37 项通过，新三项 rc=0 但留下目录：

```text
FAIL git_log_data_and_repos ... prefixes=('xlly-glog-', 'glog-')
FAIL git_blame_data_and_repos ... prefixes=('xlly-gblame-', 'gblame-')
FAIL git_diff_data_and_repos ... prefixes=('xlly-gdiff-', 'gdiff-')

3/40 项失败
R165_RED_EXIT=1
```

详情只打印每个前缀集合中最后三个 leftovers，因此不能用这三行推断模块根
单独是否已删；判定使用的是完整 leftovers 列表，任一存在即失败。

日志 `r165-git-tmp-red.log`，3540 B，SHA256：

```text
5206FBF6BE0E45A1554C995E32313BB04EEEDD7661DD662D96E44E1D2088CC4A
```

## 2. 注册所有创建点后的中间态：仍 3/40 EACCES

三模块根先接入 `rmtree_report + close_quiet`；`_repo()`、empty/plain
全部改走 `_temp_dir(prefix)`，每次 `mkdtemp` 后立即注册退出删除。
首轮复跑仍有三个 case 失败：

```text
[tmpclean] rmtree 失败 ... gblame-... errno=13 (EACCES)
[tmpclean] rmtree 失败 ... gdiff-... errno=13 (EACCES)

3/40 项失败
R165_GREEN_EXIT=1
```

日志 `r165-git-tmp-green.log`，5072 B，SHA256：

```text
7A6D30F27057525981B4EBAC450665258997B592D8DE0D1F044E368E53982E71
```

检查残留发现大量 `.git/objects/*/*` 文件属性为 **ReadOnly, Archive**，
没有发现仍占用这些目录的相关 git/ssh 进程。根因是 Windows 只读位使
`os.unlink` 报 EACCES，而不是 SQLite/日志句柄未关。

## 3. 只读探针与最小修复

独立构造只读文件，修复前 `rmtree_report` 实测失败并保留目录：

```text
[tmpclean] rmtree 失败 ... errno=13 (EACCES)
before_readonly True
after_exists True
READONLY_PROBE_FAIL
```

`_tmpclean.rmtree_report()` 改用 `shutil.rmtree(onerror=...)`；
`_force_readonly_retry()` 只在删除回调是 `os.unlink/os.remove` 且文件不可写时
清除 `stat.S_IWRITE` 并重试一次。其他异常交回原异常，由外层按原路径和
errno 报告，不使用 `ignore_errors=True` 伪装成功。

修复后同一探针：

```text
after_exists False
R165_READONLY_PROBE_PASS
```

另用模拟 `PermissionError(13)` 且 `os.access` 不进入只读分支的负例验证：

```text
non_readonly_exception_reraised 13
R165_NON_READONLY_NEGATIVE_PASS
```

该负例证明非只读异常不会被新分支吞掉；它是直接调用回调的单元级负例，
不是真实文件占用场景。

## 4. 最终 GREEN 与套件本体

```text
ok git_log_data_and_repos
ok git_blame_data_and_repos
ok git_diff_data_and_repos

审计探针临时目录清理：40/40 通过
R165_GREEN2_EXIT=0
```

日志 `r165-git-tmp-green2.log`，1969 B，SHA256：

```text
12890545EDEFABC04B2E9280DC25D1D7474E3B9C4F9B183870144DEE7A692733
```

三套件本体均 EXIT=0：

| 套件 | 日志大小 | SHA256 |
|---|---:|---|
| `git_log_test.py` | 765 B | `AE902448B2D58A2BC3B01DE90DB9C991C612BBECEE7779AABBC83A9446D85238` |
| `git_blame_test.py` | 863 B | `44B8410B51A565881AE18C9FC2253A437CC6501CB20B8CE1A00E84A7DCD9B7DC` |
| `git_diff_test.py` | 825 B | `1B4A85EA478CC781C45127FF7F57C644E0E6BEBFC9DCD2513AB3C483EA62117A` |

`py_compile` 与 CRLF 感知 `git diff --check` 均 EXIT=0。

## 5. 完整 QUICK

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
R165_QUICK_EXIT=0
```

日志 `r165-quick577.log`，185925 B，SHA256：

```text
609FA2A8D7CD229EB546C0AE65F583E3DCCA8EA13B4BC20BCDBDECCB5A8B45BE
```

重点读数：清理回归 61.0s、git_log 6.5s、git_blame 3.5s、git_diff 3.7s、
audit_cli 49.4s、static 69.3s、code_budget 5.7s，均 rc=0；未提高 120s
套件超时。

全量运行后曾修正三个文件 `# noqa: E402,F401` 的位置（只改注释，不改执行
逻辑）。最终文件 `py_compile` 通过，三个套件再次单独运行均 EXIT=0，日志为
`r165-final-<suite>.log`。因此全量证明的是同一执行逻辑；最终注释字节状态
另由编译与套件复跑补证，严格同字节全量仍留待干净提交树发布前重跑。

## 6. 记账与边界

- 模块级私有数据根累计 **35 个**：R163 的 32 个 + 本批 Git 三个。
- 清理回归 **40 case**：3 个审计/覆盖探针 + 35 个模块根 + lesson + cost +
  三个 Git 合并 case。
- 三个 Git case 还覆盖各自全部局部工作树/empty/plain 目录；目录数量随测试
  路径变化，不登记固定“仓库个数”。
- 未删除此前历史遗留目录；未对真实仓库执行 reset/clean/push/fetch/tag，
  未改写历史。
- `_tmpclean` 是测试助手，不是产品权限或删除策略；无产品运行时/API/UI/i18n/
  依赖变化。未做三平台真机/安装包、FULL、干净提交树。
