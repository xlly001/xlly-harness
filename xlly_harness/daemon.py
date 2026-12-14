"""命令行发送：把一条消息投给运行中的 XLLY 后端，并打印回复。

补回 0.16.0 打包时丢失的入口（xlly-send）。原实现随包分发时缺失，
pyproject.toml 中对应入口被注释；本次按现有 client SDK 重新实现。

用法：
    xlly-send "帮我看看电量"          # 发送并等待回复（默认）
    xlly-send --no-wait "记一下"      # 只投递，不等待回复
    xlly-send --session work "继续"   # 指定会话
    echo "你好" | xlly-send           # 从标准输入读文本

退出码：
    0 成功；2 参数错误；3 后端未运行；4 执行失败
"""
import argparse
import sys


def _read_text(args_text):
    """取要发送的文本：优先命令行参数，其次标准输入。"""
    if args_text:
        return " ".join(args_text).strip()
    if not sys.stdin.isatty():
        return sys.stdin.read().strip()
    return ""


def cli_send(argv=None):
    """xlly-send 入口。"""
    parser = argparse.ArgumentParser(
        prog="xlly-send",
        description="向运行中的 XLLY 后端发送一条消息")
    parser.add_argument("text", nargs="*", help="消息内容（缺省读标准输入）")
    parser.add_argument("--session", "-s", default="",
                        help="目标会话名（默认当前会话）")
    parser.add_argument("--no-wait", action="store_true",
                        help="只投递，不等待回复")
    parser.add_argument("--timeout", type=float, default=600,
                        help="等待回复的最长秒数（默认 600）")
    ns = parser.parse_args(argv)

    text = _read_text(ns.text)
    if not text:
        print("用法：xlly-send \"消息内容\"（或通过管道传入）", file=sys.stderr)
        return 2

    from .client.api import XllyClient, is_server_running
    if not is_server_running():
        print("后端未运行：先启动 xlly（或 xlly-server）再发送。", file=sys.stderr)
        return 3

    c = XllyClient()
    r = c.chat(text, session=ns.session or None)
    if not isinstance(r, dict) or r.get("error"):
        print(f"发送失败：{(r or {}).get('error', '未知错误')}", file=sys.stderr)
        return 4
    turn_id = r.get("turn_id") or r.get("id") or ""
    if not turn_id:
        # 后端可能同步返回了回复
        reply = r.get("reply") or r.get("text") or ""
        if reply:
            print(reply)
        return 0
    if ns.no_wait:
        print(f"已投递（turn {turn_id}）")
        return 0

    # 流式轮询并打印正文
    out_buf = []
    status = 0
    try:
        for event, data in c.stream(turn_id, timeout=ns.timeout):
            data = data if isinstance(data, dict) else {}
            if event == "content":
                chunk = data.get("text", "")
                sys.stdout.write(chunk)
                sys.stdout.flush()
                out_buf.append(chunk)
            elif event == "error":
                print(f"\n[错误] {data.get('error', '')}", file=sys.stderr)
                status = 4
            elif event == "end":
                st = data.get("status", "")
                if st and st not in ("done", "ok"):
                    status = 4
    except KeyboardInterrupt:
        print("\n已中断（回复可能未完成）", file=sys.stderr)
        return 4
    if out_buf and not str("".join(out_buf)).endswith("\n"):
        print()
    return status


def main(argv=None):
    return cli_send(argv)


if __name__ == "__main__":
    sys.exit(cli_send())
