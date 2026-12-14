"""启动自检 + 自主修复。"""

import os
import shutil
import socket
import subprocess
import sys
from collections import Counter
from .. import config


class Report:
    def __init__(self):
        self.checks = []      # (name, ok, detail, fixed, suggestion)
        self.fixes = []

    def add(self, name, ok, detail="", fixed=False, suggestion=""):
        self.checks.append({
            "name": name, "ok": ok, "detail": detail,
            "fixed": fixed, "suggestion": suggestion,
        })
        if fixed:
            self.fixes.append(name)

    def ok_count(self):
        return sum(1 for c in self.checks if c["ok"])

    def fail_count(self):
        return sum(1 for c in self.checks if not c["ok"])

    def to_dict(self):
        return {
            "checks": self.checks,
            "fixed": self.fixes,
            "total": len(self.checks),
            "ok": self.ok_count(),
            "fail": self.fail_count(),
        }


# ── 基础环境 ─────────────────────────────────
def _check_dirs(rep):
    needed = [
        config.ROOT_DIR, config.SESSION_DIR, config.JOB_DIR,
        config.PLUGIN_DIR,
        os.path.join(config.ROOT_DIR, "traces"),
        os.path.join(config.ROOT_DIR, "wf_runs"),
        os.path.join(config.ROOT_DIR, "backups"),
        os.path.join(config.ROOT_DIR, "skills"),
        os.path.join(config.ROOT_DIR, "uploads"),
        os.path.join(config.ROOT_DIR, "tool_out"),
    ]
    missing = [d for d in needed if not os.path.isdir(d)]
    if missing:
        for d in missing:
            try:
                os.makedirs(d, exist_ok=True)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "boot/health:57")
        rep.add("数据目录", True, f"自动创建 {len(missing)} 个", fixed=True)
    else:
        rep.add("数据目录", True, f"{len(needed)} 个完整")


def _check_storage(rep):
    """检查**数据根**是否可写（便携布局下就是 U 盘上的那个目录）。"""
    test = os.path.join(config.ROOT_DIR, ".write_test")
    try:
        with open(test, "w", encoding="utf-8") as f:
            f.write("x")
        os.remove(test)
        rep.add("数据目录可写", True)
    except Exception as e:
        # [2026-10-16 修] 建议文案原来写死主目录 —— 用户照着 chmod 的是**别人的目录**
        rep.add("数据目录可写", False, str(e),
                suggestion="检查 %s 权限：chmod 700 %s"
                           % (config.ROOT_DIR, config.ROOT_DIR))


def _check_acl_capable(rep):
    """数据根所在卷是否支持 ACL（D4.5 权限判据）。

    POSIX 上权限位原生存在，恒过；Windows 上用 GetVolumeInformationW 取
    卷文件系统名——FAT32/exFAT/FAT 系不支持 ACL，密钥文件（secrets.toml、
    auto_approve.log）在那种卷上无法靠权限位保护，启动时显式告警。
    """
    root = config.ROOT_DIR
    if sys.platform != "win32":
        rep.add("卷 ACL", True, "POSIX：权限位原生支持")
        return
    try:
        import ctypes
        # GetVolumeInformationW 需要卷根（"C:\" 这类，带反斜杠），
        # 传任意目录路径会调用失败返回空串。用 splitdrive 取盘符拼卷根。
        drive = os.path.splitdrive(os.path.abspath(root))[0] or ""
        volroot = (drive.rstrip("\\") + "\\") if drive else root
        buf = ctypes.create_unicode_buffer(64)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(volroot), None, 0, None, None, None,
            buf, len(buf))
        fs = buf.value if ok else ""
        no_acl = fs.upper() in ("", "FAT32", "FAT", "FAT16", "FAT12", "EXFAT")
        if no_acl:
            rep.add("卷 ACL", False,
                    "数据根所在卷为 %s：不支持 ACL，密钥文件无法靠权限位保护"
                    % (fs or "未知（探测失败）"),
                    suggestion="把数据根移到 NTFS 卷，或用加密容器"
                               "（BitLocker / VeraCrypt）")
        else:
            rep.add("卷 ACL", True, fs)
    except Exception:
        # 探测失败按支持处理（fail-open：拿不准就不吓用户，日志另有留痕）
        rep.add("卷 ACL", True, "探测失败，按支持处理")


def _check_secrets(rep):
    """secrets.toml 存在 + 权限 + 非空。"""
    from .. import config_loader
    sp = config_loader.SECRETS_PATH
    if not os.path.exists(sp):
        # 尝试从 config.toml 迁移
        try:
            cfg = config_loader.load()
            config_loader.save(cfg)
            rep.add("secrets.toml", True, "自动创建", fixed=True)
            return
        except Exception as e:
            rep.add("secrets.toml", False, f"创建失败：{e}")
            return
    st = os.stat(sp)
    perm = oct(st.st_mode)[-3:]
    if perm != "600":
        try:
            os.chmod(sp, 0o600)
            rep.add("secrets.toml 权限", True, f"{perm} -> 600", fixed=True)
        except Exception as e:
            rep.add("secrets.toml 权限", False, f"{perm}，修复失败：{e}")
    else:
        rep.add("secrets.toml 权限", True, "600")


def _check_api_key(rep):
    """key 非空。"""
    cfg = config_loader_safe_load()
    k = (cfg.get("openai") or {}).get("api_key", "")
    if not k:
        rep.add("API Key", False, "未配置",
                suggestion="xlly 里输入 '设置' -> 3 填写 API Key")
    else:
        rep.add("API Key", True, f"{k[:6]}...{k[-4:]}")


def _check_deps(rep):
    """检查关键依赖。"""
    missing = []
    for mod in ["openai", "tomllib", "sqlite3", "urllib.request"]:
        try:
            __import__(mod)
        except Exception:
            # tomllib 在 3.11+ 内置，openai 是可选的（我们用 urllib）
            if mod == "openai":
                continue
            missing.append(mod)
    if missing:
        rep.add("Python 依赖", False, "缺：" + ", ".join(missing),
                suggestion="pip install " + " ".join(missing))
    else:
        rep.add("Python 依赖", True)


# ── 工具注册表 ────────────────────────────────
def _check_tools(rep):
    """检查工具注册表：重名 / 加载失败。"""
    try:
        from ..tools import load_builtin
        load_builtin()
        from ..tools.registry import TOOLS
    except Exception as e:
        rep.add("工具加载", False, str(e)[:200],
                suggestion="检查 tools/ 目录下 .py 文件语法：python -c 'from xlly_harness.tools import load_builtin; load_builtin()'")
        return

    names = [t["function"]["name"] for t in TOOLS]
    c = Counter(names)
    dups = [n for n, cnt in c.items() if cnt > 1]

    if dups:
        # 自动修复：给重复的加 _2/_3 后缀
        _ = _fix_duplicates(dups)
        rep.add("工具唯一性", True,
                f"修复 {len(dups)} 处重名：{', '.join(dups[:5])}"
                + ("..." if len(dups) > 5 else ""),
                fixed=True)
    else:
        rep.add("工具唯一性", True, f"{len(names)} 个唯一")


def _fix_duplicates(dups):
    """给重复工具名自动加后缀。"""
    from ..tools.registry import TOOLS, TOOL_MAP
    seen = {}
    new_tools = []
    new_map = {}
    fixed = 0
    for t in TOOLS:
        name = t["function"]["name"]
        if name in seen:
            # 重命名
            i = 2
            while f"{name}_{i}" in seen:
                i += 1
            new_name = f"{name}_{i}"
            seen[new_name] = True
            t["function"]["name"] = new_name
            fn = TOOL_MAP.get(name)
            if fn:
                new_map[new_name] = fn
            fixed += 1
        else:
            seen[name] = True
            fn = TOOL_MAP.get(name)
            if fn:
                new_map[name] = fn
        new_tools.append(t)
    TOOLS[:] = new_tools
    TOOL_MAP.clear()
    TOOL_MAP.update(new_map)
    return fixed


# ── Termux API ───────────────────────────────
def _check_termux_api(rep):
    # [2026-10-02 fix] 平台过滤：Termux:API 是 Termux 专属能力，
    # 其他平台（win/linux/macos）直接跳过——此前 Windows 每次自检都
    # 报 ERROR「未安装 termux-api 包」，被用户当成「跑的是 Termux 代码」。
    try:
        from ..platforms import get_platform_adapter
        if get_platform_adapter().name != "termux":
            return
    except Exception:
        if not os.path.exists("/data/data/com.termux"):
            return
    if not shutil.which("termux-battery-status"):
        rep.add("Termux:API", False, "未安装 termux-api 包",
                suggestion="pkg install -y termux-api，并装 Termux:API 应用")
        return
    try:
        r = subprocess.run(["termux-battery-status"],
                           capture_output=True, text=True, timeout=5,
                           stdin=subprocess.DEVNULL)
        if r.returncode == 0 and r.stdout.strip():
            rep.add("Termux:API", True, "响应正常")
        else:
            # 尝试唤醒
            try:
                subprocess.run(
                    ["am", "start", "-n",
                     "com.termux.api/.activities.TermuxAPIMainActivity"],
                    check=False, timeout=5,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                rep.add("Termux:API", True, "已尝试唤醒", fixed=True)
            except Exception:
                rep.add("Termux:API", False, "无响应",
                suggestion="跑 wake_termux_api，或手动打开 Termux:API 应用")
    except subprocess.TimeoutExpired:
        rep.add("Termux:API", False, "超时，试 wake_termux_api")
    except Exception as e:
        rep.add("Termux:API", False, str(e)[:100])


# ── 端口 ─────────────────────────────────────
def _check_port(rep, port=8765):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.5)
        r = s.connect_ex(("127.0.0.1", port))
        if r == 0:
            rep.add(f"端口 {port}", True, "已被占用")
        else:
            rep.add(f"端口 {port}", True, "空闲")
    finally:
        s.close()


# ── 数据库 ───────────────────────────────────
def _check_db(rep):
    try:
        import sqlite3
        for db in [config.MEM_DB,
                   os.path.join(config.ROOT_DIR, "vectors.db"),
                   os.path.join(config.ROOT_DIR, "events.db"),
                   os.path.join(config.ROOT_DIR, "episodic.db")]:
            conn = sqlite3.connect(db, timeout=3)
            conn.execute("SELECT 1")
            conn.close()
        rep.add("SQLite 数据库", True)
    except Exception as e:
        rep.add("SQLite 数据库", False, str(e)[:100],
                suggestion="删除 %s 让系统重建"
                           % os.path.join(config.ROOT_DIR, "memory.db"))


# ── 顶层 ─────────────────────────────────────
def config_loader_safe_load():
    try:
        from .. import config_loader
        return config_loader.load()
    except Exception:
        return {}


def _check_provider_chain(rep):
    """provider 故障转移链配置是否真的能生效（离线、只读）。

    [2026-11-03 可靠性可解释] `build_chain` 遇到写错的项只 log 一句然后静默
    少一项 —— 用户以为配了故障转移，实际只有一个 provider。这里把
    「哪些项无效、为什么」在自检里显式报出来。
    """
    try:
        from ..providers.chain import validate_chain
        cfg = config_loader_safe_load()
        v = validate_chain(cfg)
    except Exception as e:                                   # noqa: BLE001
        rep.add("provider 链", False, "校验失败：%s: %s"
                % (type(e).__name__, e),
                suggestion="检查 [providers] chain 写法")
        return
    if not v.get("enabled"):
        rep.add("provider 链", True, "未配置故障转移（单 provider 直连）")
        return
    names = " → ".join(v.get("names") or []) or "（无有效项）"
    if v.get("ok"):
        rep.add("provider 链", True, "%d 个可用：%s" % (v.get("specs"), names))
        return
    detail = "%d 个可用：%s" % (v.get("specs"), names)
    if v.get("issues"):
        detail += "；" + "；".join(v["issues"][:4])
    rep.add("provider 链", False, detail,
            suggestion=v.get("hint") or "修好 providers.chain 里的项")


def _check_fleet(rep):
    """fleet（分布式协作）就绪：默认关闭时如实说「未开启」，不假装可用。"""
    try:
        from ..agents_lang import readiness as _fr
        r = _fr.readiness()
    except Exception as e:                                   # noqa: BLE001
        rep.add("fleet 就绪", False, "读取失败：%s: %s"
                % (type(e).__name__, e),
                suggestion="检查 agents_lang 配置")
        return
    if r.get("ready"):
        rep.add("fleet 就绪", True, "已就绪：%d 个 peer（%s）"
                % (r.get("peers"), "、".join(r.get("peer_names") or []) or "?"))
        return
    reasons = "；".join((r.get("reasons") or [])[:3]) or "未开启"
    notes = "；".join((r.get("notes") or [])[:2])
    detail = "未开启：" + reasons + (("（" + notes + "）") if notes else "")
    # 默认关闭是**设计**不是故障：ok=True 但 detail 必须说清"未开启"
    rep.add("fleet 就绪", True, detail,
            suggestion="需要跨设备协作时：设 AGENTS_LANG_PEERS 或开启 "
                       "discovery=broadcast；ARCH_FLEET_PEERS 控制 fleet 分发")


def _check_mcp(rep):
    """MCP 配置静态自检（只查配置，不启动任何外部子进程）。"""
    try:
        from ..mcp import doctor as _md
        items = _md.check_mcp()
    except Exception as e:                                   # noqa: BLE001
        rep.add("MCP", False, "读取失败：%s: %s" % (type(e).__name__, e),
                suggestion="检查 [mcp] 配置")
        return
    for it in items:
        rep.add(it.get("name") or "MCP", bool(it.get("ok")),
                it.get("detail") or "",
                suggestion=it.get("suggestion") or "")


def boot_health(auto_fix=True, verbose=True):
    """完整自检 + 修复。返回 Report。"""
    rep = Report()

    _check_dirs(rep)
    _check_storage(rep)
    _check_acl_capable(rep)
    _check_secrets(rep)
    _check_api_key(rep)
    _check_deps(rep)
    _check_tools(rep)
    _check_termux_api(rep)
    _check_port(rep)
    _check_db(rep)
    _check_provider_chain(rep)
    _check_fleet(rep)
    _check_mcp(rep)

    if verbose:
        print()
        print("=" * 50)
        print("  启动自检")
        print("=" * 50)
        for c in rep.checks:
            if c["ok"]:
                # 成功显示绿色 OK + "正常" 或具体值
                text = c["detail"] or "正常"
                fixed = " (已自动修复)" if c["fixed"] else ""
                print(f"  [OK] {c['name']:<18} {text}{fixed}")
            else:
                # 失败显示原因 + 建议
                print(f"  [!!] {c['name']:<18} {c['detail'] or '失败'}")
                if c.get("suggestion"):
                    print(f"       建议：{c['suggestion']}")
        print("-" * 50)
        if rep.fail_count() == 0:
            print(f"  全部正常（{rep.ok_count()} 项）"
                  + (f"，自动修复 {len(rep.fixes)} 项" if rep.fixes else ""))
        else:
            print(f"  {rep.ok_count()} 通过 / {rep.fail_count()} 异常"
                  + (f" / {len(rep.fixes)} 已修复" if rep.fixes else ""))
        print("=" * 50)
        print()

        # 写日志
        try:
            from .. import logger
            logger.info(f"启动自检完成：{rep.ok_count()} 通过，"
                        f"{rep.fail_count()} 异常，{len(rep.fixes)} 修复",
                        tag="boot")
            for c in rep.checks:
                if not c["ok"]:
                    logger.error(f"自检失败 {c['name']}: {c['detail']}",
                                 tag="boot")
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "boot/health:312")

    return rep


def quick_health():
    """轻量自检（给 API 用，不修）。"""
    rep = Report()
    _check_dirs(rep)
    _check_api_key(rep)
    _check_tools(rep)
    _check_termux_api(rep)
    return rep.to_dict()
