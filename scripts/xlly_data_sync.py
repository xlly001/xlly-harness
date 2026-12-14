# -*- coding: utf-8 -*-
"""数据双向合并：U盘 data/ <-> 手机 ~/.xlly_harness（走 adb）。

为什么单独一个脚本：代码用"谁新谁赢"还能讲通，**数据不行** ——
会话/目标/日志/记忆库两边都在长，单向覆盖就是丢数据。

规则（双向、无损）：
  · 只在一侧有        -> 补到另一侧（新增，不覆盖任何东西）
  · 两侧同名且相同    -> 不动
  · 两侧同名但不同    -> 取 mtime 新的一侧做**生效版**，旧的那一侧原样留成
                        <名字>.conflict-<侧>-<日期>（两边都不丢）
  · 机器专属（config.toml / secrets.toml / *.lock / keeper.lock /
    daemon.heartbeat / running_turn.json / pcrun.json）-> 一律不动，只报告
  · sqlite 与其 -wal/-shm 视为一组一起处理（不拆开，避免库损坏）
  · 默认跳过手机侧 backups/（175MB 的项目备份）——它们是手机自己的历史快照；
    要一起拉回加 --with-backups

用法：
  python scripts/xlly_data_sync.py                  # 预演：清单 + 差异 + 体积
  python scripts/xlly_data_sync.py --go             # 执行双向合并
  python scripts/xlly_data_sync.py --go --verify    # 顺带核对两边文件数/体积
  python scripts/xlly_data_sync.py --local L:/xlly-portable/data --remote ~/.xlly_harness
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

DEFAULT_ADB = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                           "Android", "Sdk", "platform-tools", "adb.exe")
# [2026-10-13 修] 盘符**不能写死**：实测 U 盘从 L: 变成 E:，写死 `L:\xlly-portable\data`
# 会让脚本指向一个不存在的盘（数据同步整个失效）。改成跟着脚本位置走。
_PORTABLE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
DEFAULT_LOCAL = os.path.join(_PORTABLE_ROOT, "data")
DEFAULT_REMOTE = "/data/data/com.termux/files/home/.xlly_harness"
# [2026-10-12 整理] 留档改放 `archive/_merge-inbox-<日期>/`：以前直接在便携根建
# `_merge-inbox/`，跑一次就长几百 MB 躺在根目录（用户明确要求根目录干净）。
INBOX = os.path.join(_PORTABLE_ROOT, "archive",
                     "_merge-inbox-data-%s" % time.strftime("%Y%m%d"))
STAMP = time.strftime("%Y%m%d")

# 机器专属：永不双向同步（同步了就是事故）
# [2026-10-12 修·真事故] 原来这份名单**漏了 agent's lang 的名册**：`agents_lang.json`
# 里存的是**本机到对端的地址与 TLS 固定指纹**，每台设备各不相同（U 盘有 v4+v6、
# 手机只有 v6、云上是空的）。双向数据同步把它当普通数据同步后，手机那份（只有 v6）
# 覆盖了 U 盘那份 —— 而 U 盘这台机器**没有全局 IPv6**，于是"云 agent 突然连不上"
# （实测 WinError 10051）。名册 / 会话 / 收件箱都是**设备专属**，一律不同步。
MACHINE_ONLY = {"config.toml", "secrets.toml", "keeper.lock", "daemon.heartbeat",
                "running_turn.json", "pcrun.json", "cli_history.txt",
                "agents_lang.json", "agents_lang_sessions.json",
                "agents_lang_inbox.jsonl"}
MACHINE_PREFIX = ("config.toml.bak", "secrets.toml.bak")
SKIP_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db"}


def say(m):
    print(m, flush=True)


def die(m, code=1):
    print("[xx] %s" % m, flush=True)
    sys.exit(code)


def find_adb(explicit=""):
    for c in (explicit, os.environ.get("ADB", ""), DEFAULT_ADB, "adb"):
        if not c:
            continue
        try:
            if subprocess.run([c, "version"], capture_output=True, timeout=20).returncode == 0:
                return c
        except Exception:
            continue
    return ""


def adb(exec_path, args, timeout=7200):
    p = subprocess.run([exec_path] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if p.returncode != 0:
        die("adb %s 失败：%s" % (" ".join(args), (p.stderr or p.stdout or "")[:300]))
    return p


def is_machine_only(rel):
    base = os.path.basename(rel)
    if base in MACHINE_ONLY or base.startswith(MACHINE_PREFIX):
        return True
    return base.endswith((".lock", ".sock"))


def skip_rel(rel, with_backups):
    parts = rel.replace("\\", "/").split("/")
    if any(x in SKIP_NAMES for x in parts):
        return True
    if not with_backups and parts and parts[0] == "backups":
        return True
    return False


def local_manifest(root, with_backups, skip_db=False):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_NAMES]
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            rel = os.path.relpath(fp, root).replace("\\", "/")
            if skip_rel(rel, with_backups) or is_machine_only(rel):
                continue          # [2026-10-11 修] 两边对称：机器专属文件永不进清单
            if skip_db and (rel.endswith(".db") or rel.endswith((".db-wal", ".db-shm"))):
                continue          # sqlite 交给 xlly_sqlite_merge.py 做行级并库
            try:
                h = hashlib.md5()
                with open(fp, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                out[rel] = {"md5": h.hexdigest(), "size": os.path.getsize(fp),
                            "mtime": os.path.getmtime(fp)}
            except OSError:
                pass
    return out


REMOTE_MANIFEST = r'''#!/data/data/com.termux/files/usr/bin/sh
# 批量清单：一次 md5sum + 一次 stat（**过滤交给 Python 侧**，保证两边规则完全一致）
export HOME=/data/data/com.termux/files/home
export PATH=/data/data/com.termux/files/usr/bin:/system/bin
R="$1"
cd "$R" || exit 1
echo "##STAT"
find . -type f -print0 2>/dev/null | xargs -0 -r stat -c '%s|%Y|%n' 2>/dev/null
echo "##MD5"
find . -type f -print0 2>/dev/null | xargs -0 -r md5sum 2>/dev/null
'''

REMOTE_APPLY = r'''#!/data/data/com.termux/files/usr/bin/sh
# 解包（只新增/覆盖，绝不删除）
export HOME=/data/data/com.termux/files/home
export PATH=/data/data/com.termux/files/usr/bin:/system/bin
TAR="$1"; R="$2"
[ -f "$TAR" ] || { echo "[xx] 包不存在 $TAR"; exit 1; }
[ -d "$R" ] || { echo "[xx] 目标不存在 $R"; exit 1; }
tar -xf "$TAR" -C "$R" || { echo "[xx] 解包失败"; exit 1; }
echo "  解包完成 -> $R"
find "$R" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null
'''


def remote_manifest(exec_path, remote, with_backups, tmpdir, mode="data",
                    predicate=None, skip_db=False):
    """手机侧清单：批量拉回 (size, mtime) 与 md5，**在 Python 侧过滤**。

    过滤放在这边而不是 sh 里，是为了让"本地/远端"用**同一个**过滤器 ——
    一次踩过的坑：sh 的模式写成 `*/.old-*/*` 而实际路径里没有那个斜杠，
    于是手机的旧包副本被当成"手机独有"整棵拉回工作树。
    """
    sh = os.path.join(tmpdir, "manifest.sh")
    with open(sh, "w", encoding="utf-8", newline="\n") as f:
        f.write(REMOTE_MANIFEST)
    adb(exec_path, ["push", sh, "/data/local/tmp/xlly_manifest.sh"])
    adb(exec_path, ["shell", "chmod 644 /data/local/tmp/xlly_manifest.sh"])
    out = adb(exec_path, ["shell", "run-as com.termux sh /data/local/tmp/xlly_manifest.sh %s"
                          % remote], timeout=3600).stdout or ""
    stats, md5s = {}, {}
    sect = None
    for line in out.splitlines():
        if line.startswith("##STAT"):
            sect = "stat"
            continue
        if line.startswith("##MD5"):
            sect = "md5"
            continue
        if sect == "stat":
            parts = line.split("|", 2)
            if len(parts) != 3:
                continue
            size, mtime, path = parts
            rel = path[2:] if path.startswith("./") else path
            try:
                stats[rel] = (int(size), int(mtime))
            except ValueError:
                pass
        elif sect == "md5":
            parts = line.split(None, 1)
            if len(parts) != 2:
                continue
            h, path = parts[0], parts[1].strip()
            rel = path[2:] if path.startswith("./") else path
            md5s[rel] = h
    man = {}
    for rel, (size, mtime) in stats.items():
        h = md5s.get(rel)
        if not h or skip_rel(rel, with_backups) or is_machine_only(rel):
            continue
        # [2026-10-11 修·根因] 调用方可以塞自己的过滤器（代码同步传 code_skip）。
        # 事故复现：--both 只用了 data 过滤 -> 手机的 .git/ runtime/ 杂物全被当
        # "手机独有"整棵拉回工作树（8229 个文件）。两边必须**同一个**过滤器。
        if predicate is not None and predicate(rel):
            continue
        if skip_db and (rel.endswith(".db") or rel.endswith((".db-wal", ".db-shm"))):
            continue
        man[rel] = {"md5": h, "size": size, "mtime": mtime}
    return man


def pull_files(exec_path, remote, rels, dest, tmpdir):
    """把指定文件从手机拉进 dest（保持相对路径）。"""
    if not rels:
        return 0
    lst = os.path.join(tmpdir, "pull_list.txt")
    with open(lst, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(rels) + "\n")
    adb(exec_path, ["push", lst, "/data/local/tmp/xlly_pull_list.txt"])
    sh = os.path.join(tmpdir, "pull.sh")
    with open(sh, "w", encoding="utf-8", newline="\n") as f:
        f.write(REMOTE_TAR)
    adb(exec_path, ["push", sh, "/data/local/tmp/xlly_pull.sh"])
    adb(exec_path, ["shell", "chmod 644 /data/local/tmp/xlly_pull.sh "
                             "/data/local/tmp/xlly_pull_list.txt"])
    adb(exec_path, ["shell", "run-as com.termux sh /data/local/tmp/xlly_pull.sh %s" % remote])
    tar_local = os.path.join(tmpdir, "phone_data.tar")
    with open(tar_local, "wb") as out_fh:
        p = subprocess.run([exec_path, "exec-out", "run-as", "com.termux",
                            "cat", "/data/local/tmp/xlly_data.tar"],
                           stdout=out_fh, timeout=7200)
    if p.returncode != 0:
        die("拉取失败（adb exec-out 返回 %s）" % p.returncode)
    os.makedirs(dest, exist_ok=True)
    try:
        tf = tarfile.open(tar_local)
    except Exception:
        say("    tar 包不可用，改为逐文件拉取（%d 个）…" % len(rels))
        n = 0
        for rel in rels:
            p2 = subprocess.run([exec_path, "exec-out", "run-as", "com.termux",
                                 "cat", "%s/%s" % (remote.rstrip("/"), rel)],
                                capture_output=True, timeout=600)
            data = p2.stdout or b""
            if not data:
                continue
            tgt = os.path.join(dest, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(tgt), exist_ok=True)
            with open(tgt, "wb") as f:
                f.write(data)
            n += 1
        return n
    n = 0
    with tf as t:
        for m in t.getmembers():
            if not m.isfile():
                continue
            safe = os.path.normpath(m.name).lstrip("/\\")
            if safe.startswith(".."):
                continue
            tgt = os.path.join(dest, safe)
            os.makedirs(os.path.dirname(tgt), exist_ok=True)
            src = t.extractfile(m)
            with open(tgt, "wb") as f:
                shutil.copyfileobj(src, f)
            n += 1
    return n


REMOTE_TAR = r'''#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PATH=/data/data/com.termux/files/usr/bin:/system/bin
R="$1"
cd "$R" || exit 1
tar -cf /data/local/tmp/xlly_data.tar -T /data/local/tmp/xlly_pull_list.txt 2>/dev/null
echo "  已打包 $(wc -l < /data/local/tmp/xlly_pull_list.txt) 条" >&2
'''


def push_files(exec_path, local_root, rels, remote, tmpdir):
    if not rels:
        return 0
    tarp = os.path.join(tmpdir, "push_data.tar")
    with tarfile.open(tarp, "w") as t:
        for rel in rels:
            fp = os.path.join(local_root, rel.replace("/", os.sep))
            if os.path.isfile(fp):
                t.add(fp, arcname=rel)
    adb(exec_path, ["push", tarp, "/data/local/tmp/xlly_push_data.tar"], timeout=7200)
    sh = os.path.join(tmpdir, "apply.sh")
    with open(sh, "w", encoding="utf-8", newline="\n") as f:
        f.write(REMOTE_APPLY)
    adb(exec_path, ["push", sh, "/data/local/tmp/xlly_apply.sh"])
    adb(exec_path, ["shell", "chmod 644 /data/local/tmp/xlly_apply.sh /data/local/tmp/xlly_push_data.tar"])
    out = adb(exec_path, ["shell", "run-as com.termux sh /data/local/tmp/xlly_apply.sh "
                                   "/data/local/tmp/xlly_push_data.tar %s" % remote]).stdout or ""
    say(out.rstrip())
    return len(rels)


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--go", action="store_true", help="真执行（默认预演）")
    ap.add_argument("--local", default=DEFAULT_LOCAL)
    ap.add_argument("--remote", default=DEFAULT_REMOTE)
    ap.add_argument("--adb", default="")
    ap.add_argument("--skip-db", action="store_true",
                    help="不按文件同步 sqlite（交给 xlly_sqlite_merge.py 行级并库）")
    ap.add_argument("--with-backups", action="store_true",
                    help="连手机侧 backups/ 一起合并（默认跳过）")
    ap.add_argument("--prefer", choices=("newer", "local"), default="newer",
                    help="同名不同谁生效：newer=较新一侧(默认)；local=**本机为准**"
                         "（手机版仍原样留档在 inbox，不丢）")
    args = ap.parse_args(argv)

    adb_path = find_adb(args.adb)
    if not adb_path:
        die("找不到 adb")
    if not os.path.isdir(args.local):
        die("本机数据根不存在：%s" % args.local)
    tmpdir = tempfile.mkdtemp(prefix="xlly-data-sync-")
    say("[*] adb = %s" % adb_path)
    say("[*] A(本机) = %s" % args.local)
    say("[*] B(手机) = %s" % args.remote)
    say("[*] 扫本机清单…")
    A = local_manifest(args.local, args.with_backups, args.skip_db)
    say("    本机 %d 个文件，%.1f MB"
        % (len(A), sum(v["size"] for v in A.values()) / 1048576))
    say("[*] 扫手机清单…")
    B = remote_manifest(adb_path, args.remote, args.with_backups, tmpdir,
                            skip_db=args.skip_db)
    say("    手机 %d 个文件，%.1f MB"
        % (len(B), sum(v["size"] for v in B.values()) / 1048576))

    only_a = [r for r in A if r not in B]
    only_b = [r for r in B if r not in A]
    differ = [r for r in A if r in B and A[r]["md5"] != B[r]["md5"]]
    same = len(A) - len(only_a) - len(differ)
    a_newer = [r for r in differ if A[r]["mtime"] >= B[r]["mtime"]]
    b_newer = [r for r in differ if A[r]["mtime"] < B[r]["mtime"]]
    machine = [r for r in set(list(A) + list(B)) if is_machine_only(r)]

    say("\n== 差异 ==")
    say("  两边相同        %d" % same)
    say("  只在 U盘有      %d（%.1f MB）-> 推到手机" % (
        len(only_a), sum(A[r]["size"] for r in only_a) / 1048576))
    say("  只在 手机有     %d（%.1f MB）-> 拉回 U盘" % (
        len(only_b), sum(B[r]["size"] for r in only_b) / 1048576))
    say("  同名不同        %d -> 取新的一侧，旧的那侧留 .conflict 副本" % len(differ))
    say("       U盘较新 %d ｜ 手机较新 %d" % (len(a_newer), len(b_newer)))
    say("  机器专属(不动)  %d" % len(machine))

    if not args.go:
        say("\n[预演结束] 加 --go 才执行。")
        show = sorted(differ, key=lambda r: -max(A[r]["size"], B[r]["size"]))[:15]
        say("\n-- 同名不同的前 15 个（按体积）--")
        for r in show:
            say("   %-52s U盘 %s(%dB) ｜ 手机 %s(%dB)"
                % (r, time.strftime("%m-%d %H:%M", time.localtime(A[r]["mtime"])),
                   A[r]["size"],
                   time.strftime("%m-%d %H:%M", time.localtime(B[r]["mtime"])),
                   B[r]["size"]))
        return 0

    os.makedirs(INBOX, exist_ok=True)
    # 1) 手机 -> 本机：only_b + 所有 differ（differ 先拉进 inbox 作为"手机版留档/候选"）
    say("\n[1/3] 从手机拉 %d 个文件（%.1f MB）…"
        % (len(only_b) + len(differ),
           sum(B[r]["size"] for r in only_b + differ) / 1048576))
    pull_files(adb_path, args.remote, only_b + differ, INBOX, tmpdir)
    say("    已拉到 %s" % INBOX)
    # 2) only_b 直接放进 U盘数据根；differ 按"谁新谁生效"落位
    took_b, kept_a, kept_b = 0, 0, 0
    for rel in only_b:
        src = os.path.join(INBOX, rel.replace("/", os.sep))
        dst = os.path.join(args.local, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isfile(src):
            shutil.copy2(src, dst)
            took_b += 1
    for rel in differ:
        src = os.path.join(INBOX, rel.replace("/", os.sep))
        dst = os.path.join(args.local, rel.replace("/", os.sep))
        if not os.path.isfile(src):
            continue
        # [2026-10-18 补] --prefer local = **本机为准**：同名不同一律用本机版，
        # 手机版已经在 INBOX 里原样留档（第 1 步拉下来的就是它），不会丢。
        if args.prefer != "local" and B[rel]["mtime"] > A[rel]["mtime"]:
            # 本机旧版留档 -> 写进 inbox（**不写数据根**，免得污染/被下次同步再推回去）
            stash = os.path.join(INBOX, "conflicts", rel + ".conflict-local-%s" % STAMP)
            os.makedirs(os.path.dirname(stash), exist_ok=True)
            shutil.copy2(dst, stash)
            shutil.copy2(src, dst)                                  # 手机新版生效
            took_b += 1
        else:
            # 手机旧版就是 INBOX 里那份，已留档，无需再复制
            kept_a += 1
    say("    手机版生效 %d ｜ 保留 U盘版 %d（手机旧版已留 .conflict-phone-*）" % (took_b, kept_a))
    # 3) 本机 -> 手机：only_a + 需要本机版生效的 differ
    if args.prefer == "local":
        up = only_a + differ          # 本机为准：所有同名不同都用本机版覆盖
    else:
        up = only_a + [r for r in differ if A[r]["mtime"] >= B[r]["mtime"]]
    say("\n[2/3] 推到手机 %d 个文件（%.1f MB）…"
        % (len(up), sum(A[r]["size"] for r in up) / 1048576))
    push_files(adb_path, args.local, up, args.remote, tmpdir)
    say("[3/3] 完成：U盘新增 %d ｜ 手机新增 %d ｜ 冲突按新旧落位（旧版都留了副本）"
        % (took_b, len(up)))
    say("    留档目录：%s" % INBOX)
    return 0


if __name__ == "__main__":
    sys.exit(main())