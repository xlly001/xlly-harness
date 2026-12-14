
import subprocess
import time
import shutil
import json
import os
from .registry import tool


def _safe_cwd():
    r"""当前工作目录：优先 STATE["cwd"]（对话/工作区认定的目录），退化到进程 cwd。

    [2026-10-23 修复] 以前只用 os.getcwd()，那是**进程启动目录**，跟工作区
    cwd 不是一回事：工作区设在别处时（比如 UNC 网络路径 \\tsclient\C），
    自检报出来的「工作目录」和对话实际使用的目录对不上，正是
    「当前对话和工作区路径不符」那个现象。files.py:_workspace() 早就是
    正确写法（优先 STATE），这里对齐。
    """
    try:
        from ..state import STATE
        c = STATE.get("cwd")
        if c:
            return os.path.abspath(c)
    except Exception:
        pass
    try:
        return os.getcwd()
    except Exception:
        return os.path.expanduser("~") + "  [!!] 进程 cwd 已失效（目录被改名或删除），已回退到 HOME"


def _home():
    return os.path.expanduser("~")


def _try(cmd, timeout=5):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           cwd=_home())
        return r.stdout.strip() if r.stdout else ""
    except Exception:
        return ""


def _check_termux_api(cmd, args=None, timeout=15, verify=None):
    """以退出码判断成功/失败。命令无 stdout 不算失败。
    verify: 可选回调，返回 (ok, msg)，用于额外校验（如相机是否真的产出文件）。
    """
    if not shutil.which(cmd):
        return "未安装"
    last_err = ""
    for attempt in range(3):
        try:
            r = subprocess.run([cmd] + (args or []),
                               capture_output=True, text=True, timeout=timeout,
                               stdin=subprocess.DEVNULL, cwd=_home())
            if r.returncode == 0:
                if verify:
                    ok, msg = verify()
                    if not ok:
                        last_err = msg
                        time.sleep(0.8)
                        continue
                tag = "OK"
                if attempt > 0:
                    tag = "OK（重试后正常）"
                return tag
            last_err = f"退出码 {r.returncode}"
            if r.stderr.strip():
                last_err += f"：{r.stderr.strip()[:80]}"
        except subprocess.TimeoutExpired:
            last_err = "超时（冷启动慢，已重试）"
        except Exception as e:
            last_err = f"异常：{e}"
        time.sleep(0.8)
    return last_err


@tool("self_diagnose",
      "全面自检：Python、工具、Termux API 权限、网络、存储。出问题时先用这个。",
      {}, [])
def _diagnose():
    lines = ["## 环境自检报告", ""]

    # 基础环境
    lines.append("### 基础环境")
    lines.append(f"- Python：{_try(['python', '--version']) or '未安装'}")
    lines.append(f"- Node：{_try(['node', '--version']) or '未安装'}")
    lines.append(f"- 内核：{_try(['uname', '-r']) or '未知'}")
    lines.append(f"- 工作目录：{_safe_cwd()}")
    lines.append("")

    # Termux API
    lines.append("### Termux API 状态")
    try:
        from ..utils import os_compat as _osc
        tmpdir = _osc.get_temp_dir()
    except Exception:
        tmpdir = os.environ.get("TMPDIR") or os.path.expanduser("~")
    cam_path = os.path.join(tmpdir, "diag_cam.jpg")

    def _verify_cam():
        try:
            if os.path.exists(cam_path) and os.path.getsize(cam_path) > 1024:
                return True, ""
            return False, "命令成功但未生成有效照片"
        except Exception as e:
            return False, f"校验异常：{e}"

    # 先跑轻量、无副作用的检查
    api_checks = [
        ("termux-battery-status", "电量", [], 15, None),
        ("termux-wifi-connectioninfo", "WiFi", [], 15, None),
        ("termux-notification", "通知", ["--title", "自检", "--content", "test"], 15, None),
        ("termux-clipboard-get", "剪贴板", [], 15, None),
        ("termux-vibrate", "震动", ["-d", "50"], 15, None),
        ("termux-sms-list", "短信", ["-l", "1"], 15, None),
    ]
    # 相机、定位放最后，避免被前面命令的 service 连接干扰
    api_checks += [
        ("termux-camera-photo", "相机", ["-c", "0", cam_path], 25, _verify_cam),
        ("termux-location", "定位", ["-p", "network"], 30, None),
    ]
    for cmd, cn, args, tmo, verify in api_checks:
        status = _check_termux_api(cmd, args, timeout=tmo, verify=verify)
        mark = "OK" if status == "OK" else "!!"
        lines.append(f"- [{mark}] {cn}（{cmd}）：{status}")
    # 清理相机临时文件
    try:
        if os.path.exists(cam_path):
            os.remove(cam_path)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/diagnostics:100")
    lines.append("")

    # 网络
    lines.append("### 网络")
    ping = _try(["ping", "-c", "1", "-W", "3", "1.1.1.1"], timeout=5)
    if "1 received" in ping or "1 packets received" in ping:
        lines.append("- 外网：可通")
    else:
        lines.append("- 外网：不通或超时")
    lines.append("")

    # 存储
    lines.append("### 存储")
    df = _try(["df", "-h", "/data"])
    if df:
        for l in df.splitlines()[-2:]:
            lines.append(f"- {l}")
    lines.append("")

    # 结论
    bad = [l for l in lines if "[!!]" in l]
    if bad:
        lines.append(f"### 结论：{len(bad)} 项异常")
        lines.append("")
        lines.append("常见修复：")
        lines.append("1. 打开 Termux:API 应用 → 授予所有权限")
        lines.append("2. 在系统设置 → 应用 → Termux:API → 电池优化 → 无限制")
        lines.append("3. 重新运行：`pkg install -y termux-api`")
    else:
        lines.append("### 结论：全部正常")

    return "\n".join(lines)


@tool("which_tools",
      "列出系统里已安装/未安装的常用命令。", {}, [])
def _which():
    cmds = ["python", "node", "git", "curl", "wget", "jq",
            "ffmpeg", "rg", "fzf", "sqlite3", "tmux",
            "termux-battery-status", "termux-notification",
            "termux-tts-speak", "termux-clipboard-get",
            "termux-wifi-connectioninfo", "termux-location",
            "termux-camera-photo", "termux-sms-list"]
    have = []
    miss = []
    for c in cmds:
        if shutil.which(c):
            have.append(c)
        else:
            miss.append(c)
    return f"已安装：{', '.join(have)}\n未安装：{', '.join(miss) or '（无）'}"
