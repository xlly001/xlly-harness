"""安全工具桥接 + APK 静态审计。

[2026-10-03 新增] 两块能力：

1) apk_audit —— 把人工做过一遍的 APK 静态分析流程固化成工具。
   之前查一个可疑包要跑七八条命令，现在一条出报告：
   清单/权限/组件/签名/域名与接口/可疑 API 特征。

2) sec_bridge —— 桥接系统里已有的成熟安全工具。白名单**以本模块的 `_BRIDGE`
   为准**，这里不再重复枚举（两处名单必然漂移）。本项目零第三方依赖，不重造
   这些轮子；工具不在就告诉你怎么装（pkg install），在就直接调用并整理输出。

[!] 边界：全部为只读分析或对**自己拥有/已获授权**目标的操作。
    不提供批量爆破编排、不生成攻击载荷、不做提权持久化。
"""
import os
import re
import shutil
import struct
import subprocess
import zipfile

from .registry import tool
from ..quiet import note as _qnote


def _run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"[超时] 超时（{timeout}s）"
    except Exception as e:
        return False, f"[错误] {type(e).__name__}: {e}"
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        return False, f"[错误] 退出码 {r.returncode}：{(err or out)[:200]}"
    return True, out


# 常见的可疑特征：名字 -> 正则
_SUSPECT = [
    ("运行时加载 dex/class", rb"loadDex|DexClassLoader|PathClassLoader|loadClass"),
    ("动态安装包", rb"PackageInstaller|installPackage|\.apk"),
    ("反射调用", rb"Class\.forName|getDeclaredMethod|invoke\("),
    ("加密常量", rb"AES/|DES/|RSA/|Cipher\.getInstance"),
    ("获取设备标识", rb"getImei|getDeviceId|ANDROID_ID|getSubscriberId"),
    ("读取短信/联系人", rb"content://sms|content://contacts|READ_SMS|READ_CONTACTS"),
    ("无障碍服务", rb"AccessibilityService|BIND_ACCESSIBILITY_SERVICE"),
    ("悬浮窗", rb"SYSTEM_ALERT_WINDOW|TYPE_APPLICATION_OVERLAY|setOverlay"),
    ("root/模拟器检测", rb"isRooted|/system/bin/su|isEmulator|Build\.FINGERPRINT"),
    ("WebView JS 桥", rb"addJavascriptInterface|setJavaScriptEnabled"),
]


@tool("apk_audit",
      "对一个 APK 做静态审计（只读，不运行它）：包名版本、申请的权限、组件、"
      "签名特征、内嵌域名与接口、可疑 API 特征。"
      "拿到不明来源的安装包、想快速判断它危不危险时用。",
      {"path": {"type": "string"}}, ["path"])
def _apk_audit(path):
    p = (path or "").strip()
    if not p or not os.path.isfile(p):
        return f"[错误] 找不到文件：{p}"
    try:
        z = zipfile.ZipFile(p)
    except Exception as e:
        return f"[错误] 不是有效的 APK/ZIP：{e}"

    # [2026-10-18 修·句柄泄漏] 这里原来打开 ZipFile 后从不 close：每审计一个 APK 泄漏一个 fd，
    # Windows 上还会一直锁着那个 .apk（删不掉/移不走），直到进程退出。用 try/finally 兜住所有 return。
    try:
        lines = [f"[APK 审计] {os.path.basename(p)}",
                 f"  大小: {os.path.getsize(p)/1024:.1f} KB"]

        names = z.namelist()
        dexes = sorted(n for n in names if re.match(r"classes\d*\.dex$", n))
        lines.append(f"  条目: {len(names)} 个，dex: {', '.join(dexes) if dexes else '无'}")

        blob = b""
        for d in dexes:
            try:
                blob += z.read(d)
            except Exception as _e:
                _qnote(_e, "tools/sec_bridge.py:80")

        # 权限与组件：优先用 aapt（能解析二进制清单），没有就退回字符串扫描
        if shutil.which("aapt"):
            ok, out = _run(["aapt", "dump", "permissions", p], timeout=30)
            if ok and out:
                perms = re.findall(r"uses-permission: name='([^']+)'", out)
                dangerous = [x for x in perms if re.search(
                    r"SYSTEM_ALERT_WINDOW|QUERY_ALL_PACKAGES|READ_SMS|READ_CONTACTS|"
                    r"ACCESS_FINE_LOCATION|RECORD_AUDIO|CAMERA|READ_PHONE_STATE|"
                    r"WRITE_EXTERNAL_STORAGE|PACKAGE_USAGE_STATS|REQUEST_INSTALL_PACKAGES", x)]
                lines.append(f"  权限: {len(perms)} 项")
                for x in perms[:16]:
                    mark = "[!!]" if x in dangerous else "    "
                    lines.append(f"    {mark} {x.replace('android.permission.', '')}")
                if dangerous:
                    lines.append("    ^ 带 [!!] 的是需要留意的敏感权限")
            ok2, out2 = _run(["aapt", "dump", "badging", p], timeout=30)
            if ok2:
                for key, label in [("package: name=", "包名"), ("versionName=", "版本名"),
                                   ("sdkVersion:", "最低 SDK"), ("targetSdkVersion:", "目标 SDK")]:
                    m = re.search(re.escape(key) + r"'?([^'\s]+)", out2)
                    if m:
                        lines.append(f"  {label}: {m.group(1)}")
                la = re.search(r"launchable-activity: name='([^']+)'", out2)
                if la:
                    lines.append(f"  启动页: {la.group(1)}")
        else:
            lines.append("  （没装 aapt，跳过了精细清单解析：pkg install aapt）")

        # 域名 / URL
        hosts = {}
        for m in re.finditer(rb"https?://([A-Za-z0-9\.\-]{4,60})", blob):
            h = m.group(1).decode("ascii", "ignore").lower()
            hosts[h] = hosts.get(h, 0) + 1
        if hosts:
            top = sorted(hosts.items(), key=lambda x: -x[1])[:12]
            lines.append("  内嵌域名：")
            for h, c in top:
                flag = " [!!]" if re.search(r"\.top$|\.xyz$|\.tk$|\.cn\.$|^\d+\.\d+", h) or len(h.split(".")[0]) > 14 else ""
                lines.append(f"    {c:3d}x  {h}{flag}")

        # 可疑 API 特征
        hits = []
        for label, pat in _SUSPECT:
            c = len(re.findall(pat, blob))
            if c:
                hits.append((label, c))
        if hits:
            lines.append("  可疑特征：")
            for label, c in hits:
                lines.append(f"    {c:4d} 处  {label}")
        else:
            lines.append("  可疑特征：没扫到")

        # 签名
        certs = [n for n in names if re.search(r"META-INF/.*\.(RSA|DSA|EC)$", n, re.I)]
        lines.append("  签名: " + (certs[0] if certs else "未签名（或用了 v2/v3 方案）"))

        score = len(hits) + (2 if any("QUERY_ALL_PACKAGES" in x for x in
                                      re.findall(r"uses-permission: name='([^']+)'", blob.decode("latin-1", "ignore"))) else 0)
        if score >= 6:
            lines.append("")
            lines.append("  [!!] 综合：可疑特征偏多，建议别在常用机上安装。")
        elif score >= 3:
            lines.append("")
            lines.append("  [!] 综合：有一些需要留意的点，装之前想清楚。")
        return "\n".join(lines)
    finally:
        try:
            z.close()
        except Exception as _e_close:                        # noqa: BLE001
            _qnote(_e_close, "tools/sec_bridge:apk_audit:close")


# 允许桥接的外部工具白名单（只读分析/常规网络调试类）
_BRIDGE = {
    "nmap":       ("nmap", "端口与服务扫描（需 pkg install nmap）"),
    # [2026-11-07 移除] sqlmap 是 SQL 注入利用工具（能自动注入并取数据），
    # 没有防御性用途；与 hydra 同类，一并移出白名单，不要再加回来。
    # [2026-11-07 移除] hydra 是批量口令爆破工具。本项目红线禁止提供攻击
    # 技术、禁止协助攻击，密码爆破没有正当用途；不要再加回白名单。
    "nikto":      ("nikto", "Web 服务器配置扫描（需 pkg install nikto）"),
    "whois":      ("whois", "域名注册信息（需 pkg install whois）"),
    "dig":        ("dig", "DNS 查询（需 pkg install dnsutils）"),
    "nslookup":   ("nslookup", "DNS 查询（需 pkg install dnsutils）"),
    "traceroute": ("traceroute", "路由追踪（需 pkg install traceroute）"),
    "nc":         ("nc", "TCP/UDP 连通与横幅（需 pkg install netcat-openbsd）"),
    "tcpdump":    ("tcpdump", "抓包（需 pkg install tcpdump，通常要 root/adb）"),
    "openssl":    ("openssl", "证书查询/编解码（需 pkg install openssl-tool）"),
    "ssh-keygen": ("ssh-keygen", "密钥生成（已内置）"),
}


@tool("sec_tools",
      # 描述由 `_BRIDGE` 现场拼出（导入时算一次），白名单改了就自动同步，不再手写枚举。
      "看看手机上装了哪些安全工具（" + " / ".join(_BRIDGE) + "），"
      "没装的会给出安装命令。想用某个工具前先跑这个。",
      {}, [])
def _sec_tools():
    lines = ["[安全工具可用性]"]
    have, miss = 0, 0
    for key, (binname, desc) in _BRIDGE.items():
        path = shutil.which(binname)
        if path:
            have += 1
            lines.append(f"  [ok] {key:<11} {path}")
        else:
            miss += 1
            pkg = desc.split("需 ")[1].rstrip("）") if "需 " in desc else "?"
            lines.append(f"  [--] {key:<11} 未安装 -> {pkg}")
    lines.append("")
    lines.append(f"  已装 {have} 个，缺 {miss} 个。装法：pkg install <包名>（或 apt install）")
    lines.append("  提示：Termux 的源里没有的（如 nmap 部分版本），可用 proot 发行版装。")
    return "\n".join(lines)


@tool("sec_run",
      "调用桥接的外部安全工具。tool 取白名单里的名字（先跑 sec_tools 看有哪些），"
      "args 是原样传给它的参数，例如 tool='nmap', args='-sT -Pn -p 80,443 192.168.1.1'。"
      "只允许白名单工具，只对你拥有或已授权的目标使用。",
      {"tool": {"type": "string"}, "args": {"type": "string"},
       "timeout": {"type": "integer"}}, ["tool", "args"])
def _sec_run(tool, args, timeout=120):
    name = (tool or "").strip().lower()
    a = (args or "").strip()
    if name not in _BRIDGE:
        return ("[错误] 不在白名单里。可用：" + " / ".join(sorted(_BRIDGE)) +
                "\n  （不开放任意命令，避免变成万能执行器）")
    binname = _BRIDGE[name][0]
    if not shutil.which(binname):
        pkg = _BRIDGE[name][1].split("需 ")[1].rstrip("）") if "需 " in _BRIDGE[name][1] else "?"
        return f"[错误] {binname} 没装。装法：{pkg}"
    if not a:
        return "[错误] args 不能空"
    # 基本护栏：不允许管道/重定向/命令串联，避免被当成 shell
    if re.search(r"[|;&`$><]", a):
        return "[错误] args 里不允许出现 | ; & ` $ > < —— 这里只传参数，不跑 shell"
    import shlex
    try:
        argv = [binname] + shlex.split(a)
    except Exception as e:
        return f"[错误] 参数解析失败：{e}"
    ok, out = _run(argv, timeout=int(timeout or 120))
    if not ok:
        return out
    return f"[ok] {name} 输出：\n" + (out if out else "(无输出)")[:3500]
