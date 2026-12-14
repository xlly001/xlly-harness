#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""给 Ubuntu 云主机打一个**加密的** XLLY 包（明文不上传）。

主人原话：「cloud.example 是 ubuntu 云电脑，帮我打包 ubuntu 版的 xlly 上去，
要加密一个包，不能把明文代码传上去，但是要让 agent 能运行」。

一条命令出三个文件：

    python3 scripts/xlly_pack.py --pass-file ~/.xlly-key

    dist/xlly-ubuntu-<日期>.xllypkg     ← 加密包（只有密文；明文代码进去不落盘）
    dist/xlly-ubuntu-<日期>.run.sh      ← 服务器上的运行器（**不含工程代码**）
    dist/xlly_locked.py                 ← 解密器（**不含工程代码**；v2 AEAD 优先，缺库降级标准库）

三者一起 scp 上去，服务器上：

    XLLY_KEY='口令' sh xlly-ubuntu-<日期>.run.sh

包里装什么（照跨平台铁律"核心零依赖"）：
  · `xlly-harness/` 里的代码：`xlly_harness/` + `scripts/` + `tests/` + 入口脚本 + 文档；
  · `seed/config.toml` + `seed/secrets.toml`：**只有这两个数据文件**（否则 agent 上去没 key
    跑不起来）。它们也在密文里，所以密钥不会以明文过网；
  · **不装** `runtime/`（服务器有 python3.10，且那边是 312 轮子的二进制，装了也用不上）、
    `data/`（历史/会话属隐私，不上去）、`.git/`、缓存与各种 `.bak-*`。

用法细节：
  --with-data        连 data/ 一起装（默认只装上面两个种子文件）
  --exclude NAME     额外排除（可重复）
  --no-runner        不生成 run.sh
"""
from __future__ import annotations

import argparse
import datetime as _dt
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # 仓库根（xlly-harness）
sys.path.insert(0, HERE)
import xlly_locked as L                            # noqa: E402  同一个解密器，避免两套实现
import package_rules as _pkg_rules                 # noqa: E402  打包排除口径唯一来源

#: 进包的代码/文档（相对仓库根）
# [2026-10-18 修·同步不全] 原来只收 xlly_harness/scripts/tests/entry/docs/boot/jobs，
# 本地还有 demos/examples/CMDS/assets/ops 却没进包 —— 结果是「本地有、云端没有」，
# 之前 AI 往这些目录加的东西**从没同步到云端过**。现在按"本地有什么就同步什么"补齐。
INCLUDE_DIRS = ("xlly_harness", "scripts", "tests", "entry", "docs", "boot", "jobs",
                "demos", "examples", "assets", "ops", "bugscan", ".github")
INCLUDE_FILES = ("run_tests.sh", "xlly.sh", "xlly_tui.sh", "xlly_web.sh", "xlly_deps.sh",
                 "restart_server.sh", "requirements.txt", "pyproject.toml",
                 "AGENTS.md", "README.md", "HANDOFF.md",
                 ".gitignore", ".gitattributes",
                 # [2026-10-18 补] 平台启动脚本/说明/报告也要进包（本地有的云端就该有）
                 "run.py", "run_server.py", "xlly.bat", "xlly_tui.bat", "xlly_web.bat",
                 "xlly_deps.bat", "run_tests.bat",
                 "requirements-before-uia.txt")

#: 永远不进包
EXCLUDE_DIRS = {".git", "__pycache__", "runtime", "data", "node_modules", "archive",
                "_bak", "_merge-inbox", ".selftest", ".dsh-tmp",
                "xlly_agent.bak-1002-1521"}
#: [2026-10-25] `--full` 时**不进包**的根级条目（运行态/媒体子仓/历史镜像）
PROJECT_EXCLUDE = {".git", "xlly-harness", "vibe-knowledge", "runtime", "data",
                   "dist", "archive", "_deliverables", "_cleanup",
                   "_screenshots", "logs", "evalprobe_lead", "node_modules",
                   ".screenshots", "xlly-harness-0.34.2.bundle"}

EXCLUDE_SUFFIX = (".pyc", ".pyo", ".zip", ".xllypkg", ".tgz", ".log")
EXCLUDE_CONTAINS = (".bak-", ".bak_", ".conflict-", ".fptest")

RUNNER_TMPL = r'''#!/bin/sh
# XLLY 加密封包运行器（**本文件不含工程代码**：只解密 + 铺种子 + 起进程）
#   用法：XLLY_KEY='口令' sh xlly-ubuntu-<日期>.run.sh
#         默认跑 CLI；要跑别的：XLLY_KEY=... sh xlly-ubuntu-<日期>.run.sh -- python3 -m xlly_harness.boot.bootstrap
#   口令来源（三选一，优先级从上到下）：
#     XLLY_KEY 环境变量 ｜ XLLY_KEY_FILE 指向的 root-only 文件 ｜ 交互输入
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
PKG="${XLLY_PKG:-$HERE/PKGNAME}"
# [2026-10-18 修·云事故] 原来 DEST 是**固定路径** /dev/shm/xlly-<包名>：常驻服务与任何
# 一次 `xlly -- …`（自检/诊断）共用一个目录，后者退出时的 trap 会把**正在跑的服务**的
# 代码一起 rm -rf —— 实测：一次诊断命令之后云端服务开始 ImportError / HTTP 000（真事故）。
# 现在每次进程一个独立目录（<包名>-<pid>），谁退出只擦自己那份。
DEST="${XLLY_SHM:-/dev/shm/xlly-$(basename "$PKG" .xllypkg)-$$}"
DATA="${XLLY_DATA:-/opt/xlly/data}"
PY="${XLLY_PY:-python3}"

if [ -z "$XLLY_KEY" ] && [ -n "$XLLY_KEY_FILE" ] && [ -f "$XLLY_KEY_FILE" ]; then
  XLLY_KEY="$(cat "$XLLY_KEY_FILE")"
fi
if [ -z "$XLLY_KEY" ]; then
  printf '包口令> '; stty -echo 2>/dev/null || true; read -r XLLY_KEY; stty echo 2>/dev/null || true; echo
fi
export XLLY_KEY

# [2026-10-11] Py3.10 没 tomllib：没装 tomli 的话 config.toml/secrets.toml 会被跳过，
# 表现为"模型显示 gpt-4o-mini、密钥为空"，极难查。这里先说清楚怎么修。
if ! "$PY" -c 'import tomllib' >/dev/null 2>&1 && ! "$PY" -c 'import tomli' >/dev/null 2>&1; then
  echo "[!] 这个 python 没有 TOML 解析器（3.10 无 tomllib，也没装 tomli）"
  echo "    -> 配置与密钥会被跳过（退回内置默认）。装一个即可："
  echo "       apt-get install -y python3-tomli      # 或改用 python3.11+"
fi

echo "[..] 解包（明文只进内存：$DEST）"
"$PY" "$HERE/xlly_locked.py" unlock "$PKG" --dest "$DEST"
# 退出就把内存里的明文擦掉（重启也会没）。
# 注意：**不能 exec**，否则 exec 换掉 shell、这段 trap 永不执行，明文会留在 /dev/shm
# （实测踩过：/dev/shm 里躺着一份完整源码）。要留着调试就 XLLY_NO_WIPE=1。
if [ "${XLLY_NO_WIPE:-0}" != "1" ]; then
  trap 'rm -rf "$DEST" 2>/dev/null || true' EXIT INT TERM
fi

mkdir -p "$DATA" && chmod 700 "$DATA" 2>/dev/null || true
if [ ! -f "$DATA/config.toml" ]; then
  cp "$DEST/seed/config.toml" "$DATA/config.toml" && echo "[ok] 铺了数据种子：$DATA/config.toml"
fi
if [ ! -f "$DATA/secrets.toml" ]; then
  cp "$DEST/seed/secrets.toml" "$DATA/secrets.toml" && chmod 600 "$DATA/secrets.toml" \
    && echo "[ok] 铺了密钥文件：$DATA/secrets.toml（600，只有 root 能读）"
fi

export XLLY_DATA="$DATA"
export PYTHONPATH="$DEST/xlly-harness${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
cd "$DEST/xlly-harness"

if [ "$1" = "--" ]; then
  shift
  "$@"; rc=$?
elif [ "$#" -gt 0 ]; then
  # 交给 bootstrap 的显式界面选择（cli 已在上面兜住）
  "$PY" -m xlly_harness.boot.bootstrap --ui "$1"; rc=$?
else
  # 默认：**行式 CLI**（不是 wui！）
  # 为什么：bootstrap 在「有 TTY + wui 可用」的 Linux 上会默认挑 wui（浏览器界面），
  # 用户敲 `xlly` 要的是命令行却起了浏览器 —— 实测主人就问过"为什么启动的不是 cli"。
  "$PY" -m xlly_harness.cli.repl; rc=$?
fi
if [ "${XLLY_NO_WIPE:-0}" != "1" ]; then
  echo "[ok] 退出；内存里的明文已擦掉（$DEST）"
fi
exit $rc
'''

CLI_TMPL = r'''#!/bin/sh
# XLLY 快速启动（Ubuntu）：一条 `xlly` 就起 **行式 CLI**（不是浏览器界面）。
#   xlly                    起 CLI（= xlly_harness.cli.repl）
#   xlly cli|fcli|tui|wui   换界面（cli 就是默认；wui 才是浏览器）
#   xlly -- <命令>           在解密后的内存目录里跑指定命令（自检/脚本用）
#   xlly --list             看当前用的是哪个包
#   xlly wipe               清掉内存里所有已解开的明文副本（/dev/shm/xlly-*）
#
# 口径：新包默认 v2（AEAD：AES-256-GCM 优先 / ChaCha20-Poly1305 回退），解密约 1s；
#       服务器上没有 cryptography 时解不开 v2 包 —— 先 `pip install cryptography`，
#       或让打包端用 `--cipher chacha20` 打成 v1 旧格式（纯标准库；SHAKE256/ChaCha20
#       + HMAC-SHA256，改造前就是这个口径，向后兼容）；
#       解密后的明文只进 /dev/shm（tmpfs），进程退出会擦掉、重启也会消失；
#       启动时顺手清掉**别的包**遗留的明文目录，免得它们一直躺在内存里。
#
# 口令来源（优先级从高到低）：XLLY_KEY -> XLLY_KEY_FILE -> /etc/xlly/key.env(600)
#   -> /opt/xlly/.xlly-key(600) -> 交互输入
#
# 包会自动挑**最新的那个** .xllypkg 与配套 .run.sh，所以换包不用改这个命令。
set -u
DIR="${XLLY_DIR:-/opt/xlly}"

if [ -n "${1:-}" ] && [ "$1" = "--list" ]; then
  ls -1t "$DIR"/*.xllypkg 2>/dev/null || echo "（$DIR 下没有加密包）"
  exit 0
fi

RUNNER="$(ls -1t "$DIR"/*.run.sh 2>/dev/null | head -1)"
if [ -z "$RUNNER" ]; then
  echo "xlly: 找不到运行器（$DIR/*.run.sh）。先把包和 run.sh 传到 $DIR。" >&2
  exit 1
fi
PKG="$(ls -1t "$DIR"/*.xllypkg 2>/dev/null | head -1)"
if [ -z "$PKG" ]; then
  echo "xlly: 找不到加密包（$DIR/*.xllypkg）" >&2
  exit 1
fi
export XLLY_PKG="$PKG"

# 内存清洁：只留当前包的明文目录，其余（换包前留下的）直接删掉。
# [2026-10-11 修·真事故] 必须有"在用就别删"的闸门：
#   实测踩到：`xlly wipe`（以及换包时的清理）把**正在跑的服务**的解密目录删了 ——
#   进程还活着，但文件没了；它之后才首次 import 的模块（如 xlly_harness.agent.loop）
#   直接 ModuleNotFoundError。表现是"派活给云端，云端回一句 No module named ..."。
#   所以：任何 /proc/<pid>/cwd 落在该目录里，就跳过（除非 XLLY_WIPE_FORCE=1）。
_in_use() {
  for c in /proc/[0-9]*/cwd; do
    t=$(readlink "$c" 2>/dev/null) || continue
    case "$t" in "$1"|"$1"/*) return 0 ;; esac
  done
  # [2026-10-18 修·第二个盲区] 只看 cwd 不够：服务启动后会 chdir 到 <数据根>/work
  # （持久工作区修复），于是 cwd 检查对"正在跑的服务"完全失效 -> 清理会把它的目录删掉。
  # 再查 /proc/<pid>/environ 里的 PYTHONPATH（run.sh 会注入 $DEST/xlly-harness）。
  for e in /proc/[0-9]*/environ; do
    t=$(tr '\0' '\n' < "$e" 2>/dev/null | grep -m1 '^PYTHONPATH=' 2>/dev/null) || continue
    case "$t" in *"$1"*) return 0 ;; esac
  done
  return 1
}
CUR_SHM="${XLLY_SHM:-/dev/shm/xlly-$(basename "$PKG" .xllypkg)}"
if [ "${1:-}" = "wipe" ]; then
  for d in /dev/shm/xlly-*; do
    [ -d "$d" ] || continue
    if [ "$d" = "$CUR_SHM" ] && [ -z "${XLLY_WIPE_FORCE:-}" ]; then
      echo "  跳过（这就是当前包的目录）：$d"; continue
    fi
    if _in_use "$d" && [ -z "${XLLY_WIPE_FORCE:-}" ]; then
      echo "  跳过（有进程正在用）：$d"; continue
    fi
    rm -rf "$d" 2>/dev/null
  done
  echo "[ok] 已清掉内存里的明文副本（残留：$(ls -d /dev/shm/xlly-* 2>/dev/null || echo 无)）"
  exit 0
fi
if [ "${XLLY_KEEP_OLD:-0}" != "1" ]; then
  for d in /dev/shm/xlly-*; do
    [ -d "$d" ] || continue
    [ "$d" = "$CUR_SHM" ] && continue
    _in_use "$d" && { echo "[i] 保留（有进程在用）：$d"; continue; }
    rm -rf "$d" 2>/dev/null
  done
fi

if [ -z "${XLLY_KEY:-}" ] && [ -z "${XLLY_KEY_FILE:-}" ]; then
  if [ -f /etc/xlly/key.env ]; then
    . /etc/xlly/key.env
    export XLLY_KEY
  elif [ -f "$DIR/.xlly-key" ]; then
    XLLY_KEY="$(cat "$DIR/.xlly-key")"; export XLLY_KEY
  fi
fi

# 界面选择：默认走运行器的"行式 CLI"，其余显式映射（别让 bootstrap 自己猜）
case "${1:-}" in
  ""|cli)   exec sh "$RUNNER" -- python3 -m xlly_harness.cli.repl ;;
  fcli|tui|wui|base|bootstrap)
            exec sh "$RUNNER" -- python3 -m xlly_harness.boot.bootstrap --ui "$1" ;;
  --)       exec sh "$RUNNER" "$@" ;;
  *)        exec sh "$RUNNER" -- "$@" ;;
esac
'''

README_TMPL = """# XLLY（Ubuntu 加密版）怎么跑

这个目录里的东西是**加密包 + 两个不含工程代码的脚本**，服务器磁盘上没有明文源码。

## 1 放哪儿 / 怎么跑

> **前置**：Ubuntu 22.04 自带 python3.10，它**没有** `tomllib`；缺 TOML 解析器时
> `config.toml` / `secrets.toml` 会被跳过（表现为模型显示 gpt-4o-mini、密钥为空）。
> 先装一个即可：`apt-get install -y python3-tomli`（或改用 python3.11+）。

### 1.1 一条命令启动（推荐：装一次，以后只敲 `xlly`）

```bash
cd /opt/xlly
install -m 755 xlly /usr/local/bin/xlly          # 快速启动命令（不含工程代码）
mkdir -p /etc/xlly && printf 'XLLY_KEY=%s\n' '你的口令' > /etc/xlly/key.env
chmod 600 /etc/xlly/key.env

xlly                                             # ← 就这一条：起 agent
xlly --list                                      # 看当前用的是哪个包
xlly -- python3 -c 'import xlly_harness; print("ok")'   # 在内存副本里跑任意命令
```

`xlly` 会自动挑 `/opt/xlly` 下**最新的** `.xllypkg` 与配套 `.run.sh`，所以换包不用改命令。

### 1.2 不装全局命令的裸跑法

```bash
mkdir -p /opt/xlly && cd /opt/xlly        # 三个文件放这里
XLLY_KEY='你的口令' sh xlly-ubuntu-{stamp}.run.sh
```

第一次运行会：
1. 把包解到 **/dev/shm/xlly-\\***（tmpfs，明文只在内存，退出即擦除）；
2. 在 `/opt/xlly/data` 铺 `config.toml` 与 `secrets.toml`（600）——数据落在磁盘，代码留在内存；
3. 起 agent（CLI）。

## 2 长期跑（systemd，开机自启）

```ini
# /etc/systemd/system/xlly.service
[Unit]
Description=XLLY agent (encrypted, runs from RAM)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/xlly
EnvironmentFile=/etc/xlly/key.env      # 里面写 XLLY_KEY=...（chmod 600）
ExecStart=/bin/sh /opt/xlly/xlly-ubuntu-{stamp}.run.sh
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```
```bash
printf 'XLLY_KEY=%s\\n' '你的口令' > /etc/xlly/key.env && chmod 600 /etc/xlly/key.env
systemctl daemon-reload && systemctl enable --now xlly
journalctl -u xlly -f
```

## 3 换包 / 换代

新包传到同一目录后，把 `XLLY_PKG=/opt/xlly/新包.xllypkg` 写进 `key.env` 或直接
命令行指；旧包可以删（删之前确认新包能解开：`python3 xlly_locked.py info 新包`）。

## 4 口径（照实写）

* 新包默认 **v2 / AEAD**（AES-256-GCM 优先，ChaCha20-Poly1305 回退）；v1 旧包
  （SHAKE256-XOF 或 ChaCha20 + HMAC-SHA256）仍能解，向后兼容；
* **v2 包需要解密端也有 `cryptography`**：没有就 `pip install cryptography`，
  或让打包端用 `--cipher chacha20` 打成纯标准库可解的旧格式；
* 挡的是：**传输过程**、**服务器磁盘上的静态文件**、同机别的用户翻文件；
* **不挡**拿到 root 的人：root 能读内存、改运行器、抓进程。要更强只能上硬件密钥/远端解密；
* 口令别跟包一起传；用 `EnvironmentFile`（600）或 `XLLY_KEY_FILE`，别写进命令行（会进
  shell history 和 `ps`）。

包指纹：`{fingerprint}` ｜ 生成：{when}
"""


def _keep(rel_dir: str, name: str) -> bool:
    if name in EXCLUDE_DIRS:
        return False
    if name.startswith(".") and name not in (".github", ".gitignore", ".gitattributes"):
        return False
    if name.endswith(EXCLUDE_SUFFIX):
        return False
    if any(s in name for s in EXCLUDE_CONTAINS):
        return False
    return True


def stage(dest: str, with_data: bool, extra_exclude=(), full: bool = False) -> dict:
    """把要进包的东西拷进暂存目录，返回统计。

    `full=True` 时额外把**项目根**（启动器/launchers/根 scripts/docs/xlly-saas…）
    作为 `xlly-project/` 一起打包 —— 让云端拿到的是整个项目，不只是内核子仓。
    体积大的媒体子仓（vibe-knowledge）与运行态（data/runtime/dist）永远不进。
    """
    code = os.path.join(dest, "xlly-harness")
    seed = os.path.join(dest, "seed")
    os.makedirs(code, exist_ok=True)
    os.makedirs(seed, exist_ok=True)
    ex = set(extra_exclude)
    stat = {"files": 0, "bytes": 0, "parts": []}

    def copy_tree(src, dst, top_exclude=()):
        for root, dirs, files in os.walk(src):
            rel_root = os.path.relpath(root, src)
            dirs[:] = [d for d in dirs
                       if _keep(d, d) and d not in ex
                       and not (rel_root == "." and d in top_exclude)]
            os.makedirs(os.path.join(dst, os.path.relpath(root, src)), exist_ok=True)
            for fn in files:
                if not _keep(os.path.relpath(root, src), fn) or fn in ex:
                    continue
                s = os.path.join(root, fn)
                d = os.path.join(dst, os.path.relpath(s, src))
                try:
                    shutil.copy2(s, d)
                except OSError:
                    continue
                stat["files"] += 1
                stat["bytes"] += os.path.getsize(d)

    for d in INCLUDE_DIRS:
        p = os.path.join(ROOT, d)
        if os.path.isdir(p):
            # docs/evidence 是构建/验收审计材料、docs/eval 是测试生成物，
            # 两者都不进发行物（避免「包内证据自指重打包」与「评测报告进包」）。
            # 口径唯一来源：scripts/package_rules.GENERATED_DOC_DIRS。
            copy_tree(p, os.path.join(code, d),
                      _pkg_rules.GENERATED_DOC_DIRS if d == "docs" else ())
            stat["parts"].append(d)
    for f in INCLUDE_FILES:
        p = os.path.join(ROOT, f)
        if os.path.isfile(p):
            try:
                shutil.copy2(p, os.path.join(code, f))
                stat["files"] += 1
                stat["bytes"] += os.path.getsize(p)
                stat["parts"].append(f)
            except OSError:
                pass

    # [2026-10-25 用户要求「推送完整打包版本，整个 xlly 项目」] --full 时把**项目根**
    # 一起打进 `xlly-project/`：启动器、launchers、根 scripts/docs、xlly-saas 源码等。
    # 云端因此拿到的是整个项目，而不只是内核子仓；运行态与媒体子仓仍然排除。
    if full:
        root_dir = os.path.dirname(ROOT)
        proj = os.path.join(dest, "xlly-project")
        os.makedirs(proj, exist_ok=True)
        for name in sorted(os.listdir(root_dir)):
            if name in PROJECT_EXCLUDE:
                continue
            src = os.path.join(root_dir, name)
            try:
                if os.path.isfile(src):
                    if not _keep("", name):
                        continue
                    shutil.copy2(src, os.path.join(proj, name))
                    stat["files"] += 1
                    stat["bytes"] += os.path.getsize(src)
                    stat["parts"].append("project/" + name)
                elif os.path.isdir(src):
                    copy_tree(src, os.path.join(proj, name))
                    stat["parts"].append("project/" + name + "/")
            except OSError:
                continue
        stat["full_project"] = True

    # 数据种子：只两个文件（否则 agent 上去没 key）
    data_root = os.path.join(os.path.dirname(ROOT), "data")
    for f, must in (("config.toml", True), ("secrets.toml", True)):
        p = os.path.join(data_root, f)
        if os.path.isfile(p):
            shutil.copy2(p, os.path.join(seed, f))
            stat["files"] += 1
            stat["bytes"] += os.path.getsize(p)
            stat["parts"].append("seed/" + f)
        elif must:
            print("[!] 缺少数据种子 %s（agent 上去可能没配置/没 key）" % p)
    if with_data and os.path.isdir(data_root):
        copy_tree(data_root, os.path.join(code, "data"))
        stat["parts"].append("data/")
    return stat


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="打一个 Ubuntu 用的 XLLY 加密包")
    ap.add_argument("--out-dir", default=os.path.join(os.path.dirname(ROOT), "dist"))
    ap.add_argument("--name", default="")
    ap.add_argument("--pass", dest="password", default="")
    ap.add_argument("--pass-file", default="")
    ap.add_argument("--with-data", action="store_true")
    ap.add_argument("--full", action="store_true",
                    help="把**整个项目根**也打进包（启动器/launchers/根 scripts/docs/"
                         "xlly-saas 源码…），云端就不只有内核子仓")
    ap.add_argument("--cipher", default="shake",
                    help="shake/aead（默认，v2 AEAD：AES-256-GCM 优先，缺 cryptography 时"
                         "显式告警并降级 v1/SHAKE256）｜chacha20poly1305（指定 AEAD 算法）"
                         "｜chacha20（强制旧 v1 格式，纯标准库可解，慢）")
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--no-runner", action="store_true")
    a = ap.parse_args(argv)

    pw = L.read_passphrase(a.password, a.pass_file)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M")
    name = a.name or ("xlly-ubuntu-%s.xllypkg" % stamp)
    os.makedirs(a.out_dir, exist_ok=True)
    out_pkg = os.path.join(a.out_dir, name)

    tmp = tempfile.mkdtemp(prefix="xlly-pack-")
    try:
        st = stage(tmp, a.with_data, a.exclude, full=a.full)
        print("[..] 暂存：%d 个文件 / %.1f MiB（%s）"
              % (st["files"], st["bytes"] / 1048576, "、".join(st["parts"])))
        # 放一份说明进包（服务器上解出来就能看）
        readme = os.path.join(tmp, "RUN-README.md")
        with open(readme, "w", encoding="utf-8") as f:
            f.write(README_TMPL.format(stamp=stamp, fingerprint="（见 pack 输出）",
                                       when=_dt.datetime.now().strftime("%Y-%m-%d %H:%M")))
        raw = L.tar_bytes(tmp, name_root=".")
        blob = L.encrypt_bytes(raw, pw, cipher=a.cipher, name=os.path.basename(out_pkg))
        L._write_atomic(out_pkg, blob, 0o600)
        fp = L._fingerprint(blob)
        head = L.info(blob)
        print("[ok] 加密包：%s（%s，明文 %.1f MiB -> 密文 %.1f MiB，指纹 %s）"
              % (out_pkg, head.get("cipher", "").split("（")[0] or "AEAD",
                 len(raw) / 1048576, len(blob) / 1048576, fp))
        # 格式决定**解密端**的要求：v2 需要服务器上也有 cryptography，否则解不开。
        # 这里必须说清楚，不能让"本机打得开、云上开不了"变成静默故障。
        if head.get("format") == "v2":
            print("[i] 包格式 v2（AEAD）：服务器端也需要 cryptography；"
                  "没有就先 `pip install cryptography`，")
            print("    或用 `--cipher chacha20` 重打成纯标准库可解的旧格式。")
        else:
            print("[i] 包格式 v1（标准库自研流密码）：任何有 python3 的机器都能解。")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # [2026-10-15 新增·实跑发现] 口令与包**同盘**时，加密只防传输、不防"拿到盘的人"：
    # 本盘的 `--pass-file .xlly-key`（32 字符明文）就躺在 dist/ 的隔壁，exFAT 也没有
    # 任何权限位。这里做一次显式告警 —— 不改行为（口令怎么给是用户的选择），
    # 但必须让后果可见。
    _disk_root = os.path.dirname(os.path.abspath(a.out_dir))
    _risk = []
    if a.pass_file:
        try:
            if os.path.commonpath(
                    [os.path.abspath(a.pass_file), _disk_root]) == _disk_root:
                _risk.append("--pass-file 指向盘内：%s" % a.pass_file)
        except Exception:
            pass
    for _cand in (".xlly-key", "xlly-key", "key.env"):
        _p = os.path.join(_disk_root, _cand)
        if os.path.exists(_p):
            _risk.append("盘根存在口令文件：%s" % _p)
    if _risk:
        print("")
        print("[!!] 口令与加密包**在同一块盘上** —— 加密只防传输，不防「拿到盘的人」：")
        for _x in _risk:
            print("     · %s" % _x)
        print("     建议：打包完把口令文件移走或删除，或换一个只存在于服务器上的口令，")
        print("           别让 dist/*.xllypkg 与它的口令同盘传播。")

    # 解密器（服务器上要用的那份）
    dst_locked = os.path.join(a.out_dir, "xlly_locked.py")
    if os.path.abspath(os.path.join(HERE, "xlly_locked.py")) != os.path.abspath(dst_locked):
        shutil.copy2(os.path.join(HERE, "xlly_locked.py"), dst_locked)
        os.chmod(dst_locked, 0o644)
    print("[ok] 解密器：%s" % dst_locked)

    if not a.no_runner:
        runner = os.path.join(a.out_dir, name.replace(".xllypkg", "") + ".run.sh")
        body = RUNNER_TMPL.replace("PKGNAME", os.path.basename(out_pkg))
        with open(runner, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
        os.chmod(runner, 0o755)
        print("[ok] 运行器：%s（不含工程代码）" % runner)

    # 快速启动命令（服务器上装一次，之后一句 `xlly` 就起 agent）
    cli = os.path.join(a.out_dir, "xlly")
    with open(cli, "w", encoding="utf-8", newline="\n") as f:
        f.write(CLI_TMPL)
    try:
        os.chmod(cli, 0o755)
    except OSError:
        pass
    print("[ok] 快速启动命令：%s" % cli)

    print("\n下一步（服务器上）：")
    print("  scp %s %s %s root@<主机>:/opt/xlly/"
          % (os.path.basename(out_pkg), "xlly_locked.py",
             os.path.basename(name.replace('.xllypkg', '')) + ".run.sh"))
    print("  ssh root@<主机> \"cd /opt/xlly && XLLY_KEY='口令' sh %s.run.sh -- python3 -c 'import xlly_harness; print(\\\"ok\\\")'\""
          % os.path.basename(name.replace(".xllypkg", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
