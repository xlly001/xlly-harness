"""连续语音模式：说一句，agent 答一句，循环。"""

import shutil
import subprocess
import time
from ..ui import C


def _stt(timeout=15):
    if not shutil.which("termux-speech-to-text"):
        return None
    try:
        r = subprocess.run(["termux-speech-to-text"],
                           capture_output=True, text=True, timeout=timeout)
        text = (r.stdout or "").strip()
        return text or None
    except Exception:
        return None


def _tts(text):
    if not shutil.which("termux-tts-speak"):
        return
    try:
        subprocess.run(["termux-tts-speak", text[:300]], check=False, timeout=20)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/voice_loop:25")


def _vibrate(ms=80):
    if shutil.which("termux-vibrate"):
        try:
            subprocess.run(["termux-vibrate", "-d", str(ms)],
                           check=False, timeout=3)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/voice_loop:34")


def _rlw(s):
    """[2026-09-29] readline 提示符 ANSI 包裹：不包裹会算错宽度导致重绘覆盖。"""
    import re as _re
    return _re.sub(r"\x1b\[[0-9;]*m",
                   lambda m: chr(1) + m.group(0) + chr(2), s)


def voice_session(app, cfg, history):
    """进入语音循环。返回 'back'/'quit'。"""
    from ..agent.loop import run_agent
    from ..storage import sessions

    print()
    print(f"{C.MAGENTA}── 语音模式 ──{C.RESET}")
    print(f"{C.DIM}说 '退出' 或 Ctrl+C 结束{C.RESET}\n")

    while True:
        print(f"{C.YELLOW}🎤 请说话…{C.RESET}", flush=True)
        _vibrate(50)
        text = _stt()
        if not text:
            print(f"{C.DIM}(没听清){C.RESET}")
            time.sleep(0.5)
            continue

        print(f"{C.CYAN}你说：{text}{C.RESET}")

        if text in ("退出", "结束", "再见", "拜拜"):
            print(f"{C.MAGENTA}退出语音模式{C.RESET}")
            _tts("再见")
            return "back"

        try:
            result = run_agent(text, history)
        except KeyboardInterrupt:
            print(f"\n{C.YELLOW}已中断{C.RESET}")
            continue
        except Exception as e:
            result = f"[错误] {e}"

        # 结果去掉换行，TTS 更适合
        speak = (result or "").replace("\n", "，")[:300]
        _tts(speak)
        sessions.save(history)

        try:
            ans = input(_rlw(f"{C.DIM}[回车继续说话，q 退出语音模式]{C.RESET} ")).strip().lower()
            if ans == "q":
                return "back"
        except (EOFError, KeyboardInterrupt):
            print()
            return "back"
