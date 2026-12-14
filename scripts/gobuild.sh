#!/data/data/com.termux/files/usr/bin/bash
# Go 工具交叉编译脚本：一条命令出齐全部平台。
#
# [2026-10-03 新增] 为什么需要它：
#   xlly 的 U 盘便携版要覆盖 Termux/Linux/macOS/Windows 四个平台。
#   Python 侧靠 runtime/<平台>/ 打包运行时（合计 184MB）才能免环境，
#   而 Go 只需要一个静态二进制（约 2MB/平台），是免环境的最佳载体。
#   但交叉编译有三个坑，每次手敲命令必踩：
#     1) 不加 CGO_ENABLED=0 就是动态链接，拷到别的机器跑不起来。
#        Android 上尤其明显——默认产物会链到 /system/bin/linker64，
#        拿到别的 Linux 上直接报 "no such file or directory"。
#     2) 每个「平台+架构」都要单独编一份，漏一个就在那个平台歇菜。
#     3) 忘了 -trimpath -ldflags="-s -w"，体积能大一倍还带本机路径。
#   本脚本把这三件事固化下来。
#
# 用法：
#   bash scripts/gobuild.sh <源文件.go> [输出目录]
#
# 示例：
#   bash scripts/gobuild.sh tools/go/scan/main.go
#   bash scripts/gobuild.sh ~/tmp/bench/bench_go.go /tmp/gotest
#
# 输出：<输出目录>/<os>-<arch>/<名字>[.exe]
# 默认输出目录：<项目根>/bin/gotools
#
# 只想编当前平台（快）：
#   XLLY_GO_TARGETS="android/arm64" bash scripts/gobuild.sh main.go

set -u
cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"

SRC="${1:-}"
OUT="${2:-$ROOT/bin/gotools}"

if [ -z "$SRC" ]; then
  echo "用法: bash scripts/gobuild.sh <源文件.go> [输出目录]"
  exit 1
fi

if [ ! -f "$SRC" ]; then
  echo "[!!] 源文件不存在: $SRC"
  exit 1
fi

if ! command -v go >/dev/null 2>&1; then
  echo "[!!] 未找到 go 命令，请先安装 Go SDK"
  exit 1
fi

NAME="$(basename "$SRC" .go)"

# 默认目标矩阵（os/arch）。可用 XLLY_GO_TARGETS 覆盖，空格分隔。
if [ -n "${XLLY_GO_TARGETS:-}" ]; then
  TARGETS="$XLLY_GO_TARGETS"
else
  TARGETS="android/arm64 linux/amd64 linux/arm64 darwin/amd64 darwin/arm64 windows/amd64 windows/arm64"
fi

echo "源文件 : $SRC"
echo "输出到 : $OUT"
echo "目标   : $TARGETS"
echo

FAILED=0
DONE=0
for t in $TARGETS; do
  GOOS="${t%%/*}"
  GOARCH="${t##*/}"
  EXT=""
  [ "$GOOS" = "windows" ] && EXT=".exe"

  DEST="$OUT/$GOOS-$GOARCH"
  if ! mkdir -p "$DEST"; then
    echo "[!!] $GOOS/$GOARCH 无法创建目录 $DEST"
    FAILED=$((FAILED + 1))
    continue
  fi

  ERRF=$(mktemp 2>/dev/null || echo "/tmp/gobuild_err.$$")
  if CGO_ENABLED=0 GOOS="$GOOS" GOARCH="$GOARCH" \
     go build -trimpath -ldflags="-s -w" -o "$DEST/$NAME$EXT" "$SRC" 2>"$ERRF"; then
    SZ="$(ls -lh "$DEST/$NAME$EXT" 2>/dev/null | awk '{print $5}')"
    echo "[ok] $GOOS/$GOARCH -> $SZ  $DEST/$NAME$EXT"
    DONE=$((DONE + 1))
  else
    echo "[!!] $GOOS/$GOARCH 编译失败:"
    sed 's/^/       /' "$ERRF" | head -5
    FAILED=$((FAILED + 1))
  fi
  rm -f "$ERRF"
done

echo
if [ "$FAILED" -eq 0 ]; then
  echo "[完成] $DONE 个平台全部编译成功"
else
  echo "[完成] 成功 $DONE 个，失败 $FAILED 个"
fi
exit "$FAILED"
