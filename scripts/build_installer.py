#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把当前树打成一个**终端一条命令就能装**的安装器（0.43 起）。

产物（都在 `dist/`）：

    xlly-<ver>-install.sh      ← 单文件安装器（内嵌 base64 载荷），sh 就能跑
    xlly-<ver>.tar.gz          ← 同一份载荷（离线/手工解包用）
    xlly-<ver>-install.sh.sha256

为什么不用 `xlly_pack.py`：
    `xlly_pack` 出的是**加密云包**（`.xllypkg` + 解密运行器 + 口令），面向
    「服务器上不想落明文代码」的场景，装起来要口令、要 `/dev/shm`。
    本脚本出的是**明文本地安装器**，面向「在自己机器/手机上一条命令装好」：
    解包到前缀目录、生成 `xlly` 命令、需要时补装可选依赖。

用法：
    python scripts/build_installer.py                     # 版本取 xlly_harness.__version__
    python scripts/build_installer.py --with-docs         # 连 docs/（含截图，包会大很多）
    python scripts/build_installer.py --out-dir ../dist

安装（终端）：
    sh xlly-0.43.0-install.sh                      # 装到 ~/.xlly
    sh xlly-0.43.0-install.sh --prefix /opt/xlly   # 装到指定前缀
    sh xlly-0.43.0-install.sh --no-deps            # 只要纯标准库版本（默认）
    sh xlly-0.43.0-install.sh --deps               # 顺手 pip 装可选依赖
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import os
import re
import shutil
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                 # xlly-harness/
PROJECT = os.path.dirname(ROOT)              # 盘根
sys.path.insert(0, HERE)

import xlly_pack as _pack                     # noqa: E402  复用同一套 INCLUDE/EXCLUDE 口径


def _version() -> str:
    sys.path.insert(0, ROOT)
    import xlly_harness
    return getattr(xlly_harness, "__version__", "0.0.0")


#: 模板里所有 {{ }} 都是**字面量**；占位符用 __XXX__ 形式，避免 str.format 的
#: 花括号地狱（shell 里 ${VAR:-默认} 太多了）。
INSTALLER_TMPL = r'''#!/bin/sh
# ============================================================
#  XLLY __VER__ 安装器（单文件 · 终端安装）
#
#    sh __FNAME__                    装到 ~/.xlly，并把 xlly 命令放进 ~/.local/bin
#    sh __FNAME__ --prefix /opt/xlly 装到指定前缀（/usr/local 需要 sudo）
#    sh __FNAME__ --deps             装完再 pip 装可选依赖（加密/行编辑/HTTP/ASGI/渲染）
#    sh __FNAME__ --no-deps          只要纯标准库版本（默认就不装依赖）
#    sh __FNAME__ --force            目标目录已存在也覆盖
#
#  装完做什么：
#    xlly                起行式 CLI（默认界面）
#    xlly tui            全屏 TUI
#    xlly doctor         体检（会告诉你哪些可选依赖缺席、少了什么能力）
#    xlly config set base_url ...    配模型出口
#
#  依赖：本包内嵌 Python 运行时（runtime/python），无需系统 python3；
#        只有未带运行时的包（如 Termux）才回退系统 python3.10+。
# ============================================================
set -eu

PREFIX="${XLLY_PREFIX:-$HOME/.xlly}"
WITH_DEPS=0
FORCE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="${2:?--prefix 需要目录}"; shift 2 ;;
    --deps) WITH_DEPS=1; shift ;;
    --no-deps) WITH_DEPS=0; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "[!!] 不认识的参数：$1（--help 看用法）" >&2; exit 2 ;;
  esac
done

# ── 1) 解包载荷（内嵌 base64，从本文件里读）────────────
# 先解包：自包含包会带 runtime/python，解包后才用得上自带解释器。
PY_BOOT=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then PY_BOOT="$(command -v "$c")"; break; fi
done
echo "[..] 解包（__SIZE_MB__）…"
if command -v base64 >/dev/null 2>&1; then
  sed -n '/^__XLLY_PAYLOAD_BEGIN__$/,/^__XLLY_PAYLOAD_END__$/p' "$0" \
    | sed '1d;$d' | base64 -d | tar -xz -C "$PREFIX"
else
  if [ -z "$PY_BOOT" ]; then
    echo "[!!] 系统缺少 base64 且没有 python3，无法解包（本包解包需要其中任意一个）" >&2
    exit 3
  fi
  sed -n '/^__XLLY_PAYLOAD_BEGIN__$/,/^__XLLY_PAYLOAD_END__$/p' "$0" \
    | sed '1d;$d' \
    | "$PY_BOOT" -c 'import base64,sys; sys.stdout.buffer.write(base64.b64decode(sys.stdin.buffer.read()))' \
    | tar -xz -C "$PREFIX"
fi

# ── 2) 选择 python：优先自带运行时，其次系统 3.10+ ──────
PY=""
BUNDLED="$PREFIX/runtime/python/bin/python3"
if [ -x "$BUNDLED" ]; then
  PY="$BUNDLED"
  echo "[..] python：$PY（自带运行时，无需系统 python3）"
else
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1; then
      if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
        PY="$(command -v "$c")"; break
      fi
    fi
  done
  if [ -n "$PY" ]; then
    echo "[..] python：$PY ($("$PY" -c 'import platform;print(platform.python_version())'))"
  fi
fi
if [ -z "$PY" ]; then
  echo "[!!] 这个包未带 Python 运行时，且系统没有 python3.10+。" >&2
  echo "     Debian/Ubuntu: sudo apt install python3    Termux: pkg install python" >&2
  echo "     macOS: brew install python3" >&2
  exit 3
fi
echo "[..] 目标前缀：$PREFIX"

# ── 3) 首次安装：铺种子配置（已有配置绝不覆盖）──────────
if [ -d "$PREFIX/seed" ]; then
  mkdir -p "$PREFIX/data"
  for f in config.toml secrets.toml; do
    if [ -f "$PREFIX/seed/$f" ] && [ ! -f "$PREFIX/data/$f" ]; then
      cp "$PREFIX/seed/$f" "$PREFIX/data/$f"
      chmod 600 "$PREFIX/data/$f" 2>/dev/null || true
      echo "[ok] 种子配置 -> $PREFIX/data/$f（记得换成自己的 key）"
    fi
  done
fi

# ── 4) 生成 xlly 命令 ───────────────────────────────────
mkdir -p "$PREFIX/bin"
cat > "$PREFIX/bin/xlly" <<XLLY_LAUNCHER
#!/bin/sh
# XLLY __VER__ 启动器（安装器生成；删掉这个文件不影响数据）
XLLY_HOME="$PREFIX/xlly-harness"
DATA_HOME="$PREFIX/data"
LIBS_HOME="$PREFIX/runtime/py-libs"
# Git Bash / Cygwin（MSYS）下 python 是原生 Windows 版，POSIX 路径它不认 —— 转一下
if command -v cygpath >/dev/null 2>&1; then
  XLLY_HOME="$(cygpath -w "$XLLY_HOME")"
  DATA_HOME="$(cygpath -w "$DATA_HOME")"
  LIBS_HOME="$(cygpath -w "$LIBS_HOME" 2>/dev/null || echo "$LIBS_HOME")"
fi
export XLLY_ROOT="\${XLLY_ROOT:-\$XLLY_HOME}"
export XLLY_DATA="\${XLLY_DATA:-\$DATA_HOME}"
export PYTHONUTF8=1
export PYTHONPATH="\$XLLY_HOME\${PYTHONPATH:+:\$PYTHONPATH}"
if [ -d "\$LIBS_HOME" ]; then
  export PYTHONPATH="\$LIBS_HOME:\$PYTHONPATH"
fi
PY=""
BUNDLED_RUNTIME="$PREFIX/runtime/python/bin/python3"
if [ -x "\$BUNDLED_RUNTIME" ]; then
  PY="\$BUNDLED_RUNTIME"
else
  for c in python3 python; do
    # 必须**真的能跑**才算：Windows 上 `python` 常常是应用商店的空壳别名，
    # 只有 command -v 命中但一执行就报 "Python was not found"。
    if command -v "\$c" >/dev/null 2>&1 \
       && "\$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
      PY="\$c"; break
    fi
  done
fi
if [ -z "\$PY" ]; then echo "[!!] 找不到可用的 python3（要 3.10+）" >&2; exit 3; fi
exec "\$PY" -m xlly_harness.cli.repl "\$@"
XLLY_LAUNCHER
chmod +x "$PREFIX/bin/xlly"
echo "[ok] 命令：$PREFIX/bin/xlly"

# ── 5) 可选依赖（默认不装；--deps 才装）────────────────
if [ "$WITH_DEPS" -eq 1 ]; then
  echo "[..] 装可选依赖（失败不影响核心可用）…"
  if "$PY" -m pip install --user --quiet cryptography prompt_toolkit httpx \
        starlette uvicorn markdown-it-py pygments rich; then
    echo "[ok] 可选依赖已装（加密/行编辑/HTTP/ASGI/渲染全开）"
  else
    echo "[!] 可选依赖没装全 —— 核心仍可跑，只是部分能力缺失。"
    echo "    稍后手动：$PY -m pip install cryptography prompt_toolkit httpx starlette uvicorn"
  fi
fi

# ── 6) 收尾提示 ─────────────────────────────────────────
case ":$PATH:" in
  *":$PREFIX/bin:"*) ;;
  *) echo ""
     echo "[!] $PREFIX/bin 不在 PATH 里。加一行到 shell 配置后重开终端："
     echo "    export PATH=\"$PREFIX/bin:\$PATH\"" ;;
esac
echo ""
echo "[ok] 安装完成。下一步："
echo "     $PREFIX/bin/xlly doctor         # 体检：缺哪些可选依赖、各少什么能力"
echo "     $PREFIX/bin/xlly config set base_url \"https://api.deepseek.com\""
echo "     $PREFIX/bin/xlly config set key \"sk-...\""
echo "     $PREFIX/bin/xlly                # 起 CLI；xlly tui 是全屏界面"

exit 0

__XLLY_PAYLOAD_BEGIN__
__PAYLOAD__
__XLLY_PAYLOAD_END__
'''


#: `seed/` 里这几类键值**绝不允许以明文进发行包**：xlly_pack 为了「云上开箱有 key」
#: 会把本机 data/secrets.toml 原样拷进 seed（那包是加密的）；但这里的 install.sh /
#: posix.tar.gz 是**明文**发行物，必须把值抹成空模板，否则等于随包发密钥。
_SECRET_LINE = re.compile(
    r'^(\s*(?:api_key|token|password|passphrase|secret|key)\s*=\s*)'
    r'(["\'])([^"\'\n]*)\2(\s*(?:#.*)?)$', re.M)


def _scrub_seed(tmp: str) -> int:
    """把 seed/ 下的密钥值抹成空模板，返回被抹掉的条数（0 = 本来就没有）。"""
    n = 0
    for name in ("secrets.toml", "config.toml"):
        p = os.path.join(tmp, "seed", name)
        if not os.path.isfile(p):
            continue
        src = open(p, encoding="utf-8", errors="replace").read()

        def _blank(m):
            nonlocal n
            if not m.group(3).strip():          # 本来就是空值 → 不动
                return m.group(0)
            n += 1
            return m.group(1) + '""' + m.group(4)

        out = _SECRET_LINE.sub(_blank, src)
        if out != src:
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(out)
    if n:
        print("[..] seed/ 已抹掉 %d 处密钥值（发行包不带明文 key/token）" % n)
    return n


def _stage(tmp: str, with_docs: bool, runtime: str = "") -> int:
    """用 xlly_pack 的口径暂存代码；docs 体积大默认不带；
    runtime 非空时把该 Python 运行时拷到载荷 runtime/python（自包含包）。
    """
    st = _pack.stage(tmp, with_data=False, full=False)
    if runtime:
        src = os.path.abspath(runtime)
        dst = os.path.join(tmp, "runtime", "python")
        shutil.copytree(src, dst)
        print("[..] 已内嵌 Python 运行时：%s -> runtime/python（%.1f MiB）"
              % (src, _tree_size(dst) / 1048576))
    _scrub_seed(tmp)
    if not with_docs:
        docs = os.path.join(tmp, "xlly-harness", "docs")
        if os.path.isdir(docs):
            size = sum(os.path.getsize(os.path.join(r, f))
                       for r, _, fs in os.walk(docs) for f in fs)
            shutil.rmtree(docs, ignore_errors=True)
            print("[..] 已剔除 docs/（%.1f MiB；--with-docs 可保留）" % (size / 1048576))
    return st["files"]


def _tree_size(path: str) -> int:
    return sum(os.path.getsize(os.path.join(r, f))
               for r, _, fs in os.walk(path) for f in fs)


def _tar_gz(src: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=9,
                      format=tarfile.GNU_FORMAT) as tf:
        for name in sorted(os.listdir(src)):
            tf.add(os.path.join(src, name), arcname=name)
    return buf.getvalue()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="构建终端安装包（单文件 install.sh + tar.gz）")
    ap.add_argument("--out-dir", default=os.path.join(PROJECT, "dist"))
    ap.add_argument("--with-docs", action="store_true",
                    help="把 docs/ 也打进包（含截图，体积大）")
    ap.add_argument("--version", default="", help="默认取 xlly_harness.__version__")
    ap.add_argument("--runtime", default="",
                    help="内嵌该目录的 Python 运行时（如 ../runtime/linux）")
    a = ap.parse_args(argv)

    ver = a.version or _version()
    os.makedirs(a.out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="xlly-installer-")
    try:
        files = _stage(tmp, a.with_docs, a.runtime)
        raw = _tar_gz(tmp)
        print("[ok] 载荷：%d 个文件 / 解压后 %.1f MiB → tar.gz %.2f MiB"
              % (files, _tree_size(tmp) / 1048576, len(raw) / 1048576))
        payload = base64.b64encode(raw).decode("ascii")
        # 每行 76 字符：某些 shell/sed 对超长行不友好
        payload = "\n".join(payload[i:i + 76] for i in range(0, len(payload), 76))

        fname = "xlly-%s-install.sh" % ver
        text = (INSTALLER_TMPL
                .replace("__VER__", ver)
                .replace("__FNAME__", fname)
                .replace("__SIZE_MB__", "%.1f MiB" % (len(raw) / 1048576))
                .replace("__PAYLOAD__", payload))
        out_sh = os.path.join(a.out_dir, fname)
        with open(out_sh, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        try:
            os.chmod(out_sh, 0o755)
        except OSError:
            pass

        out_tgz = os.path.join(a.out_dir, "xlly-%s.tar.gz" % ver)
        with open(out_tgz, "wb") as f:
            f.write(raw)

        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        sum_path = out_sh + ".sha256"
        with open(sum_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("%s  %s\n" % (digest, fname))

        print("[ok] 安装器：%s（%.1f MiB）"
              % (out_sh, os.path.getsize(out_sh) / 1048576))
        print("[ok] 离线包：%s（%.2f MiB）" % (out_tgz, len(raw) / 1048576))
        print("[ok] 校验值：%s" % sum_path)
        print("\n安装：sh %s [--prefix DIR] [--deps|--no-deps]" % fname)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
