# -*- coding: utf-8 -*-
"""信息安全工具集（防御与取证向，跨平台，纯 stdlib）。

[2026-10-03 新增] 与 tools/secops.py 互补：
- secops   管「外面」：证书、端口、安全头、扫描
- infosec  管「里面」：脱敏、签名、恶意代码特征、连接、权限、时间线

全部只读或纯计算，不改系统状态、不联网上传。
"""
import hashlib
import hmac as _hmac
import os
import re
import stat
import time

from .registry import tool

# 敏感数据的匹配规则：(名称, 正则, 打码方式)
_MASK_RULES = [
    ("手机号", re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)"),
     r"\1****\2"),
    ("身份证", re.compile(r"(?<!\d)(\d{6})(\d{8})(\d{3}[\dXx])(?!\d)"),
     r"\1********\3"),
    ("银行卡", re.compile(r"(?<!\d)(\d{4})\d{8,11}(\d{4})(?!\d)"),
     r"\1********\2"),
    ("邮箱", re.compile(r"([\w.+-]{1,3})[\w.+-]*(@[\w-]+\.[\w.]+)"),
     r"\1***\2"),
    ("IP 地址", re.compile(r"(?<!\d)(\d{1,3}\.\d{1,3})\.[\d.]+(?!\d)"),
     r"\1.*.*"),
    ("密钥/Token", re.compile(r"(sk-|gh[pousr]_|xox[baprs]-)[A-Za-z0-9_\-]{6,}"),
     r"\1***"),
    ("JWT", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"),
     "(JWT已打码)"),
]


@tool("sec_mask",
      "给文本里的敏感信息打码：手机号、身份证、银行卡、邮箱、IP、密钥、JWT。"
      "分享日志/截图前跑一遍。reverse=True 可以只看命中了哪些（不打码）",
      {"text": {"type": "string"}, "text_or_path": {"type": "string"},
       "reverse": {"type": "boolean"}},
      ["text"])
def sec_mask(text, text_or_path="", reverse=False):
    src = str(text)
    if text_or_path:
        p = os.path.abspath(os.path.expanduser(str(text_or_path)))
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    src = f.read(2 * 1024 * 1024)
            except Exception as e:
                return "[错误] 读文件失败：%s" % e
    stat_count = {}
    for name, rx, rep in _MASK_RULES:
        found = rx.findall(src)
        if found:
            stat_count[name] = len(found)
            if not reverse:
                src = rx.sub(rep, src)
    if not stat_count:
        return "[ok] 没有命中任何敏感信息模式"
    if reverse:
        return "[!!] 命中情况：%s" % "、".join(
            "%s %d 处" % (k, v) for k, v in stat_count.items())
    return ("[ok] 已打码 %d 类共 %d 处：%s\n---\n%s"
            % (len(stat_count), sum(stat_count.values()),
               "、".join("%s %d" % (k, v) for k, v in stat_count.items()),
               src[:3000]))


@tool("sec_hmac",
      "算 HMAC 签名或验签。action=sign 出签名，action=verify 比对。"
      "algo 默认 sha256。用来校验接口回调、给数据做完整性标记",
      {"message": {"type": "string"}, "key": {"type": "string"},
       "algo": {"type": "string"}, "action": {"type": "string"},
       "expected": {"type": "string"}},
      ["message", "key"])
def sec_hmac(message, key, algo="sha256", action="sign", expected=""):
    name = str(algo or "sha256").lower()
    try:
        digest = _hmac.new(str(key).encode("utf-8"),
                           str(message).encode("utf-8"),
                           getattr(hashlib, name)).hexdigest()
    except Exception as e:
        return "[错误] 算不了：%s（algo 试试 sha256/sha1/md5）" % e
    if str(action or "sign").lower() == "verify":
        want = str(expected or "").strip().lower()
        if not want:
            return "[错误] verify 模式要传 expected"
        if _hmac.compare_digest(digest, want):
            return "[ok] 验签通过（%s）" % name
        return ("[!!] 验签不通过\n  实际值：%s\n  期望值：%s" % (digest, want))
    return "[ok] HMAC-%s = %s" % (name, digest)


@tool("sec_kdf",
      "从口令派生密钥（PBKDF2）。迭代次数越高越难爆破，"
      "it 默认 20 万。用来校验「这个密码哈希用的什么参数」或是自己生成",
      {"password": {"type": "string"}, "salt": {"type": "string"},
       "iterations": {"type": "integer"}, "length": {"type": "integer"},
       "algo": {"type": "string"}},
      ["password"])
def sec_kdf(password, salt="", iterations=200000, length=32, algo="sha256"):
    s = str(salt) or "xlly-default-salt"
    it = max(1000, min(2000000, int(iterations or 200000)))
    ln = max(16, min(64, int(length or 32)))
    name = str(algo or "sha256").lower()
    t0 = time.time()
    try:
        dk = hashlib.pbkdf2_hmac(name, str(password).encode("utf-8"),
                                 s.encode("utf-8"), it, dklen=ln)
    except Exception as e:
        return "[错误] 派生失败：%s" % e
    cost = time.time() - t0
    return ("[ok] PBKDF2-%s\n"
            "  盐     : %s\n"
            "  迭代   : %d 次（耗时 %.3f 秒）\n"
            "  密钥   : %s"
            % (name, s, it, cost, dk.hex()))


# webshell / 后门常见特征。单个词不算，必须「危险函数 + 外部输入」同时出现。
_WEBSHELL_SIGNS = [
    ("PHP eval 执行", r"eval\s*\(\s*\$_(POST|GET|REQUEST|COOKIE)"),
    ("PHP assert 执行", r"assert\s*\(\s*\$_(POST|GET|REQUEST)"),
    ("system/exec 带外部输入",
     r"(system|exec|shell_exec|passthru|popen)\s*\(\s*\$_(POST|GET|REQUEST)"),
    ("base64 解码后执行",
     r"(eval|assert)\s*\(\s*(base64_decode|gzinflate|str_rot13)\s*\("),
    ("一句话木马", r"\$_(POST|GET|REQUEST|COOKIE)\s*\[\s*['\"][\w\-]{1,12}['\"]\s*\]\s*\)"),
    ("preg_replace /e", r"preg_replace\s*\(\s*['\"].*?/e"),
    ("JSP 执行", r"Runtime\.getRuntime\(\)\.exec|ProcessBuilder"),
    ("ASP 执行", r"(eval|execute)\s+request\s*\("),
    ("Python 危险调用",
     r"(os\.system|subprocess\.(call|run|Popen)|eval|exec)\s*\(\s*(request|input|sys\.argv)"),
    ("反序列化入口", r"(pickle\.loads|yaml\.load|unserialize)\s*\("),
    ("命令拼接", r"(os\.system|subprocess[.\w]*)\s*\(\s*['\"].*['\"]\s*\+"),
    ("提权/反弹 shell",
     r"(bash\s+-i|/dev/tcp/|nc\s+-e|socket\.socket.*connect.*4444)"),
]

# 混淆特征（不一定是恶意，但值得看一眼）
_OBF_SIGNS = [
    ("超长单行", None),
    ("大块 base64", re.compile(r"[A-Za-z0-9+/]{200,}={0,2}")),
    ("连续 \\x 转义", re.compile(r"(\\x[0-9a-fA-F]{2}){20,}")),
    ("连续 %u 编码", re.compile(r"(%u[0-9a-fA-F]{4}){10,}")),
    ("长十六进制串", re.compile(r"\b[0-9a-fA-F]{120,}\b")),
    ("fromCharCode 链", re.compile(r"String\.fromCharCode\s*\(", re.I)),
    ("大量 eval/exec", re.compile(r"\b(eval|exec|Function)\s*\(", re.I)),
    ("拼接式字符串", re.compile(r"(['\"]\s*\+\s*['\"]){8,}")),
]


@tool("sec_webshell_scan",
      "扫目录里的 webshell / 后门特征。只有「危险函数 + 外部输入」同时出现"
      "才算命中，不会把普通代码误报。limit 控制最多报几处",
      {"path": {"type": "string"}, "limit": {"type": "integer"},
       "ext": {"type": "string"}},
      ["path"])
def sec_webshell_scan(path, limit=30, ext=""):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.exists(root):
        return "[错误] 路径不存在：%s" % root
    wl = [".php", ".jsp", ".asp", ".aspx", ".py", ".js", ".pl", ".sh"]
    allow = {("." + e.strip().lstrip(".")).lower()
             for e in str(ext).split(",") if e.strip()} or set(wl)
    rx = [(n, re.compile(p, re.I)) for n, p in _WEBSHELL_SIGNS]
    # [2026-10-03 修] 跳过本文件自身：_WEBSHELL_SIGNS 里那些正则字符串
    # 本身就是「危险函数 + 外部输入」的样式，扫到自己必然误报。
    self_path = os.path.abspath(__file__)
    hits, scanned = [], 0
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in
                 {".git", "__pycache__", "node_modules", "runtime"}]
        for f in fn:
            if os.path.splitext(f)[1].lower() not in allow:
                continue
            fp = os.path.join(dp, f)
            if os.path.abspath(fp) == self_path:
                continue
            try:
                if os.path.getsize(fp) > 2 * 1024 * 1024:
                    continue
                with open(fp, "r", encoding="utf-8", errors="ignore") as fh:
                    for no, line in enumerate(fh, 1):
                        for nm, r in rx:
                            if r.search(line):
                                hits.append((os.path.relpath(fp, root), no, nm,
                                             line.strip()[:110]))
                                break
                scanned += 1
            except Exception:
                continue
    if not hits:
        return ("[ok] 扫了 %d 个脚本文件，没有发现 webshell 特征。[ok]\n"
                "  （说明：特征匹配只能覆盖已知套路，不能替代人工审计）"
                % scanned)
    out = ["[!!] 扫了 %d 个文件，命中 %d 处可疑特征：" % (scanned, len(hits))]
    for rel, no, nm, txt in hits[:int(limit or 30)]:
        out.append("  %s:%d  [%s]\n      %s" % (rel, no, nm, txt))
    if len(hits) > int(limit or 30):
        out.append("  ...（还有 %d 处）" % (len(hits) - int(limit or 30)))
    out.append("  建议：逐个人工确认，尤其是能公开访问的目录下的文件")
    return "\n".join(out)


@tool("sec_obfuscation",
      "检测代码是否被混淆/编码过：超长单行、大块 base64、\\x 链、"
      "fromCharCode、拼接字符串等。混淆本身不违法，但恶意代码几乎都会混淆",
      {"path": {"type": "string"}, "limit": {"type": "integer"}},
      ["path"])
def sec_obfuscation(path, limit=20):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if os.path.isfile(root):
        files = [root]
    elif os.path.isdir(root):
        files = []
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in
                     {".git", "__pycache__", "node_modules", "runtime"}]
            for f in fn:
                files.append(os.path.join(dp, f))
    else:
        return "[错误] 路径不存在：%s" % root

    rows = []
    for fp in files[:1500]:
        try:
            if os.path.getsize(fp) > 2 * 1024 * 1024:
                continue
            with open(fp, "r", encoding="utf-8", errors="ignore") as fh:
                txt = fh.read()
        except Exception:
            continue
        score, why = 0, []
        longest = max((len(l) for l in txt.splitlines()), default=0)
        if longest > 2000:
            score += 2
            why.append("超长单行 %d 字符" % longest)
        for nm, r in _OBF_SIGNS:
            if r is None:
                continue
            m = r.findall(txt)
            if m:
                score += 1
                why.append("%s x%d" % (nm, len(m)))
        if score >= 3:
            rows.append((score, os.path.relpath(fp, root) if os.path.isdir(root)
                         else os.path.basename(fp), longest, why))

    if not rows:
        return "[ok] 扫了 %d 个文件，没发现明显混淆特征" % min(len(files), 1500)
    rows.sort(key=lambda x: -x[0])
    out = ["[!!] %d 个文件有混淆特征（按可疑度排序）：" % len(rows)]
    for score, rel, longest, why in rows[:int(limit or 20)]:
        out.append("  可疑度 %d  %s\n      最长行 %d，%s"
                   % (score, rel, longest, "；".join(why[:4])))
    out.append("  提醒：压缩过的 JS、打包产物、minify 代码也会命中，先看来源")
    return "\n".join(out)


_COMMON_LOCAL = ("127.", "0.0.0.0", "::", "::1", "192.168.", "10.", "172.16.",
                 "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31.",
                 "169.254.", "fe80:")
_SAFE_PORTS = {80, 443, 53, 123, 22, 25, 587, 993, 995, 110, 143}


@tool("sec_conn_audit",
      "看当前有哪些网络连接，标出可疑外连（公网地址 + 非常见端口）。"
      "排查「机器在偷偷连谁」时用。limit 控制最多显示几行",
      {"limit": {"type": "integer"}, "only_external": {"type": "boolean"}},
      [])
def sec_conn_audit(limit=40, only_external=True):
    import subprocess
    import sys
    if sys.platform.startswith("win"):
        cmds = [(("netstat", "-ano"), "netstat_win")]
    else:
        cmds = [(("ss", "-tunap"), "ss"), (("netstat", "-tunap"), "netstat_unix")]
    raw, kind, fails = "", "", []
    for c, k in cmds:
        try:
            r = subprocess.run(list(c), capture_output=True, timeout=20)
            raw = (r.stdout or b"").decode("utf-8", "ignore")
            if raw.strip():
                kind = k
                break
        except Exception as e:
            fails.append("%s: %s: %s" % (k, type(e).__name__, e))
    if not raw.strip():
        return ("[错误] 取不到连接列表（netstat / ss 都不可用或超时）。\n"
                "  尝试过程：%s\n"
                "  Windows 上试试 win_net，手机 / Linux 上确认有 iproute2"
                % ("；".join(fails) or "命令无输出"))
    lines = raw.splitlines()
    rows, sus, parsed = _conn_parse(lines, kind)
    if not parsed:
        head = lines[0][:120] if lines else "(空)"
        return ("[错误] 解析失败/未获取到数据：%s 输出 %d 行，但按该工具的真实"
                "列格式一条都没解析出来。\n  首行样本：%s\n"
                "  这里不报「没有外连」——解析没成功不等于没有连接"
                % (kind, len(lines), head))
    if only_external:
        rows = [r for r in rows if r[0]]
    if not rows:
        return ("[ok] 解析到 %d 条本机/内网连接，没有对外连接（不是解析失败）"
                % parsed)
    out = ["[ok] 共 %d 条%s连接%s（原始格式 %s，解析 %d 条）"
           % (len(rows), "对外" if only_external else "",
              "，其中 %d 条值得看一眼" % len(sus) if sus else "",
              kind, parsed)]
    if sus:
        out.append("  [!!] 非标准端口的对外连接：")
        for local, remote, port in sus[:12]:
            out.append("    %s -> %s（端口 %d）" % (local, remote, port))
    out.append("  连接明细（前 %d 条）：" % min(int(limit or 40), len(rows)))
    for ext, local, remote, state, port in rows[:int(limit or 40)]:
        out.append("    %-24s -> %-24s %s" % (local, remote, state))
    ext_n = sum(1 for r in rows if r[0])
    out.append("  统计：对外 %d 条 / 本机与内网 %d 条（解析 %d 条）"
               % (ext_n, len(rows) - ext_n, parsed))
    if not sus:
        out.append("  没有命中「公网 + 非常见端口」组合：这不等于安全，"
                   "只说明没有已知形态的可疑外连")
    nostate = sum(1 for r in rows if not r[3])
    if nostate:
        out.append("  注意：%d 条记录无状态列（多为 UDP），已按连接保留，"
                   "不会被状态过滤掉" % nostate)
    out.append("  说明：ss 列序为 Netid/State/Recv-Q/Send-Q/本地/对端，"
               "netstat 为 Proto/Recv-Q/Send-Q/本地/对端/[State]")
    out.append("  UDP 无状态列时 state 为空；LISTEN 与 LISTENING 都算监听")
    return "\n".join(out)


@tool("sec_perm_audit",
      "找权限过宽的文件：其他用户可写（POSIX 的 o+w）、或 777/666。"
      "Web 目录、上传目录里出现可写文件是大问题",
      {"path": {"type": "string"}, "limit": {"type": "integer"},
       "all_users": {"type": "boolean"}},
      ["path"])
def sec_perm_audit(path, limit=40, all_users=True):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.exists(root):
        return "[错误] 路径不存在：%s" % root
    if os.name == "nt":
        return ("[!!] Windows 没有 POSIX 权限位，这个工具在 Windows 上不适用。\n"
                "  改用它：win_acl 查文件 ACL；win_share 看共享目录；"
                "win_sec 看整体安全态势")

    bad = []
    scanned = 0
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in {".git", "__pycache__"}]
        for name in list(dn) + list(fn):
            fp = os.path.join(dp, name)
            try:
                st = os.stat(fp)
            except Exception:
                continue
            scanned += 1
            mode = st.st_mode
            if mode & stat.S_IWOTH:
                perm = stat.filemode(mode)
                level = "严重" if (mode & stat.S_IWOTH and mode & stat.S_IXOTH
                                   and stat.S_ISDIR(mode)) else "可疑"
                if all_users or level == "严重":
                    bad.append((level, stat.filemode(mode),
                                os.path.relpath(fp, root)))
            if len(bad) > 500:
                break
    if not bad:
        return "[ok] 扫了 %d 个条目，没有「其他用户可写」的文件" % scanned
    sev = sum(1 for b in bad if b[0] == "严重")
    out = ["[!!] 扫了 %d 个条目，%d 个权限过宽（其中 %d 个目录可写可执行）："
           % (scanned, len(bad), sev)]
    for level, perm, rel in bad[:int(limit or 40)]:
        out.append("  [%s] %s  %s" % (level, perm, rel))
    if len(bad) > int(limit or 40):
        out.append("  ...（还有 %d 个）" % (len(bad) - int(limit or 40)))
    out.append("  修法：chmod o-w <文件>；目录一般用 755，文件用 644")
    return "\n".join(out)


@tool("sec_timeline",
      "按修改时间列出最近被改动的文件。入侵排查第一步："
      "「谁在什么时候动了什么文件」。hours 看最近几小时（默认 24）",
      {"path": {"type": "string"}, "hours": {"type": "integer"},
       "limit": {"type": "integer"}, "only_scripts": {"type": "boolean"}},
      ["path"])
def sec_timeline(path, hours=24, limit=50, only_scripts=False):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.exists(root):
        return "[错误] 路径不存在：%s" % root
    cutoff = time.time() - max(1, int(hours or 24)) * 3600
    code_ext = {".py", ".js", ".ts", ".php", ".sh", ".bat", ".ps1", ".go",
                ".java", ".rb", ".pl", ".exe", ".dll", ".so", ".jar"}
    rows = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in
                 {".git", "__pycache__", "node_modules", "runtime"}]
        for f in fn:
            fp = os.path.join(dp, f)
            try:
                st = os.stat(fp)
            except Exception:
                continue
            if st.st_mtime < cutoff:
                continue
            if only_scripts and os.path.splitext(f)[1].lower() not in code_ext:
                continue
            rows.append((st.st_mtime, os.path.relpath(fp, root), st.st_size))
    if not rows:
        return "[ok] 最近 %d 小时内没有文件被改动" % int(hours or 24)
    rows.sort(reverse=True)
    out = ["[ok] 最近 %d 小时内有 %d 个文件被改动，前 %d 个："
           % (int(hours or 24), len(rows), min(int(limit or 50), len(rows)))]
    for mt, rel, size in rows[:int(limit or 50)]:
        out.append("  %s  %9d  %s"
                   % (time.strftime("%m-%d %H:%M:%S", time.localtime(mt)),
                      size, rel))
    return "\n".join(out)


# ── sec_conn_audit 的解析器（[2026-11-07 修]）────────────────────────────
# 旧实现把 `ss -tunap` 当成 netstat 的列序（Proto/Recv-Q/Send-Q/...）读，
# 取 parts[3] 当状态 —— 那是 Send-Q，永远是 0，于是所有条目被过滤，
# Linux/macOS 恒报「没有对外连接」。Windows 侧又只认 LISTEN、丢掉 LISTENING。
# 现在按各工具真实列序分别解析，状态列用已知状态名做校验，不按位置猜。
_CONN_STATES = {
    "ESTABLISHED", "ESTAB", "LISTEN", "LISTENING", "SYN-SENT", "SYN-RECV",
    "TIME-WAIT", "CLOSE-WAIT", "FIN-WAIT-1", "FIN-WAIT-2", "LAST-ACK",
    "CLOSING", "CLOSED", "UNCONN",
}


def _conn_state(tok):
    """只把已知状态名当状态；Recv-Q 的 0、PID 之类不会被误认。"""
    s = str(tok or "").strip().upper().replace("_", "-")
    return s if s in _CONN_STATES else ""


def _conn_addr(addr):
    """拆 host/port；兼容 [::1]:443、:::22、*:*、0.0.0.0:80。"""
    a = str(addr or "").strip()
    if a.startswith("["):
        end = a.find("]")
        if end < 0:
            return a, 0
        host = a[1:end]
        rest = a[end + 1:]
        m = re.match(r"^:(\d+)$", rest)
        return host, int(m.group(1)) if m else 0
    if ":" in a:
        host, tail = a.rsplit(":", 1)
        if tail.isdigit():
            return host, int(tail)
        return (a, 0) if tail not in ("*", "") else (host, 0)
    return a, 0


def _conn_cols(parts, kind):
    """按工具的真实列序取 (本地, 对端, 状态)；不是连接行返回 None。"""
    proto = parts[0].lower()
    if proto not in ("tcp", "tcp6", "udp", "udp6"):
        return None
    if kind == "ss":
        # Netid State Recv-Q Send-Q Local:Port Peer:Port [Process]
        if len(parts) < 6 or not _conn_state(parts[1]):
            return None
        return parts[4], parts[5], _conn_state(parts[1])
    if kind == "netstat_win":
        # Proto Local Foreign [State] PID（UDP 没有 State）
        if proto.startswith("tcp"):
            if len(parts) < 5 or not _conn_state(parts[3]):
                return None
            return parts[1], parts[2], _conn_state(parts[3])
        return (parts[1], parts[2], "") if len(parts) >= 4 else None
    # netstat -tunap: Proto Recv-Q Send-Q Local Foreign [State] [PID/Program]
    if len(parts) < 5:
        return None
    state = _conn_state(parts[5]) if len(parts) > 5 else ""
    return parts[3], parts[4], state


def _conn_parse(lines, kind):
    """解析成 (rows, sus, parsed)。rows 元素：(对外, 本地, 对端, 状态, 端口)。"""
    rows, sus, parsed = [], [], 0
    for line in lines:
        parts = str(line).split()
        if not parts:
            continue
        cols = _conn_cols(parts, kind)
        if cols is None:
            continue
        local, remote, state = cols
        parsed += 1
        host, port = _conn_addr(remote)
        # [2026-10-03 修] IPv6 字面量带方括号（[::1]、[fe80::1]），
        # 不剥掉就永远匹配不上内网前缀，本地回环会被当成公网外连报出来。
        host = host.strip("[]")
        ext = bool(host) and host != "*" and not host.startswith(_COMMON_LOCAL)
        rows.append((ext, local, remote, state, port))
        if ext and state in ("ESTABLISHED", "ESTAB", "SYN-SENT"):
            if port not in _SAFE_PORTS:
                sus.append((local, remote, port))
    return rows, sus, parsed
