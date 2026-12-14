"""Windows 媒体控制：播放 / 暂停 / 上一首 / 下一首 / 音量。

[2026-10-02 新增 · 补日常配套] 手机侧有 media_control（控制正在播的音乐），
Windows 侧此前只能用 win_vol 调音量，没法控制播放。

实现方式：发系统媒体键（VK_MEDIA_*）。这是 Windows 上最通用的一招——
任何尊重系统媒体键的播放器（Spotify、网易云、QQ音乐、浏览器里的视频）
都会响应，不需要去适配每家播放器的私有接口。

代价：拿不到「当前在播什么」。要读曲目名得走 WinRT 的
GlobalSystemMediaTransportControls，那需要额外装配，暂不做。
"""
from __future__ import annotations

import os

from .registry import tool
from .win_common import ps

IS_WIN = os.name == "nt"

# 媒体键虚拟码
_VK = {
    "next": 176,        # VK_MEDIA_NEXT_TRACK
    "prev": 177,        # VK_MEDIA_PREV_TRACK
    "stop": 178,        # VK_MEDIA_STOP
    "toggle": 179,      # VK_MEDIA_PLAY_PAUSE
    "mute": 173,        # VK_VOLUME_MUTE
    "vol_up": 175,      # VK_VOLUME_UP
    "vol_down": 174,    # VK_VOLUME_DOWN
}


@tool("win_media",
      "控制 Windows 上正在播放的媒体：action=play/pause/toggle 播放或暂停，"
      "next/prev 切歌，stop 停止，mute 静音，vol_up/vol_down 调音量。"
      "发的是系统媒体键，任何尊重它的播放器都响应。",
      {"action": {"type": "string"}, "times": {"type": "integer"}})
def win_media(action="toggle", times=1):
    if not IS_WIN:
        return "[错误] 这是 Windows 专用工具，当前系统是 %s" % os.sys.platform
    a = (action or "toggle").strip().lower()
    key = {"play": "toggle", "pause": "toggle", "resume": "toggle",
           "next": "next", "prev": "prev", "previous": "prev",
           "stop": "stop", "mute": "mute",
           "vol_up": "vol_up", "up": "vol_up",
           "vol_down": "vol_down", "down": "vol_down"}.get(a)
    if key is None:
        return ("[错误] 未知 action：%s\n"
                "可用：play/pause/toggle/next/prev/stop/mute/vol_up/vol_down" % action)
    n = max(1, min(int(times or 1), 30))
    code = _VK[key]
    script = ("$w = New-Object -ComObject WScript.Shell;"
              "1..%d | ForEach-Object { $w.SendKeys([char]%d); "
              "Start-Sleep -Milliseconds 60 };" % (n, code))
    rc, out = ps(script, timeout=30)
    labels = {"toggle": "播放/暂停", "next": "下一首", "prev": "上一首",
              "stop": "停止", "mute": "静音切换",
              "vol_up": "音量+", "vol_down": "音量-"}
    return "[ok] 已发送：%s%s" % (labels.get(key, key), (" x%d" % n) if n > 1 else "") \
        if rc == 0 else out


# [2026-10-02] 文件分享（win_share_file）已挪到 win_file.py——
# 本模块只负责「媒体控制」，文件名与职责要对得上。

