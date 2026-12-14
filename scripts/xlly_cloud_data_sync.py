# -*- coding: utf-8 -*-
r"""把本机数据根里的**"人的数据"**推到云主机（agent's lang 的主机）。

背景（为什么要这个脚本）：
  · 代码有 `xlly_adb_sync.py`（手机那条腿），数据有 `xlly_data_sync.py`（也是 adb 腿）；
  · 但**云端没有数据腿** —— 云上 `/opt/xlly/data` 一直是部署时那套空壳：
    没有 `current_persona`、`personas/` 少文件、`lessons.json` 只有几百字节、
    `skills/` 是空的，于是"云 agent 还是旧的"。

口径（刻意保守）：
  · 只同步"人的数据"：人格、长期记忆、技能、目标、任务、统计缓存；
  · **绝不动**设备相关的：`config.toml`（角色/令牌/端口）、`secrets.toml`、
    `agents_lang.json`（TLS 指纹与名册）、`tls/`、`logs/ traces/ tool_out/ sessions/ jobs/
    backups/ uploads/ recordings/ snapshots/`、各种 `*.lock` 与运行态标记；
  · SQLite 不用裸拷贝：先在本机用 `sqlite3.Connection.backup()` 做一致快照，
    并在**远端停服**期间替换（避免运行中的服务握着旧句柄）；
  · 写之前先把云端可能被覆盖的文件打包备份到 `/root/`；
  · 默认**预演**，加 `--go` 才真写。

用法：
  python scripts/xlly_cloud_data_sync.py --compare        # 只看差异
  python scripts/xlly_cloud_data_sync.py --to cloud       # 预演推送
  python scripts/xlly_cloud_data_sync.py --to cloud --go  # 真推送
  python scripts/xlly_cloud_data_sync.py --both           # 预演双向（哪边新用哪边）
  python scripts/xlly_cloud_data_sync.py --both --go      # 真双向
  （--both 默认不碰 SQLite；要连库一起搬加 --with-db，会停一次云端服务）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
for _p in (HERE, REPO):                    # 直接执行 / 被 scripts.* 导入都能找到
    if _p not in sys.path:
        sys.path.insert(0, _p)
try:
    from scripts import xlly_ssh as SSH
except ImportError:                        # python scripts/xlly_cloud_data_sync.py
    import xlly_ssh as SSH

HOST = "cloud"                      # ~/.ssh/config 里的别名（免口令 ops 钥匙）
RDATA = "/opt/xlly/data"
SERVICE = "xlly-lang"

DIRS = ["personas", "skills", "goals", "goal_states", "tasks"]
FILES = ["current_persona", "lessons.json", "auto_learn.json", "quick_commands.json",
         "workspaces.json", "triggers.json", "schedules.json", "safety_state.json",
         "goal_state.json", "tasks.json", "embed_cache.json"]
DBS = ["memory.db", "episodic.db", "user_model.db", "vectors.db", "history.db",
       "events.db", "rag.db"]


def say(m):
    print("  " + m, flush=True)


def run(cmd, timeout=600, check=True):
    # [2026-11-10 补·无 stdin 崩溃] 与 deploy_cloud.py 对齐：不给 stdin 时子进程会继承
    # 父进程 stdin，在服务/工具调用等无有效 stdin 的环境里 Windows 抛 OSError [WinError 6]。
    p = subprocess.run(cmd, capture_output=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    if check and p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace")
        # [2026-11-15 加·诊断码] 只抛 ssh 原文时，上层只能看到 "Permission denied
        # (publickey)"，分不清是服务端没收钥还是本地签不了名；补一个稳定归类码。
        raise RuntimeError("%s\n[%s]\n%s" % (
            " ".join(cmd), SSH.classify_failure(p.returncode, err), err[:400]))
    return p


def ssh(script, timeout=900, check=True):
    # [2026-11-10 修·argv 收口] 统一走 scripts/xlly_ssh.py：非交互（agent/服务/管道）
    # 加 BatchMode=yes，缺口令立刻失败并报真错；人在 tty 里手跑则保留口令提示。
    return run(SSH.ssh_argv(HOST, script, interactive=SSH.is_interactive()),
               timeout=timeout, check=check)


def scp_to(local, remote, timeout=1800):
    return run(SSH.scp_argv([local], "%s:%s" % (HOST, remote),
                            interactive=SSH.is_interactive()), timeout=timeout)


def local_data() -> str:
    from xlly_harness import config as C
    from xlly_harness import config_loader as CL
    C.apply(CL.load())
    return str(C.ROOT_DIR)


def dbsnap(src, dst):
    """一致的 SQLite 快照：先验源库，再 `VACUUM INTO` 导出全新库。

    [2026-10-22 修·实测] 这里**不能再做 `wal_checkpoint(TRUNCATE)`**：源库残留
    旧 `-wal/-shm` 时，checkpoint 会把坏页折回主库，直接把好库写坏
    （episodic.db 连续两次 "2nd reference to page 58"）。现在只读校验 + VACUUM INTO，
    不碰源库的 WAL。
    """
    import sqlite3
    import os as _os
    if _os.path.exists(dst):
        _os.remove(dst)
    c = sqlite3.connect("file:%s?mode=ro" % src.replace("\\", "/"), uri=True)
    try:
        if str(c.execute("pragma integrity_check").fetchone()[0]) != "ok":
            raise RuntimeError("源库已损坏，拒绝快照：%s" % src)
        c.execute("VACUUM INTO ?", (dst,))
    finally:
        c.close()
    if not _sqlite_ok(dst):
        raise RuntimeError("快照损坏（integrity_check != ok）：%s" % src)

def _sqlite_ok(path):
    """SQLite 文件能否通过 integrity_check（打不开也算坏）。"""
    import sqlite3
    try:
        c = sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"),
                            uri=True)
        try:
            return str(c.execute("pragma integrity_check").fetchone()[0]) == "ok"
        finally:
            c.close()
    except Exception:                                             # noqa: BLE001
        return False


def local_size(root, rel):
    p = os.path.join(root, rel)
    if os.path.isdir(p):
        n = 0
        for _r, _dd, fs in os.walk(p):
            n += len(fs)
        return n, "dir"
    if os.path.isfile(p):
        return os.path.getsize(p), "file"
    return None, "missing"


def remote_sizes():
    parts = []
    for d in DIRS:
        parts.append('printf "%%s\\t%%s\\n" "%s" "$(find %s/%s -type f 2>/dev/null | wc -l)"'
                     % (d, RDATA, d))
    for f in FILES + DBS:
        parts.append('printf "%%s\\t%%s\\n" "%s" "$(stat -c %%s %s/%s 2>/dev/null || echo -)"'
                     % (f, RDATA, f))
    out = ssh("; ".join(parts)).stdout.decode("utf-8", "replace")
    res = {}
    for line in out.splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            res[k.strip()] = v.strip()
    return res


def compare(local_root):
    say("项目            本机            云上")
    r = remote_sizes()
    for name in DIRS:
        n, _k = local_size(local_root, name)
        rv = r.get(name, "-")
        say("%-14s %-14s %s" % (name, ("%d 个文件" % n) if n is not None else "缺失",
                                ("%s 个文件" % rv) if rv != "-" else "缺失"))
    for name in FILES + DBS:
        sz, _k = local_size(local_root, name)
        ltxt = ("%d B" % sz) if sz is not None else "缺失"
        rv = r.get(name, "-")
        rtxt = ("%d B" % int(rv)) if rv.isdigit() else "缺失"
        flag = ""
        if sz is not None and rv.isdigit() and int(rv) != sz:
            flag = "  <- 不一致"
        say("%-14s %-14s %s%s" % (name, ltxt, rtxt, flag))


def push(local_root, go=False):
    import tempfile
    tmp = tempfile.mkdtemp(prefix="xlly_push_")
    plan = []
    for d in DIRS:
        p = os.path.join(local_root, d)
        if os.path.isdir(p):
            plan.append(("dir", d, p))
    for f in FILES:
        p = os.path.join(local_root, f)
        if os.path.isfile(p):
            plan.append(("file", f, p))
    for f in DBS:
        p = os.path.join(local_root, f)
        if os.path.isfile(p):
            plan.append(("db", f, (p, os.path.join(tmp, f))))

    say("计划推送 %d 项（%s）" % (len(plan), "真写" if go else "预演"))
    if not go:
        for kind, rel, _p in plan:
            sz, _k = local_size(local_root, rel)
            say("  [%s] %-18s %s" % (kind, rel, sz))
        return 0

    ts = time.strftime("%Y%m%d-%H%M%S")
    names = " ".join(rel for _k, rel, _p in plan)
    say("远端备份 -> /root/xlly-data-backup-%s.tar.gz" % ts)
    ssh("cd %s && tar czf /root/xlly-data-backup-%s.tar.gz %s 2>/dev/null; echo backup-done"
        % (RDATA, ts, names))

    say("暂停云端服务（避免数据库被运行中的服务握着）")
    ssh("systemctl stop %s; echo stopped" % SERVICE, check=False)

    ok = fail = 0
    for kind, rel, src in plan:
        try:
            if kind == "dir":
                tar = subprocess.Popen(["tar", "-cf", "-", "-C", local_root, rel],
                                       stdout=subprocess.PIPE)
                p = subprocess.run(
                    SSH.ssh_argv(HOST, "tar -xf - -C %s" % RDATA,
                                 interactive=SSH.is_interactive()),
                    stdin=tar.stdout, capture_output=True, timeout=1800)
                tar.stdout.close()
                tar.wait()
                if p.returncode != 0:
                    raise RuntimeError(p.stderr.decode("utf-8", "replace")[:200])
            elif kind == "file":
                scp_to(src, "%s/%s" % (RDATA, rel))
            else:
                path, snap = src
                dbsnap(path, snap)
                scp_to(snap, "/tmp/%s.new" % rel)
                ssh("mv -f /tmp/%s.new %s/%s && chmod 600 %s/%s"
                    % (rel, RDATA, rel, RDATA, rel))
            sz, _k = local_size(local_root, rel)
            say("[ok] %-18s %s" % (rel, sz))
            ok += 1
        except Exception as e:                                    # noqa: BLE001
            say("[!!] %-18s %s" % (rel, str(e)[:160]))
            fail += 1

    say("恢复云端服务")
    out = ssh("systemctl start %s; sleep 12; systemctl is-active %s" % (SERVICE, SERVICE),
              check=False).stdout.decode("utf-8", "replace").strip()
    say("服务状态: %s" % out.replace("\n", " "))
    say("完成：成功 %d ／ 失败 %d" % (ok, fail))
    return 0 if fail == 0 else 1


# ── 双向同步（2026-10-17 新增）────────────────────────────────
# 为什么原来只做 push：docs/guides/三端同步.md 的口径是"云上那份是副本，永远比本机旧"。
# 实测不成立：云上 lessons.json 117667 B、本机当时只剩 1240 B；本机 memory.db 98 KB、
# 云上 12 KB —— 两边各有各的新东西，单向必有一头被覆盖。
#
# 口径：
#   · 目录类（personas/skills/goals/goal_states/tasks）**逐文件**比：缺的补、都有取新的；
#   · 平文件 / 5 个 SQLite 整文件比（mtime 相同再看大小）；
#   · 输的一侧一律留档：本机 <data>/_merge-inbox/cloud-sync-<ts>/，
#     云端 /root/xlly-sync-<ts>.tar.gz；
#   · 设备相关（config.toml / secrets.toml / agents_lang.json / tls/ …）依旧绝不碰。

_REMOTE_INV = """import os, json
RDATA = %r
DIRS = %r
FILES = %r
out = {'dirs': {}, 'files': {}}
for rel in DIRS:
    base = os.path.join(RDATA, rel)
    d = {}
    for r, _dd, fs in os.walk(base):
        for f in fs:
            p = os.path.join(r, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            d[os.path.relpath(p, base).replace(os.sep, '/')] = [st.st_size, int(st.st_mtime)]
    out['dirs'][rel] = d
for rel in FILES:
    p = os.path.join(RDATA, rel)
    try:
        st = os.stat(p)
        out['files'][rel] = [st.st_size, int(st.st_mtime)]
    except OSError:
        out['files'][rel] = None
print(json.dumps(out))
"""


def _ssh_py(code, timeout=1200):
    p = subprocess.run(SSH.ssh_argv(HOST, "python3 -",
                                    interactive=SSH.is_interactive()),
                       input=code.encode("utf-8"),
                       capture_output=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or b"").decode("utf-8", "replace")[:300])
    return p.stdout.decode("utf-8", "replace")


def _local_inv(root):
    out = {"dirs": {}, "files": {}}
    for rel in DIRS:
        base = os.path.join(root, rel)
        d = {}
        for r, _dd, fs in os.walk(base):
            for f in fs:
                p = os.path.join(r, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                d[os.path.relpath(p, base).replace(os.sep, "/")] = [st.st_size,
                                                                    int(st.st_mtime)]
        out["dirs"][rel] = d
    for rel in FILES + DBS:
        p = os.path.join(root, rel)
        try:
            st = os.stat(p)
            out["files"][rel] = [st.st_size, int(st.st_mtime)]
        except OSError:
            out["files"][rel] = None
    return out


def _newer(lm, rm):
    """两边都有取新的；只有一边就补过去。"""
    if lm and not rm:
        return "push"
    if rm and not lm:
        return "pull"
    if not lm and not rm:
        return ""
    if lm[1] > rm[1]:
        return "push"
    if rm[1] > lm[1]:
        return "pull"
    if lm[0] != rm[0]:                    # 同一秒写入：长的更全
        return "push" if lm[0] > rm[0] else "pull"
    return ""


def _fmt(meta):
    return "%d B" % meta[0] if meta else "缺失"


def build_plan(root):
    r = json.loads(_ssh_py(_REMOTE_INV % (RDATA, DIRS, FILES + DBS)))
    l = _local_inv(root)
    plan = []
    for d in DIRS:
        L, R = l["dirs"].get(d, {}), r["dirs"].get(d, {})
        for sub in sorted(set(L) | set(R)):
            how = _newer(L.get(sub), R.get(sub))
            if how:
                plan.append(("dir", d, sub, how, L.get(sub), R.get(sub)))
    for f in FILES + DBS:
        how = _newer(l["files"].get(f), r["files"].get(f))
        if how:
            plan.append(("db" if f in DBS else "file", f, "", how,
                         l["files"].get(f), r["files"].get(f)))
    return plan


def _archived_locally(root, sub):
    """本机 tasks/_archive*/ 下已有同名文件 -> 这是主动归档，不该被云端旧副本复活。"""
    if "/" in sub:      # 已经在 _archive*/ 里的副本本身，不再套用"已归档"判定
        return False
    base = os.path.join(root, "tasks")
    name = os.path.basename(sub)
    try:
        for d in os.listdir(base):
            if d.startswith("_archive") and os.path.isfile(os.path.join(base, d, name)):
                return True
    except OSError:
        pass
    return False


def _merge_history(local_db, cloud_db, out_db):
    """history.db 专用：按 (ws, sn, seq) 这一组自然键取并集。

    为什么不用通用 merge_one：它的键是自增 id，两台设备各自分配过 id，
    同一个 id 很可能是**两条不同的消息**（云上那张 __merge_conflict 里 1334 行
    就是这么来的）。会话内的 seq 才是真键。
    """
    import sqlite3
    tmp = tempfile.mkdtemp(prefix="xlly_histmerge_")
    a = os.path.join(tmp, "a.db")
    shutil.copy2(local_db, a)
    for ext in ("-wal", "-shm"):
        if os.path.exists(local_db + ext):
            shutil.copy2(local_db + ext, a + ext)
    con = sqlite3.connect(a)
    try:
        con.execute("attach database ? as C", (cloud_db,))
        before = con.execute("select count(*) from messages").fetchone()[0]
        con.execute("insert into messages (ws, sn, seq, role, content, ts, turn_id) "
                    "select c.ws, c.sn, c.seq, c.role, c.content, c.ts, c.turn_id "
                    "from C.messages c where not exists ("
                    "select 1 from main.messages m "
                    "where m.ws = c.ws and m.sn = c.sn and m.seq = c.seq)")
        after = con.execute("select count(*) from messages").fetchone()[0]
        dup = con.execute("select count(*) from C.messages c where exists ("
                          "select 1 from main.messages m "
                          "where m.ws = c.ws and m.sn = c.sn and m.seq = c.seq)").fetchone()[0]
        con.commit()
        con.execute("detach database C")
        integ = con.execute("pragma integrity_check").fetchone()[0]
    finally:
        con.close()
    shutil.copy2(a, out_db)
    return {"tables": {"messages": {"A": before, "B": None, "merged": after,
                                    "added_from_B": after - before,
                                    "same_seq_skipped": dup}},
            "integrity": integ}


def _wait_inactive(timeout=25):
    """等 systemd **真的**把服务停掉再动数据库。

    [2026-10-18 修·实测事故] 这台机器上 `systemctl stop xlly-lang` 有过
    "stop-sigterm timed out" 的历史：命令返回了，进程还在跑。此时 mv 数据库
    = 让运行中的进程握着旧 inode 继续写 → 事后两个库都报页级损坏
    （history.db "Rowid out of order" / user_model.db malformed）。
    所以停服之后必须轮询 is-active，超时就强杀，绝不在"以为停了"的时候动文件。
    """
    for _ in range(int(timeout)):
        st = ssh("systemctl is-active %s" % SERVICE, check=False).stdout.decode(
            "utf-8", "replace").strip()
        if st not in ("active", "activating", "deactivating", "reloading"):
            return True
        time.sleep(1)
    ssh("systemctl kill -s KILL %s" % SERVICE, check=False)
    time.sleep(2)
    return False


def _db_same(lpath, rel):
    """本机库与云端库内容是否完全一致（md5 对比；用来跳过"白并一次 + 白停一次服"）。"""
    import hashlib
    try:
        out = ssh("md5sum %s/%s 2>/dev/null | cut -d' ' -f1" % (RDATA, rel)).stdout
        remote = out.decode("utf-8", "replace").strip()
    except Exception:                                             # noqa: BLE001
        return False
    if not remote:
        return False
    h = hashlib.md5()
    with open(lpath, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest() == remote


def sync_both(root, go=False, with_db=False):
    say("取两端清单…")
    plan = build_plan(root)
    pull_n = len([p for p in plan if p[3] == "pull"])
    push_n = len([p for p in plan if p[3] == "push"])
    say("差异 %d 项：本机较新 %d、云端较新 %d" % (len(plan), push_n, pull_n))

    # 三道闸门（都是踩过的坑，不是保险起见）：
    #   1) SQLite 默认不动：mtime 由服务写入驱动（云上一次重启就全员变新），
    #      但本机 vectors.db 348 KB / 云上 28 KB —— 按 mtime 拉会当场抹掉本机向量库。
    #   2) 体积骤减：一侧不到另一侧一半就不自动覆盖（lessons.json 出过 117 KB -> 1.2 KB）。
    #   3) 本机已归档的任务不复活（云端还留着归档前的旧副本）。
    kept, held, dbs = [], [], []
    for p in plan:
        kind, rel, sub, how, lm, rm = p
        name = rel + ("/" + sub if sub else "")
        if kind == "db":
            dbs.append(p)
            continue
        if kind == "dir" and rel == "tasks" and how == "pull" and _archived_locally(root, sub):
            held.append((name, "本机 _archive* 里已有同名 -> 主动归档，不复活"))
            continue
        if kind == "file" and lm and rm:
            # 只拦"变小"：推的时候本机骤小 / 拉的时候云上骤小 —— 那才是覆盖丢数据
            shrink = (how == "push" and lm[0] < rm[0] * 0.5) or \
                     (how == "pull" and rm[0] < lm[0] * 0.5)
            if shrink:
                held.append((name, "体积骤减 %s -> %s，留人工确认" % (_fmt(lm), _fmt(rm))))
                continue
        kept.append(p)

    if dbs:
        say("SQLite %d 个：默认不动（加 --with-db 才碰）" % len(dbs))
        for _k, rel, _s, how, lm, rm in dbs:
            say("  %-14s 本机 %-10s 云上 %-10s  mtime 倾向 %s"
                % (rel, _fmt(lm), _fmt(rm), "推" if how == "push" else "拉"))
    if held:
        say("闸门拦下 %d 项（两端都保留、未动）：" % len(held))
        for n, why in held:
            say("  %-38s %s" % (n, why))
    plan = kept + (dbs if with_db else [])

    for kind, rel, sub, how, lm, rm in plan[:60]:
        name = rel + ("/" + sub if sub else "")
        say("  [%s] %-44s 本机 %-10s 云上 %-10s"
            % ("推向云" if how == "push" else "拉回本", name, _fmt(lm), _fmt(rm)))
    if len(plan) > 60:
        say("  … 其余 %d 项略" % (len(plan) - 60))
    if not plan:
        say("没有可自动做的项")
        return 0
    if not go:
        say("预演结束（加 --go 才真写）")
        return 0

    ts = time.strftime("%Y%m%d-%H%M%S")
    ok = fail = 0

    # 1) 两侧留档
    losers = [p for p in plan if p[3] == "pull" and p[4]]
    if losers:
        box = os.path.join(root, "_merge-inbox", "cloud-sync-" + ts)
        for kind, rel, sub, how, lm, rm in losers:
            src = os.path.join(root, rel, *sub.split("/")) if sub else os.path.join(root, rel)
            if not os.path.isfile(src):
                continue
            dst = os.path.join(box, rel, *sub.split("/")) if sub else os.path.join(box, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        say("本机旧版留档 -> %s（%d 项）" % (box, len(losers)))

    rlosers = [p for p in plan if p[3] == "push" and p[5] and p[0] != "db"]
    if rlosers:
        names = " ".join(("%s/%s/%s" % (RDATA, rel, sub)) if sub else ("%s/%s" % (RDATA, rel))
                         for _k, rel, sub, _h, _l, _r in rlosers)
        ssh("tar czf /root/xlly-sync-%s.tar.gz %s 2>/dev/null; echo backed" % (ts, names),
            check=False)
        say("云端旧版留档 -> /root/xlly-sync-%s.tar.gz（%d 项）" % (ts, len(rlosers)))

    # 2) 目录 + 平文件
    for kind, rel, sub, how, lm, rm in plan:
        if kind == "db":
            continue
        name = rel + ("/" + sub if sub else "")
        try:
            if sub:
                lpath = os.path.join(root, rel, *sub.split("/"))
                rpath = "%s/%s/%s" % (RDATA, rel, sub)
            else:
                lpath, rpath = os.path.join(root, rel), "%s/%s" % (RDATA, rel)
            if how == "push":
                if not os.path.isfile(lpath):
                    continue
                ssh("mkdir -p '%s'" % os.path.dirname(rpath), check=False)
                scp_to(lpath, rpath)
            else:
                os.makedirs(os.path.dirname(lpath) or ".", exist_ok=True)
                run(SSH.scp_argv(["%s:%s" % (HOST, rpath)], lpath, preserve=False,
                                 interactive=SSH.is_interactive()))
                if rm:
                    os.utime(lpath, (rm[1], rm[1]))     # Windows 的 scp -p 只对上传生效
            say("[ok] %-8s %s" % (how, name))
            ok += 1
        except Exception as e:                                    # noqa: BLE001
            say("[!!] %-40s %s" % (name, str(e)[:120]))
            fail += 1

    # 3) SQLite：**行级并库**，不是整库二选一（两边都各自长过行）
    dbs = [p for p in plan if p[0] == "db"]
    if dbs:
        sys.path.insert(0, HERE)
        try:
            import xlly_sqlite_merge as SM
        except Exception as e:                                    # noqa: BLE001
            say("[!!] 并库模块不可用（scripts/xlly_sqlite_merge.py）：%s" % e)
            return 1
        box = os.path.join(root, "_merge-inbox", "cloud-sync-" + ts, "db")
        os.makedirs(box, exist_ok=True)
        tmp = tempfile.mkdtemp(prefix="xlly_cloud_dbm_")
        say("SQLite 行级并库（云端用 backup API 取一致快照；只有真变了才停服回写）")
        pending = []
        for _k, rel, _s, _how, lm, rm in dbs:
            lpath = os.path.join(root, rel)
            try:
                snap = os.path.join(tmp, "cloud-" + rel)
                _ssh_py("import sqlite3\n"
                        # [2026-10-18 修·实测] 云端也踩同一个坑：只读连接 + 未 checkpoint
                        # 的 WAL -> backup 出来是坏副本（"database disk image is malformed"）。
                        # 用读写连接先 checkpoint（服务在跑时可能被拒，忽略即可，
                        # 读写连接的 backup 本身会走 WAL），再做快照。
                        "s = sqlite3.connect('%s/%s')\n"
                        "try:\n"
                        "    s.execute('pragma wal_checkpoint(TRUNCATE)')\n"
                        "    s.commit()\n"
                        "except Exception:\n"
                        "    pass\n"
                        "d = sqlite3.connect('/tmp/%s.snap')\n"
                        "s.backup(d); d.close(); s.close()\n"
                        "print('snap-ok')\n" % (RDATA, rel, rel))
                run(SSH.scp_argv(["%s:/tmp/%s.snap" % (HOST, rel)], snap,
                                 interactive=SSH.is_interactive()))
                out = os.path.join(tmp, "merged-" + rel)
                # [2026-10-18 修·实测] 本地库**必须走 backup API 取一致快照**再并：
                # 裸拷 db + -wal + -shm 在库被打开过（哪怕此刻没人写）时会拷出
                # 互相不匹配的三件套，merge 直接报 "database disk image is malformed"。
                # 实测：history.db / user_model.db 就是这样失败的，而两库各自
                # integrity_check 都是 ok —— 坏的是拷出来的那一份，不是库本身。
                lsnap = os.path.join(tmp, "local-" + rel)
                dbsnap(lpath, lsnap)
                rep = (_merge_history(lsnap, snap, out) if rel == "history.db"
                       else SM.merge_one(rel, lsnap, snap, out))
                with open(out, "rb") as f1, open(lpath, "rb") as f2, \
                        open(snap, "rb") as f3:
                    merged, local_b, cloud_b = f1.read(), f2.read(), f3.read()
                # 不能只比本机：云端 missing/空库时，merge 结果可能正好等于本机，
                # 旧逻辑会跳过回写，云端永远补不上（events.db 实测就是 0 B）。
                changed = (merged != local_b) or (merged != cloud_b)
                brief = ", ".join("%s %s→%s" % (t, d.get("A"), d.get("merged"))
                                  for t, d in rep["tables"].items()
                                  if not t.endswith("__merge_conflict") and "error" not in d)
                if not changed:
                    say("[--] %-14s 并库结果与本机一致，不动（%s）" % (rel, brief[:80]))
                    continue
                # [2026-10-22 修] 合并结果先自证，再原子替换本机库：
                # 坏输出绝不覆盖本地（episodic.db 已被这个坑弄坏过两次）。
                if not _sqlite_ok(out):
                    raise RuntimeError("合并输出损坏，未覆盖本机库（原库保持不动）")
                shutil.copy2(lpath, os.path.join(box, rel))
                _new = lpath + ".newdb"
                shutil.copy2(out, _new)
                for suf in ("-wal", "-shm"):
                    if os.path.exists(_new + suf):
                        os.remove(_new + suf)
                os.replace(_new, lpath)
                for suf in ("-wal", "-shm"):
                    if os.path.exists(lpath + suf):
                        os.remove(lpath + suf)
                say("[ok] %-14s %s ｜ integrity=%s" % (rel, brief[:100], rep.get("integrity")))
                pending.append(rel)
                ok += 1
            except Exception as e:                                # noqa: BLE001
                say("[!!] %-40s %s" % (rel, str(e)[:140]))
                fail += 1
        if pending:
            say("停服回写 %d 个库：%s" % (len(pending), ", ".join(pending)))
            ssh("systemctl stop %s; echo stopped" % SERVICE, check=False)
            _wait_inactive()
            for rel in pending:
                lpath = os.path.join(root, rel)
                try:
                    scp_to(lpath, "/tmp/%s.new" % rel)
                    ssh("mv -f /tmp/%s.new %s/%s && chmod 600 %s/%s"
                        " && rm -f %s/%s-wal %s/%s-shm"
                        % (rel, RDATA, rel, RDATA, rel, RDATA, rel, RDATA, rel))
                    say("[ok] 回写云端 %s" % rel)
                except Exception as e:                            # noqa: BLE001
                    say("[!!] 回写 %s 失败：%s" % (rel, str(e)[:120]))
                    fail += 1
            out = ssh("systemctl start %s; sleep 12; systemctl is-active %s"
                      % (SERVICE, SERVICE), check=False).stdout.decode(
                          "utf-8", "replace").strip()
            say("服务状态: %s" % out.replace("\n", " "))

    say("完成：成功 %d ／ 失败 %d" % (ok, fail))
    return 0 if fail == 0 else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="把'人的数据'与云主机双向对齐")
    ap.add_argument("--compare", action="store_true", help="只对比")
    ap.add_argument("--to", default="", help="目标（目前只支持 cloud）")
    ap.add_argument("--both", action="store_true",
                    help="双向：哪边新就用哪边（旧的一侧留档），不再是单向 push")
    ap.add_argument("--with-db", action="store_true",
                    help="双向时连 7 个 SQLite 一起搬（会停一次云端服务；默认不动）")
    ap.add_argument("--go", action="store_true", help="真执行（默认预演）")
    a = ap.parse_args(argv)
    root = local_data()
    say("本机数据根: %s" % root)
    say("云端数据根: %s:%s" % (HOST, RDATA))
    if a.compare:
        compare(root)
        return 0
    if a.both:
        rc = sync_both(root, go=a.go, with_db=a.with_db)
        if a.go:
            print()
            say("同步后对比：")
            compare(root)
        return rc
    if a.to != "cloud":
        say("用法：--compare ｜ --to cloud [--go] ｜ --both [--go]")
        return 2
    rc = push(root, go=a.go)
    if a.go:
        print()
        say("推送后对比：")
        compare(root)
    return rc


if __name__ == "__main__":
    sys.exit(main())
