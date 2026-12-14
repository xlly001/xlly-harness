#!/usr/bin/env bash
# ============================================================
#  XLLY 总入口（Linux / macOS / Termux）
#
#  无参数运行 -> 弹出菜单
#  带参数运行 -> 直接执行，便于脚本调用
#
#      base     基础/行式界面（零依赖；交给 bootstrap 自动选 repl/wui）
#      tui      Textual 全屏 TUI（需要 textual 依赖；缺依赖会报错并回退基础界面）
#      web      Web 工作台（自动开浏览器）
#      deps     把可选依赖装进 U 盘的 runtime/py-libs
#      restart  重启后端服务
#      test     跑回归测试
#      model    切换模型（云端 / 本地 janas .jns，启动菜单 8 用它）
#      run      CLI 子命令透传（run/sessions/switch/version/help）
#      list     列出所有子脚本
#
#  例：  bash xlly.sh web
# ============================================================
set -u
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1

# ── 定位盘根 runtime/ ────────────────────────────────────
# [2026-10-10 修·真缺陷] 原来下面 find_py() 用的是**相对当前目录**的
# `./runtime/...`，而本脚本第 19 行已经 cd 到 `xlly-harness/` —— 于是在
# `xlly-harness/runtime/` 下找不到 linux/macos 运行时（那里只有一份弃用的
# py-libs 副本），`[ -x "$RT" ]` 恒为假，**静默回退到系统 python3**。
# 也就是说：盘上明明有自带运行时，Linux/macOS 却一直在用系统的。
# 现在统一按"脚本上一级 = 盘根"解析成绝对路径。
RUNTIME="$(cd .. && pwd)/runtime"

# ── 平台专属 py-libs 优先 ────────────────────────────────
# [2026-10-10 新增] `runtime/py-libs/` 里带的二进制扩展是**分平台**的
# （PIL 的 `_imaging` 在 Windows/macOS/Linux 各编一份）。四个平台目录
# (`linux-aarch64` / `linux-x86_64` / `macos-x86_64` / `macos-arm64`)
# 各自是一份完整的 PIL。把**当前平台**那份排在最前，PIL 就会整包解析到它；
# 其余纯 Python 包（rich/textual/requests…）继续从通用 `py-libs` 取。
# 排前面而不是放后面：`.pth`/`sys.path` 是先命中先赢，
# 若把 Windows 版的 PIL 排在前面，非 Windows 上 `import PIL` 会直接失败。
# [2026-10-18 fix] Termux 必须先认出来：它的 uname 是 Linux/aarch64，会落进下面
# 的 default 分支，把 py-libs/linux-aarch64 里 **glibc 编译**的 .so 塞进 bionic
# 的 python —— import PIL 直接崩，表现为「Termux 上启动器起不来」。
# Termux 只用纯 Python 包，不加任何平台二进制前缀。
case "${PREFIX:-}" in
  *com.termux*) PLAT_LIBS="" ;;
  *) case "$(uname -s 2>/dev/null)" in
  Darwin)
    case "$(uname -m 2>/dev/null)" in
      arm64|aarch64) PLAT_LIBS="$RUNTIME/py-libs/macos-arm64" ;;
      *)             PLAT_LIBS="$RUNTIME/py-libs/macos-x86_64" ;;
    esac ;;
  MINGW*|MSYS*|CYGWIN*)
    # [2026-10-10] Git Bash / MSYS 下 uname 报的是 MINGW64_NT-…，若落进下面的
    # default 分支会选成 linux-x86_64，把 Linux 的 .so 塞给 Windows 的 python ——
    # 那会让 `import PIL` 直接失败。这种环境下盘根 py-libs 里放的本来就是
    # Windows 版的 .pyd，直接用它，不加平台前缀。
    PLAT_LIBS="" ;;
  *)
    case "$(uname -m 2>/dev/null)" in
      aarch64|arm64) PLAT_LIBS="$RUNTIME/py-libs/linux-aarch64" ;;
      *)             PLAT_LIBS="$RUNTIME/py-libs/linux-x86_64" ;;
    esac ;;
esac
esac
if [ -d "$PLAT_LIBS" ]; then
  export PYTHONPATH="$(pwd):$PLAT_LIBS:$RUNTIME/py-libs:${PYTHONPATH:-}"
else
  export PYTHONPATH="$(pwd):$RUNTIME/py-libs:${PYTHONPATH:-}"
fi

# ── 找解释器：盘上自带 > 系统 ─────────────────────────
# [2026-10-18 fix] 挑 python 的三条铁律（此前四端各猜一套，踩了真坑）：
#  1. 候选必须**真跑一次**才算数 —— 只 `command -v` 会命中 Windows 商店的假壳
#     （Microsoft\WindowsApps\python3.exe），它在 bash 里看着可执行，一跑就报
#     「Python was not found」并返回非零，正是「选 1 直接退出码 49」的根因。
#  2. 外部（智能启动器）已经探测出结果时，用 XLLY_PY 传进来即可，不再重猜一遍
#     —— 两套逻辑各猜一次必然分家（启动器显示 ✔，引擎却挑到假壳）。
#  3. 版本门槛 3.10 在这里就卡死，别让用户跑到 import 才看见语法错误。
py_ok() {   # $1=候选命令；成功则回显版本号
  "$1" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null
}
ver_ge_310() {  # $1="3.13"
  local maj="${1%%.*}" min="${1##*.}"
  [ "$maj" -gt 3 ] || { [ "$maj" -eq 3 ] && [ "$min" -ge 10 ]; }
}

find_py() {
  local cand c v
  # ① 外部传入优先（智能启动器 / 上层脚本已探好）
  if [ -n "${XLLY_PY:-}" ] && v="$(py_ok "$XLLY_PY")" && ver_ge_310 "$v"; then
    echo "$XLLY_PY"; return 0
  fi

  # ② 盘上自带运行时
  case "$(uname -s 2>/dev/null)" in
    Darwin) RT="$RUNTIME/macos/bin/python3" ;;
    MINGW*|MSYS*|CYGWIN*)
      # [2026-10-18 fix] 原来这里 RT="" 直接放弃盘上运行时，于是 Windows 上跑
      # .sh 只能碰系统 python（还碰上假壳）；而 .bat 那侧一直优先 winpython。
      # 同一块盘两套结果 = 用户说的「启动器不一样」。现在两边一致。
      RT="$RUNTIME/winpython/python.exe" ;;
    *)      RT="$RUNTIME/linux/bin/python3" ;;
  esac
  if [ -n "$RT" ] && [ -f "$RT" ] && v="$(py_ok "$RT")" && ver_ge_310 "$v"; then
    echo "$RT"; return 0
  fi

  # ③ 系统候选：逐个真跑验证，跳过商店假壳
  for c in python3 python3.13 python3.12 python3.11 python3.10 python; do
    cand="$(command -v "$c" 2>/dev/null)" || continue
    case "$cand" in
      */WindowsApps/*) continue ;;   # 商店占位符，跑不起来还会弹安装提示
    esac
    v="$(py_ok "$cand")" || continue
    ver_ge_310 "$v" || continue
    echo "$cand"; return 0
  done
  return 1
}

is_termux() {
  [ -n "${PREFIX:-}" ] && printf '%s' "$PREFIX" | grep -q "com.termux"
}

has_mod() { "$1" -c "import $2" >/dev/null 2>&1; }

# ── 各功能 ───────────────────────────────────────────
do_base() {
  # 与原 xlly.sh 行为完全一致：交给 bootstrap 决定跑什么 TUI。
  PY="$(find_py)" || {
    echo "[ERROR] 找不到 Python 3.10+，也没有盘上自带的运行时。"
    echo "  装法：Debian/Ubuntu: sudo apt install python3"
    echo "        macOS:         brew install python3"
    return 1
  }
  export PYTHONIOENCODING=utf-8
  # 数据目录：只兜底，真正判断在 bootstrap 里（它看 data/ 与 portable.flag）
  if [ -z "${XLLY_DATA:-}" ]; then
    # [2026-10-02 fix] 便携版的数据在上一级（xlly-portable/data）。
    # 只认同级 ./data 的话，从 xlly-harness/ 启动会判成非便携，
    # 回落 ~/.xlly_harness，表现就是「配置读不到」。
    if [ -f "../data/config.toml" ]; then
      export XLLY_DATA="$(cd .. && pwd)/data"
    elif [ -d "./data" ] || [ -f "./portable.flag" ]; then
      export XLLY_DATA="$(pwd)/data"
    else
      export XLLY_DATA="$HOME/.xlly_harness"
    fi
  fi
  exec "$PY" -m xlly_harness.boot.bootstrap "$@"
}

do_tui() {
  # [2026-10-20] 全屏 TUI v2（opencode 式布局：全屏对话列 + 底部输入/状态行 +
  # 命令面板/会话对话框）。需要真终端；非 TTY 会明确退 2 而不是画花屏。
  # XLLY_TUI=legacy 强制旧版；v2 起不来时也自动回退旧版（界面保证可用）。
  PY="$(find_py)" || {
    echo "[!!] 找不到 Python 3.10+，也没有盘上自带的运行时。"
    echo "     装法：Debian/Ubuntu: sudo apt install python3"
    echo "          macOS:         brew install python3"
    return 1
  }
  export PYTHONIOENCODING=utf-8
  if [ "${XLLY_TUI:-}" = "legacy" ]; then
    exec "$PY" -m xlly_harness.cli.tui_native2
  fi
  "$PY" -m xlly_harness.cli.tui_app
  rc=$?
  if [ $rc -eq 0 ]; then
    return 0
  fi
  echo "[!!] TUI v2 未能启动（退出码 $rc），回退旧 TUI…"
  exec "$PY" -m xlly_harness.cli.tui_native2
}

do_web() {
  bash ./xlly_web.sh "$@"
}

do_deps() {
  bash ./xlly_deps.sh
}

do_restart() {
  if [ -f ./restart_server.sh ]; then
    bash ./restart_server.sh
  else
    PY="$(find_py)" || return 1
    "$PY" -c "
import sys
from pathlib import Path
sys.path.insert(0, '.')
print('提示：找不到 restart_server.sh，改用安全重启')
"
  fi
}

do_test() {
  bash ./run_tests.sh "${@:-}"
}

do_cli() {
  # [2026-10-11 新增] **明确**的行式 CLI 入口（就是 `xlly_harness.cli.repl`）。
  # 为什么单列：`base` 交给 bootstrap 自己挑界面，而 bootstrap 在"有 TTY + wui 可用"的
  # Linux/macOS 上会挑 **wui（浏览器界面）** —— 用户敲 `xlly` 想要的是 CLI，却起了浏览器，
  # 于是问"为什么启动的不是 cli"。要 CLI 就用这个，别再靠猜。
  PY="$(find_py)" || {
    echo "[ERROR] 找不到 Python 3.10+，也没有盘上自带的运行时。"
    echo "  装法：Debian/Ubuntu: sudo apt install python3"
    echo "        macOS:         brew install python3"
    return 1
  }
  export PYTHONIOENCODING=utf-8
  if [ -z "${XLLY_DATA:-}" ]; then
    if [ -f "../data/config.toml" ]; then
      export XLLY_DATA="$(cd .. && pwd)/data"
    elif [ -d "./data" ] || [ -f "./portable.flag" ]; then
      export XLLY_DATA="$(pwd)/data"
    fi
  fi
  exec "$PY" -m xlly_harness.cli.repl "$@"
}

do_list() {
  echo "项目里的脚本："
  ls -1 *.sh *.bat 2>/dev/null | sed 's/^/  /'
}

do_model() {
  # [2026-11-07] 启动菜单 8) 切换模型：云端（目录/自定义/按模型存 key）与本地
  # janas .jns 同一张清单。这里不走 exec —— 切完要回菜单（exec 会把 shell 顶掉）。
  PY="$(find_py)" || {
    echo "[ERROR] 找不到 Python 3.10+，也没有盘上自带的运行时。"
    echo "  装法：Debian/Ubuntu: sudo apt install python3"
    echo "        macOS:         brew install python3"
    return 1
  }
  export PYTHONIOENCODING=utf-8
  if [ -z "${XLLY_DATA:-}" ]; then
    if [ -f "../data/config.toml" ]; then
      export XLLY_DATA="$(cd .. && pwd)/data"
    elif [ -d "./data" ] || [ -f "./portable.flag" ]; then
      export XLLY_DATA="$(pwd)/data"
    fi
  fi
  "$PY" -m xlly_harness.cli.repl model switch "$@"
}

show_menu() {
  PY="$(find_py)" || PY=""
  if [ -n "$PY" ]; then
    PYSHOW="$PY"
  else
    PYSHOW="未找到"
  fi
  # [2026-10-28] 服务三态与 Windows 侧 xlly.bat 完全同口径（同一份 probe.py）：
  # 0=我们的服务 1=未运行 2=被其它程序占用。少了这个文件时如实显示「未知」，
  # 绝不把「python 打不开脚本」的退出码 2 当成端口被占用。
  AGENT_ST="未运行"
  GW_ST="未运行"
  PROBE="$(cd .. && pwd)/xlly-saas/gateway/probe.py"
  if [ -n "$PY" ]; then
    if [ ! -f "$PROBE" ]; then
      AGENT_ST="未知"
      GW_ST="未知"
    else
      "$PY" "$PROBE" "http://127.0.0.1:8765/api/status" >/dev/null 2>&1
      case $? in 0) AGENT_ST="运行中" ;; 2) AGENT_ST="被其它程序占用" ;; esac
      "$PY" "$PROBE" "http://127.0.0.1:8780/healthz" >/dev/null 2>&1
      case $? in 0) GW_ST="运行中" ;; 2) GW_ST="被其它程序占用" ;; esac
    fi
  fi

  echo "============================================"
  echo "  XLLY 控制台"
  echo "============================================"
  echo "  Python: $PYSHOW"
  echo "  目录:   $(pwd)/"
  echo "--------------------------------------------"
  echo "  服务:   agent(8765) $AGENT_ST | 网关(8780) $GW_ST"
  echo "--------------------------------------------"
  echo "  1) 基础命令行 CLI（零依赖）"
  echo "  2) 全屏 TUI（opencode 式，备用屏幕）"
  echo "  3) Web 工作台（浏览器）        <- 网关 $GW_ST"
  echo "  4) 安装/更新依赖到 U 盘"
  echo "  5) 重启后端服务"
  echo "  6) 跑回归测试"
  echo "  7) 列出所有子脚本"
  echo "  8) 切换模型（云端/本地）"
  echo "  0) 退出"
  echo "--------------------------------------------"
  printf "请选择 [0-8]: "
  read -r choice
  choice="${choice//[[:space:]]/}"    # 去掉管道输入带的 CR/空格再匹配
  case "$choice" in
    1) do_base ; exit $? ;;
    2) do_tui ; exit $? ;;
    3) do_web ; exit $? ;;
    4) do_deps ; exit $? ;;
    5) do_restart ; exit $? ;;
    6) do_test ; exit $? ;;
    7) do_list ;;
    8) do_model ; exit $? ;;
    0|"") exit 0 ;;
    *) echo "无效选择"; exit 1 ;;
  esac
}

# ── 入口分发 ─────────────────────────────────────────
cmd="${1:-}"
[ $# -gt 0 ] && shift || true

case "$cmd" in
  cli)     do_cli "$@" ;;
  # [2026-10-20] CLI 子命令透传：`xlly run -p ...` 不必再写 `cli run ...`。
  # 这里只做转发；子命令的语义/退出码全在 cli/entry.py + cli/run_cmd.py。
  run|sessions|switch|version|help|-h|--help|--version|-V|-p|--prompt)
           do_cli "$cmd" "$@" ;;
  base)    do_base "$@" ;;
  tui)     do_tui "$@" ;;
  web)     do_web "$@" ;;
  deps)    do_deps "$@" ;;
  restart) do_restart "$@" ;;
  test)    do_test "$@" ;;
  model)   do_model "$@" ;;
  list)    do_list ;;
  "")      show_menu ;;
  *)       echo "未知子命令：$cmd"; echo "可用：cli base tui web deps restart test model list run sessions switch version help"; exit 1 ;;
esac
