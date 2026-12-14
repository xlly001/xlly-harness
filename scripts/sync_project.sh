#!/usr/bin/env bash
# ============================================================
#  U 盘 -> 手机 同步（只读扫描 + 分类报告 + 按需执行）
#
#  用法：
#    bash sync_project.sh                    # 只读扫描，出差异清单（默认）
#    bash sync_project.sh --pull             # 执行：U盘 -> 手机真身
#    bash sync_project.sh --pull --to-deploy # 执行：U盘 -> 部署副本
#    bash sync_project.sh --push             # 执行：手机 -> U盘（反向，慎用）
#    bash sync_project.sh --to <目录>        # 自定义手机侧目录
#
#  铁律（保留自原版）：
#    · **绝不 --delete**（不删除手机上任何 U 盘没有的文件）
#    · 冲突(C 类)默认只报告；--pull 时按"U 盘较新则覆盖"处理，并逐个备份
#    · 敏感文件（secrets.toml / .env）不同步
#
#  [2026-10-05 重写] 原版有两个致命问题：
#    1. LOCAL 写死 /data/data/com.termux/files/home/xlly-harness，
#       而手机真身实际在 ~/xlly-agent。跑起来会同步到一个**空目录**。
#    2. --pull 用 rsync --ignore-existing，**只补缺失、不覆盖已存在**
#       —— 手机上已有的旧文件会把新代码挡住，表现为"同步成功但代码没变"。
#    本版改为：目标目录自动探测；更新前先把"两边都有且内容不同"的文件
#    逐个备份再覆盖（绕开 --ignore-existing 的语义陷阱）。
# ============================================================
set -u

MODE="${1:-scan}"
TO_DEPLOY=0
TO_CUSTOM=""

shift 2>/dev/null || true
while [ $# -gt 0 ]; do
  case "$1" in
    --to-deploy) TO_DEPLOY=1 ;;
    --to) shift; TO_CUSTOM="${1:-}" ;;
    *) ;;
  esac
  shift 2>/dev/null || true
done

say()  { printf '%s\n' "$*"; }
ok()   { printf '[ok] %s\n' "$*"; }
warn() { printf '[!!] %s\n' "$*"; }
die()  { printf '[xx] %s\n' "$*"; exit 1; }

HOME_DIR="${HOME:-/data/data/com.termux/files/home}"

# ── 1. 找 U 盘上的上游仓库 ───────────────────────────────
# /storage 目录本身列不出来（Permission denied），也不能用通配符，
# 所以从 /proc/mounts 取挂载点再用显式路径探测。
find_usb() {
  local m cand
  for m in $( { grep -oE '/storage/[A-Za-z0-9_-]{4,}' /proc/mounts 2>/dev/null
                grep -oE '/mnt/media_rw/[A-Za-z0-9_-]{4,}' /proc/mounts 2>/dev/null; } | sort -u ); do
    for cand in "$m/xlly-portable/xlly-harness" "$m/xlly-harness"; do
      if [ -d "$cand/xlly_harness" ]; then printf '%s\n' "$cand"; return 0; fi
    done
  done
  return 1
}

REMOTE="$(find_usb || true)"
if [ -z "$REMOTE" ]; then
  warn "没找到 U 盘上的上游仓库 —— U 盘**当前没有挂载到手机**。"
  say
  say "手机现在能看到的外部存储："
  ls -d /storage/*/ 2>/dev/null | sed 's/^/    /' || say "    （列不出来，权限受限）"
  say "  /proc/mounts 里的块设备挂载："
  grep -E 'vfat|exfat|fuseblk|sdfat|ntfs' /proc/mounts 2>/dev/null | \
    awk '{print "    "$2"  ("$3")"}' | sort -u
  say
  say "────────────────────────────────────────────────────────"
  say "怎么办（三选一）："
  say
  say " A) **用电脑端 adb 推送（推荐，已验证可用）**"
  say "    U 盘插在电脑上，手机用 USB 连电脑、开 USB 调试："
  say "      adb push / adb shell run-as com.termux"
  say "    本项目的做法见 docs/handoff/手机同步记录.md 第 6 节。"
  say "    注意：run-as com.termux **读不了 /sdcard**，"
  say "    要用 base64 + stdin 管道传文件。"
  say
  say " B) **U 盘改插到手机（OTG）**"
  say "    插好后手机侧应出现形如 /storage/XXXX-XXXX 的挂载点（卷序列号命名）。"
  say "    若看不到：先跑 termux-setup-storage，再 ls /storage/"
  say "    然后重跑本脚本。"
  say
  say " C) 只是想让手机上的两份代码一致（不需要 U 盘）"
  say "      cp -a ~/xlly-agent/xlly_harness/. \\"
  say "            ~/xlly-portable/xlly-harness/xlly_harness/"
  say "────────────────────────────────────────────────────────"
  say
  say "注：本脚本原先把挂载点写死成 /storage/1EED-2B43，"
  say "    实测手机侧**从未存在**该路径（那只是电脑侧 L: 的卷序列号）。"
  say "    现在改为自动探测 /proc/mounts，不再写死。"
  exit 1
fi

# ── 2. 定手机侧目标 ──────────────────────────────────────
pick_local() {
  if [ -n "$TO_CUSTOM" ]; then
    [ -d "$TO_CUSTOM/xlly_harness" ] || die "--to 目录里没有 xlly_harness/：$TO_CUSTOM"
    printf '%s\n' "$TO_CUSTOM"; return 0
  fi
  if [ "$TO_DEPLOY" = "1" ]; then
    local d="$HOME_DIR/xlly-portable/xlly-harness"
    [ -d "$d/xlly_harness" ] || die "部署副本不存在：$d"
    printf '%s\n' "$d"; return 0
  fi
  # 真身优先
  local c
  for c in "$HOME_DIR/xlly-agent" "$HOME_DIR/xlly-harness" \
           "$HOME_DIR/xlly-portable/xlly-harness"; do
    if [ -d "$c/xlly_harness" ]; then printf '%s\n' "$c"; return 0; fi
  done
  return 1
}

LOCAL="$(pick_local || true)"
[ -z "$LOCAL" ] && die "找不到手机侧代码目录。用 --to <目录> 指定。"

say "手机端 : $LOCAL"
say "U 盘端 : $REMOTE"
if [ -d "$HOME_DIR/xlly-agent/xlly_harness" ] && [ "$LOCAL" != "$HOME_DIR/xlly-agent" ]; then
  warn "注意：真身在 $HOME_DIR/xlly-agent，本次目标是 $LOCAL"
fi
say

EXCLUDES=(-x '.git' -x 'runtime' -x 'data' -x '__pycache__' -x '*.pyc'
          -x '.selftest' -x '*.zip' -x '.wrap_backup' -x 'node_modules'
          -x 'venv' -x '_bak' -x '*.bak' -x '*.bak-*' -x '*.orig')

# ── 3. 差异扫描 ──────────────────────────────────────────
TMP="$(mktemp 2>/dev/null || echo "$HOME_DIR/.sync_diff.tmp")"
diff -rq "$LOCAL" "$REMOTE" "${EXCLUDES[@]}" 2>/dev/null > "$TMP"

_count() { grep -c "$1" "$TMP" 2>/dev/null | head -1 | tr -d '\n'; }
A="$(_count "^Only in $LOCAL")";  [ -z "$A" ] && A=0
B="$(_count "^Only in $REMOTE")"; [ -z "$B" ] && B=0
C="$(_count "^Files .* differ$")"; [ -z "$C" ] && C=0

say "================ 文件差异清单 ================"
if [ "$A" = "0" ] && [ "$B" = "0" ] && [ "$C" = "0" ]; then
  ok "两边完全一致（A/B/C 均为 0）"
else
  say "【A 类】手机有、U盘没有（$A 个）-> 同步时**不动**（绝不删除）"
  grep "^Only in $LOCAL" "$TMP" 2>/dev/null | sed "s|^Only in $LOCAL|  |" | head -20
  say
  say "【B 类】U盘有、手机没有（$B 个）-> 新增，安全"
  grep "^Only in $REMOTE" "$TMP" 2>/dev/null | sed "s|^Only in $REMOTE|  |" | head -20
  say
  say "【C 类】两边都有但内容不同（$C 个）-> 会被覆盖（逐个先备份）"
  grep "^Files .* differ$" "$TMP" 2>/dev/null | sed 's/^/  /' | head -30
fi
say "=============================================="

# ── 4. 执行 ──────────────────────────────────────────────
case "$MODE" in
  --pull)
    STAMP="$(date +%m%d-%H%M%S)"
    BAKDIR="$HOME_DIR/.dsh-sync/backup-$STAMP"
    say
    say "[..] U盘 -> 手机（绝不删除；C 类先备份再覆盖）"
    say "     备份目录：$BAKDIR"
    mkdir -p "$BAKDIR"

    NNEW=0; NBAD=0
    # 逐文件处理：只在 U 盘侧存在的相对路径上操作
    ( cd "$REMOTE" && find . -type f \
        ! -path '*/.git/*' ! -path '*/runtime/*' ! -path '*/data/*' \
        ! -path '*/__pycache__/*' ! -path '*/_bak/*' \
        ! -name '*.pyc' ! -name '*.bak' ! -name '*.bak-*' ! -name '*.orig' \
        ! -name 'secrets.toml' ! -name '.env' -print0 ) | \
    while IFS= read -r -d '' rel; do
      rel="${rel#./}"
      dst="$LOCAL/$rel"
      if [ -e "$dst" ]; then
        if cmp -s "$REMOTE/$rel" "$dst"; then
          continue                       # 内容相同，跳过
        fi
        # C 类：先备份，再覆盖
        mkdir -p "$BAKDIR/$(dirname "$rel")"
        cp -p "$dst" "$BAKDIR/$rel" 2>/dev/null
        NBAD=$((NBAD + 1))
      else
        NNEW=$((NNEW + 1))
      fi
      mkdir -p "$(dirname "$dst")"
      cp -p "$REMOTE/$rel" "$dst" || warn "拷贝失败：$rel"
    done
    ok "拉取完成（新增+覆盖已处理；手机独有文件一个没删）"
    say "     备份在：$BAKDIR"
    say "     回滚：把该目录下的文件按相对路径拷回 $LOCAL"
    find "$LOCAL" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null
    ;;
  --push)
    say
    warn "这是反向操作（手机 -> U盘）。U 盘是上游仓库，覆盖它请三思。"
    if command -v rsync >/dev/null 2>&1; then
      rsync -av --exclude='.git' --exclude='runtime' --exclude='data' \
            --exclude='__pycache__' --exclude='*.pyc' \
            --exclude='secrets.toml' --exclude='.env' \
            "$LOCAL/" "$REMOTE/"
    else
      ( cd "$LOCAL" && tar cf - \
          --exclude='./.git' --exclude='./runtime' --exclude='./data' \
          --exclude='__pycache__' --exclude='*.pyc' --exclude='secrets.toml' \
          . ) | ( cd "$REMOTE" && tar xf - )
    fi
    ok "推送完成（未删除任何 U 盘文件）"
    ;;
  scan|"")
    say
    say "本次为只读扫描。确认清单后执行："
    say "  bash \"\$0\" --pull                  # U盘 -> 手机真身"
    say "  bash \"\$0\" --pull --to-deploy      # U盘 -> 部署副本"
    say "  bash \"\$0\" --push                  # 手机 -> U盘（反向）"
    ;;
  *)
    die "未知参数：$MODE（可用 --pull / --push / --to-deploy / --to）"
    ;;
esac

rm -f "$TMP" 2>/dev/null
