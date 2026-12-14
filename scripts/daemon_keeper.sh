#!/data/data/com.termux/files/usr/bin/bash
# xlly 守护进程「常驻点火器」。
#
# [2026-10-02 新增] 为什么需要它：
#   ~/.termux/boot/start-xlly.sh 是「一次性点火」——开机启动一次就退出了。
#   xlly-daemon 一旦挂掉（被 pkill 连带、被 fuser 误杀、被 Android doze
#   回收），就再也没有任何人管它，通知栏那条会变成一具尸体。
#   本脚本常驻轮询：进程不在 / 心跳过期，就重新拉起。
#
# 判活两条标准（AND）：
#   1) 进程在（pgrep -f xlly-daemon）
#   2) 心跳新鲜（~/.xlly_harness/daemon.heartbeat 的 mtime 在阈值内）
# 只看进程会漏掉「进程还在但卡死」的情况，所以心跳是必要的第二条。
#
# 用法：setsid nohup bash scripts/daemon_keeper.sh >/dev/null 2>&1 < /dev/null &

set -u

INTERVAL="${XLLY_KEEPER_INTERVAL:-10}"       # 轮询间隔（秒）
STALE="${XLLY_KEEPER_STALE:-90}"             # 心跳多久算过期（秒）
# [2026-10-05 新增] 刚拉起 daemon 后的宽限期（秒）。
# 为什么需要：daemon 从进程启动到写第一次心跳之间要跑
#   prune_backups -> _start_server+sleep(3) -> _start_perc -> 通知 x2
# 实测（手机）这段约 145 秒，而 STALE 只有 90 秒 —— keeper 会在 daemon
# 还没写出心跳时就判它"疑似卡死"，pkill 掉再拉一个新的；新的同样来不及，
# 形成死循环（daemon.log 里「守护进程退出」累计 857 次，日志涨到 320KB）。
# daemon 侧已改为进程一起来就先落一次心跳（boot/daemon.py）；
# 这条宽限是第二道保险，防"启动那一刻"的竞态。
GRACE="${XLLY_KEEPER_GRACE:-200}"

# [2026-10-02 W1 fix] 目录必须与 agent 本体一致，否则便携模式下必定错位：
#   daemon 把心跳写在 config.ROOT_DIR（= XLLY_DATA 优先），
#   而本脚本原来写死 $HOME/.xlly_harness —— 便携盘上两者不是同一个目录，
#   表现是「心跳文件不存在」恒成立，keeper 每 10 秒无脑重启一次 daemon。
DATA="${XLLY_DATA:-$HOME/.xlly_harness}"
# 代码目录：XLLY_AGENT_DIR > XLLY_ROOT/xlly-agent > XLLY_ROOT/xlly-harness
#          > $HOME/xlly-agent > $HOME/xlly-harness
# [2026-10-04 fix] 目录从 xlly-harness 改名成 xlly-agent 时，漏改了这里的回退
# 分支。后果是 keeper 每次启动都因为「找不到项目目录」立即退出，守护形同虚设
# —— 而它的职责恰恰是「daemon 挂了要重新拉起来」。
# 证据：~/.xlly_harness/logs/keeper.log 连续三条都是同一句
#   "找不到项目目录（/data/data/com.termux/files/home/xlly-harness），退出"
#   （2026-10-03 14:04:22、14:04:38、2026-10-04 12:39:39 各一次）
# 现在先认新名 xlly-agent，认不到再回退旧名，两边目录都能跑。
#
# [2026-10-05 再加固] 实测：从非交互上下文（如 run-as / 某些启动器）拉起
# 本脚本时，$HOME 可能是 **/data/user/0/com.termux** 而不是
# /data/data/com.termux/files/home —— 于是上面所有 `$HOME/...` 分支全不成立，
# keeper 打印「找不到项目目录（/data/user/0/com.termux/xlly-harness），退出」
# 后**静默退出**，守护形同虚设。
# 现在最后再兜一层：显式探测 Termux 的两个已知家目录。
if [ -n "${XLLY_AGENT_DIR:-}" ]; then
    AGENT="$XLLY_AGENT_DIR"
elif [ -n "${XLLY_ROOT:-}" ] && [ -d "$XLLY_ROOT/xlly-agent" ]; then
    AGENT="$XLLY_ROOT/xlly-agent"
elif [ -n "${XLLY_ROOT:-}" ] && [ -d "$XLLY_ROOT/xlly-harness" ]; then
    AGENT="$XLLY_ROOT/xlly-harness"
elif [ -d "$HOME/xlly-agent" ]; then
    AGENT="$HOME/xlly-agent"
elif [ -d "$HOME/xlly-harness" ]; then
    AGENT="$HOME/xlly-harness"
else
    # 兜底：显式探测已知位置（$HOME 不可信时用）
    for _c in /data/data/com.termux/files/home/xlly-agent \
              /data/data/com.termux/files/home/xlly-harness \
              /data/user/0/com.termux/files/home/xlly-agent \
              "$(dirname "$0")/.."; do
        if [ -d "$_c/xlly_harness" ]; then AGENT="$_c"; break; fi
    done
    [ -n "${AGENT:-}" ] || AGENT="$HOME/xlly-harness"
fi

HB="$DATA/daemon.heartbeat"
LOG="$DATA/logs/keeper.log"

mkdir -p "$DATA/logs"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }

# 自己别被重复拉起：用 pidfile + kill -0 判活。
# [2026-10-02 fix] 原来用 `pgrep -f daemon_keeper.sh` 判重，结果匹配到了
# 「启动它的那条命令行」（sh -c ... setsid nohup bash scripts/daemon_keeper.sh），
# keeper 一启动就以为自己已经在跑，直接 exit 0。改用记录 PID 的方式，
# 启动器的 PID 永远不会被记进去。
LOCK="$DATA/keeper.lock"
if [ -f "$LOCK" ]; then
    old="$(cat "$LOCK" 2>/dev/null)"
    if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
        log "已有 keeper 在跑 pid=$old，本次退出"
        exit 0
    fi
    log "发现陈旧锁（pid=$old 已不在），接管"
fi
echo $$ > "$LOCK"
trap 'rm -f "$LOCK"' EXIT
# [2026-10-02 fix] INT/TERM 必须真正退出：原来的 EXIT INT TERM 单条 trap
# 收到 TERM 只删 lock 不退出，keeper 停不掉，还会删掉判重锁导致多开。
trap 'exit 0' INT TERM

log "keeper 启动 pid=$$ interval=${INTERVAL}s stale=${STALE}s"
# 唤醒锁：keeper 本身也要活下来，否则没人守 daemon
termux-wake-lock 2>/dev/null

cd "$AGENT" || { log "找不到项目目录（$AGENT），退出"; exit 1; }
export XLLY_DATA="$DATA"
export PYTHONPATH="$AGENT:${PYTHONPATH:-}"

# 上次拉起 daemon 的时刻（0 = 本次进程内还没拉过）。
# 用于宽限期判断，见下面 STALE 分支。
LAST_START=0

while true; do
    need_start=0
    reason=""

    if ! pgrep -f "bin/xlly-daemon|-m xlly_harness[.]boot[.]daemon" >/dev/null 2>&1; then
        need_start=1
        reason="进程不存在"
    else
        # 进程在，看心跳是否新鲜
        now=$(date +%s)
        # 刚拉起不久？给 daemon 时间写第一次心跳（它启动要 ~145 秒）
        in_grace=0
        if [ "$LAST_START" -gt 0 ]; then
            since_start=$((now - LAST_START))
            if [ "$since_start" -lt "$GRACE" ]; then
                in_grace=1
            fi
        fi

        if [ -f "$HB" ]; then
            mtime=$(stat -c %Y "$HB" 2>/dev/null || echo 0)
            age=$((now - mtime))
            if [ "$age" -gt "$STALE" ] && [ "$in_grace" = "0" ]; then
                need_start=1
                reason="心跳过期 ${age}s > ${STALE}s（疑似卡死）"
            fi
        else
            # 心跳文件不存在：宽限期内先等它写，别急着杀
            if [ "$in_grace" = "0" ]; then
                need_start=1
                reason="心跳文件不存在"
            fi
        fi
    fi

    if [ "$need_start" = "1" ]; then
        log "拉起 daemon：$reason"
        # 卡死的情况先清掉残骸，避免叠进程
        pkill -f "xlly-daemon" 2>/dev/null
        sleep 1
        # 优先用 pip 安装的 console script；没装（便携场景常见）时退回
        # `python -m xlly_harness.boot.daemon`——cwd 与 PYTHONPATH 上面已设好。
        # [2026-10-02 W1] 原实现只有 command -v，未 pip install 的盘上
        # 会一直打印「找不到 xlly-daemon 命令」，通知栏永远拉不起来。
        DAEMON="$(command -v xlly-daemon)"
        if [ -z "$DAEMON" ]; then
            setsid nohup python -u -m xlly_harness.boot.daemon \
                >> "$DATA/logs/daemon.log" 2>&1 < /dev/null &
            disown
            log "已拉起 pid=$!（python -m xlly_harness.boot.daemon）"
        else
            setsid nohup python -u "$DAEMON" \
                >> "$DATA/logs/daemon.log" 2>&1 < /dev/null &
            disown
            log "已拉起 pid=$!"
        fi
        # [2026-10-05] 记下本次拉起时刻，后面 GRACE 秒内不再因"心跳旧"杀它。
        LAST_START=$(date +%s)
    fi

    sleep "$INTERVAL"
done
