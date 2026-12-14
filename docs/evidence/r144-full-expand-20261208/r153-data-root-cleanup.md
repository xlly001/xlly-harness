# R153 测试私有数据根退出清理 · 验证记录（2026-12-08）

> 范围：`goal_state_test.py`、`mode_api_test.py`、`engine_lock_test.py` 与
> `audit_tmp_cleanup_test.py`。当前 Windows 共享工作树，不是隔离提交树。
> 未执行 Git commit / push / tag。

## 1. RED：功能成功，数据根仍在

把三个真实脚本加入 `audit_tmp_cleanup_test.py` 后，在修复前运行：

```powershell
python tests/audit_tmp_cleanup_test.py
```

结果：

```text
ok   ssa 临时目录已删净
ok   badpy 临时目录已删净
ok   cov 临时目录已删净
FAIL goal_state_data 临时目录已删净
     rc=0 leftovers=[...\xlly_gstate_test_e5yrd43e]
FAIL mode_api_data 临时目录已删净
     rc=0 leftovers=[...\xlly_modeapi_test_1wx36c30]
FAIL engine_lock_data 临时目录已删净
     rc=0 leftovers=[...\xlly_lock_test_gq25_9ac]

3/6 项失败
R153_RED_EXIT=1
```

三个子进程的功能返回码均为 0，失败仅来自进程退出后的目录存在性检查。
原始日志 `r153-data-roots-red.log`，SHA256：

```text
EB90F711BEA7F2BD56CA330CB201CEE8B3D8670259CD04F154EC7012645893C2
```

## 2. 修复与 GREEN

三个套件均在强制私有 `XLLY_DATA` 后执行同一模式：

```python
from _tmpclean import close_quiet, rmtree_report
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根
```

未改业务断言、状态结构、测试数据或环境隔离。复跑：

```text
ok   ssa 临时目录已删净
ok   badpy 临时目录已删净
ok   cov 临时目录已删净
ok   goal_state_data 临时目录已删净
ok   mode_api_data 临时目录已删净
ok   engine_lock_data 临时目录已删净

审计探针临时目录清理：6/6 通过
R153_GREEN_EXIT=0
```

原始日志 `r153-data-roots-green.log`，SHA256：

```text
D8B1A2338E60BBB625056FB604E5FA324BDF60E50A20B56434028DE4CB4B5517
```

套件本体：

| 套件 | EXIT | 日志 SHA256 |
|---|---:|---|
| `goal_state_test.py` | 0 | `754F69A7E34DEAAF66AEB14D56CF37125B1C13355E54B396A0D8326116C53410` |
| `mode_api_test.py` | 0 | `C071C949499CEBBB6457C75B6366B0B4D6F15EF3860F992E63C76ADFF6345CC3` |
| `engine_lock_test.py` | 0 | `48E17832F33C68E7C4560A7B9DAF9FF3996DE7FBF93B397178247730E29A1BDB` |

四个相关脚本 `py_compile` EXIT=0，`git diff --check` EXIT=0。
没有新增测试文件，因此 QUICK 仍为 **577**；本批只扩展既有套件的 case 数。

## 3. 启发式普查：192 / 46 / 146 的含义

用 `root_env_audit._iter_tests` 与 AST 识别
`os.environ["XLLY_DATA"] = tempfile.mkdtemp(...)`，再检查同文件是否出现以下
任一标记：

- `atexit.register`；
- `addCleanup`；
- `rmtree` / `rmtree_report`；
- `TemporaryDirectory`；
- `with` 上下文（包括启发式接受的 `_Env` / `env`）；
- 任意 `__exit__` 方法。

结果：

```text
FORCED_TOTAL 192
COVERED 46
MISSING 146
PARSEFAIL 0
```

**这不是“146 个已证实泄漏”**，原因包括：

1. 共享 `_Env` 可能在另一个模块实现清理，本文件没有上述标记；
2. 子进程可能由父进程在 `finally` 中统一删除沙箱；
3. `__exit__` 可能属于无关的上下文类，不能证明它清理 `XLLY_DATA`；
4. `TemporaryDirectory` 或 `rmtree` 也可能只处理另一个目录。

所以 T823 的路线是：先按 prefix/家族做**真实进程外目录差分**，再决定修复与基线；
不能拿这个启发式数字直接判红，也不做 200 个文件的机械批量替换。

## 4. 未验证 / 边界

- 本批后未重跑完整 577 套 QUICK；R152 的 577/577 是本批改动前基线。
- `runtime/tmp` 观察器报告的其他目录尚未逐族核实，不能全部称为垃圾。
- 未在 Linux/macOS/Termux 真机验证 atexit/日志句柄差异；三平台安装包未重建。
- 无 Agent 运行时、三界面、协议、配置、工具、依赖或 i18n 变更。
