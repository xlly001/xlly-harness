"""Windows 文件搬运与占用排查：带校验的复制 / 目录对比 / 谁占着文件。

[2026-10-02 新增 · 第四批] 便携版最常干的两件事：
    把东西拷到 U 盘、把 U 盘的东西拷回本机。
拷完不校验等于没拷——所以 win_copy 默认带哈希校验。

[2026-11-07 P0 修] 校验口径从「文件数 + 总大小」改成**逐文件 SHA256**：
    旧实现只比 `Measure-Object Count/Sum`，实测把「同名同大小但内容已损坏」
    的副本判成 VALID——而这正是拷 U 盘最需要拦下的情况（坏块、写一半断电）。
    现在先按大小预筛（大小不同直接判不同），大小相同才读内容算 SHA256；
    读不了的文件如实列进「校验未完成」，不冒充通过。

win_diff 用来回答「这两个目录是不是一样」，比人眼一行行对快。
win_lock 用来回答「这文件删不掉是谁占着」——Windows 的经典问题。
"""
from __future__ import annotations

import hashlib
import os

from .registry import tool
from .win_common import admin_hint, human_bytes, ps, q, run

#: 比对结果里每类差异最多列多少条（其余只报数字，避免刷屏）。
_LIST_CAP = 20


def _sha256(path, chunk=1 << 20):
    """流式算 SHA256。

    用 sha256 而不是 md5：FIPS 合规模式会直接禁掉 md5，那样校验会以
    `ValueError` 的形式崩掉——校验工具自己崩掉比不校验更糟。
    """
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(chunk), b""):
            h.update(blk)
    return h.hexdigest()


def _manifest(root):
    """目录 -> `{相对路径: (大小, 绝对路径)}`，返回 `(items, errors)`。

    读不了的目录/文件写进 errors 往上抛，不用 `SilentlyContinue` 把它变成
    「少几个文件」——那会让校验在缺文件时仍然报通过。
    """
    items, errors = {}, []

    def _bad(e):
        errors.append("%s: %s" % (getattr(e, "filename", None) or "?", e))

    for dp, dns, fns in os.walk(root, onerror=_bad, followlinks=False):
        dns.sort()
        for fn in sorted(fns):
            ap = os.path.join(dp, fn)
            rel = os.path.relpath(ap, root).replace(os.sep, "/")
            try:
                items[rel] = (os.path.getsize(ap), ap)
            except OSError as e:
                errors.append("%s: %s" % (rel, e))
    return items, errors


def _cmp_trees(a, b, use_hash=True):
    """逐文件比对两个目录，返回差异字典（含 `ok` 总判定）。"""
    ma, ea = _manifest(a)
    mb, eb = _manifest(b)
    common = sorted(set(ma) & set(mb))
    size_diff, hash_diff, hash_err, hashed = [], [], [], 0
    for rel in common:
        if ma[rel][0] != mb[rel][0]:
            size_diff.append(rel)
            continue
        if not use_hash:
            continue
        try:
            hashed += 1
            if _sha256(ma[rel][1]) != _sha256(mb[rel][1]):
                hash_diff.append(rel)
        except OSError as e:
            hash_err.append("%s: %s" % (rel, e))
    cmp = {
        "only_a": sorted(set(ma) - set(mb)),
        "only_b": sorted(set(mb) - set(ma)),
        "size_diff": size_diff,
        "hash_diff": hash_diff,
        "hash_err": hash_err,
        "read_err": ea + eb,
        "count_a": len(ma), "count_b": len(mb),
        "bytes_a": sum(v[0] for v in ma.values()),
        "bytes_b": sum(v[0] for v in mb.values()),
        "hashed": hashed,
    }
    cmp["ok"] = not (cmp["only_a"] or cmp["only_b"] or size_diff
                     or hash_diff or hash_err or cmp["read_err"])
    return cmp


def _cmp_lines(cmp, std):
    """把差异字典渲染成给人看的行；每类差异最多列 `_LIST_CAP` 条。"""
    lines = [std,
             "A 侧 %d 个文件 / %s；B 侧 %d 个文件 / %s；实际读内容 %d 个"
             % (cmp["count_a"], human_bytes(cmp["bytes_a"]),
                cmp["count_b"], human_bytes(cmp["bytes_b"]), cmp["hashed"])]

    def _sec(title, names):
        if not names:
            return
        lines.append("%s：%d 个" % (title, len(names)))
        lines.extend("  " + n for n in names[:_LIST_CAP])
        if len(names) > _LIST_CAP:
            lines.append("  ...（另有 %d 个未列出）" % (len(names) - _LIST_CAP))

    _sec("只在 A 有", cmp["only_a"])
    _sec("只在 B 有", cmp["only_b"])
    _sec("大小不同", cmp["size_diff"])
    _sec("同名同大小但内容不同（SHA256 不一致）", cmp["hash_diff"])
    _sec("无法读取（这些文件没校验到，不能算通过）",
         cmp["read_err"] + cmp["hash_err"])
    return lines


@tool("win_copy",
      "复制文件/目录并校验：src 源，dst 目标，verify 默认 true"
      "（拷完逐文件 SHA256 比对：先按大小预筛，大小相同才读内容），"
      "robocopy 模式支持断点续传和大量文件。mirror=true 时镜像（会删除目标多余文件）。"
      "用于拷 U 盘这类「不能拷坏」的场景。",
      {"src": {"type": "string"}, "dst": {"type": "string"},
       "verify": {"type": "boolean"}, "mirror": {"type": "boolean"}},
      ["src", "dst"])
def win_copy(src, dst, verify=True, mirror=False):
    s = os.path.abspath(src)
    d = os.path.abspath(dst)
    if not os.path.exists(s):
        return "[错误] 源不存在：%s" % s
    if os.path.isfile(s):
        # robocopy 只认目录，单文件走 Copy-Item
        if os.path.isdir(d):
            target = os.path.join(d, os.path.basename(s))
        else:
            target = d
            parent = os.path.dirname(target)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
        rc, out = ps("Copy-Item -LiteralPath %s -Destination %s -Force"
                     % (q(s), q(target)), timeout=900)
        if rc != 0:
            return "[错误] 复制失败：%s" % admin_hint(out)
        if not verify:
            return ("[ok] 已复制：%s -> %s\n"
                    "（verify=false：未校验内容完整性，只保证 Copy-Item 没报错）"
                    % (s, target))
        try:
            g1, g2 = _sha256(s), _sha256(target)
        except OSError as e:
            return ("[!!] 复制完成但**校验未完成**：%s: %s\n"
                    "源   %s\n目标 %s\n"
                    "下一步：确认目标文件没被杀软/占用锁定后重跑本工具"
                    % (type(e).__name__, e, s, target))
        same = g1 == g2
        return "[%s] 复制%s校验（标准：SHA256）\n源   %s\n目标 %s" % (
            "ok" if same else "!!", "通过" if same else "不一致！", g1, g2)
    if mirror:
        args = ["robocopy", s, d, "/E", "/Z", "/R:1", "/W:1", "/NP", "/NFL", "/NDL", "/MIR"]
    else:
        # robocopy 参数：/E 含空目录 /Z 断点续传 /R:1 /W:1 少重试 /NP 不显示百分比
        args = ["robocopy", s, d, "/E", "/Z", "/R:1", "/W:1", "/NP", "/NFL", "/NDL"]
    rc, out = run(args, timeout=1800)
    # robocopy 返回码 <8 都算成功（1=有文件复制，2=有额外文件，3=两者都有…）
    ok = rc < 8
    tail = "\n".join([l for l in (out or "").splitlines() if l.strip()][-8:])
    if not ok:
        return "[错误] 复制失败（robocopy rc=%d）\n%s" % (rc, admin_hint(tail))
    if not verify:
        return ("[ok] 已复制：%s -> %s\n%s\n"
                "（verify=false：未校验内容完整性，只保证 robocopy rc<8）"
                % (s, d, tail))
    cmp = _cmp_trees(s, d, use_hash=True)
    body = "\n".join(_cmp_lines(
        cmp, "校验标准：逐文件 SHA256（大小不同直接判不同；大小相同才读内容）"))
    if cmp["ok"]:
        return "[ok] 复制完成，校验通过\n%s\n源   %s\n目标 %s" % (body, s, d)
    return ("[!!] 复制完成但校验未通过\n%s\n源   %s\n目标 %s\n"
            "下一步：\n"
            "  1) 重跑本工具（robocopy /Z 会续传，只补差异文件）\n"
            "  2) 源文件若在复制期间被写入，先停掉写方再拷\n"
            "  3) 「无法读取」多为杀软/占用锁定，解锁后重跑"
            % (body, s, d))


@tool("win_diff",
      "对比两个目录（或两个文件）：列出只在 A 有、只在 B 有、以及同名但内容不同的文件。"
      "内容判定标准：大小不同直接判「不同」；大小相同则比对 SHA256（hash=false 时"
      "只比大小，并在结果里标明未校验内容）。",
      {"a": {"type": "string"}, "b": {"type": "string"},
       "hash": {"type": "boolean"}},
      ["a", "b"])
def win_diff(a, b, hash=True):
    pa, pb = os.path.abspath(a), os.path.abspath(b)
    for p in (pa, pb):
        if not os.path.exists(p):
            return "[错误] 路径不存在：%s" % p
    use_hash = bool(hash)
    std = ("对比标准：大小不同即判不同；大小相同比对 SHA256"
           if use_hash else
           "对比标准：**只比对大小**（hash=false，未校验内容完整性）")
    if os.path.isfile(pa) and os.path.isfile(pb):
        sa, sb = os.path.getsize(pa), os.path.getsize(pb)
        lines = [std, "A %s（%s）" % (pa, human_bytes(sa)),
                 "B %s（%s）" % (pb, human_bytes(sb))]
        if sa != sb:
            return "\n".join(lines + ["结论：内容不同（大小不同）"])
        if not use_hash:
            return "\n".join(lines + ["结论：大小相同；内容未校验（hash=false）"])
        try:
            same = _sha256(pa) == _sha256(pb)
        except OSError as e:
            return "\n".join(lines + ["[!!] 读取失败，无法比对：%s: %s"
                                      % (type(e).__name__, e)])
        return "\n".join(lines + ["结论：%s" % ("内容相同" if same
                                               else "内容不同（大小相同，SHA256 不一致）")])
    if os.path.isfile(pa) or os.path.isfile(pb):
        return ("[错误] 两侧类型不一致，没法比：A 是%s，B 是%s\n"
                "要么两个都是目录，要么两个都是文件"
                % ("文件" if os.path.isfile(pa) else "目录",
                   "文件" if os.path.isfile(pb) else "目录"))
    cmp = _cmp_trees(pa, pb, use_hash=use_hash)
    body = "\n".join(_cmp_lines(cmp, std))
    verdict = ("结论：两个目录一致" if cmp["ok"] else
               "结论：两个目录不一致（差异见上）")
    if not use_hash and cmp["ok"]:
        verdict = ("结论：大小层面无差异；**内容未校验**（hash=false），"
                   "要查同大小损坏请用默认 hash=true")
    return body + "\n" + verdict


@tool("win_lock",
      "查文件被谁占用（删不掉/改不了时用）：path 传文件或目录。"
      "先试独占打开判断是否被锁，再找出加载了同名模块的进程。",
      {"path": {"type": "string"}},
      ["path"])
def win_lock(path):
    p = os.path.abspath(path)
    if not os.path.exists(p):
        return "[错误] 路径不存在：%s" % p
    name = os.path.basename(p.rstrip("\\/"))
    script = (
        "$p = %s;"
        "try { $fs = [System.IO.File]::Open($p, 'Open', 'ReadWrite', 'None');"
        "  $fs.Close(); 'LOCKED: no（当前没有被独占占用）' }"
        "catch { 'LOCKED: yes（被占用）' };"
        "'--- 加载了同名模块的进程 ---';"
        "$n = %s;"
        "$found = Get-Process -ErrorAction SilentlyContinue | "
        "Where-Object { $_.ProcessName -like ('*' + $n.Split('.')[0] + '*') } | "
        "Select-Object -First 10;"
        "if (-not $found) { '（按名字没匹配到，可能被系统或服务持有）' } else { "
        "$found | ForEach-Object { '  ' + $_.ProcessName + '  PID=' + $_.Id } }"
        % (q(p), q(name)))
    return ps(script, timeout=60)[1] or "[ok] 没查到结果"
