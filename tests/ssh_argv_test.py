# -*- coding: utf-8 -*-
"""云端 SSH argv 构造：三平台选项组合 + 负向对照（2026-11-10）。

只测**纯函数**（`scripts/xlly_ssh.py`），不建连、不读真实 `~/.ssh`、不起 ssh 进程。

为什么必须测这个：2026-11-10 的事故是"私钥带口令 + 子进程够不到 Windows ssh-agent"，
表现却是**无限挂起**。修法的核心是给所有云端入口统一加 `BatchMode=yes`——
它一旦漏掉，故障就退回"静默挂住"，界面上看不出任何异常。所以这里用负向对照
把"漏 BatchMode"钉成红灯，而不是只断言正常路径。

但 `BatchMode` 只在**非交互**时加：人在终端里手跑脚本要保留口令提示（否则就
变成用新 bug 换旧 bug）。三档都必须留证据——非 tty 有、tty 无、`XLLY_SSH_BATCHMODE`
可强制覆盖；`ConnectTimeout` 则两种模式恒加（它是防挂起的另一半）。

2026-11-15 追加：Windows **不得**再注入 `-o IdentityAgent=...`。实测该值会被
ssh 再转义一次，运行期变成 `\\.\\pipe\\...`，agent 连不上后只能拿带口令的磁盘
私钥签名，而 `BatchMode=yes` 又不许询问，最终报成 `Permission denied (publickey)`
——与服务端授权无关。这里把"不注入"钉成红灯，防止有人把旧写法加回来。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scripts import xlly_ssh as X

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def batchmode(argv):
    """argv 里是否有成对的 `-o BatchMode=yes`。"""
    return ("-o", "BatchMode=yes") in set(zip(argv, argv[1:]))


def compliant(argv):
    """合规判定：必须成对出现 `-o BatchMode=yes`，且带 ConnectTimeout。

    这条判据是给负向对照用的——把 BatchMode 从 argv 里摘掉后，它必须返回 False。
    """
    return batchmode(argv) and \
        any(str(a).startswith("ConnectTimeout=") for a in argv)


class _FakeTTY(object):
    """假 stdin：只实现 isatty，避免测试依赖真实终端（跑在 CI/管道里也能测）。"""

    def __init__(self, value):
        self.value = value

    def isatty(self):
        return self.value


def win_opts(argv):
    return [a for a in argv if str(a).startswith("IdentityAgent=")]


def main():
    # ── 1. Windows：系统自带 OpenSSH 存在时优先它 ──
    w = X.ssh_argv("cloud", "hostname", platform="win", env={},
                   ssh=r"C:\WINDOWS\System32\OpenSSH\ssh.exe")
    check("win argv 顺序", w[0].endswith("ssh.exe") and w[-2] == "cloud"
          and w[-1] == "hostname", w)
    check("win 带 BatchMode", compliant(w), w)
    check("win 带 ConnectTimeout=10", "ConnectTimeout=10" in w, w)
    # 2026-11-15：旧写法 `-o IdentityAgent=\\.\pipe\...` 会被 ssh 双重转义而连不上
    # agent，导致 "Permission denied (publickey)"。这里必须为空（反回归）。
    check("win 不注入 IdentityAgent（反回归 2026-11-15）", win_opts(w) == [], w)
    check("win argv 不出现 pipe", not any("pipe" in a for a in w), w)
    # 已有 SSH_AUTH_SOCK 时同样不覆盖（保持既有契约）
    w2 = X.ssh_argv("cloud", "hostname", platform="win",
                    env={"SSH_AUTH_SOCK": "/tmp/custom-agent"},
                    ssh=r"C:\WINDOWS\System32\OpenSSH\ssh.exe")
    check("win 已有 SSH_AUTH_SOCK 时不覆盖 IdentityAgent", win_opts(w2) == [], w2)
    check("win 已有 SSH_AUTH_SOCK 时仍带 BatchMode", compliant(w2), w2)

    # ── 2. Linux：不加 IdentityAgent，ssh 走 PATH ──
    l = X.ssh_argv("cloud", "hostname", platform="linux", ssh="/usr/bin/ssh")
    check("linux 带 BatchMode", compliant(l), l)
    check("linux 不带 IdentityAgent", win_opts(l) == [], l)
    check("linux 不出现反斜杠管道", not any("pipe" in a for a in l), l)

    # ── 3. macOS / Termux：与 Linux 同构 ──
    for plat in ("macos", "termux"):
        a = X.ssh_argv("cloud", "hostname", platform=plat, ssh="/usr/bin/ssh")
        check("%s 带 BatchMode" % plat, compliant(a), a)
        check("%s 不带 IdentityAgent" % plat, win_opts(a) == [], a)

    # ── 4. Windows 但系统 ssh 不存在 → 退回 which ──
    b = X.ssh_bin(platform="win", system_root=r"C:\NoSuchWindows",
                  exists=lambda p: False, which=lambda n: r"D:\tools\%s.exe" % n)
    check("win 无系统 ssh 时退回 which", b == r"D:\tools\ssh.exe", b)
    c = X.ssh_bin(platform="win", system_root=r"C:\Win",
                  exists=lambda p: True, which=lambda n: "WRONG")
    check("win 系统 ssh 存在时优先它",
          c == os.path.join(r"C:\Win", "System32", "OpenSSH", "ssh.exe"), c)
    d = X.ssh_bin(platform="linux", exists=lambda p: False,
                  which=lambda n: "/usr/local/bin/ssh")
    check("linux 只走 which", d == "/usr/local/bin/ssh", d)

    # ── 5. scp：与 ssh 同一套 -o，且远端串在最后 ──
    s = X.scp_argv(["/a.pkg", "/b.py"], "cloud:/opt/xlly/", platform="win", env={},
                   scp=r"C:\WINDOWS\System32\OpenSSH\scp.exe")
    check("scp 顺序", s[0].endswith("scp.exe") and s[-3:] ==
          ["/a.pkg", "/b.py", "cloud:/opt/xlly/"], s)
    check("scp 带 BatchMode", compliant(s), s)
    check("scp 保留 -q -p", "-q" in s and "-p" in s, s)
    sp = X.scp_argv(["/a.pkg"], "cloud:/opt/xlly/", platform="linux", scp="scp")
    check("POSIX scp 不带 IdentityAgent", win_opts(sp) == [], sp)

    # ── 6. 隧道式 extra：插在公共 -o 之后、host 之前 ──
    t = X.ssh_argv("cloud", None, platform="win", ssh="ssh.exe", env={},
                   extra=["-N", "-L", "8443:127.0.0.1:443"], connect_timeout="15")
    check("隧道 extra 在 host 前", t[-1] == "cloud" and "-N" in t, t)
    check("隧道 ConnectTimeout 可覆盖", "ConnectTimeout=15" in t, t)
    check("隧道仍带 BatchMode", compliant(t), t)

    # ── 7. 负向对照：去掉 BatchMode 必须判红 ──
    bad = [a for a in l if a != "BatchMode=yes"]
    check("负向对照：剥掉 BatchMode 后判定为不合规", not compliant(bad), bad)
    bad2 = [a for a in l if not str(a).startswith("ConnectTimeout=")]
    check("负向对照：剥掉 ConnectTimeout 后判定为不合规", not compliant(bad2), bad2)

    # ── 8. 交互三档：BatchMode 只按「谁能回答口令」决定，ConnectTimeout 恒加 ──
    # 非 tty（agent / 后台 / GUI / 管道）：必须加，缺口令要立刻失败而不是挂住。
    n_tty = X.ssh_argv("cloud", "hostname", platform="linux", ssh="/usr/bin/ssh",
                       interactive=False, env={})
    check("非 tty → 带 BatchMode", batchmode(n_tty), n_tty)
    check("非 tty → 仍带 ConnectTimeout=10", "ConnectTimeout=10" in n_tty, n_tty)
    # tty（人在终端里手跑脚本）：不加，保留口令提示，行为与改造前一致。
    y_tty = X.ssh_argv("cloud", "hostname", platform="linux", ssh="/usr/bin/ssh",
                       interactive=True, env={})
    check("tty → 不带 BatchMode（保留口令提示）", not batchmode(y_tty), y_tty)
    check("tty → 仍带 ConnectTimeout=10", "ConnectTimeout=10" in y_tty, y_tty)
    # env 强制：优先级高于 interactive，两个方向都要生效。
    f_off = X.ssh_argv("cloud", "hostname", platform="linux", ssh="/usr/bin/ssh",
                       interactive=False, env={X.BATCHMODE_ENV: "0"})
    check("env=0 强制关（即使非 tty）→ 不带 BatchMode", not batchmode(f_off), f_off)
    check("env=0 时 ConnectTimeout 仍在", "ConnectTimeout=10" in f_off, f_off)
    f_on = X.ssh_argv("cloud", "hostname", platform="linux", ssh="/usr/bin/ssh",
                      interactive=True, env={X.BATCHMODE_ENV: "1"})
    check("env=1 强制开（即使在 tty）→ 带 BatchMode", batchmode(f_on), f_on)
    # scp 与 ssh 同一套规则。
    s_tty = X.scp_argv(["/a.pkg"], "cloud:/opt/xlly/", platform="linux", scp="scp",
                       interactive=True, env={})
    check("scp tty → 不带 BatchMode", not batchmode(s_tty), s_tty)
    check("scp tty → 仍带 ConnectTimeout=10", "ConnectTimeout=10" in s_tty, s_tty)

    # ── 9. 纯函数边界：isatty 只在 is_interactive 里读，判定本身是纯的 ──
    check("is_interactive：假 tty 为 True", X.is_interactive(_FakeTTY(True)) is True)
    check("is_interactive：假文件为 False", X.is_interactive(_FakeTTY(False)) is False)
    check("is_interactive：没有 isatty 的流按非交互",
          X.is_interactive(object()) is False)
    check("want_batchmode 纯函数：只看入参",
          X.want_batchmode({}, True) is False and X.want_batchmode({}, False) is True)
    check("默认 ConnectTimeout 单点在 xlly_ssh", X.CONNECT_TIMEOUT == "10",
          X.CONNECT_TIMEOUT)

    # ── 10. 失败归类：稳定诊断码（2026-11-15） ──
    cf = X.classify_failure
    check("classify：rc=0 → ok", cf(0, "") == X.FAIL_OK)
    check("classify：publickey denied",
          cf(255, "root@host: Permission denied (publickey).") == X.FAIL_PUBLICKEY)
    check("classify：主机指纹变化",
          cf(255, "@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@")
          == X.FAIL_HOSTKEY)
    check("classify：Host key verification failed",
          cf(255, "Host key verification failed.") == X.FAIL_HOSTKEY)
    check("classify：私钥口令（Load key/incorrect passphrase）",
          cf(255, 'Load key "k": incorrect passphrase supplied to decrypt '
                  'private key') == X.FAIL_KEYFILE)
    check("classify：agent 管道不可达（-v 日志）",
          cf(255, r"debug1: unable to connect to pipe \\.\pipe\openssh-ssh-agent,"
                  " error: 3") == X.FAIL_AGENT)
    check("classify：DNS 解析失败",
          cf(255, "ssh: Could not resolve hostname cloud: Name or service not "
                  "known") == X.FAIL_DNS)
    check("classify：网络超时/拒绝",
          cf(255, "ssh: connect to host x port 22: Connection timed out")
          == X.FAIL_NETWORK)
    check("classify：未知输出不冒充已知原因",
          cf(1, "something unexpected") == X.FAIL_UNKNOWN)
    check("classify：keyfile 优先于随后的 publickey 行",
          cf(255, 'Load key "k": incorrect passphrase\n'
                  "Permission denied (publickey).") == X.FAIL_KEYFILE)

    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\nSSH argv 构造测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
