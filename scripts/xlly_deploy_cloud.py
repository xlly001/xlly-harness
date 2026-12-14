# -*- coding: utf-8 -*-
r"""一键部署到云主机（打包 → 上传 → 装 wrapper → **清理旧产物** → 重启 → 自证）。

为什么要脚本化：以前是手敲一串 scp/systemctl，结果 `/opt/xlly` 里堆了 **10 份**
`.run.sh`（包装脚本只取最新那个 `ls -1t | head -1`，其余纯垃圾）。手工流程不会清理，
所以把它固化成脚本，每次部署顺带 prune。

用法：
  python scripts/xlly_deploy_cloud.py            # 打包 + 部署 + 重启 + 自证
  python scripts/xlly_deploy_cloud.py --no-pack  # 用 dist/ 里现有包
  python scripts/xlly_deploy_cloud.py --dry      # 只打印会做什么
"""
from __future__ import annotations

import argparse
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ROOT = os.path.dirname(REPO)
for _p in (HERE, REPO):                    # 直接执行 / 被 scripts.* 导入都能找到
    if _p not in sys.path:
        sys.path.insert(0, _p)
try:
    from scripts import xlly_ssh as SSH
except ImportError:                        # python scripts/xlly_deploy_cloud.py
    import xlly_ssh as SSH

DIST = os.path.join(ROOT, "dist")
KEYFILE = os.path.join(ROOT, ".xlly-key")
HOST = "cloud"
DIR = "/opt/xlly"
SERVICE = "xlly-lang"


def say(m):
    print("  " + m, flush=True)


def _t(key, **kw):
    """多语言文案；i18n 不可用时退回**英文短句**。

    兜底只允许是 key 名或英文短句：正式文案一律走 `xlly_harness.i18n`（10 语种）。
    把中文长句写死在脚本里，和把文案写死在页面里是同一个问题——绕过了 i18n，
    等于给自己留了一份永远不翻译的第二事实源。
    """
    try:
        from xlly_harness.i18n import t
        return t(key, **kw)
    except Exception:                                        # noqa: BLE001
        return _FALLBACK.get(key, key).format(**kw)


#: i18n 加载失败时的英文短句兜底（与 i18n 里的 en 文案同义，但更短）。
_FALLBACK = {
    "sync.deploy.ssh_failed": "cannot reach cloud (ssh exit {rc}): {err}",
    "sync.deploy.ssh_hint":
        "diag {cause}: check authorized_keys / key passphrase / ssh-agent (ssh-add -l)",
    "sync.deploy.probe_unknown":
        "unrecognized cloud probe output: stdout={out} stderr={err}",
}


def _pkg_format(path):
    """只读包头判格式（不解密）：v2=AEAD（需 cryptography），v1=旧标准库流密码。"""
    try:
        with open(path, "rb") as f:
            magic = f.read(8)
    except OSError:
        return "?"
    if magic == b"XLLYPKG2":
        return "v2"
    if magic == b"XLLYPKG1":
        return "v1"
    return "?"


def run(cmd, timeout=3600):
    # [2026-10-27 修·无 stdin 崩溃] 原来没给 stdin，在无有效 stdin 的环境
    # （agent 工具调用 / 服务 / 管道）里 Windows 直接抛 OSError [WinError 6]
    # 句柄无效，整个云端部署第一步就崩。
    p = subprocess.run(cmd, capture_output=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    return p


def ssh(script):
    # [2026-11-10 修·argv 收口] 原来裸调 ["ssh", HOST, ...]：没有 BatchMode，
    # 私钥带口令时 ssh 会在无 pty 的子进程里**一直等输入**（实测挂 14 分钟+）。
    # 现在统一走 scripts/xlly_ssh.py：非交互加 BatchMode、两种模式都带 ConnectTimeout、
    # Windows 再补 IdentityAgent。人在终端里手跑时（stdin 是 tty）保留口令提示。
    return run(SSH.ssh_argv(HOST, script, interactive=SSH.is_interactive()))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-pack", action="store_true", help="不重新打包")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="v2 包而云端缺 cryptography 时仍然继续上传（默认中止）")
    a = ap.parse_args(argv)

    if not a.no_pack:
        say("打包（口令来自 .xlly-key）")
        if a.dry:
            say("  [dry] python scripts/xlly_pack.py --pass-file .xlly-key --out-dir dist")
        else:
            p = run([sys.executable, os.path.join(HERE, "xlly_pack.py"),
                     "--pass-file", KEYFILE, "--out-dir", DIST])
            for ln in (p.stdout or b"").decode("utf-8", "replace").splitlines():
                if "加密包" in ln or "指纹" in ln:
                    say(ln.strip())

    pkgs = sorted(glob.glob(os.path.join(DIST, "*.xllypkg")), key=os.path.getmtime)
    if not pkgs:
        say("dist/ 里没有 .xllypkg")
        return 2
    pkg = os.path.basename(pkgs[-1])
    runner = pkg.replace(".xllypkg", ".run.sh")
    say("最新包: %s" % pkg)
    fmt = _pkg_format(os.path.join(DIST, pkg))
    say("包格式: %s（%s）" % (fmt, "v2/AEAD，解密端需要 cryptography" if fmt == "v2"
                              else "v1/标准库自研流密码，任何 python3 都能解"))
    if fmt == "v2":
        say("[!] v2 包要求云端 python 也能 import cryptography，否则 unlock 会明确失败：")
        say("    先在云端 `pip install cryptography`，或用 `--cipher chacha20` 重打成 v1。")
        # [2026-10-25 加·部署前置闸] 以前只是"告警一句然后照传"，结果是云端解锁
        # 才失败、而且旧的 v1 包已被删 —— 一次无效发布把服务搞停。现在先探云端
        # 能否 import cryptography，探不到就**中止上传**（--force 可越过）。
        if not a.dry:
            probe = ssh("python3 -c 'import cryptography;print(\"CRYPTO\", cryptography.__version__)'"
                        " 2>/dev/null || echo NO_CRYPTO")
            out = (probe.stdout or b"").decode("utf-8", "replace").strip()
            err = (probe.stderr or b"").decode("utf-8", "replace").strip()
            # [2026-11-10 修·假结论] 原来这里只看 stdout：ssh 认证失败时 stdout 为空、
            # 真错误在 stderr，`"CRYPTO" not in ""` 却成立 —— 于是"连不上"被报成
            # 「云端没有 cryptography」，人会被引到完全错误的方向（去 pip install）。
            # 现在先按**退出码**分叉：非零=连不上/命令跑不了，把 stderr 原文摊给用户；
            # 零退出才看输出内容，且把"没给预期输出"与"确实没有 cryptography"分开。
            if probe.returncode != 0:
                # [2026-11-15 修·只说"连不上"] 旧文案把任何失败都引向"口令"，
                # 真凶却是本地签名失败（agent 不可达 + 钥带口令 + BatchMode）。
                # 现在先给出稳定诊断码，再列可核查项，不再一口咬定某个原因。
                cause = SSH.classify_failure(probe.returncode, err or out)
                say("[!!] " + _t("sync.deploy.ssh_failed", rc=probe.returncode,
                                 err=(err or out or "(no output)")[:400]))
                say("     " + _t("sync.deploy.ssh_hint", cause=cause))
                return 4
            if "CRYPTO" not in out and "NO_CRYPTO" not in out:
                say("[!!] " + _t("sync.deploy.probe_unknown",
                                 out=(out or "(empty)")[:200],
                                 err=(err or "(empty)")[:200]))
                return 4
            if "NO_CRYPTO" in out:
                if not a.force:
                    say("[!!] 云端没有 cryptography —— 已中止上传（传上去也解不开）。")
                    say("     两条出路：① 云端 `pip3 install cryptography` 后重跑；")
                    say("               ② 改打 v1：`python scripts/xlly_pack.py --pass-file .xlly-key --cipher chacha20` 后加 --no-pack 重跑。")
                    say("     确认云端已装好可加 --force 越过本检查。")
                    return 3
                say("[!] --force：跳过云端 cryptography 检查，继续上传 v2 包。")
            else:
                say("云端 cryptography: %s" % out.replace("CRYPTO", "").strip())

    if a.dry:
        say("  [dry] scp %s xlly_locked.py %s xlly -> %s:%s/" % (pkg, runner, HOST, DIR))
        say("  [dry] install wrapper + 删旧包/旧 run.sh + restart %s + 自证" % SERVICE)
        return 0

    p = run(SSH.scp_argv([os.path.join(DIST, pkg), os.path.join(DIST, "xlly_locked.py"),
                          os.path.join(DIST, runner), os.path.join(DIST, "xlly")],
                         "%s:%s/" % (HOST, DIR), interactive=SSH.is_interactive()))
    if p.returncode != 0:
        say("scp 失败: %s" % (p.stderr or b"").decode("utf-8", "replace")[:300])
        return 1

    script = (
        "cd %s && install -m 755 xlly /usr/local/bin/xlly"
        " && ls -1t *.xllypkg | tail -n +2 | xargs -r rm -f"
        " && ls -1t *.run.sh | tail -n +2 | xargs -r rm -f"
        " && echo '现存产物:' && ls -1 *.xllypkg *.run.sh 2>/dev/null"
        " && systemctl restart %s && sleep 14 && echo -n '服务: ' && systemctl is-active %s"
        % (DIR, SERVICE, SERVICE))
    p = ssh(script)
    for ln in (p.stdout or b"").decode("utf-8", "replace").splitlines():
        if ln.strip():
            say(ln.strip())
    if p.returncode != 0:
        say("部署命令非零退出: %s" % (p.stderr or b"").decode("utf-8", "replace")[:200])

    say("自证：")
    # [2026-10-18 修·自证假空] 原来这里写死 `https://127.0.0.1:80`，可这台云机的
    # systemd drop-in 把端口改成了 **443**（override.conf: XLLY_PORT=443），于是
    # 部署明明成功、自证却打印空 —— 一次真实部署（12:07）就是这么"无自证"地过的。
    # 现在：从实际监听端口里挑一个再 curl，挑不到才报错。
    p = ssh(
        # 端口按**优先级**逐个试（443 -> 80 -> 常见备选），不能按数值排：
        # 这台机器上 8000 是另一个进程在听，按数值最大就会挑错（12:09 那次就是）。
        "PORT=''; "
        "for P in 443 80 8000 8080 3000; do "
        "  if ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE \"[:.]$P\\$\"; then "
        "    PORT=$P; break; fi; done; "
        "if [ -z \"$PORT\" ]; then echo '  [!!] 没找到监听端口'; exit 3; fi; "
        "echo -n \"  https($PORT) hello: \"; "
        "curl -sk -m 8 \"https://127.0.0.1:$PORT/v1/agents/lang/hello\" | head -c 200; echo")
    out = (p.stdout or b"").decode("utf-8", "replace").rstrip()
    print(out if out else "  [!!] 自证没有输出（自查 ssh/curl）")
    if "ok" not in out:
        say("[!!] 自证里没看到 ok 字段 —— 部署完成但服务可能没起好")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
