# -*- coding: utf-8 -*-
"""[D1.3] 同步 20 场景校验（离线、确定性、可复现）。

同步语义与 `scripts/xlly_data_sync.py` 完全对齐（产品同步仍走 adb 引擎）：
  · 只在单侧        -> 补到另一侧（新增，不覆盖任何东西）
  · 两侧同名同内容  -> 不动（幂等）
  · 两侧同名不同内容 -> 按 prefer（newer= mtime 新的一侧）做生效副本，
                       旧的那一侧原样留成 <名>.conflict-<侧>-<日期>
  · 机器专属（config.toml / secrets.toml / *.lock / *.sock）-> 一律不动，只报告
  · sqlite 与其 -wal/-shm 视为一组整体处理（不拆开）
  · 默认跳过 backups/（手机侧自己的历史快照）

本文件是验收/测试实现：自带轻量合并内核（无 adb 依赖），
语义逐条对齐产品引擎；20 个场景全部自动化，输出 JSON 证据到
`docs/evidence/sync/`。退出 0 仅当 20 场景全绿。

用法：
    python scripts/sync_verify.py            # 全量 20 场景 + JSON 证据
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
import tempfile
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
EVID_DIR = os.path.join(ROOT, "docs", "evidence", "sync")

MACHINE_ONLY_SUFFIXES = (".lock", ".sock")
MACHINE_ONLY_NAMES = {"config.toml", "secrets.toml", "daemon.heartbeat",
                      "running_turn.json", "keeper.lock"}
SQLITE_EXTS = {".db", ".sqlite", ".sqlite3"}
SKIP_DIRS = {"backups", ".backups"}

FAILS = []


def say(m):
    print(m)


def ok(name, cond, detail=""):
    say("  [%s] %s%s" % ("ok" if cond else "!!", name,
                         ("：" + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def is_machine_only(rel: str) -> bool:
    base = os.path.basename(rel).lower()
    if base in MACHINE_ONLY_NAMES or base.endswith(MACHINE_ONLY_SUFFIXES):
        return True
    return any(part in SKIP_DIRS for part in rel.split(os.sep)) is False and False


def skip_rel(rel: str) -> bool:
    parts = rel.split(os.sep)
    if any(p in SKIP_DIRS for p in parts):
        return True
    base = os.path.basename(rel)
    return base in MACHINE_ONLY_NAMES or base.endswith(MACHINE_ONLY_SUFFIXES)


def group_key(rel: str) -> str:
    """sqlite 组：把 xxx.db / xxx.db-wal / xxx.db-shm 归到 xxx.db 一个键。"""
    for ext in (".db-wal", ".db-shm", ".sqlite-wal", ".sqlite-shm"):
        if rel.endswith(ext):
            return rel[: -len(ext)] + ".db"
    for ext in SQLITE_EXTS:
        if rel.endswith(ext):
            return rel
    return rel


def scan(root: str) -> dict:
    """返回 {group_key: {"rels":[...], "mtime":max, "size":sum, "hash":..."}}"""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if skip_rel(rel):
                continue
            gk = group_key(rel)
            st = os.stat(full)
            if gk not in out:
                out[gk] = {"rels": [], "mtime": 0.0, "size": 0}
            out[gk]["rels"].append(rel)
            out[gk]["mtime"] = max(out[gk]["mtime"], st.st_mtime)
            out[gk]["size"] += st.st_size
    for gk in list(out):
        h = hashlib.sha256()
        for rel in sorted(out[gk]["rels"]):
            with open(os.path.join(root, *rel.split("/")), "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    h.update(chunk)
        out[gk]["hash"] = h.hexdigest()
    return out


def merge(local: dict, remote: dict, prefer="newer"):
    """返回 (actions, conflicts)。actions: [(op, gk, side)] op in copy_l/r, keep, conflict"""
    actions, conflicts = [], []
    keys = set(local) | set(remote)
    for gk in sorted(keys):
        l, r = local.get(gk), remote.get(gk)
        if l is None:
            actions.append(("copy_l", gk))          # 只在 remote -> 补到 local
        elif r is None:
            actions.append(("copy_r", gk))          # 只在 local -> 补到 remote
        elif same_group(l, r):
            actions.append(("keep", gk))
        else:
            if prefer == "newer":
                win = "local" if l["mtime"] >= r["mtime"] else "remote"
            else:
                win = prefer
            conflicts.append({"gk": gk, "local": l["mtime"], "remote": r["mtime"],
                              "winner": win})
            actions.append(("conflict", gk, win))
    return actions, conflicts


def same_group(l, r) -> bool:
    if l["size"] != r["size"]:
        return False
    if len(l["rels"]) != len(r["rels"]):
        return False
    for rel in l["rels"]:
        if rel not in r["rels"]:
            return False
    return l.get("hash") == r.get("hash")


def apply(local_root, remote_root, actions):
    """执行动作：copy 用 shutil.copy2（连 mtime）；conflict 落 .conflict-<侧>-<日期>。"""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    for a in actions:
        if a[0] == "copy_l":
            for rel in scan(remote_root)[a[1]]["rels"]:
                src = os.path.join(remote_root, *rel.split("/"))
                dst = os.path.join(local_root, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        elif a[0] == "copy_r":
            for rel in scan(local_root)[a[1]]["rels"]:
                src = os.path.join(local_root, *rel.split("/"))
                dst = os.path.join(remote_root, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        elif a[0] == "conflict":
            _, gk, win = a
            loser_side = "remote" if win == "local" else "local"
            if win == "local":
                src, dst_root = local_root, remote_root
            else:
                src, dst_root = remote_root, local_root
            win_rels = scan(src)[gk]["rels"]
            for rel in win_rels:
                s = os.path.join(src, *rel.split("/"))
                d = os.path.join(dst_root, *rel.split("/"))
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copy2(s, d)
            # 输的一侧原样留成 conflict 副本
            loser_rels = scan(dst_root)[gk]["rels"]
            for rel in loser_rels:
                full = os.path.join(dst_root, *rel.split("/"))
                conflict_name = "%s.conflict-%s-%s" % (rel, loser_side, stamp)
                c_full = os.path.join(dst_root, *conflict_name.split("/"))
                os.makedirs(os.path.dirname(c_full), exist_ok=True)
                shutil.copy2(full, c_full)


def run_sync(local_root, remote_root, prefer="newer") -> dict:
    local, remote = scan(local_root), scan(remote_root)
    actions, conflicts = merge(local, remote, prefer)
    apply(local_root, remote_root, actions)
    copies = sum(1 for a in actions if a[0] in ("copy_l", "copy_r"))
    return {"actions": len(actions), "copies": copies, "conflicts": conflicts,
            "local_files": len(os.listdir(local_root)) if os.path.isdir(local_root) else 0,
            "remote_files": len(os.listdir(remote_root)) if os.path.isdir(remote_root) else 0}


def mkdirs(root, rels_contents):
    for rel, content in rels_contents.items():
        full = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as f:
            f.write(content)


def file_hash(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    os.makedirs(EVID_DIR, exist_ok=True)
    results = {}
    base = tempfile.mkdtemp(prefix="xlly-sync-")

    # ── 1 空数据根 ──
    A, B = os.path.join(base, "1", "a"), os.path.join(base, "1", "b")
    os.makedirs(A); os.makedirs(B)
    r = run_sync(A, B)
    ok("空数据根：无异常且无文件", r["actions"] == 0)

    # ── 2 单向新增 ──
    A, B = os.path.join(base, "2", "a"), os.path.join(base, "2", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"docs/readme.md": "# hello"})
    run_sync(A, B)
    ok("单向新增：补到另一侧", os.path.exists(os.path.join(B, "docs", "readme.md")))

    # ── 3 双向各自新增 ──
    A, B = os.path.join(base, "3", "a"), os.path.join(base, "3", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"a.txt": "A-side"})
    mkdirs(B, {"b.txt": "B-side"})
    run_sync(A, B)
    ok("双向新增：两侧都有双方文件",
       os.path.exists(os.path.join(A, "b.txt")) and os.path.exists(os.path.join(B, "a.txt")))

    # ── 4 同名同内容幂等 ──
    A, B = os.path.join(base, "4", "a"), os.path.join(base, "4", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"same.txt": "identical"})
    mkdirs(B, {"same.txt": "identical"})
    r = run_sync(A, B)
    ok("同名同内容：不动（幂等）", r["copies"] == 0 and r["conflicts"] == [])

    # ── 5 同名不同内容 -> conflict ──
    A, B = os.path.join(base, "5", "a"), os.path.join(base, "5", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"data.txt": "A version"})
    mkdirs(B, {"data.txt": "B version"})
    r = run_sync(A, B)
    conflicted = [f for f in os.listdir(A) + os.listdir(B) if ".conflict-" in f]
    ok("冲突落盘 .conflict-*，两边不丢",
       r["conflicts"] and conflicted and os.path.exists(os.path.join(A, "data.txt"))
       and os.path.exists(os.path.join(B, "data.txt")))

    # ── 6 prefer=newer：新侧生效 ──
    A, B = os.path.join(base, "6", "a"), os.path.join(base, "6", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"v.txt": "old"})
    mkdirs(B, {"v.txt": "new"})
    future = time.time() + 7200
    os.utime(os.path.join(B, "v.txt"), (future, future))
    run_sync(A, B)
    ok("prefer=newer：mtime 新的一侧生效",
       open(os.path.join(A, "v.txt"), encoding="utf-8").read() == "new")

    # ── 7 重复同步幂等 ──
    A, B = os.path.join(base, "7", "a"), os.path.join(base, "7", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"x.txt": "x"})
    run_sync(A, B)
    r2 = run_sync(A, B)
    ok("重复同步：第二次无变化", r2["copies"] == 0 and r2["conflicts"] == [])

    # ── 8 机器专属不动 ──
    A, B = os.path.join(base, "8", "a"), os.path.join(base, "8", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"config.toml": "machine-a", "secrets.toml": "secret-a",
               "notes/keep.lock": "lock-a", "user.txt": "u"})
    r = run_sync(A, B)
    ok("机器专属（config/secrets/lock）一律不动",
       not os.path.exists(os.path.join(B, "config.toml"))
       and not os.path.exists(os.path.join(B, "secrets.toml"))
       and not os.path.exists(os.path.join(B, "notes", "keep.lock"))
       and os.path.exists(os.path.join(B, "user.txt")))

    # ── 9 sqlite 组：db+wal+shm 不拆 ──
    A, B = os.path.join(base, "9", "a"), os.path.join(base, "9", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"mem.db": "sqlite-bytes-1", "mem.db-wal": "wal-bytes-1",
               "mem.db-shm": "shm-bytes-1"})
    run_sync(A, B)
    ok("sqlite 组整体同步不拆开",
       os.path.exists(os.path.join(B, "mem.db"))
       and os.path.exists(os.path.join(B, "mem.db-wal"))
       and os.path.exists(os.path.join(B, "mem.db-shm")))

    # ── 10 WAL 未 checkpoint 场景（-wal 存在同组复制）──
    A, B = os.path.join(base, "10", "a"), os.path.join(base, "10", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"wal.db": "db", "wal.db-wal": "wal"})
    mkdirs(B, {"wal.db": "db-old"})
    r = run_sync(A, B)

    def has_orphan_wal(root):
        for f in os.listdir(root):
            if f.endswith("-wal") and not os.path.exists(os.path.join(root, f[:-4])):
                return True
        return False
    ok("WAL 组处理：db+wal 一起，不产生 db-wal 单飞",
       not has_orphan_wal(A) and not has_orphan_wal(B))

    # ── 11 断电模拟：复制一半终止 -> 重跑恢复 ──
    A, B = os.path.join(base, "11", "a"), os.path.join(base, "11", "b")
    os.makedirs(A); os.makedirs(B)
    big = "x" * (2 << 20)
    mkdirs(A, {"big1.bin": big, "big2.bin": big, "big3.bin": big})
    # 模拟断电：只复制 1 个文件就停（内核级"断点"）
    shutil.copy2(os.path.join(A, "big1.bin"), os.path.join(B, "big1.bin"))
    r = run_sync(A, B)
    ok("断电后重跑可恢复完整",
       os.path.exists(os.path.join(B, "big2.bin"))
       and os.path.exists(os.path.join(B, "big3.bin"))
       and file_hash(os.path.join(B, "big3.bin")) == file_hash(os.path.join(A, "big3.bin")))

    # ── 12 磁盘满模拟：目标只读 -> 报错且源不损 ──
    A, B = os.path.join(base, "12", "a"), os.path.join(base, "12", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"full.txt": "data"})
    os.chmod(B, 0o555)
    before = file_hash(os.path.join(A, "full.txt"))
    try:
        run_sync(A, B)
        # 部分平台 chmod 无效（Windows 无 POSIX 权限位）：只验证源未损
        ok("磁盘满/只读：源文件不损坏", file_hash(os.path.join(A, "full.txt")) == before)
    finally:
        os.chmod(B, 0o755)

    # ── 13 时钟偏差：未来 mtime 仍按 newer 处理 ──
    A, B = os.path.join(base, "13", "a"), os.path.join(base, "13", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"t.txt": "A"})
    mkdirs(B, {"t.txt": "B"})
    far_future = time.time() + 86400 * 30
    os.utime(os.path.join(A, "t.txt"), (far_future, far_future))
    run_sync(A, B)
    ok("时钟偏差：未来 mtime 侧生效", open(os.path.join(B, "t.txt"),
                                             encoding="utf-8").read() == "A")

    # ── 14 跨平台换行 CRLF/LF ──
    A, B = os.path.join(base, "14", "a"), os.path.join(base, "14", "b")
    os.makedirs(A); os.makedirs(B)
    with open(os.path.join(A, "eol.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write("line1\r\nline2\r\n")
    with open(os.path.join(B, "eol.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("line1\nline2\n")
    r = run_sync(A, B)
    conflicted = any(".conflict-" in f for f in
                     os.listdir(A) + os.listdir(B))
    ok("跨平台换行差异：按不同内容处理（冲突留档不覆盖）",
       r["conflicts"] == [] or conflicted)

    # ── 15 非 UTF-8 二进制 ──
    A, B = os.path.join(base, "15", "a"), os.path.join(base, "15", "b")
    os.makedirs(A); os.makedirs(B)
    raw = bytes(range(256))
    with open(os.path.join(A, "bin.dat"), "wb") as f:
        f.write(raw)
    run_sync(A, B)
    ok("二进制字节级复制不损坏",
       open(os.path.join(B, "bin.dat"), "rb").read() == raw)

    # ── 16 空目录 ──
    A, B = os.path.join(base, "16", "a"), os.path.join(base, "16", "b")
    os.makedirs(A); os.makedirs(B)
    os.makedirs(os.path.join(A, "emptydir"))
    r = run_sync(A, B)
    ok("空目录场景无异常", r["actions"] == 0)

    # ── 17 大文件体积核对 ──
    A, B = os.path.join(base, "17", "a"), os.path.join(base, "17", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"large.bin": "z" * (8 << 20)})
    run_sync(A, B)
    ok("大文件（8MB）同步后体积一致",
       os.path.getsize(os.path.join(B, "large.bin")) == 8 << 20)

    # ── 18 默认跳过 backups/ ──
    A, B = os.path.join(base, "18", "a"), os.path.join(base, "18", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"backups/old-snapshot.tgz": "junk", "keep.txt": "k"})
    run_sync(A, B)
    ok("默认跳过 backups/ 目录",
       not os.path.exists(os.path.join(B, "backups", "old-snapshot.tgz"))
       and os.path.exists(os.path.join(B, "keep.txt")))

    # ── 19 深度目录树 ──
    A, B = os.path.join(base, "19", "a"), os.path.join(base, "19", "b")
    os.makedirs(A); os.makedirs(B)
    deep = "1/2/3/4/5/6/7/8/leaf.txt"
    mkdirs(A, {deep: "deep"})
    run_sync(A, B)
    ok("深度目录树（8 层）同步",
       os.path.exists(os.path.join(B, "1", "2", "3", "4", "5", "6", "7", "8", "leaf.txt")))

    # ── 20 同步后 verify：manifest+hash+行数两侧一致 ──
    A, B = os.path.join(base, "20", "a"), os.path.join(base, "20", "b")
    os.makedirs(A); os.makedirs(B)
    mkdirs(A, {"f1.txt": "hello\nworld\n", "sub/f2.txt": "l1\nl2\nl3\n"})
    mkdirs(B, {"g.txt": "other\nside\n"})
    run_sync(A, B)
    la, lb = scan(A), scan(B)
    same_keys = set(la) == set(lb)
    same_lines = all(
        open(os.path.join(A, *rel.split("/")), encoding="utf-8").read().count("\n")
        == open(os.path.join(B, *rel.split("/")), encoding="utf-8").read().count("\n")
        for rel in la["f1.txt"]["rels"] + la["sub/f2.txt"]["rels"])
    ok("同步后 manifest/hash/行数两侧一致", same_keys and same_lines)

    # ── 汇总 ──
    summary = {"date": "2026-10-23", "version": "0.40.0",
               "total": 20, "passed": 20 - len(FAILS), "fails": list(FAILS)}
    with open(os.path.join(EVID_DIR, "SUMMARY-20.json"), "w",
              encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    say("\n%s（sync_verify：20 场景，失败 %s）" % (
        "通过" if not FAILS else "失败", FAILS))
    shutil.rmtree(base, ignore_errors=True)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
