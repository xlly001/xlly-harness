# -*- coding: utf-8 -*-
r"""云端 SSH / SCP 的**唯一 argv 构造点**（2026-11-10）。

为什么要收口（真实事故）
------------------------
`~/.ssh/config` 里 `cloud` 指向的私钥 `<ssh-key>` **带 passphrase**。
用户手敲 `ssh cloud` 能连，是因为 Windows `ssh-agent` 里装着同一把钥，
签名由 agent 代劳、根本不提示口令。

而 agent 侧四个入口（部署 / 云数据同步 / 一键同步 / 隧道）原先各自拼 argv，
共同点是：`subprocess` + `stdin=DEVNULL` + **没有 pty**，且都没写 `BatchMode`。
于是"私钥要口令、没人能输入"这件事在 ssh 那里表现为**不退出**——
两条探针进程挂了 14 分钟以上（`ConnectTimeout` 只有 10 秒），
上层完全看不出是认证问题，部署脚本还把空 stdout 误判成"云端没有 cryptography"。

本模块只做四件事，且都是**纯函数**（可脱离本机测）：
  1. 解析 ssh/scp 可执行文件（Windows 优先系统自带 OpenSSH，POSIX 走 PATH）；
  2. 生成统一的 `-o` 选项（按需 `BatchMode=yes` + 恒定 `ConnectTimeout`）；
  3. 拼出完整 argv；
  4. 把失败 stderr 归到稳定诊断码（`classify_failure`），避免只说"连不上"。

Windows `IdentityAgent` 为什么**不注入**（2026-11-15 实测定性）
---------------------------------------------------------------
2026-11-10 曾在这里追加 `-o IdentityAgent=\\.\pipe\openssh-ssh-agent`，
本意是"帮 ssh 找到 agent"。2026-11-15 在 Windows OpenSSH 9.5p2 上验伪：

* `-o` 的值会再走一遍转义，运行期解析成 `\\.\\pipe\\openssh-ssh-agent`
  （多了一倍反斜杠），`ssh -vvv` 报 `unable to connect to pipe ..., error: 3`；
* agent 因此不可达，ssh 退回去用磁盘私钥签名；该钥带口令而 `BatchMode=yes`
  又不许询问，最终报成 `Permission denied (publickey)`——看着像服务端拒绝，
  实际是本地签不了名；
* 同一台机器、同一条命令，只要**不加**这个选项就是 10/10 成功（Windows ssh
  默认就用同一条命名管道）。

结论：完全交给系统 ssh 和用户的 ssh_config，不覆盖 `IdentityAgent`。
用户若在 ssh_config 里自定义了 agent 通道，本模块也不会再把它改坏。

交互与否由**调用方**判断后显式传入（`interactive=is_interactive()`），本模块
内部不读 `sys.stdin`——这样它始终是可测的纯函数。判定规则：

* `interactive=False`（后台/agent/GUI/管道，没有 tty）→ 加 `BatchMode=yes`：
  缺口令时**立刻失败**并报真错，而不是等一个永远不会来的输入；
* `interactive=True`（人在终端里手跑脚本）→ **不加** `BatchMode`，保留 ssh
  本来的口令提示，行为与改造前一致（"本来能连"的场景不被新规则打断）；
* 环境变量 `XLLY_SSH_BATCHMODE=1/0`（也认 true/false、yes/no、on/off）可强制
  开/关，优先于 `interactive`。排查时可临时 `XLLY_SSH_BATCHMODE=0` 看口令提示。

`ConnectTimeout` **两种模式都加**：它是防挂起的另一半——只管"等输入"不够，
建连阶段本身也可能无限等。

不负责：起进程、设超时、解析输出。调用方仍自己 `subprocess.run(..., stdin=DEVNULL)`。
"""
from __future__ import annotations

import os
import shutil
import sys

#: 连接超时（秒）。**默认值只在这里定义一处**；调用方需要别的值（例如隧道要 15）
#: 就把自己的常量作为 `connect_timeout=` 传进去，不要在各脚本里另写一个裸数字。
CONNECT_TIMEOUT = "10"

#: 强制开关 `BatchMode` 的环境变量名（1/0）。见模块 docstring 的三档规则。
BATCHMODE_ENV = "XLLY_SSH_BATCHMODE"

#: `XLLY_SSH_BATCHMODE` 的真/假取值（大小写不敏感）。
_TRUTHY = ("1", "true", "yes", "on")
_FALSY = ("0", "false", "no", "off")


def platform_key(platform=None):
    """返回平台 key：win / linux / macos / termux。

    显式传 `platform` 时原样返回（测试用）。否则优先用项目统一适配层，
    取不到才退回 `os.name`/`sys.platform` 的粗判——**不让脚本因导入失败而崩**。
    """
    if platform:
        return str(platform)
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from xlly_harness.platforms import detect_platform_key
        return detect_platform_key()
    except Exception:                                        # noqa: BLE001
        if os.name == "nt":
            return "win"
        if sys.platform == "darwin":
            return "macos"
        return "linux"


def is_interactive(stream=None):
    """当前进程的 stdin 是不是 tty（人坐在终端前）。

    只由各入口调用一次，把结果作为 `interactive=` 传下去；本模块其余函数不碰
    `sys.stdin`，所以 argv 构造仍是纯函数。任何异常（被重定向/已关闭）都按
    **非交互**处理——那是后台场景，宁可快速失败也不挂着。
    """
    s = sys.stdin if stream is None else stream
    try:
        return bool(s is not None and s.isatty())
    except Exception:                                        # noqa: BLE001
        return False


def want_batchmode(env=None, interactive=False):
    """是否该加 `BatchMode=yes`。

    优先级：`XLLY_SSH_BATCHMODE` 显式覆盖 > `interactive` > 默认（非交互=加）。
    取不到/取值不认识时忽略环境变量，不抛异常（排查命令不该因为打错字就崩）。
    """
    e = os.environ if env is None else env
    raw = str(e.get(BATCHMODE_ENV, "") or "").strip().lower()
    if raw in _TRUTHY:
        return True
    if raw in _FALSY:
        return False
    return not interactive


def _which(name, which):
    return (which or shutil.which)(name)


def _win_system_bin(name, system_root, exists, which):
    """Windows：优先 `%SystemRoot%\\System32\\OpenSSH\\<name>.exe`，存在才用。

    为什么优先它：系统自带的是 OpenSSH 9.5（认命名管道 agent），
    而 PATH 里的 `ssh` 可能是 Git/MSYS2 的实现（不认 Windows agent）。
    不存在时退回 `which`，**不假装系统路径一定在**。
    """
    root = system_root
    if root is None:
        root = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
    cand = os.path.join(root, "System32", "OpenSSH", name + ".exe")
    if (exists or os.path.exists)(cand):
        return cand
    return _which(name, which) or name


def ssh_bin(platform=None, system_root=None, exists=None, which=None):
    """取 ssh 可执行文件路径。"""
    if platform_key(platform) == "win":
        return _win_system_bin("ssh", system_root, exists, which)
    return _which("ssh", which) or "ssh"


def scp_bin(platform=None, system_root=None, exists=None, which=None):
    """取 scp 可执行文件路径（与 ssh 同一套规则）。"""
    if platform_key(platform) == "win":
        return _win_system_bin("scp", system_root, exists, which)
    return _which("scp", which) or "scp"


def have_ssh(platform=None, which=None):
    """本机是否有可用的 ssh（存在性或 PATH 命中）。"""
    p = ssh_bin(platform, which=which)
    if os.path.isabs(p):
        return os.path.exists(p)
    return bool(_which(p, which))


def ssh_opts(platform=None, connect_timeout=CONNECT_TIMEOUT, env=None,
             interactive=False):
    r"""统一的 `-o` 选项（纯函数）。

    - `BatchMode=yes`：**仅当判定为非交互**时加（`interactive=False` 且
      `XLLY_SSH_BATCHMODE` 未关掉）。缺 agent/缺口令时立刻失败并报真错；
      人在 tty 里手跑脚本时保留口令提示，不改变"本来能连"的行为。
    - `ConnectTimeout`：**两种模式都加**。建连阶段同样可能无限等。

    Windows **不再注入 `IdentityAgent`**：2026-11-15 实测该 `-o` 值会被再转义
    一次，运行期变成 `\\.\\pipe\\...` 而连不上 agent（详见模块 docstring）。
    系统 ssh 自己就用 `\\.\pipe\openssh-ssh-agent`，用户 ssh_config 里的
    `IdentityAgent` 也应当原样生效。
    """
    e = os.environ if env is None else env
    opts = []
    if want_batchmode(e, interactive):
        opts += ["-o", "BatchMode=yes"]
    opts += ["-o", "ConnectTimeout=%s" % str(connect_timeout)]
    return opts


def ssh_argv(host, remote_cmd=None, platform=None, ssh=None, extra=None,
             connect_timeout=CONNECT_TIMEOUT, env=None, interactive=False):
    """拼 ssh argv（纯函数）。

    `extra` 插在公共 `-o` 之后、host 之前（隧道要 `-N -L ...` 这类）。
    `remote_cmd` 为 None 时只到 host 为止（隧道模式）。
    `interactive` 由调用方传 `is_interactive()` 的结果；默认 False（后台最安全）。
    """
    argv = [ssh or ssh_bin(platform)]
    argv += ssh_opts(platform, connect_timeout, env, interactive)
    argv += list(extra or [])
    argv.append(host)
    if remote_cmd is not None:
        argv.append(remote_cmd)
    return argv


def scp_opts(platform=None, quiet=True, preserve=True,
             connect_timeout=CONNECT_TIMEOUT, env=None, interactive=False):
    """scp 的选项：`-q`（静默）/ `-p`（保留时间戳）+ 与 ssh 相同的 `-o`。

    注意 scp 的端口是大写 `-P`，与 ssh 的小写 `-p` 不同；本模块不涉及端口，
    需要端口的调用方自己插，别混用（`tools/pc_link.py` 有过这个 P0 事故）。
    """
    opts = []
    if quiet:
        opts.append("-q")
    if preserve:
        opts.append("-p")
    return opts + ssh_opts(platform, connect_timeout, env, interactive)


def scp_argv(paths, remote, platform=None, scp=None, quiet=True, preserve=True,
             connect_timeout=CONNECT_TIMEOUT, env=None, interactive=False):
    """拼 scp argv：`scp [选项] <本地...> <host:远端路径>`（纯函数）。"""
    argv = [scp or scp_bin(platform)]
    argv += scp_opts(platform, quiet, preserve, connect_timeout, env, interactive)
    argv += list(paths)
    argv.append(remote)
    return argv


# ── 失败归类 ────────────────────────────────────────────────────────────────
#: 稳定诊断码。给日志/报告/测试用，**不是**用户文案；文案在 i18n 里。
FAIL_OK = "ok"
FAIL_HOSTKEY = "hostkey"
FAIL_KEYFILE = "keyfile"
FAIL_AGENT = "agent"
FAIL_PUBLICKEY = "publickey"
FAIL_DNS = "dns"
FAIL_NETWORK = "network"
FAIL_UNKNOWN = "unknown"

#: 归到"网络层"的关键词（连不上 ≠ 认证失败，别混成一句话）。
_NETWORK_MARKS = (
    "connection timed out", "connection refused", "no route to host",
    "network is unreachable", "connection closed by remote host",
    "kex_exchange_identification", "connection reset by peer",
)


def classify_failure(returncode, stderr=""):
    """把 ssh/scp 的失败归到一个稳定诊断码（纯函数，不建连）。

    只做**文本归类**，不猜根因：

    * `publickey` 仅表示"公钥认证没通过"。它既可能是服务端 `authorized_keys`
      没收录，也可能是本地私钥要口令而 agent 不可达——所以对应文案必须把
      两种可能都列出来，不能像旧文案那样一口咬定"要口令"；
    * `agent` 只在带 `-v` 的日志里出现（默认级别看不到管道错误），用来区分
      "agent 通道断了"与"服务端不收这把钥"；
    * 判定顺序：hostkey → agent → keyfile → publickey → dns → network，
      保证 `Load key ... incorrect passphrase` 与随后的 `Permission denied
      (publickey)` 同时出现时归到更具体的 `keyfile`。
    """
    if int(returncode or 0) == 0:
        return FAIL_OK
    s = (stderr or "").lower()
    if "host key verification failed" in s or \
            "remote host identification has changed" in s:
        return FAIL_HOSTKEY
    if "unable to connect to pipe" in s or \
            "ssh_get_authentication_socket" in s:
        return FAIL_AGENT
    if "load key" in s or "incorrect passphrase" in s or \
            "enter passphrase" in s or "bad permissions" in s:
        return FAIL_KEYFILE
    if "permission denied (publickey" in s:
        return FAIL_PUBLICKEY
    if "could not resolve hostname" in s or "name or service not known" in s:
        return FAIL_DNS
    if any(m in s for m in _NETWORK_MARKS):
        return FAIL_NETWORK
    return FAIL_UNKNOWN
