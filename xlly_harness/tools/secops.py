# -*- coding: utf-8 -*-
"""网络安全工具箱（防御向，跨平台，纯 stdlib）。

[2026-10-03 新增] 定位是「自查与审计」，不是攻击工具：
- 查自己项目里有没有漏出去的密钥
- 查自己的密码扛不扛得住
- 查自己站点的证书什么时候过期、缺哪些安全头
- 查自己的日志里有没有异常登录

所有联网动作只做只读探测：不写入、不爆破、不利用漏洞。
局域网扫描只用来清点自己的设备。
"""
import fnmatch
import hashlib
import math
import os
import re
import socket
import time
import urllib.request
from collections import Counter

from .registry import tool
from .netops import Budget
from ..quiet import note as _qnote

# 常见凭据模式。保守为主，宁可漏报也别把正常代码报成泄漏。
# 每条：(名称, 正则, 遮罩方式)。遮罩方式只决定「命中行怎么给模型看」：
#   token  —— 整段命中就是一个密钥
#   kv     —— 形如 name = "value"，只遮引号里的值
#   marker —— 只保留类型标记（私钥文件头这类）
_SECRET_PATTERNS = [
    ("AWS AccessKey", r"AKIA[0-9A-Z]{16}", "token"),
    ("OpenAI/DeepSeek Key", r"sk-[A-Za-z0-9_-]{20,}", "token"),
    ("Google API Key", r"AIza[0-9A-Za-z_\-]{35}", "token"),
    ("GitHub Token", r"gh[pousr]_[A-Za-z0-9]{36,}", "token"),
    ("Slack Token", r"xox[baprs]-[0-9A-Za-z-]{10,}", "token"),
    ("私钥文件头", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "marker"),
    ("JWT", r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
     "token"),
    ("硬编码密码", r"(?i)((?:password|passwd|pwd)\s*[=:]\s*['\"])([^'\"]{6,})"
     r"(['\"])", "kv"),
    ("硬编码密钥", r"(?i)((?:api[_-]?key|secret[_-]?key|access[_-]?token)"
     r"\s*[=:]\s*['\"])([^'\"]{8,})(['\"])", "kv"),
]
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv",
              "runtime", "backups", "logs", "traces", "dist", "build",
              "py-libs", "_bak", ".xlly_harness"}
_SCAN_EXT = {".py", ".js", ".ts", ".json", ".toml", ".yaml", ".yml",
             ".env", ".md", ".txt", ".ini", ".cfg", ".conf", ".sh",
             ".bat", ".ps1", ".go", ".java", ".php", ".rb", ".xml"}
_MAX_FILE = 2 * 1024 * 1024

# 已知高敏路径：**照常扫描、照常列出位置**，但值强制遮罩。
# 不做目录跳过——跳过只会让真正的泄漏从报告里消失（少报）；
# 这里要的是「位置留下、值不出去」。
_PROTECTED_DIRS = ("data",)
_PROTECTED_EXTS = (".toml", ".env")


def _mask_value(tok):
    """把一段密钥压成「首 3 + **** + 末 4」；过短的全遮。"""
    s = str(tok)
    if len(s) <= 8:
        return "****"
    return s[:3] + "****" + s[-4:]


def _mask_line(text, rules):
    """按全部规则遮蔽一行；不止遮「命中那一条」，同行其它值也遮。"""
    out = str(text)
    for _name, rx, style in rules:
        if style == "kv":
            out = rx.sub(
                lambda m: m.group(1) + _mask_value(m.group(2)) + m.group(3),
                out)
        elif style == "marker":
            out = rx.sub("[已遮罩]", out)
        else:
            out = rx.sub(lambda m: _mask_value(m.group(0)), out)
    return out


def _is_protected(rel, extra):
    """相对路径是否属于「只给位置、不给原文」的高敏集合。"""
    p = str(rel).replace("\\", "/").lower()
    parts = [x for x in p.split("/") if x]
    for pat in list(_PROTECTED_DIRS) + list(extra):
        q = str(pat).strip().lower()
        if not q:
            continue
        if q.startswith(".") and p.endswith(q):
            return True
        if q in parts:
            return True
        if any(ch in q for ch in "*?[") and fnmatch.fnmatch(p, q):
            return True
    return any(p.endswith(ext) for ext in _PROTECTED_EXTS)


def _secret_rules(kind):
    """按 kind 过滤规则；返回 ([(名称, 正则, 遮罩方式)], 错误文本)。"""
    pats = _SECRET_PATTERNS
    if kind:
        k = str(kind).lower()
        pats = [p for p in pats if k in p[0].lower()]
        if not pats:
            return [], "[错误] 没有匹配的规则：%s" % kind
    return [(n, re.compile(p), s) for n, p, s in pats], ""


def _secret_files(root):
    """收集待扫文件；data/ 与 *.toml 不跳过，只是值会被强制遮罩。"""
    if os.path.isfile(root):
        return [root]
    files = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in _SKIP_DIRS]
        for f in fn:
            if os.path.splitext(f)[1].lower() in _SCAN_EXT:
                files.append(os.path.join(dp, f))
    return files


def _secret_scan(files, root, rules, cap, extra):
    """扫文件；返回 (hits, scanned, unread)。hits 同时保留原文与遮罩版。"""
    hits, scanned, unread = [], 0, []
    stop = max(1, int(cap)) * 3
    for fp in files[:4000]:
        try:
            if os.path.getsize(fp) > _MAX_FILE:
                continue
            rel = os.path.relpath(fp, root)
            guarded = _is_protected(rel, extra)
            with open(fp, "r", encoding="utf-8", errors="ignore") as fh:
                for no, line in enumerate(fh, 1):
                    if len(line) > 4000:
                        continue
                    for name, rx, _style in rules:
                        if rx.search(line):
                            raw = line.strip()[:110]
                            hits.append((rel, no, name, _mask_line(raw, rules),
                                         raw, guarded))
                            break
                    if len(hits) >= stop:
                        break
            scanned += 1
        except Exception as e:
            unread.append("%s（%s）" % (
                os.path.relpath(fp, root) if os.path.exists(fp) else fp,
                type(e).__name__))
            continue
        if len(hits) >= stop:
            break
    return hits, scanned, unread


def _secret_policy(extra):
    """把生效的「只给位置不给原文」规则写成可审计的一行。"""
    rules_txt = "、".join(
        list(_PROTECTED_DIRS) + ["*" + e for e in _PROTECTED_EXTS])
    if extra:
        rules_txt += "；自定义：" + "、".join(extra)
    return rules_txt


def _secret_report(hits, scanned, cap, show_values, extra, unread):
    """生成报告：位置照常列，值按策略遮罩。"""
    cap = max(1, int(cap))
    policy = _secret_policy(extra)
    if show_values:
        note = ("  脱敏：show_values=true，非高敏路径显示原文；"
                "高敏路径（%s）仍强制遮罩" % policy)
    else:
        note = ("  脱敏：默认只给位置+掩码；原文需 show_values=true；"
                "高敏路径（%s）无论 show_values 都强制遮罩" % policy)
    tail = ""
    if unread:
        tail = ("  读不了 %d 个文件（未计入扫描）：%s"
                % (len(unread), "；".join(unread[:3])))
    if not hits:
        body = ("[ok] 扫了 %d 个文件，没有发现敏感信息。[ok]\n"
                "  （说明：只按已知模式匹配，不能保证 100%% 干净）\n%s"
                % (scanned, note))
        return body + ("\n" + tail if tail else "")
    stat = Counter(h[2] for h in hits)
    head = ("值已遮罩" if not show_values else "按 show_values 展示")
    lines = ["[!!] 扫了 %d 个文件，命中 %d 处敏感信息（%s）："
             % (scanned, len(hits), head),
             "  类型分布：" + "、".join("%s %d" % (k, v)
                                  for k, v in stat.most_common()),
             note]
    guarded_n = sum(1 for h in hits if h[5])
    if guarded_n:
        lines.append("  其中 %d 处位于高敏路径：路径照常列出，值强制遮罩"
                     % guarded_n)
    for rel, no, name, masked, raw, guarded in hits[:cap]:
        txt = raw if (show_values and not guarded) else masked
        lines.append("  %s:%d  [%s]\n      %s" % (rel, no, name, txt))
    if len(hits) > cap:
        lines.append("  ...（还有 %d 处未显示）" % (len(hits) - cap))
    if tail:
        lines.append(tail)
    return "\n".join(lines)


@tool("sec_secrets",
      "扫描目录/文件里的敏感信息：API Key、私钥、硬编码密码、JWT、"
      "手机号等。limit 控制最多报几处。提交代码前跑一遍很值。"
      "**默认只回位置与掩码**，避免把密钥原文送进模型上下文；"
      "show_values=true 才显示原文（data/、*.toml、*.env 等高敏路径仍强制遮罩）；"
      "protect 可追加「只给位置不给原文」的路径/后缀（逗号分隔）",
      {"path": {"type": "string"}, "limit": {"type": "integer"},
       "kind": {"type": "string"}, "show_values": {"type": "boolean"},
       "protect": {"type": "string"}},
      ["path"])
def sec_secrets(path, limit=40, kind="", show_values=False, protect=""):
    root = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.exists(root):
        return "[错误] 路径不存在：%s" % root
    rules, err = _secret_rules(kind)
    if err:
        return err
    extra = [x.strip() for x in str(protect or "").split(",") if x.strip()]
    hits, scanned, unread = _secret_scan(
        _secret_files(root), root, rules, int(limit or 40), extra)
    return _secret_report(hits, scanned, int(limit or 40),
                          bool(show_values), extra, unread)


# 常见弱密码（取自公开的年度弱密码榜，只放最高频的一小撮）
_WEAK = {
    "123456", "password", "12345678", "qwerty", "123456789", "12345",
    "1234", "111111", "1234567", "dragon", "123123", "baseball",
    "abc123", "football", "monkey", "letmein", "696969", "shadow",
    "master", "666666", "qwertyuiop", "123321", "mustang", "1234567890",
    "michael", "654321", "pussy", "superman", "1qaz2wsx", "7777777",
    "fuckyou", "121212", "000000", "qazwsx", "123qwe", "killer",
    "trustno1", "jordan", "jennifer", "zxcvbnm", "asdfgh", "hunter",
    "buster", "soccer", "harley", "batman", "andrew", "tigger",
    "sunshine", "iloveyou", "2000", "charlie", "robert", "thomas",
    "hockey", "ranger", "daniel", "starwars", "klaster", "112233",
    "george", "asshole", "computer", "michelle", "jessica", "pepper",
    "1111", "zxcvbn", "555555", "11111111", "131313", "freedom",
    "777777", "pass", "fuck", "maggie", "159753", "aaaaaa",
    "ginger", "princess", "joshua", "cheese", "amanda", "summer",
    "love", "ashley", "nicole", "chelsea", "biteme", "matthew",
    "access", "yankees", "987654321", "dallas", "austin", "thunder",
    "taylor", "matrix", "admin", "root", "toor", "passw0rd", "p@ssw0rd",
}


@tool("sec_pw_strength",
      "评估密码强度：长度、字符集、是否常见弱密码、信息熵、估算离线破解"
      "时间。只做本地计算，不联网、不上传",
      {"password": {"type": "string"}}, ["password"])
def sec_pw_strength(password):
    s = str(password)
    n = len(s)
    classes = 0
    notes = []
    if re.search(r"[a-z]", s):
        classes += 26
    if re.search(r"[A-Z]", s):
        classes += 26
    if re.search(r"\d", s):
        classes += 10
    if re.search(r"[^A-Za-z0-9]", s):
        classes += 33
    classes = max(1, classes)

    ent = n * math.log2(classes) if n else 0.0
    # 离线爆破：假设每秒 100 亿次（现代 GPU 集群量级）
    guesses = (classes ** n) if n <= 12 else (2 ** ent)
    secs = guesses / 1e10 if guesses else 0
    if secs < 1:
        crack = "瞬时"
    elif secs < 3600:
        crack = "%.1f 分钟" % (secs / 60)
    elif secs < 86400:
        crack = "%.1f 小时" % (secs / 3600)
    elif secs < 31536000:
        crack = "%.1f 天" % (secs / 86400)
    elif secs < 31536000 * 100:
        crack = "%.1f 年" % (secs / 31536000)
    else:
        crack = "%.1e 年（实际上不可破解）" % (secs / 31536000)

    score = 0
    if n >= 8:
        score += 1
    if n >= 12:
        score += 1
    if n >= 16:
        score += 1
    if classes >= 36:
        score += 1
    if classes >= 60:
        score += 1
    if s.lower() in _WEAK:
        score = 0
        notes.append("[!!] 这是公开弱密码榜上的常客，直接判零分")
    if re.match(r"^(.)\1+$", s):
        score = min(score, 1)
        notes.append("[!!] 全是同一个字符重复")
    if re.match(r"^(0123456789|abcdefghij|qwertyuiop)", s.lower()):
        score = min(score, 1)
        notes.append("[!!] 键盘/数字顺序串")
    if re.match(r"^\d+$", s):
        score = min(score, 2)
        notes.append("[*] 纯数字，字典攻击最先试这类")
    if re.search(r"(?i)(password|admin|root|123456|qwerty)", s):
        notes.append("[*] 含常见词/常见数字")
    if n < 8:
        notes.append("[!!] 短于 8 位，多数系统直接拒绝")

    levels = ["极弱", "很弱", "弱", "中等", "较强", "强", "很强"]
    lv = levels[min(6, score)]
    body = ["[%s] 强度：%s（%d/6）" % ("!!" if score <= 2 else "ok", lv, score),
            "  长度   : %d" % n,
            "  字符集 : %d 种（大小写/数字/符号的组合）" % classes,
            "  信息熵 : %.1f bit" % ent,
            "  估算破解（离线 100 亿次/秒）：%s" % crack]
    body += ["  " + x for x in notes]
    if score <= 2:
        body.append("  建议：长度拉到 14 位以上，混三类字符，别用词典词")
    return "\n".join(body)


@tool("sec_cert",
      "检查 TLS 证书：主体、颁发者、有效期、是否过期、还剩几天。"
      "默认 443 端口",
      {"host": {"type": "string"}, "port": {"type": "integer"},
       "timeout": {"type": "integer"}},
      ["host"])
def sec_cert(host, port=443, timeout=8):
    import ssl
    h = str(host).strip()
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    cert, proto, cipher = None, "?", None
    try:
        with socket.create_connection((h, int(port or 443)),
                                      timeout=int(timeout or 8)) as sock:
            with ctx.wrap_socket(sock, server_hostname=h) as ss:
                proto = ss.version()
                cipher = ss.cipher()
    except Exception as e:
        return "[错误] 连不上 %s:%s -> %s: %s" % (h, port, type(e).__name__, e)

    # [2026-10-03 修] 上面为了让自签名/过期证书也能连上，把 verify_mode 设成
    # CERT_NONE；但这个模式下 getpeercert() **返回空 dict**，证书详情一个都
    # 取不到（实测就是「连上了但取不到详情」）。改成单独拉一次 PEM，再交给
    # CPython 自带的证书解析器，解出来的结构和 getpeercert() 完全一致。
    try:
        import tempfile
        pem = ssl.get_server_certificate((h, int(port or 443)),
                                         timeout=int(timeout or 8))
        with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False,
                                         encoding="ascii") as tf:
            tf.write(pem)
            tmp = tf.name
        try:
            cert = ssl._ssl._test_decode_cert(tmp)
        finally:
            try:
                os.unlink(tmp)
            except Exception as _e:
                _qnote(_e, "tools/secops.py:250")
    except Exception:
        cert = None

    if not cert:
        return ("[!!] 连上了（%s，%s）但取不到证书详情。\n"
                "  这种情况通常是自签名证书、或对端不是 TLS 服务"
                % (proto, cipher[0] if cipher else "?"))

    def _name(seq):
        out = []
        for rdn in seq or []:
            for k, v in rdn:
                out.append("%s=%s" % (k, v))
        return ", ".join(out) or "(无)"

    subj = _name(cert.get("subject"))
    iss = _name(cert.get("issuer"))
    lines = ["[ok] %s:%s" % (h, port),
             "  协议   : %s / %s" % (proto, cipher[0] if cipher else "?"),
             "  主体   : %s" % subj,
             "  颁发者 : %s" % iss]
    na = cert.get("notAfter")
    if na:
        try:
            exp = time.mktime(time.strptime(na, "%b %d %H:%M:%S %Y %Z"))
            left = (exp - time.time()) / 86400.0
            lines.append("  到期   : %s（还剩 %.1f 天）" % (na, left))
            if left < 0:
                lines.append("  [!!] 已经过期了！")
            elif left < 14:
                lines.append("  [!!] 不到两周就过期，赶紧续")
        except Exception:
            lines.append("  到期   : %s" % na)
    sans = cert.get("subjectAltName") or ()
    if sans:
        names = [v for _, v in sans][:12]
        lines.append("  SAN    : %s%s" % (", ".join(names),
                                          " ..." if len(sans) > 12 else ""))
    if subj == iss:
        lines.append("  [*] 自签名证书（主体和颁发者一样）")
    return "\n".join(lines)


_COMMON_PORTS = [
    21, 22, 23, 25, 53, 80, 110, 135, 139, 143, 443, 445, 587, 993, 995,
    1080, 1433, 1521, 1723, 2375, 3000, 3306, 3389, 5000, 5432, 5555, 5900,
    6379, 7001, 8000, 8080, 8081, 8443, 8888, 9000, 9090, 9200, 11211, 27017,
]
_HIGH_RISK = {21: "FTP 明文", 23: "Telnet 明文", 135: "RPC",
              139: "NetBIOS", 445: "SMB（勒索软件重灾区）",
              1433: "SQL Server", 2375: "Docker 未加密 API",
              3306: "MySQL", 3389: "远程桌面", 5432: "PostgreSQL",
              5900: "VNC", 6379: "Redis（常无密码）",
              11211: "Memcached", 27017: "MongoDB（常无密码）",
              5555: "ADB（安卓调试）", 9200: "Elasticsearch"}

# [2026-11-07 加·总预算] 两个扫描工具必须有自己上限：sec_portscan 上限
# 2000 个端口 × 5 秒、sec_hostscan 254 个地址 × 2 秒，串行最坏都是几十分钟，
# 远超全局工具超时（默认 30 秒）。撞上全局上限后外层放弃等待，但**线程还在
# 继续连**，用户看到的是「工具卡住、没有结果」。20 秒留 10 秒给解析与回执。
# 口径与 netops.Budget 一致：只认真实流逝时间。
_SCAN_BUDGET_S = 20.0


@tool("sec_portscan",
      "扫一台主机的端口通不通。ports 留空扫常见 39 个端口，也可写 "
      "'22,80,443' 或 '1-1024'。只连不做任何数据交互",
      {"host": {"type": "string"}, "ports": {"type": "string"},
       "timeout": {"type": "number"}},
      ["host"])
def sec_portscan(host, ports="", timeout=0.6):
    h = str(host).strip()
    spec = str(ports or "").strip()
    if not spec:
        plist = list(_COMMON_PORTS)
    elif "-" in spec and "," not in spec:
        try:
            a, b = spec.split("-", 1)
            plist = list(range(max(1, int(a)), min(65535, int(b)) + 1))
        except Exception:
            return "[错误] 端口范围格式不对：%s" % spec
    else:
        try:
            plist = [int(x) for x in spec.replace(" ", "").split(",") if x]
        except Exception:
            return "[错误] 端口列表格式不对：%s" % spec
    if len(plist) > 2000:
        return "[错误] 一次最多扫 2000 个端口（现在 %d 个）" % len(plist)

    t = max(0.05, min(5.0, float(timeout or 0.6)))
    # [2026-11-07 修·总预算] 每轮连接的实际超时都压进剩余预算，扫不完就如实说
    # 「已扫 N/M + 截断」，不能把没扫的端口含糊地当成「关闭」。
    b = Budget(_SCAN_BUDGET_S)
    opened, scanned = [], 0
    for p in plist:
        if b.expired():
            break
        scanned += 1
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(b.cap(t))
                if s.connect_ex((h, p)) == 0:
                    opened.append(p)
        except Exception as _e:
            _qnote(_e, "tools/secops.py:sec_portscan")
    cost = b.spent()
    trunc = ""
    if scanned < len(plist):
        trunc = ("总预算用尽：剩 %d 个端口未扫，"
                 "可调小 timeout 或分批再扫" % (len(plist) - scanned))
    if not opened:
        msg = ("[ok] %s：扫了 %d/%d 个端口，一个都没开"
               "（总预算 %.0f 秒，实测 %.1f 秒）\n"
               "  提示：目标可能开了防火墙，或超时设太短"
               % (h, scanned, len(plist), _SCAN_BUDGET_S, cost))
        return msg + ("\n  [截断] " + trunc if trunc else "")
    lines = ["[!!] %s：扫了 %d/%d 个端口，开了 %d 个"
             "（总预算 %.0f 秒，实测 %.1f 秒）"
             % (h, scanned, len(plist), len(opened), _SCAN_BUDGET_S, cost)]
    for p in opened:
        risk = _HIGH_RISK.get(p)
        lines.append("  %-6d %s" % (p, ("<- " + risk) if risk else ""))
    risky = [p for p in opened if p in _HIGH_RISK]
    if risky:
        lines.append("  [!!] 其中 %d 个属于高风险端口，确认是不是真需要对外开"
                     % len(risky))
    if trunc:
        lines.append("  [截断] " + trunc)
    return "\n".join(lines)


@tool("sec_hostscan",
      "发现局域网里有哪台设备在线（只扫最后一段 1~254）。"
      "网段写 '192.168.1' 会扫 192.168.1.1-254；"
      "probe_port 用来判断在线（默认 445，也可试 80/22）",
      {"subnet": {"type": "string"}, "probe_port": {"type": "integer"},
       "timeout": {"type": "number"}},
      ["subnet"])
def sec_hostscan(subnet, probe_port=445, timeout=0.35):
    pre = str(subnet).strip().rstrip(".")
    if pre.count(".") != 2:
        return ("[错误] 网段要写成前三段，例如 192.168.1（现在：%s）\n"
                "  用 127.0.0 可以自测" % subnet)
    port = int(probe_port or 445)
    t = max(0.05, min(2.0, float(timeout or 0.35)))
    # [2026-11-07 修·总预算] 254 个地址 × 2 秒最坏 8 分钟；同样压进总预算，
    # 探不完如实报「已探 N/254 + 截断」，不把没探的地址当成不在线。
    b = Budget(_SCAN_BUDGET_S)
    alive, probed = [], 0
    for i in range(1, 255):
        if b.expired():
            break
        probed += 1
        ip = "%s.%d" % (pre, i)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(b.cap(t))
                if s.connect_ex((ip, port)) == 0:
                    alive.append(ip)
        except Exception as _e:
            _qnote(_e, "tools/secops.py:sec_hostscan")
    cost = b.spent()
    trunc = ""
    if probed < 254:
        trunc = ("总预算用尽：剩 %d 个地址未探，"
                 "可调小 timeout 或分批再扫" % (254 - probed))
    if not alive:
        msg = ("[ok] %s.1-254：探了 %d/254 个地址，没探到在线设备"
               "（探针端口 %d，总预算 %.0f 秒，实测 %.1f 秒）\n"
               "  提示：很多设备不开 %d 端口。换 80 / 22 / 139 再试，"
               "或把超时调大点"
               % (pre, probed, port, _SCAN_BUDGET_S, cost, port))
        return msg + ("\n  [截断] " + trunc if trunc else "")
    head = ("[ok] %s.1-254：探了 %d/254 个地址，探到 %d 台在线"
            "（探针端口 %d，总预算 %.0f 秒，实测 %.1f 秒）"
            % (pre, probed, len(alive), port, _SCAN_BUDGET_S, cost))
    body = "\n  ".join(alive)
    return head + "\n  " + body + ("\n  [截断] " + trunc if trunc else "")


_SAFE_HEADERS = {
    "strict-transport-security": "强制 HTTPS（HSTS）",
    "content-security-policy": "内容安全策略（挡 XSS）",
    "x-content-type-options": "禁止 MIME 嗅探",
    "x-frame-options": "防点击劫持（iframe 嵌套）",
    "referrer-policy": "控制 Referer 泄漏",
    "permissions-policy": "限制摄像头/麦克风等权限",
    "cross-origin-opener-policy": "隔离跨源窗口",
}


@tool("sec_headers",
      "检查一个 HTTP 站点缺哪些安全响应头，并看服务端指纹有没有暴露",
      {"url": {"type": "string"}, "timeout": {"type": "integer"}},
      ["url"])
def sec_headers(url, timeout=12):
    u = str(url).strip()
    if not u.lower().startswith(("http://", "https://")):
        u = "https://" + u
    req = urllib.request.Request(u, method="GET",
                                 headers={"User-Agent": "Mozilla/5.0 xlly-audit"})
    try:
        with urllib.request.urlopen(req, timeout=int(timeout or 12)) as r:
            hdrs = {k.lower(): v for k, v in r.headers.items()}
            code = getattr(r, "status", 200)
    except Exception as e:
        return "[错误] 请求失败 %s -> %s: %s" % (u, type(e).__name__, e)

    have = [k for k in _SAFE_HEADERS if k in hdrs]
    miss = [k for k in _SAFE_HEADERS if k not in hdrs]
    lines = ["[ok] %s（HTTP %s）" % (u, code),
             "  已有的安全头 %d 个：" % len(have)]
    for k in have:
        lines.append("    + %-32s %s" % (k, str(hdrs[k])[:60]))
    if miss:
        lines.append("  [!!] 缺 %d 个：" % len(miss))
        for k in miss:
            lines.append("    - %-32s %s" % (k, _SAFE_HEADERS[k]))
    leaked = [k for k in ("server", "x-powered-by", "x-aspnet-version")
              if k in hdrs]
    if leaked:
        lines.append("  [*] 暴露了服务端指纹：")
        for k in leaked:
            lines.append("    %s: %s" % (k, hdrs[k]))
    if not miss and not leaked:
        lines.append("  [ok] 安全头齐全，也没泄漏指纹")
    return "\n".join(lines)


@tool("sec_entropy",
      "算一段数据的信息熵，判断它是明文、压缩包还是密文。"
      "熵接近 8 基本就是加密/压缩过的；低于 4 多半是自然语言。"
      "也能扫文件（给 path）",
      {"text": {"type": "string"}, "path": {"type": "string"}}, [])
def sec_entropy(text="", path=""):
    data = b""
    src = ""
    if path:
        p = os.path.abspath(os.path.expanduser(str(path)))
        if not os.path.exists(p):
            return "[错误] 文件不存在：%s" % p
        with open(p, "rb") as f:
            data = f.read(4 * 1024 * 1024)
        src = "%s（前 %d 字节）" % (os.path.basename(p), len(data))
    else:
        data = str(text).encode("utf-8")
        src = "输入文本（%d 字节）" % len(data)
    if not data:
        return "[错误] 没有数据"
    cnt = Counter(data)
    n = len(data)
    ent = -sum((c / n) * math.log2(c / n) for c in cnt.values())
    if ent > 7.5:
        guess = "加密数据 / 已压缩 / 随机字节"
    elif ent > 6.5:
        guess = "压缩过的文本，或含大量符号的代码"
    elif ent > 4.5:
        guess = "结构化文本 / 代码 / 二进制文件头"
    elif ent > 3.0:
        guess = "自然语言（中英文正常文本）"
    else:
        guess = "高度重复，或极短样本"
    top = cnt.most_common(5)
    top_txt = "、".join("%02x(%d)" % (b, c) for b, c in top)
    return ("[ok] %s\n"
            "  信息熵   : %.4f bit/字节（满值 8.0）\n"
            "  判断     : %s\n"
            "  字节种类 : %d / 256\n"
            "  最高频   : %s"
            % (src, ent, guess, len(cnt), top_txt))


@tool("sec_url_audit",
      "审一个 URL 像不像钓鱼：IP 直连、超长、编码藏字符、可疑顶级域、"
      "同形字、伪装子域等",
      {"url": {"type": "string"}}, ["url"])
def sec_url_audit(url):
    import urllib.parse
    u = str(url).strip()
    full = u if "://" in u else "http://" + u
    try:
        sp = urllib.parse.urlsplit(full)
    except Exception as e:
        return "[错误] URL 解析失败：%s" % e
    host = (sp.netloc or "").split(":")[0]
    flags = []

    if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", host):
        flags.append("[!!] 直接用 IP 访问，正规站点几乎不这样")
    if len(full) > 100:
        flags.append("[*] URL 很长（%d 字符），常用于藏参数" % len(full))
    if full.count("%") >= 6:
        flags.append("[!!] 大量 URL 编码（%d 处），可能在藏真实地址" % full.count("%"))
    if "@" in (sp.netloc or ""):
        flags.append("[!!] 带 @ 符号，真实主机在 @ 后面，是经典钓鱼手法")
    if host.count(".") >= 4:
        flags.append("[*] 子域层级过深（%d 层），常用于伪装" % host.count("."))
    if re.search(r"(?i)(login|verify|account|secure|update|bank|pay|signin)",
                 full):
        flags.append("[*] 含登录/账户/支付类关键词，钓鱼高发词")
    if re.search(r"\.(tk|ml|ga|cf|gq|xyz|top|buzz)$", host, re.I):
        flags.append("[!!] 免费/高滥用顶级域（.tk/.ml/.xyz 等）")
    if any(ch.isdigit() for ch in host.split(".")[0]) and \
            re.search(r"[a-z]", host.split(".")[0], re.I):
        flags.append("[*] 主域名里字母数字混排，像随机生成")
    if re.search(r"https?://[^/]*https?://", full):
        flags.append("[!!] 出现两个 http 前缀，典型的伪装跳转")
    for ch in host:
        if ord(ch) > 127:
            flags.append("[!!] 主机名含非 ASCII 字符，可能是同形字攻击")
            break

    lines = ["[ok] %s" % full,
             "  主机   : %s" % host,
             "  协议   : %s" % sp.scheme,
             "  路径   : %s" % (sp.path or "/")]
    if not flags:
        lines.append("  [ok] 没有命中任何已知钓鱼特征")
    else:
        lines.append("  [!!] 命中 %d 条可疑特征：" % len(flags))
        lines += ["    " + f for f in flags]
        lines.append("  提醒：这些只说明「像」，不代表一定有问题")
    return "\n".join(lines)


@tool("sec_filehash",
      "算文件的哈希，可用来校验下载完整性。"
      "compare 填期望值就自动比对；给多个文件用逗号分隔",
      {"path": {"type": "string"}, "algo": {"type": "string"},
       "compare": {"type": "string"}},
      ["path"])
def sec_filehash(path, algo="sha256", compare=""):
    name = str(algo or "sha256").lower()
    want = str(compare or "").strip().lower()
    out = []
    for p in [x.strip() for x in str(path).split(",") if x.strip()]:
        fp = os.path.abspath(os.path.expanduser(p))
        if not os.path.isfile(fp):
            out.append("  [!!] 不存在：%s" % fp)
            continue
        try:
            h = hashlib.new(name)
        except Exception:
            return "[错误] 不支持的算法：%s" % name
        try:
            with open(fp, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
        except Exception as e:
            out.append("  [!!] 读不了 %s：%s" % (fp, e))
            continue
        d = h.hexdigest()
        size = os.path.getsize(fp)
        line = "  %s\n    %s (%s)  %d 字节" % (os.path.basename(fp), d, name, size)
        if want:
            line += "\n    -> %s" % ("[ok] 与期望值一致"
                                     if d.lower() == want
                                     else "[!!] 与期望值不一致！文件可能被改动")
        out.append(line)
    head = "[ok] 算了 %d 个文件（%s）" % (len(out), name)
    return head + "\n" + "\n".join(out)
