# -*- coding: utf-8 -*-
"""一键把本机项目同步到手机 Termux 项目（走 adb）。

背景：HANDOFF.md 4.2 记的那套"tar 打包 -> adb push 到 /data/local/tmp ->
`run-as com.termux` 解包"是**手工步骤**：每次都要现敲、现拼 Python 打包命令，
还得记住"必须排除 __pycache__，否则跑的是旧字节码"。本脚本把它固化：

  python scripts/xlly_adb_sync.py --both --go     # **双向** union（推荐）：两边各自的更新都合过来
  python scripts/xlly_adb_sync.py --both          # 双向预演（只报差异，不写两边）
  python scripts/xlly_adb_sync.py                 # 单向预演：算清单/包大小/目标探测
  python scripts/xlly_adb_sync.py --go            # 真同步：备份 -> 推送 -> 解包 -> 自检
  python scripts/xlly_adb_sync.py --go --verify   # 顺带在手机上跑关键套件
  python scripts/xlly_adb_sync.py --devices       # 看 adb 设备
  根级规则文件（xlly.md / agents.md / claude.md / gemini.md / .cursorrules）会一并双向同步到
手机 home（`dirname(--to)`），这样两端 agent 都能读到同一份项目规则；`--no-rules` 可关掉，
`--list-rules` 可离线看会带哪些（不需要插设备）。

python scripts/xlly_adb_sync.py --go --to /data/data/com.termux/files/home/xlly-agent

铁律（与 sync_project.sh 一致）：
  · **绝不删除**手机上的任何文件（只覆盖同名 + 新增）
  · 覆盖前先在手机侧打一份 tar.gz 备份（默认 ~/xlly-agent.bak-adb-<日期>.tgz）
  · 排除 .git / runtime / data / __pycache__ / *.pyc / 各种 *.bak-*（手机侧
    的运行时数据与配置在 ~/.xlly_harness，不在这棵树里）
  · 解包后再清一次字节码，并跑一遍 compileall 自检
"""
import argparse
import posixpath
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_ADB = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                           "Android", "Sdk", "platform-tools", "adb.exe")
DEFAULT_TARGET = "/data/data/com.termux/files/home/xlly-agent"
PKG_NAME = "pkg-xlly-sync.tar"

# 不打包的目录 / 文件名特征（与 HANDOFF 手工步骤一致，另加常见的本地杂物）
SKIP_DIRS = {".git", "__pycache__", "runtime", "data", ".selftest", "_bak",
             "archive", "mode_jobs", "jobs", "logs", "sessions", "plugins",
             ".dsh-tmp", ".githooks", "node_modules"}
SKIP_SUFFIX = (".pyc", ".pyo", ".log", ".lock")
SKIP_NAME_PARTS = ("bak-", "-bak", "pre-0284", ".before-", ".bak.")
SKIP_PREFIX_DIRS = ("tmp-", "tmp_")

# 同步后要确认到位的关键文件（缺一个就说明包打漏了）
KEY_FILES = [
    "xlly_harness/arch/base.py", "xlly_harness/arch/react.py",
    "xlly_harness/arch/plan_execute.py", "xlly_harness/arch/reflexion.py",
    "xlly_harness/arch/debate.py", "xlly_harness/arch/__init__.py",
    "xlly_harness/agents/orchestrator.py", "xlly_harness/agents/roles.py",
    "xlly_harness/tools/subagent.py", "xlly_harness/agents/expert_registry.py",
    "xlly_harness/agents/team_engine.py", "xlly_harness/agent/loop.py",
    "xlly_harness/goal_mode/ledger.py", "xlly_harness/goal_mode/policy.py",
    "xlly_harness/cli/slash_commands.py", "xlly_harness/server/app.py",
    "tests/run_quick.py", "run_tests.sh", "pyproject.toml",
]


# 读回内容里出现这些，说明"其实没读到文件"，不是文件内容
_READ_ERROR_MARKS = ("No such file or directory", "Permission denied",
                     "Is a directory")


def _looks_like_read_error(text) -> bool:
    """内容像"读文件失败"的报错吗（只看开头，避免误伤正文里提到这些词的文档）。"""
    head = str(text or "")[:200]
    return head.lstrip().lower().startswith("cat:") or any(
        m in head for m in _READ_ERROR_MARKS)


def phone_read_file(adb, target, rel):
    """把手机侧单个文件读回来（双向比对用）；**不存在或读失败返回 None**。

    [2026-10-11 修·真机才暴露] 原来只看返回码：`adb exec-out ... cat <缺失文件>`
    会把 cat 的报错文本并进 stdout，而 adb 客户端仍返回 0 —— 于是"文件不存在"
    被当成"有内容"，规则同步把错误文本写成了本地文件（4 个假规则文件，
    还会被注入每轮提示词）。现在**先问存在性再读**，外加内容自检。
    """
    path = "%s/%s" % (target.rstrip("/"), rel)
    try:
        q = subprocess.run([adb, "exec-out", "run-as", "com.termux", "sh", "-c",
                            '[ -f "%s" ] && echo XLLY-FILE-YES || echo XLLY-FILE-NO' % path],
                           capture_output=True, timeout=120)
        if b"XLLY-FILE-YES" not in (q.stdout or b""):
            return None
        p = subprocess.run([adb, "exec-out", "run-as", "com.termux", "sh", "-c",
                            'cat "%s"' % path],
                           capture_output=True, timeout=600)
    except Exception:                                            # noqa: BLE001
        return None
    data = p.stdout or b""
    if not data:
        return None
    if _looks_like_read_error(data.decode("utf-8", "replace")):
        return None
    return data


# ── 双向同步共用的过滤规则（本地 / 手机侧**必须逐条一致**）──────────────
CODE_SKIP_DIRS = {".git", "runtime", "__pycache__", ".selftest", "node_modules",
                  ".egg-info", "egg-info", "_merge-inbox", "_tidy-2026-10-11",
                  "_bak", "archive", "mode_jobs", ".dsh-tmp", "backups",
                  # [2026-10-11 修] 代码同步**不碰任何 data/**：
                  #   ① 数据根里是 SQLite —— 正被进程打开着的库跨设备搬来搬去会坏库；
                  #   ② 还有个结构坑：本地删掉旧数据根后，手机那边还有同一份，
                  #      union 同步会把它当"手机独有的代码"又拉回来（实测踩了两次）。
                  #   数据走 xlly_data_sync.py 那条线（它有 sqlite 合并那套）。
                  "data"}
CODE_SKIP_DIR_PREFIX = ("tmp-",)
CODE_SKIP_SUFFIX = (".pyc", ".pyo")
# [2026-10-11 修] SQLite 的活文件也跟着库一起被扫进来就会出事：
#   · `-shm` / `-wal` / `-journal` 属于**正在被使用的数据库**：本机那侧往往被
#     agent/服务占着，拉回来直接 `PermissionError: WinError 32`（实测同步中断）；
#   · 它们本来就是临时文件，跨设备搬没有意义（库本身另走数据库合并那套）。
CODE_SKIP_SUFFIX += ("-shm", "-wal", "-journal", ".db-shm", ".db-wal", ".db-journal")
CODE_SKIP_PARTS = ("bak-", "-bak", "pre-0284", ".bak.", ".bak", "-1003", "-1004",
                   "-1005", "udisk", ".before-", ".orig", ".testbak", ".old-",
                   ".egg-info", "_kill")


# ── 根级规则文件同步（[2026-10-11] 用户口径：跨设备快速使用 agent）──
# 规则文件必须在每台设备上都在；白名单 + 只认顶层，避免误伤仓库里的同名文件。
RULE_EXTRAS = ("xlly.md", "agents.md", "claude.md", "gemini.md", ".cursorrules")


def rules_predicate(rel) -> bool:
    """只放行"顶层 + 白名单"的规则文件。"""
    r = str(rel or "").replace("\\", "/").lstrip("./")
    return ("/" not in r) and (r in RULE_EXTRAS)


def rule_extras(workspace=None) -> list:
    """工作区根里**实际存在**的规则文件（按 RULE_EXTRAS 顺序）。"""
    ws = workspace or os.path.dirname(ROOT)
    out = []
    for name in RULE_EXTRAS:
        p = os.path.join(ws, name)
        if os.path.isfile(p) and rules_predicate(name):
            out.append(name)
    return out


def rule_plan(target=None, workspace=None) -> dict:
    """离线可算的同步计划：本地有哪些、远端根在哪、逐文件映射。"""
    ws = workspace or os.path.dirname(ROOT)
    tgt = (target or DEFAULT_TARGET).rstrip("/")
    remote_root = posixpath.dirname(tgt) or tgt
    names = rule_extras(ws)
    return {"workspace": ws, "remote_root": remote_root, "target": tgt,
            "names": names,
            "files": [{"name": n, "local": os.path.join(ws, n),
                       "remote": remote_root + "/" + n} for n in names]}


def sync_rules(adb, target, go=False, both=False, workspace=None) -> int:
    """把根级规则文件在 U盘工作区根 <-> 手机 home 之间双向同步（绝不盲覆盖）。"""
    plan = rule_plan(target, workspace)
    ws, remote_root, names = plan["workspace"], plan["remote_root"], plan["names"]
    say("[*] 根级规则文件：远端根 %s" % remote_root)
    if not names:
        say("    本地没有规则文件（找过：%s）" % "、".join(RULE_EXTRAS))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    moved = {"push": 0, "pull": 0, "same": 0, "stash": 0}
    for name in RULE_EXTRAS:
        local = os.path.join(ws, name)
        remote_bytes = phone_read_file(adb, remote_root, name)
        # 防御性：拉回内容像读错误 -> 当作"手机没有"，绝不把报错写成文件
        if remote_bytes is not None and _looks_like_read_error(
                remote_bytes.decode("utf-8", "replace")):
            say("    [跳过] %s：读回内容像报错（手机侧大概没有这个文件）" % name)
            remote_bytes = None
        if not os.path.isfile(local):
            if remote_bytes is None:
                continue
            say("    [拉回] %s（本地没有）" % name)
            if go:
                with open(local, "wb") as f:
                    f.write(remote_bytes)
            moved["pull"] += 1
            continue
        with open(local, "rb") as f:
            local_bytes = f.read()
        if remote_bytes is None:
            say("    [推过去] %s（手机没有）" % name)
            if go:
                push_one_file(adb, local, remote_root, name)
            moved["push"] += 1
            continue
        if (remote_bytes.replace(b"\r\n", b"\n")
                == local_bytes.replace(b"\r\n", b"\n")):
            moved["same"] += 1
            continue
        say("    [有差异] %s：手机侧先备份，再把 U盘 版本推过去" % name)
        if go:
            adb_run(adb, ["shell", "run-as com.termux sh -c "
                                 "'cp -p %s/%s %s/%s.bak-adb-%s'"
                                 % (remote_root, name, remote_root, name, stamp)],
                    check=False)
            push_one_file(adb, local, remote_root, name)
            if both:
                inbox = os.path.join(ws, "_merge-inbox")
                os.makedirs(inbox, exist_ok=True)
                stash = os.path.join(inbox, "%s.from-phone-%s" % (name, stamp))
                with open(stash, "wb") as f:
                    f.write(remote_bytes)
                say("        手机版留档：%s" % stash)
                moved["stash"] += 1
        moved["push"] += 1
    if not go:
        say("    [预演] 加 --go 才真正同步规则文件")
    else:
        say("[ok] 规则文件：推 %d ｜ 拉 %d ｜ 相同 %d ｜ 留档 %d"
            % (moved["push"], moved["pull"], moved["same"], moved["stash"]))
    return 0


def _phone_cli_launcher(target: str) -> str:
    """手机侧 `xlly` 命令：直接进行式 CLI，而不是先 cd 再 bash。"""
    home = "/data/data/com.termux/files/home"
    tgt = target if target.startswith(home) else home + "/xlly-agent"
    rel = tgt[len(home):].lstrip("/")
    return (
        "#!/data/data/com.termux/files/usr/bin/sh\n"
        "export PYTHONUTF8=1\n"
        "export PYTHONIOENCODING=utf-8\n"
        "export XLLY_DATA=\"${XLLY_DATA:-$HOME/.xlly_harness}\"\n"
        "exec bash \"$HOME/%s/xlly.sh\" cli \"$@\"\n" % rel
    )


def install_phone_cli_command(adb, target) -> bool:
    """把 `xlly` 装进 Termux 的 $PREFIX/bin（Unix 可执行权限）。"""
    tmp = tempfile.mkdtemp(prefix="xlly-termux-cmd-")
    local = os.path.join(tmp, "xlly")
    with open(local, "w", encoding="utf-8", newline="\n") as f:
        f.write(_phone_cli_launcher(target))
    remote = "/data/local/tmp/xlly-cli"
    try:
        adb_run(adb, ["push", local, remote])
        adb_run(adb, ["shell", "chmod 644 " + remote])
        dest = "/data/data/com.termux/files/usr/bin/xlly"
        p = adb_run(adb, ["shell", "run-as com.termux sh -c "
                          "'mkdir -p /data/data/com.termux/files/usr/bin && "
                          "cp %s %s && chmod 755 %s'" % (remote, dest, dest)],
                    check=False)
        # run-as 的 PATH 不含 Termux $PREFIX/bin，不能用 command -v 验；
        # 直接验绝对路径可执行 + shebang。
        q = adb_run(adb, ["shell", "run-as com.termux sh -c "
                          "'test -x %s && head -1 %s'" % (dest, dest)],
                    check=False)
        text = ((p.stdout or "") + (q.stdout or "")).lower()
        if "com.termux/files/usr/bin/sh" in text:
            say("[ok] 手机命令已安装：在 Termux 里直接输入 xlly")
            return True
        say("[!!] 手机 xlly 命令安装未确认；可手动 cp 到 $PREFIX/bin")
        return False
    except Exception as e:                                    # noqa: BLE001
        say("[!!] 手机 xlly 命令安装失败：%s" % e)
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def push_one_file(adb, local_path, remote_root, name) -> bool:
    """推单个小文件到手机（/data/local/tmp 中转 + run-as cat，避免权限问题）。"""
    tmp_remote = "/data/local/tmp/xlly_rule_%s" % name.replace("/", "_")
    adb_run(adb, ["push", local_path, tmp_remote])
    adb_run(adb, ["shell", "chmod 644 " + tmp_remote])
    p = adb_run(adb, ["shell", "run-as com.termux sh -c "
                             "'cat %s > %s/%s && echo RULE-OK'"
                             % (tmp_remote, remote_root, name)], check=False)
    ok = "RULE-OK" in (p.stdout or "")
    say("        %s %s" % ("[ok]" if ok else "[!!]", name))
    return ok


def code_skip(rel):
    parts = [x for x in str(rel or "").replace("\\", "/").split("/") if x]
    # [2026-10-11 修] 名字里带 `:` 或反斜杠的条目一律不碰：Windows 建不出这种路径，
    # 硬拉会把整个同步打断（实测：手机上一个测试残留目录 `C:\Users\<user>/...`
    # 让 `--both` 直接 PermissionError: WinError 32，同步中断在半路）。
    if any((":" in seg) or ("\\" in seg) for seg in parts):
        return True
    if any(x in CODE_SKIP_DIRS for x in parts):
        return True
    if any(seg.startswith("tmp-") for seg in parts):
        return True
    # 目录段也过一遍杂物模式（两边一致）：xlly_agent.old-1003/、*.bak-*/ 这类旧副本
    if any(any(p in seg for p in CODE_SKIP_PARTS) for seg in parts[:-1]):
        return True
    base = parts[-1] if parts else ""
    if base.endswith(CODE_SKIP_SUFFIX):
        return True
    return any(p in base for p in CODE_SKIP_PARTS)


def say(msg):
    print(msg, flush=True)


def die(msg, code=1):
    print("[xx] %s" % msg, flush=True)
    sys.exit(code)


def find_adb(explicit=""):
    for c in (explicit, os.environ.get("ADB", ""), DEFAULT_ADB, "adb"):
        if not c:
            continue
        try:
            out = subprocess.run([c, "version"], capture_output=True, text=True,
                                 timeout=20)
            if out.returncode == 0:
                return c
        except Exception:
            continue
    return ""


def adb_run(adb, args, timeout=1800, check=True):
    p = subprocess.run([adb] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if check and p.returncode != 0:
        die("adb %s 失败（rc=%s）：%s" % (" ".join(args), p.returncode,
                                          (p.stderr or p.stdout or "")[:300]))
    return p


def devices(adb):
    out = adb_run(adb, ["devices", "-l"]).stdout or ""
    rows = [ln.strip() for ln in out.splitlines()[1:] if ln.strip()]
    live = [r for r in rows if "\tdevice" in r or " device " in r]
    return live, rows


def target_python(adb, target):
    """目标机上有没有 python3（决定后面跑不跑自检）。"""
    p = adb_run(adb, ["shell", "run-as com.termux sh -c "
                             "'command -v python3 >/dev/null && echo yes || echo no'"],
                check=False)
    return "yes" in (p.stdout or "")


def build_tar(out_path):
    def skip(name):
        if name in SKIP_DIRS or name.startswith(SKIP_PREFIX_DIRS):
            return True
        if name.endswith(SKIP_SUFFIX):
            return True
        if any(pp in name for pp in SKIP_NAME_PARTS):
            return True
        return name in (".DS_Store", "Thumbs.db")

    n = 0
    total = 0
    with tarfile.open(out_path, "w") as t:
        for dirpath, dirnames, filenames in os.walk(ROOT):
            rel = os.path.relpath(dirpath, ROOT)
            dirnames[:] = [d for d in dirnames if not skip(d)]
            for fn in filenames:
                if skip(fn):
                    continue
                fp = os.path.join(dirpath, fn)
                arc = fn if rel == "." else os.path.join(rel, fn)
                t.add(fp, arcname=arc)
                n += 1
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    with tarfile.open(out_path) as t:
        names = set(t.getnames())
    missing = [k for k in KEY_FILES if k not in names]
    packed = [x for x in names if "__pycache__" in x or x.endswith(".pyc")]
    return {"files": n, "bytes": total, "missing": missing,
            "packed_bad": len(packed), "names": names}


PHONE_SCRIPT = """#!/data/data/com.termux/files/usr/bin/sh
# 由 scripts/xlly_adb_sync.py 生成：手机侧部署（备份 -> 解包 -> 清字节码 -> 自检）
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
TARGET="$1"
TAR="$2"
BAK="$3"
fail() { echo "[xx] $*"; exit 1; }
[ -d "$TARGET" ] || fail "目标不存在：$TARGET"
cd "$TARGET" || fail "进不去 $TARGET"
echo "== 备份将被覆盖的代码 =="
if [ -f "$BAK" ]; then
  echo "   已有备份，跳过：$BAK"
else
  tar -czf "$BAK" --exclude='__pycache__' --exclude='*.pyc' \
      xlly_harness tests scripts docs ops boot entry CMDS examples assets demos \
      2>/dev/null
  echo "   备份完成：$(du -h "$BAK" | cut -f1)  $BAK"
fi
echo "== 解包覆盖（不删除任何手机独有文件）=="
[ -f "$TAR" ] || fail "包不存在：$TAR"
tar -xf "$TAR" -C "$TARGET" || fail "解包失败"
echo "== 清字节码 =="
find "$TARGET" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null
find "$TARGET" -name '*.pyc' -delete 2>/dev/null
[ -f "$TARGET/run_tests.sh" ] && chmod +x "$TARGET/run_tests.sh"
echo "== 编译自检 =="
cd "$TARGET" && python3 -m compileall -q xlly_harness >/dev/null 2>&1
echo "   compileall rc=$?"
echo "== 关键文件 =="
"""

VERIFY_SCRIPT = """#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
export LD_LIBRARY_PATH=$PREFIX/lib
export PYTHONPATH=TARGET_PLACEHOLDER
export PYTHONIOENCODING=utf-8
cd TARGET_PLACEHOLDER || exit 1
for t in arch_base_test arch_plan_execute_test arch_reflexion_test arch_debate_test \
         arch_cli_test subagent_parity_test goal_budget_ledger_test \
         goal_provider_usage_test goal_ledger_cli_test smoke_test behavior_test; do
  out=$(python3 tests/$t.py 2>&1); rc=$?
  last=$(printf '%s\\n' "$out" | grep -E '全部通过|FAILED|失败 [0-9]+ 项|通过' | tail -1)
  printf '  %-28s rc=%s  %s\\n' "$t" "$rc" "$last"
done
"""


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--go", action="store_true", help="真同步（默认只预演）")
    ap.add_argument("--both", action="store_true",
                    help="双向 union：手机独有拉回、U盘独有推过去、同名不同按"
                         "行尾归一/超集/mtime 择优，输的一侧留档")
    ap.add_argument("--verify", action="store_true", help="同步后在手机上跑关键套件")
    ap.add_argument("--to", default=DEFAULT_TARGET, help="手机侧目标目录")
    ap.add_argument("--adb", default="", help="adb 可执行文件路径")
    ap.add_argument("--devices", action="store_true", help="只列设备")
    ap.add_argument("--no-rules", action="store_true",
                    help="不同步根级规则文件（xlly.md 等）")
    ap.add_argument("--list-rules", action="store_true",
                    help="只列出会同步的根级规则文件（不需要设备）")
    args = ap.parse_args(argv)

    if args.list_rules:
        plan = rule_plan(args.to)
        say("[*] 工作区根：%s" % plan["workspace"])
        say("[*] 手机侧规则根：%s（= dirname(--to)）" % plan["remote_root"])
        for x in plan["files"]:
            say("    %-14s -> %s" % (x["name"], x["remote"]))
        if not plan["files"]:
            say("    （本地没有规则文件；找过：%s）" % "、".join(RULE_EXTRAS))
        say("[*] 手机端 agent 从 ~ 或其子目录启动都能读到这些规则（向上查找）")
        return 0

    adb = find_adb(args.adb)
    if not adb:
        die("找不到 adb。用 --adb <路径> 或设 ADB 环境变量。")
    say("[*] adb = %s" % adb)
    live, rows = devices(adb)
    if not live:
        die("没有可用的 adb 设备（adb devices 输出：%s）"
            % ("；".join(rows) or "空"))
    say("[*] 设备：%s" % live[0])
    if args.devices:
        return 0

    target = args.to
    p = adb_run(adb, ["shell", "run-as com.termux sh -c "
                             "'[ -d %s ] && echo yes || echo no'" % target],
                check=False)
    if "yes" not in (p.stdout or ""):
        die("手机上找不到目标目录：%s（先用 --to 指定，或确认 Termux 项目路径）" % target)
    say("[*] 目标：%s" % target)

    # [2026-10-11] 根级规则文件：先同步（规则要跟着设备走）
    if not args.no_rules:
        try:
            sync_rules(adb, target, go=args.go, both=args.both)
        except Exception as _e:                                  # noqa: BLE001
            say("[!!] 规则文件同步失败（不影响代码同步）：%s: %s"
                % (type(_e).__name__, _e))

    tmpdir = tempfile.mkdtemp(prefix="xlly-adb-sync-")
    tar_path = os.path.join(tmpdir, PKG_NAME)
    say("[*] 打包本机 %s" % ROOT)
    info = build_tar(tar_path)
    size_mb = os.path.getsize(tar_path) / 1048576.0
    say("    文件 %d 个，原始 %.1f MB，包 %.1f MB"
        % (info["files"], info["bytes"] / 1048576.0, size_mb))
    if info["missing"]:
        die("包内缺少关键文件：%s" % "、".join(info["missing"]))
    if info["packed_bad"]:
        die("包里混进了 %d 个 __pycache__/.pyc（会导致跑旧字节码）"
            % info["packed_bad"])
    say("    关键文件齐全，无字节码混入")


    if args.both:
        # [2026-10-11 新增·双向] 用户口径：两边都可能各更新一部分，**不许单向覆盖**。
        # 规则：只在一侧有 -> 补到另一侧；只差行尾(CRLF/LF) -> 视为相同；
        #       一边是另一边超集 -> 取超集那侧；真分叉 -> 取 mtime 新的一侧，
        #       输的一侧写进 _merge-inbox（两边都不丢）。
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import xlly_data_sync as DS

        A = {}
        for dirpath, dirnames, filenames in os.walk(ROOT):
            rel_dir = os.path.relpath(dirpath, ROOT)
            dirnames[:] = [d for d in dirnames if not code_skip(
                (rel_dir + "/" + d).lstrip("./"))]
            for fn in filenames:
                rel = fn if rel_dir == "." else os.path.join(rel_dir, fn)
                if code_skip(rel):
                    continue
                fp = os.path.join(dirpath, fn)
                try:
                    h = hashlib.md5()
                    with open(fp, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            h.update(chunk)
                    A[rel.replace(os.sep, "/")] = {"md5": h.hexdigest(),
                                                   "size": os.path.getsize(fp),
                                                   "mtime": os.path.getmtime(fp),
                                                   "path": fp}
                except OSError:
                    pass
        B = DS.remote_manifest(adb, target, False, tmpdir, mode="code",
                               predicate=code_skip)
        only_a = sorted(r for r in A if r not in B)
        only_b = sorted(r for r in B if r not in A)
        differ = [r for r in A if r in B and A[r]["md5"] != B[r]["md5"]]
        real = []
        for r in differ:
            try:
                with open(A[r]["path"], "rb") as fh:
                    ld = fh.read()
            except OSError:
                continue
            pd = phone_read_file(adb, target, r)
            if pd is not None and (pd.replace(b"\r\n", b"\n")
                                   == ld.replace(b"\r\n", b"\n")):
                continue          # 假冲突：只差行尾
            real.append(r)
        say("[*] 双向：U盘 %d 文件 ｜ 手机 %d 文件" % (len(A), len(B)))
        say("    只在 U盘 %d（-> 推手机）｜ 只在手机 %d（-> 拉回）｜ 同名不同 %d（真分叉 %d）"
            % (len(only_a), len(only_b), len(differ), len(real)))
        if not args.go:
            say("[预演结束] 加 --go 才执行双向合并。")
            for r in only_b[:15]:
                say("    [拉回] " + r)
            for r in real[:15]:
                say("    [择优] " + r)
            return 0

        # [2026-10-11 整理] 留档改放 `archive/_merge-inbox-…`：以前直接在便携根建
        # `_merge-inbox/`，一次同步就能长出几百 MB 躺在那儿，根目录看着很乱。
        inbox = os.path.join(os.path.dirname(ROOT), "archive",
                             "_merge-inbox-%s" % time.strftime("%Y%m%d"),
                             "code-both-%s" % time.strftime("%Y%m%d"))
        os.makedirs(inbox, exist_ok=True)
        # [2026-10-11 修] 拉取前先在本地过一遍过滤器：手机侧可能还有本机建不出来的
        # 路径（带 `:`/`\`）或不该同步的杂物，硬拉会 PermissionError 把同步打断。
        pull = [r for r in sorted(set(only_b) | set(real)) if not code_skip(r)]
        skipped = len(sorted(set(only_b) | set(real))) - len(pull)
        say("[*] 从手机拉 %d 个文件…%s"
            % (len(pull), ("（另有 %d 个条目不合法/被过滤，跳过）" % skipped) if skipped else ""))
        if pull:
            DS.pull_files(adb, target, pull, inbox, tmpdir)
        for r in only_b:
            if code_skip(r):            # 双保险：绝不把被过滤掉的东西写进工作树
                continue
            s = os.path.join(inbox, r.replace("/", os.sep))
            d = os.path.join(ROOT, r.replace("/", os.sep))
            if os.path.isfile(s):
                try:
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    shutil.copy2(s, d)
                except OSError as e:
                    # 单个文件写不进去（被占用/路径不合法）不该拖垮整次同步
                    say("    [!!] 跳过 %s：%s" % (r, e))
        took_phone = []
        for r in real:
            s = os.path.join(inbox, r.replace("/", os.sep))
            if not os.path.isfile(s):
                continue
            if r in B and B[r]["mtime"] > A[r]["mtime"] + 60:
                cd = os.path.join(inbox, "conflicts", r + ".conflict-local")
                os.makedirs(os.path.dirname(cd), exist_ok=True)
                shutil.copy2(A[r]["path"], cd)
                shutil.copy2(s, A[r]["path"])
                took_phone.append(r)
        push = sorted(set(only_a) | set(r for r in real if r not in took_phone))
        say("[*] 推给手机 %d 个文件…" % len(push))
        if push:
            DS.push_files(adb, ROOT, push, target, tmpdir)
        say("[ok] 双向合并完成：拉回 %d ｜ 推过去 %d ｜ 取手机版 %d（本机旧版留档）"
            % (len(only_b), len(push), len(took_phone)))
        say("     留档：%s" % inbox)
        install_phone_cli_command(adb, target)
        return 0

    if not args.go:
        say("[预演结束] 加 --go 才会推送。目标 %s，包 %s" % (target, tar_path))
        return 0

    say("[!!] 这是单向推送（U盘 -> 手机）：手机侧较新的文件会被覆盖。"
        "要双向请用 --both --go。")
    remote_tar = "/data/local/tmp/" + PKG_NAME
    t0 = time.time()
    say("[*] 推送 %s -> %s" % (os.path.basename(tar_path), remote_tar))
    adb_run(adb, ["push", tar_path, remote_tar], timeout=3600)
    say("    推送完成（%.1fs）" % (time.time() - t0))

    stamp = time.strftime("%Y%m%d")
    bak = "/data/data/com.termux/files/home/xlly-agent.bak-adb-%s.tgz" % stamp
    script = os.path.join(tmpdir, "phone_deploy.sh")
    with open(script, "w", encoding="utf-8", newline="\n") as f:
        f.write(PHONE_SCRIPT)
        for k in KEY_FILES:
            f.write('  [ -f "$TARGET/%s" ] && echo "   [ok] %s" '
                    '|| echo "   [!!] 缺 %s"\n' % (k, k, k))
    remote_sh = "/data/local/tmp/phone_deploy.sh"
    adb_run(adb, ["push", script, remote_sh])
    adb_run(adb, ["shell", "chmod 644 %s %s" % (remote_tar, remote_sh)])
    say("[*] 手机侧部署（含备份）")
    out = adb_run(adb, ["shell", "run-as com.termux sh %s %s %s %s"
                        % (remote_sh, target, remote_tar, bak)],
                  timeout=3600).stdout or ""
    print(out.rstrip())

    if args.verify:
        vs = os.path.join(tmpdir, "phone_verify.sh")
        with open(vs, "w", encoding="utf-8", newline="\n") as f:
            f.write(VERIFY_SCRIPT.replace("TARGET_PLACEHOLDER", target))
        remote_vs = "/data/local/tmp/phone_verify.sh"
        adb_run(adb, ["push", vs, remote_vs])
        adb_run(adb, ["shell", "chmod 644 " + remote_vs])
        say("[*] 手机侧验证")
        print((adb_run(adb, ["shell", "run-as com.termux sh " + remote_vs],
                       timeout=3600).stdout or "").rstrip())

    say("[ok] 同步完成：%s（备份 %s）" % (target, bak))
    install_phone_cli_command(adb, target)
    say("     提示：手机侧若在跑 agent 服务，需要重启才用上新代码"
        "（pkill -f xlly_harness.server.app 后由 xlly-daemon 拉起）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())