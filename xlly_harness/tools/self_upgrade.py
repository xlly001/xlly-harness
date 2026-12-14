"""自我升级工具：带备份、sanity check、回滚保护。"""

import os
import shutil
import subprocess
import sys
from datetime import datetime
from .registry import tool, ToolResult
from .. import config
# [2026-11-03 修] `_find_bash` 的 except 里用 _qnote 留痕，但本模块从未绑定它
# （静态守卫抓到 undefined-name：真异常时会再抛 NameError 盖住真因）。
from ..quiet import note as _qnote

BACKUP_DIR = os.path.join(config.ROOT_DIR, "backups")
def _project_dir() -> str:
    """[W3] 代码目录走适配层（便携盘 / XLLY_ROOT 场景不再写死 HOME）。"""
    try:
        from ..platforms import get_platform_adapter
        return get_platform_adapter().get_agent_dir()
    except Exception:
        return os.path.expanduser("~/xlly-harness")


PROJECT_DIR = _project_dir()

# ── 备份保留策略（2026-09-30 新增，修指南里的 P3）──
# 实测：336/373 条目是 auto-edit（每次改自己代码前自动留一份），
# 合计 740MB 且只增不减。这两个类别的价值完全不同：
#   auto-edit  —— 高频、可丢弃，留最近几次就够回滚
#   checkpoint —— 带语义标签（before-xxx / l4-upgrade / 手动 tar.gz），
#                 是"已知好状态"，必须留着
# 所以分开定策略，绝不一刀切。
KEEP_AUTO_EDIT = 8          # auto-edit 保留最近 N 份
KEEP_PER_TAG = 3            # 每个自定义标签至少保留最近 N 份
KEEP_MANUAL_FILES = 0       # tar.gz 等手动快照：0 = 永不自动删
BACKUP_PRUNE_SOFT_LIMIT = 120   # 条目数超过它才考虑清理非 auto-edit


def _ts():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _is_auto_edit(name):
    return "auto-edit" in name


def _entry_mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


# ── 保留策略的触发（2026-09-30 修 P3 的遗留问题）──
# 原实现只在 daemon 启动且条目 >120 时轮转，于是**长会话期间会一直涨**：
# 实测一次自我编辑密集的会话就攒了 10 条 auto-edit（上限 8），规则对但没跑到。
# 现在把触发挪进 _backup() 本身——备份是唯一会让目录变大的动作，
# 在这里检查才能保证策略真的执行。
PRUNE_EVERY_N_BACKUPS = 10    # 每 N 次备份检查一次，避免每次都去 walk 几百 MB
_PRUNE_TICK = 0


def _maybe_prune_after_backup():
    """备份成功后调用：按节流节奏执行轮转。永不抛异常、绝不影响备份本身。"""
    global _PRUNE_TICK
    try:
        _PRUNE_TICK += 1
        if _PRUNE_TICK % PRUNE_EVERY_N_BACKUPS != 0:
            return
        # 便宜的门槛：先数条目，够了才做真正的清理（含体积统计）
        try:
            n = len(os.listdir(BACKUP_DIR))
        except OSError:
            return
        if n <= KEEP_AUTO_EDIT + 8:
            return
        r = prune_backups(dry_run=False)
        if r.get("removed"):
            from .. import logger
            logger.info(f"备份轮转（自动）：{r['before_entries']} -> "
                        f"{r['after_entries']} 条目，释放 {r['freed_mb']}MB",
                        tag="self_upgrade")
    except Exception as _e:
        _qnote(_e, "self_upgrade:_maybe_prune_after_backup")


def backup_usage():
    """返回备份目录的 {条目数, 总字节}，供自检/工具报告。"""
    if not os.path.isdir(BACKUP_DIR):
        return {"entries": 0, "bytes": 0}
    n = 0
    total = 0
    for name in os.listdir(BACKUP_DIR):
        p = os.path.join(BACKUP_DIR, name)
        n += 1
        try:
            if os.path.isdir(p):
                for d, _, fs in os.walk(p):
                    for f in fs:
                        try:
                            total += os.path.getsize(os.path.join(d, f))
                        except OSError:
                            pass
            else:
                total += os.path.getsize(p)
        except OSError:
            pass
    return {"entries": n, "bytes": total}


def plan_prune(keep_auto=KEEP_AUTO_EDIT, keep_tag=KEEP_PER_TAG):
    """算出该删哪些备份条目。返回 (to_delete[name...], 原因说明 dict)。

    规则：
      1. auto-edit 类：按时间倒序，保留最近 keep_auto 份，其余删。
      2. 带自定义标签的目录：按标签分组，每组每类至少保留最近 keep_tag 份，
         永不删到该标签一份不剩（回滚点不能丢）。
      3. 手动 tar.gz / 未知形态：永不自动删（KEEP_MANUAL_FILES=0）。
      4. 只有条目数超过 soft limit 时才动非 auto-edit，避免误伤。
    """
    if not os.path.isdir(BACKUP_DIR):
        return [], {}
    entries = []
    for name in os.listdir(BACKUP_DIR):
        p = os.path.join(BACKUP_DIR, name)
        entries.append((name, p, _entry_mtime(p), os.path.isdir(p)))
    entries.sort(key=lambda x: x[2], reverse=True)

    delete = []
    reason = {}

    # 1) auto-edit：保留最近 N
    autos = [e for e in entries if _is_auto_edit(e[0])]
    for name, p, _, _ in autos[keep_auto:]:
        delete.append(name)
        reason[name] = f"auto-edit 超出最近 {keep_auto} 份"

    # 2/3) 非 auto-edit
    others = [e for e in entries if not _is_auto_edit(e[0])]
    if len(entries) <= BACKUP_PRUNE_SOFT_LIMIT:
        return delete, reason

    # 分类：手动快照文件（永不删） / 目录型（按标签分组）
    manual_files = [e for e in others if not e[3]]
    dirs = [e for e in others if e[3]]

    def tag_of(name):
        # 形如 20260930-101746-before-auto-approve -> before-auto-approve
        parts = name.split("-", 2)
        return parts[2] if len(parts) >= 3 else name

    groups = {}
    for e in dirs:
        groups.setdefault(tag_of(e[0]), []).append(e)
    for tag, es in groups.items():
        es.sort(key=lambda x: x[2], reverse=True)
        # 该标签保留最近 keep_tag 份，且至少 1 份
        keep = max(1, keep_tag)
        for name, p, _, _ in es[keep:]:
            delete.append(name)
            reason[name] = f"标签 {tag} 超出最近 {keep} 份"
    _ = manual_files        # 显式保留：不加入 delete
    return delete, reason


def prune_backups(dry_run=False, keep_auto=KEEP_AUTO_EDIT, keep_tag=KEEP_PER_TAG):
    """执行/预演备份清理。返回统计 dict。"""
    before = backup_usage()
    delete, reason = plan_prune(keep_auto=keep_auto, keep_tag=keep_tag)
    freed = 0
    done = []
    for name in delete:
        p = os.path.join(BACKUP_DIR, name)
        try:
            if os.path.isdir(p):
                for d, _, fs in os.walk(p):
                    for f in fs:
                        try:
                            freed += os.path.getsize(os.path.join(d, f))
                        except OSError:
                            pass
            else:
                freed += os.path.getsize(p)
        except OSError:
            pass
        if dry_run:
            done.append(name)
            continue
        try:
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)
            done.append(name)
        except Exception as _e:
            _qnote(_e, "self_upgrade:prune")
            pass
    after = backup_usage()
    return {
        "dry_run": dry_run,
        "removed": len(done),
        "freed_bytes": freed,
        "freed_mb": round(freed / 1048576.0, 1),
        "before_entries": before["entries"],
        "after_entries": after["entries"],
        "before_mb": round(before["bytes"] / 1048576.0, 1),
        "after_mb": round(after["bytes"] / 1048576.0, 1),
        "sample": sorted(done)[:10],
        "reasons": reason,
    }


def _backup(tag=""):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    base = _ts() + (f"-{tag}" if tag else "")
    # [2026-09-30 fix] 备份名只精确到秒，同一秒内两次编辑会撞名，
    # 而 copytree 遇到已存在的目标目录会抛 FileExistsError ->
    # _backup 返回 None -> _safe_edit 直接"备份失败，放弃改动"，
    # 第二次编辑被静默拒绝。实测就是连续两次自我编辑触发的。
    # 撞名时顺延 -2 / -3，保证每次备份都能落地。
    name, dest, n = base, os.path.join(BACKUP_DIR, base), 1
    while os.path.exists(dest):
        n += 1
        name = f"{base}-{n}"
        dest = os.path.join(BACKUP_DIR, name)
    try:
        shutil.copytree(
            PROJECT_DIR, dest,
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", "*.egg-info",
                ".git", "build", "dist", "*.egg-info",
                # [2026-10 修·备份膨胀根因] runtime/ 实测 163MB（临时脚本、
                # _rq_*.log、tool_out 等运行产物），每份 auto-edit 都整份拷走，
                # 导致单份备份 230~250MB、8 份 ≈ 1.9GB，而健康检查阈值是
                # 800MB —— 保留策略与阈值天生矛盾，该项自检必然长期红。
                # 回滚代码用不到运行产物，排除后单份降到约 50MB。
                "runtime", "logs", ".selftest", "_bak", "archive",
                "node_modules", ".pytest_cache", ".mypy_cache",
                # [D4.5] 备份默认不含 secrets 双保险：即便代码目录混入
                # 敏感文件（.xlly-key / secrets.toml / auto_approve.log），
                # 备份快照也不带走。
                ".xlly-key", "secrets.toml", "auto_approve.log",
                "auto_approve.log.*", "*.db", "*.db-*"))
        # [2026-09-30] 在这里触发保留策略。备份是唯一让目录变大的动作，
        # 挂在 daemon 启动上会漏掉"长会话里反复自我编辑"这种情况。
        _maybe_prune_after_backup()
        return name, dest
    except Exception as e:
        return None, str(e)


def _sanity():
    """改完自己以后的健康检查。

    [2026-09-30 fix] 补上 compileall 全量语法检查。
    原来这里只做三处 try-import，而 import 失败未必暴露语法问题——
    AI_FIXER_GUIDE 里记的 P1 就是这件事：历史上 tools/__init__.py 缩进错、
    agent/prompt.py 字符串提前闭合，都让整模块 ImportError，而 self_check
    报"所有模块 import 通过"。语法错误在这个项目里是头号杀手，必须单独扫。
    compileall 在 245 文件规模上约 0.7 秒（有 pycache 时更快），
    每次 self_edit_file 都跑得起。
    """
    pkg_dir = os.path.join(PROJECT_DIR, "xlly_harness")
    try:
        r = subprocess.run(
            [sys.executable, "-m", "compileall", "-q", pkg_dir],
            cwd=PROJECT_DIR, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            out = ((r.stdout or "") + (r.stderr or "")).strip()
            return False, ("语法检查未通过（compileall）：\n" + out[:800])
    except Exception as e:
        return False, f"compileall 执行异常：{e}"

    cmds = [
        [sys.executable, "-c",
         "from xlly_harness import __version__; print(__version__)"],
        [sys.executable, "-c",
         "from xlly_harness.tools import load_builtin; load_builtin(); print('tools ok')"],
        [sys.executable, "-c",
         "from xlly_harness.cli import repl; print('cli ok')"],
    ]
    for c in cmds:
        try:
            r = subprocess.run(c, cwd=PROJECT_DIR,
                               capture_output=True, text=True, timeout=30)
        except Exception as e:
            return False, f"执行异常：{e}"
        if r.returncode != 0:
            err = (r.stderr or r.stdout or "").strip()
            return False, err[:500]
    return True, "语法检查通过，所有模块 import 通过"


# ── 自动回归（2026-09-30 新增，L4→L5 的关键一跃）──
# 此前 run_tests.sh 只能靠人手工敲。改坏了自己不会知道，等于没有防线。
#
# [2026-11-07 修·180 秒是个不可能满足的预算]
# 全量 run_quick 实测 386 个套件、约 1452 秒（24 分钟级），而旧实现固定等
# 180 秒 —— 每次自我编辑都必然超时，最终只报"回归未验证"，等于花最长时间
# 换零收益。按使用数据回测过"只跑受影响测试"，遗漏率 28.4%（12 个真实提交
# 里 7 个漏掉过测试），不足以当唯一门禁，因此不启用选择法。
# 现在改成**同步不等**：把全量回归丢到后台（jobstore 纳管，job_status /
# job_tail 可取结论），自我编辑立刻返回。未验证仍然是未验证，绝不报成通过。
REGRESSION_JOB_PREFIX = "self-edit-regression"


def _regression_cmd():
    """返回 (命令列表, 标签)；没有测试入口时返回 (None, "")。

    只跑全量入口：`tests/run_quick.py` 的 QUICK 清单里已经包含
    `behavior_test.py`（它是第 16 个套件），再单独跑一遍是重复劳动。
    """
    runner = os.path.join(PROJECT_DIR, "run_tests.sh")
    quick = os.path.join(PROJECT_DIR, "tests", "run_quick.py")
    bash = _find_bash()
    if os.path.exists(runner) and bash:
        return [bash, runner], "run_tests.sh"
    if os.path.exists(quick):
        return [sys.executable, quick], "run_quick.py"
    bt = os.path.join(PROJECT_DIR, "tests", "behavior_test.py")
    if os.path.exists(bt):
        return [sys.executable, bt], "behavior_test.py"
    return None, ""


def _running_regression():
    """已经在跑的全量回归 job_id；没有则 None。避免每次编辑各起一份。"""
    try:
        from ..storage import jobs as jobstore
        for ent in jobstore.list_all():
            if str(ent.get("name") or "").startswith(REGRESSION_JOB_PREFIX) \
                    and ent.get("status") == "running":
                return ent.get("jid")
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "self_upgrade:_running_regression")
    return None


def _start_regression(backup_name=""):
    """把全量回归丢到后台并纳管。返回 (job_id, 说明) 或 (None, 失败原因)。

    [2026-11-07 修·为什么要后台] 前台同步等 regress 这条路已经证明走不通：
    全量 24 分钟，任何预算都必然超时，最后只剩"未验证"三个字，等于白花时间。
    现在只负责把进程拉起来并登记进 jobstore，结论由 `job_status` /
    `job_tail` 去取 —— 未验证仍然是未验证，但至少结论真的能拿到。
    """
    cmd, label = _regression_cmd()
    if not cmd:
        return None, "（没有找到测试入口，回归无法执行）"
    busy = _running_regression()
    if busy:
        return busy, ("已有回归在后台运行（job_id=%s），本次复用该任务；"
                      "注意它可能是在这行改动之前启动的，要严格以当前代码为准"
                      "请另起一次" % busy)
    try:
        from ..storage import jobs as jobstore
        from ..utils import os_compat as osc
        os.makedirs(config.JOB_DIR, exist_ok=True)
        path = os.path.join(config.JOB_DIR, "regression-%s.log" % _ts())
        fh = open(path, "w", encoding="utf-8")
        # 子进程输出按 UTF-8 写，父进程也按 UTF-8 收：Windows 上被重定向的
        # stdout 默认走 locale（GBK），父进程按 UTF-8 收会把中文整段丢掉，
        # 日志里只剩英文标记 —— 失败原因就读不出来了。
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            proc = subprocess.Popen(
                cmd, cwd=PROJECT_DIR, stdout=fh, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                errors="ignore", env=env, **osc.popen_platform_kwargs())
        except Exception:
            fh.close()
            raise
    except Exception as ex:                                  # noqa: BLE001
        return None, "（后台回归启动失败：%s）" % ex
    name = "%s:%s" % (REGRESSION_JOB_PREFIX, backup_name or "-")
    jid = jobstore.adopt(proc, " ".join(cmd), name, fh=fh, out_path=path)
    if isinstance(jid, tuple):
        # 登记失败就别把进程留在后台：没人能通过 job_* 找到它，24 分钟的
        # 全量回归会变成一只谁也管不着的孤儿进程。
        try:
            proc.terminate()
        except Exception as _e:                              # noqa: BLE001
            _qnote(_e, "self_upgrade:_start_regression:terminate")
        return None, "（回归已启动但登记失败，已终止该进程：%s）" % jid[1]
    return jid, "%s 已在后台运行" % label


def _find_bash():
    """找一个**真能执行**的 bash；找不到返回 None。

    [2026-10-29 实测] Windows 上 PATH 里可能同时有 Git Bash（2.4MB，能跑）和
    `WindowsApps\\bash.exe`（**0 字节**的 Microsoft Store 应用执行别名）。后者被
    exec 时报 `OSError [WinError 1920] 系统无法访问此文件`。
    [2026-11-03 平台集中度] 这段平台差异已收进平台适配器
    （`BasePlatform.find_bash` / win adapter 跳过 0 字节别名），业务层不再写
    `if os.name != "nt"`。
    """
    try:
        from ..platforms import safe_get_platform_adapter
        ad = safe_get_platform_adapter()
        if ad is not None:
            # 适配器在就有权威答案：它返回空 = 没有可用 bash（不要再用
            # shutil.which 兜底 —— 那可能正好命中 0 字节的 Store 别名）。
            return ad.find_bash() or None
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "tools/self_upgrade:_find_bash")
    return shutil.which("bash")


def _regression_check(backup_name=""):
    """把全量回归**转到后台**并立即返回。返回 (ok, msg, ran)。

    - `ok` 恒为 None：前台不再判定通过/失败，结论在后台任务里。
    - `ran=True` 表示后台进程确实起来了；False 表示没起来（无入口 / 启动失败）。
      两者都不能当作"通过"。

    [2026-11-07 替换] 旧实现在前台 `subprocess.run(timeout=180)` 等全量回归，
    而全量是 24 分钟级 —— 每次必然超时，只换来一句"回归未验证"。13 天里
    这个工具烧掉 3.1 小时却零收益。现在不猜预算、也不放大超时，而是
    明确异步：改完立即返回 job_id，用 `job_status` / `job_tail` 取结论。
    """
    jid, note = _start_regression(backup_name)
    if jid is None:
        return None, note, False
    # [2026-11-15 L2] 把 job 句柄记进回合状态（独立字段，不进 history）：
    # 后台回归是异步的，回合结束时结论通常还没出来。不记账的话，
    # 「改动已保存」会被当成「改好了」，而回归结果再也回不到这一轮的用户。
    try:
        from ..state import STATE as _ST
        _ST.setdefault("pending_verify", []).append(
            {"job_id": jid, "backup": backup_name or ""})
    except Exception:                                        # noqa: BLE001
        pass
    return None, "%s（job_id=%s）" % (note, jid), True


def _rollback(name):
    src = os.path.join(BACKUP_DIR, name)
    if not os.path.exists(src):
        return False, f"备份不存在：{name}"
    try:
        for item in os.listdir(PROJECT_DIR):
            if item == ".git":
                continue
            p = os.path.join(PROJECT_DIR, item)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.isfile(p):
                os.remove(p)
        for item in os.listdir(src):
            s = os.path.join(src, item)
            d = os.path.join(PROJECT_DIR, item)
            if os.path.isdir(s):
                shutil.copytree(s, d)
            else:
                shutil.copy2(s, d)
        return True, "已回滚"
    except Exception as e:
        return False, str(e)


def _restart_hint():
    """自改「已保存」后的重启提示（Z2，2026-11-15）。

    为什么要这句：`_safe_edit` 只改磁盘上的源码，**当前进程仍在跑旧代码**。
    不提示的话，模型下一步会基于旧行为断言"已生效"，用户看到的现象也对不上。
    i18n key：`self_upgrade.restart_required`（10 语种）。
    """
    try:
        from ..i18n import t
        return t("self_upgrade.restart_required")
    except Exception:                                        # noqa: BLE001
        # 兜底不写中文：i18n 真挂了宁可少一句，也不把中文塞进别的语种界面。
        return ""


def _safe_edit(path, content=None, old_text=None, new_text=None):
    backup_name, _ = _backup(tag="auto-edit")
    if backup_name is None:
        return None, "备份失败，放弃改动"
    p = os.path.expanduser(path)
    if not os.path.isabs(p):
        p = os.path.join(PROJECT_DIR, p)
    try:
        if content is not None:
            os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
            # [2026-10-26 修·行尾污染] 整写时也要跟随原文件行尾；新文件用 LF。
            _eol = "\n"
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8", newline="") as rf:
                    _head = rf.read(8192)
                if "\r\n" in _head:
                    _eol = "\r\n"
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(content.replace("\r\n", "\n").replace("\n", _eol))
        elif old_text is not None and new_text is not None:
            # [2026-10-26 修·行尾污染] 原来 open(p,"r") 走 universal newlines 把
            # CRLF 折成 LF，open(p,"w") 又按 os.linesep 写回 —— Windows 上每次
            # 自我编辑都会把整个 LF 文件改成 CRLF，git diff 虚高约 60 倍
            # （实测：tests/behavior_test.py 真实改 24 行，git 报 1370 行）。
            # 这里读写都锁 newline=""，并让新内容跟随原文件的行尾风格。
            with open(p, "r", encoding="utf-8", newline="") as f:
                c = f.read()
            _eol = "\r\n" if "\r\n" in c else "\n"
            # [2026-10-27 修·编辑 CRLF 文件永远匹配不上] 上面对行尾做了保留后，
            # CRLF 文件里存的是 "\r\n"，而调用方给的 old_text 里是 "\n"，
            # `old_text not in c` 恒为真 —— 改任何 CRLF 文件都会报"未找到"。
            # 匹配前先把 old_text 归一化成文件的行尾风格。
            _old = old_text
            if _eol == "\r\n" and "\r\n" not in old_text:
                _old = old_text.replace("\r\n", "\n").replace("\n", "\r\n")
            if _old not in c:
                return backup_name, "[错误] 未找到要替换的内容（未改动）"
            _new = new_text.replace("\r\n", "\n").replace("\n", _eol)
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(c.replace(_old, _new, 1))
        ok, msg = _sanity()
        if not ok:
            _rollback(backup_name)
            return backup_name, f"[自检失败已回滚]\n{msg}"
        # [2026-09-30] 自动回归：改完代码自动跑全量测试。
        # [2026-11-07 改·异步] 全量 24 分钟，前台等不到；这里只负责把回归
        # 丢到后台并如实告诉用户"未验证 + 去哪取结论"，绝不报成通过。
        _, rmsg, ran = _regression_check(backup_name)
        if not ran:
            return backup_name, (
                f"[回归未验证] 改动已保存，自检（compileall + import）通过，"
                f"但自动回归没能启动：{rmsg}\n"
                f"未验证 ≠ 通过。人工确认：{sys.executable} "
                f"tests/run_quick.py\n"
                f"{_restart_hint()}\n"
                f"备份：{backup_name}")
        return backup_name, (
            f"改动已保存，自检（compileall + import）通过。\n"
            f"{rmsg}\n"
            f"未验证 ≠ 通过：请用 job_status / job_tail 取到回归结论后再视为"
            f"完成；要撤销本次改动用 self_rollback backup_name={backup_name}。\n"
            f"{_restart_hint()}\n"
            f"备份：{backup_name}")
    except Exception as e:
        _rollback(backup_name)
        return backup_name, f"[异常已回滚] {e}"


@tool("self_backup",
      "备份整个项目到数据目录的 backups/（XLLY_DATA 决定，U 盘场景即盘内 data/backups）。"
      "改动自己代码前先调。",
      {"tag": {"type": "string"}}, [])
def _self_backup(tag=""):
    name, dest = _backup(tag)
    if name is None:
        return f"备份失败：{dest}"
    return f"已备份为 {name}\n路径：{dest}"


@tool("self_list_backups", "列出所有自我升级备份。", {}, [])
def _self_list():
    if not os.path.isdir(BACKUP_DIR):
        return "(无备份)"
    items = sorted(os.listdir(BACKUP_DIR), reverse=True)
    if not items:
        return "(无备份)"
    return "\n".join(f"- {i}" for i in items[:20])


@tool("self_check",
      "两层自检：①语法/import 健康度（compileall + 核心 import）；"
      "②行为级子系统自检（记忆/事件/定时/配置/上下文计量/模型出口/能力模块 "
      "真的能不能干活）。改完代码必跑——很多缺陷是「能 import 但功能静默失效」，"
      "只有行为检查能发现。",
      {}, [])
def _self_check():
    ok, msg = _sanity()
    head = ("[通过] " if ok else "[失败] ") + msg
    # 行为级自检：即便 import 层通过也要跑——这正是它存在的意义
    try:
        from ..health import run_all
        passed, failed, results = run_all()
        body = [f"行为自检：{passed}/{len(results)} 项通过"]
        for r in results:
            body.append(f"  {'[ok]' if r['ok'] else '[失败]'} "
                        f"{r['name']}：{r['detail']}")
        if failed:
            body.append("")
            body.append(f"[!!] {len(failed)} 项子系统「能 import 但干不了活」，"
                        "import 检查发现不了这类问题：")
            for r in failed:
                body.append(f"      - {r['name']}：{r['detail']}")
        return head + "\n\n" + "\n".join(body)
    except Exception as e:
        return head + f"\n\n[行为自检异常] {type(e).__name__}: {e}"


@tool("self_rollback",
      "从指定备份回滚整个项目。",
      {"backup_name": {"type": "string"}}, ["backup_name"])
def _self_rollback(backup_name):
    ok, msg = _rollback(backup_name)
    if ok:
        return f"{msg}（{backup_name}），请重启 xlly"
    return f"[回滚失败] {msg}"


@tool("self_prune_backups",
      "清理自我升级备份目录（修 P3 膨胀）。策略：auto-edit 类只留最近 8 份；"
      "带语义标签的保留每类最近 3 份且绝不删空；手动 tar.gz 永不自动删。"
      "默认 dry_run=true 只预演不删——先看清楚会删什么再执行。",
      {"dry_run": {"type": "boolean"}}, [])
def _self_prune(dry_run=True):
    r = prune_backups(dry_run=bool(dry_run))
    tag = "预演（未删除）" if r["dry_run"] else "已执行"
    lines = [f"[{tag}] 备份 {r['before_entries']} -> {r['after_entries']} 条目，"
             f"{r['before_mb']}MB -> {r['after_mb']}MB，"
             f"可释放 {r['freed_mb']}MB（{r['removed']} 项）"]
    if r["sample"]:
        lines.append("涉及（前 10）：")
        for s in r["sample"]:
            lines.append(f"  - {s}  ← {r['reasons'].get(s, '')}")
    if r["dry_run"] and r["removed"]:
        lines.append("确认无误后调 self_prune_backups(dry_run=false) 真正执行。")
    return "\n".join(lines)


@tool("self_progress",
      "按天汇报真失败率与调用量趋势，用来判断最近的改动到底有没有效果。"
      "读日志重建（token_stats 没有 cache 拆分与失败率）。", {}, [])
def _self_progress():
    from ..health import progress_summary
    by_day, err = progress_summary()
    if err:
        return f"[失败] {err}"
    if not by_day:
        return "(暂无工具调用记录)"
    lines = ["日期        调用   真失败   失败率"]
    for day in sorted(by_day):
        d = by_day[day]
        c, f = d["calls"], d["fail"]
        lines.append(f"{day}  {c:>5}  {f:>6}  {f/max(1,c)*100:>6.1f}%")
    lines.append("")
    lines.append("说明：真失败率已剔除历史上被日志 bug 误判为失败的工具"
                 "（intent/styled_output 等）；改动前该口径会虚高约 3 倍。")
    return "\n".join(lines)


@tool("self_backup_usage",
      "查看备份目录占用（条目数 / MB）。", {}, [])
def _self_backup_usage():
    u = backup_usage()
    return (f"备份目录：{u['entries']} 条目，"
            f"{u['bytes'] / 1048576.0:.1f}MB（{BACKUP_DIR}）")


@tool("self_edit_file",
      "带自动备份、回滚和自动回归的自我编辑：改自己代码时用这个，不是 edit_file。"
      "替换文件中第一次出现的 old_text。改完同步做 compileall + import 自检，"
      "不过就自动回滚；全量回归**在后台跑**并立即返回 job_id，用 job_status / "
      "job_tail 取结论——未验证不等于通过。",
      {"path": {"type": "string"}, "old_text": {"type": "string"},
       "new_text": {"type": "string"}},
      ["path", "old_text", "new_text"])
def _self_edit(path, old_text, new_text):
    _, msg = _safe_edit(path, old_text=old_text, new_text=new_text)
    return msg


@tool("self_write_file",
      "带自动备份、回滚和自动回归的自我写入：改自己代码时用这个，不是 write_file。"
      "改完同步做 compileall + import 自检，不过就自动回滚；全量回归**在后台跑**"
      "并立即返回 job_id，用 job_status / job_tail 取结论——未验证不等于通过。",
      {"path": {"type": "string"}, "content": {"type": "string"}},
      ["path", "content"])
def _self_write(path, content):
    _, msg = _safe_edit(path, content=content)
    return msg


@tool("self_git_pull",
      "从远端 git 仓库拉取最新代码，带自动备份和失败回滚。"
      "需要项目是 git 仓库且已配置 remote。",
      {}, [])
def _git_pull():
    """成败由本函数**显式声明**（ToolResult.ok），不交给下游按文本前缀猜。

    为什么改：旧实现把 7 条返回路径的结论都写成自由文本，靠
    `registry.result_ok()` 的 `ERR_PREFIXES` 前缀去反推。实测 4 条失败路径
    被判成成功 —— 其中 "git pull 失败，已回滚" 那句并不在前缀表里，
    另外三条（不是 git 仓库 / 没装 git / 备份失败）连前缀都没有。
    用户看到"拉取成功"，实际工作树已被回滚或根本没拉到。

    修法不是"再补一条前缀字符串"：靠文本猜结果本身就不成立——文案随时会被
    改写，而判定依赖它的字面量。工具自己知道结果，就在这里把结果带上；
    前缀仍保留给人/模型读，但**不参与判定**。
    """
    def _fail(text):
        return ToolResult(text, ok=False)

    if not os.path.isdir(os.path.join(PROJECT_DIR, ".git")):
        return _fail("项目还不是 git 仓库。先 git init 并 push 到远端。")
    if not shutil.which("git"):
        return _fail("未安装 git，跑：pkg install -y git")
    backup_name, _ = _backup(tag="pre-pull")
    if backup_name is None:
        return _fail("备份失败，放弃拉取")
    try:
        r = subprocess.run(["git", "pull"], cwd=PROJECT_DIR,
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            _rollback(backup_name)
            return _fail(f"[git pull 失败，已回滚]\n{(r.stderr or r.stdout)[:500]}")
        ok, msg = _sanity()
        if not ok:
            _rollback(backup_name)
            return _fail(f"[自检失败，已回滚]\n{msg}")
        return ToolResult(
            f"git pull 成功，自检通过。\n{(r.stdout or '')[:400]}\n备份：{backup_name}",
            ok=True)
    except Exception as e:
        _rollback(backup_name)
        return _fail(f"[异常已回滚] {e}")
