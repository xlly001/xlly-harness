#!/data/data/com.termux/files/usr/bin/bash
# 启动一个「完全隔离」的 xlly 实例。
#
# 背景：默认所有终端共用 ~/.xlly_harness（同一份 config.toml / sessions /
# memory.db），而 hotload 会盯 config.toml 的 mtime——一个终端改了配置，
# 另一个立刻跟着变。想要「一个终端跑一套配置」，就得让数据目录和端口
# 都分开：一个实例 = 一套 XLLY_DATA + 一个 XLLY_PORT。
#
# 用法：
#   bash scripts/xlly_instance.sh <名字> [端口]
#   bash scripts/xlly_instance.sh work 8766     # 独立实例，数据在 ~/.xlly_harness-work
#   bash scripts/xlly_instance.sh              # 列出所有实例
#
# 首次运行会自动建目录并从主实例拷一份配置模板（含 API key），
# 之后两边完全独立——改任一边的配置都不影响另一边。

set -u

list_instances() {
    echo "已存在的实例（数据目录）："
    for d in "$HOME"/.xlly_harness*; do
        [ -d "$d" ] || continue
        case "$d" in
            *.bak*|*backup*) continue ;;
        esac
        name="$(basename "$d")"
        conf="无配置"
        [ -f "$d/config.toml" ] && conf="有配置"
        port="-"
        [ -f "$d/instance.port" ] && port="$(cat "$d/instance.port")"
        printf "  %-28s %-8s 端口 %s\n" "$name" "$conf" "$port"
    done
    echo
    echo "启动新实例：bash scripts/xlly_instance.sh <名字> [端口]"
}

if [ $# -eq 0 ]; then
    list_instances
    exit 0
fi

NAME="$1"
PORT="${2:-}"
BASE="$HOME/.xlly_harness"
DATA="$HOME/.xlly_harness-$NAME"

# 端口不指定就自动挑一个空的（从 8766 往上找）
if [ -z "$PORT" ]; then
    PORT=8766
    while [ "$PORT" -lt 8800 ]; do
        if ! (echo > /dev/tcp/127.0.0.1/"$PORT") 2>/dev/null; then
            break
        fi
        PORT=$((PORT + 1))
    done
fi

mkdir -p "$DATA/logs" "$DATA/sessions" "$DATA/jobs" "$DATA/plugins"
echo "$PORT" > "$DATA/instance.port"
echo "[实例] 名字=$NAME  数据=$DATA  端口=$PORT"

# 首次运行：拷配置模板（不含 sessions/memory，那些要各跑各的）
if [ ! -f "$DATA/config.toml" ] && [ -f "$BASE/config.toml" ]; then
    cp "$BASE/config.toml" "$DATA/config.toml"
    echo "[实例] 已从主实例复制 config.toml 模板"
fi
if [ ! -f "$DATA/secrets.toml" ] && [ -f "$BASE/secrets.toml" ]; then
    cp "$BASE/secrets.toml" "$DATA/secrets.toml"
    chmod 600 "$DATA/secrets.toml"
    echo "[实例] 已复制 secrets.toml（含 API key）"
fi

export XLLY_DATA="$DATA"
export XLLY_PORT="$PORT"
export XLLY_SERVER="http://127.0.0.1:$PORT"

# 服务端：没起就脱组拉起一个属于本实例的
if ! curl -s -m 2 "$XLLY_SERVER/v1/status" >/dev/null 2>&1; then
    echo "[实例] 拉起服务端…"
    setsid nohup python -u -m xlly_harness.server.app \
        >> "$DATA/logs/server.log" 2>&1 < /dev/null &
    disown
    for _ in $(seq 1 20); do
        sleep 0.5
        if curl -s -m 2 "$XLLY_SERVER/v1/status" >/dev/null 2>&1; then
            echo "[实例] 服务端就绪 $XLLY_SERVER"
            break
        fi
    done
else
    echo "[实例] 服务端已在跑 $XLLY_SERVER"
fi

# 客户端：接本实例的服务端
echo "[实例] 进入 TUI（Ctrl+C 退出，服务端继续在后台）"
exec xlly
