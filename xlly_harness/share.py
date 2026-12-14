"""系统分享接收：把外部 App 分享过来的文本/链接交给 XLLY。

补回 0.16.0 打包时丢失的入口（xlly-share）。原实现未随源码包分发，
pyproject.toml 中对应入口被注释；本次按现有 client SDK 重新实现。

用法（Android 分享菜单选中、或手动调用）：
    xlly-share "https://example.com/article"   # 直接传分享内容
    xlly-share                                 # 无参数时读剪贴板

行为：
    1. 后端在运行 -> 直接发给 agent，可选等待并通知结果；
    2. 后端不在   -> 落到 share_inbox.jsonl，待后端启动后由 agent 处理；
    3. 结果通过 termux-notification 提示（装了 Termux:API 才通知）。

退出码：0 成功投递；3 后端未运行（已暂存）；4 失败
"""
import json
import os
import subprocess
import sys
from datetime import datetime
from .quiet import note as _qnote


def _inbox_path():
    try:
        from . import config
        root = config.ROOT_DIR
    except Exception:
        root = os.path.expanduser("~/.xlly_harness")
    return os.path.join(root, "share_inbox.jsonl")


def _clipboard_text():
    """读系统剪贴板（需要 Termux:API）。读不到返回空串。"""
    try:
        r = subprocess.run(["termux-clipboard-get"],
                           capture_output=True, text=True, timeout=5)
        return (r.stdout or "").strip()
    except Exception as _e:
        _qnote(_e, "share:clipboard")
        return ""


def _notify(title, content):
    """发系统通知（失败静默）。"""
    try:
        subprocess.run(["termux-notification",
                        "--title", title, "--content", content[:400]],
                       capture_output=True, timeout=5)
    except Exception:
        _qnote(sys.exc_info()[1], "share:51")
        pass


def _stash(text):
    """后端不在运行时暂存，返回暂存路径。"""
    p = _inbox_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    rec = {"time": datetime.now().isoformat(), "text": text}
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return p


def _take_stash():
    """取出暂存内容（清空文件）。供后端启动时调用。"""
    p = _inbox_path()
    if not os.path.exists(p):
        return []
    out = []
    try:
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        os.remove(p)
    except Exception:
        return []
    return out


def handle_shared(*args, wait=True, timeout=300):
    """xlly-share 入口：把分享内容交给 agent。

    args 为分享内容（可多段，拼接）；为空时读剪贴板。
    wait=True 时等待 agent 回复并通知；False 只投递。
    """
    text = " ".join(str(a) for a in args).strip() if args else ""
    if not text:
        text = _clipboard_text()
    if not text:
        print("没有收到分享内容（参数为空且剪贴板不可读）。", file=sys.stderr)
        return 4

    from .client.api import XllyClient, is_server_running
    if not is_server_running():
        p = _stash(text)
        print(f"后端未运行，已暂存：{p}")
        _notify("XLLY 分享已暂存", "后端启动后处理：" + text[:100])
        return 3

    c = XllyClient()
    prompt = text if text.startswith("/") else "分享内容：" + text
    r = c.chat(prompt)
    if not isinstance(r, dict) or r.get("error"):
        print(f"投递失败：{(r or {}).get('error', '未知错误')}", file=sys.stderr)
        return 4
    turn_id = r.get("turn_id") or r.get("id") or ""

    if not wait or not turn_id:
        print("已投递给 XLLY")
        return 0

    buf = []
    try:
        for event, data in c.stream(turn_id, timeout=timeout):
            data = data if isinstance(data, dict) else {}
            if event == "content":
                buf.append(data.get("text", ""))
            elif event == "end":
                break
    except KeyboardInterrupt:
        pass
    reply = "".join(buf).strip()
    if reply:
        print(reply)
        _notify("XLLY 回复", reply[:200])
    return 0


def main(argv=None):
    return handle_shared(*(argv if argv is not None else sys.argv[1:]))


if __name__ == "__main__":
    sys.exit(main())
