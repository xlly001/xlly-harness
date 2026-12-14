"""数据恢复工具：从 U 盘/镜像里找回已删除的文件（2026-09-30）。

面向的场景：U 盘上删了文件，挂载点看是没了，但扇区上数据还在。
挂载点只能看到"活文件系统视图"，所以必须**绕过文件系统读原始扇区**，
再靠三条互补的路子找回：FAT 已删条目、特征雕刻、无特征文本扫描。

现实约束（实测，必须让调用方知道）：
    * Termux **打不开 /dev 块设备**（/dev Permission denied），
      所以不能直接 `dd` 整个 U 盘
    * 无 /dev/fuse、内核无 exfat/ntfs -> 自己挂载不可行
    * 可行路径：① 用 Android 已挂载的卷路径（若 Termux 有权读）
                ② 通过 termux-usb 把设备 fd 交给本模块扫
本模块只负责"给我一个能读的字节源，我就能扫"，不假设字节源怎么来的。
"""

import os

from .registry import tool
from . import recovery as _rec

# [2026-10-02 跨平台] 同上，改用家目录推导
OUT_DIR = os.path.join(os.path.expanduser("~"), ".xlly_recovered")


@tool("recovery_targets",
      "列出可以做数据恢复的字节源：已挂载的外部卷、块设备（若可见）、"
      "以及已有的镜像文件。恢复前先调它。",
      {}, [])
def _targets():
    lines = ["【可恢复的字节源】"]

    # 1. 已挂载的外部卷（Android 挂载的 U 盘/SD）
    mounted = []
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="ignore") as f:
            for ln in f:
                parts = ln.split()
                if len(parts) < 3:
                    continue
                dev, mnt = parts[0], parts[1]
                if mnt.startswith("/mnt/media_rw/") or \
                        (mnt.startswith("/storage/") and "emulated" not in mnt):
                    mounted.append((dev, mnt))
    except OSError as e:
        from ..quiet import note as _qnote
        _qnote(e, "recovery_tools:mounts")

    if mounted:
        lines.append(f"\n【已挂载的外部卷】{len(mounted)} 个")
        for dev, mnt in sorted(set(mounted)):
            readable = os.access(mnt, os.R_OK)
            lines.append(f"  - {mnt}  (设备 {dev})  可读={readable}")
            if os.access(mnt, os.W_OK):
                lines.append("      ⚠️ 可写：恢复期间不要往这个卷写东西，"
                             "否则会覆盖要找回的数据")
    else:
        lines.append("\n【已挂载的外部卷】无"
                     "（插上 U 盘后再看；Android 通常会自动挂载）")

    # 2. 块设备可见性（通常是不可见的，明确告知）
    blk = [p for p in ("/dev/block/vold", "/dev/block") if os.path.exists(p)]
    lines.append(f"\n【原始块设备】{'可见：' + ', '.join(blk) if blk else '不可见'}")
    if not blk:
        lines.append("  （Termux 无 /dev 读权限，这是 Android 安全模型的限制。"
                     "要读原始扇区需走 termux-usb 拿设备 fd）")

    # 3. 已有镜像
    imgs = []
    for d in (OUT_DIR, os.path.expanduser("~/storage/downloads"),
              os.path.expanduser("~/storage/shared")):
        if os.path.isdir(d):
            for fn in os.listdir(d):
                if fn.lower().endswith((".img", ".dd", ".raw", ".bin")):
                    imgs.append(os.path.join(d, fn))
    if imgs:
        lines.append(f"\n【已有镜像文件】{len(imgs)} 个")
        for i in imgs[:10]:
            lines.append(f"  - {i}")

    lines.append(f"\n输出目录：{OUT_DIR}")
    lines.append("用法：先用 recovery_scan 只读扫描（不改动任何数据），"
                 "再用 recovery_save 把结果落盘。")
    return "\n".join(lines)


def _resolve_source(path):
    p = os.path.expanduser(str(path or "").strip())
    if not p:
        return None, "[错误] 需要 source（字节源路径，用 recovery_targets 查）"
    if not os.path.exists(p):
        return None, (f"[错误] 路径不存在：{p}\n"
                      f"先跑 recovery_targets 看有哪些可用字节源。")
    if os.path.isdir(p):
        return None, (f"[错误] {p} 是目录。数据恢复需要**字节源**"
                      f"（块设备或磁盘镜像），不能直接扫目录——"
                      f"目录视图看不到已删文件。")
    if not os.access(p, os.R_OK):
        return None, f"[错误] 没有读权限：{p}（Termux 可能无权读该卷）"
    return p, None


@tool("recovery_scan",
      "只读扫描一个字节源，找回已删除的文件。三条路子：FAT 已删目录条目、"
      "按文件特征雕刻、无特征文本扫描。**不改动源数据**。",
      {"source": {"type": "string"}, "max_mb": {"type": "string"},
       "text": {"type": "string"}}, ["source"])
def _scan(source, max_mb="64", text="true"):
    p, err = _resolve_source(source)
    if err:
        return err
    try:
        mb = max(1, min(int(str(max_mb)), 4096))
    except Exception:
        mb = 64
    do_text = str(text).strip().lower() not in ("0", "false", "no")
    try:
        rep = _rec.scan_report(p, fat_scan=True, do_carve=True,
                              do_text=do_text, max_carve_mb=mb)
    except PermissionError:
        return (f"[错误] 无权限读取 {p}。\n"
                f"若这是 Android 挂载的 U 盘，Termux 可能无权直读；"
                f"考虑用 termux-usb 走设备 fd。")
    except Exception as e:
        from ..quiet import note as _qnote
        _qnote(e, "recovery_tools:scan")
        return f"[错误] 扫描失败：{type(e).__name__}: {e}"

    out = [f"扫描：{p}"]
    fs = rep.get("fs")
    if fs:
        out.append(f"  文件系统：{fs['type']}  {fs['bytes_per_sector']}B/扇区  "
                   f"{fs['cluster_size']}B/簇  {fs['clusters']} 簇")
    else:
        out.append("  文件系统：未识别（可能不是 FAT，或引导区损坏）")
    for e in rep.get("errors", []):
        out.append(f"  ⚠️ {e}")

    de = rep.get("deleted_entries") or []
    out.append(f"\n【已删目录条目】{len(de)} 个"
               + ("（文件名可恢复，首字符因 0xE5 覆盖已丢失）" if de else ""))
    for e in de[:20]:
        out.append(f"  - {e['name']}  cluster={e['cluster']} "
                   f"size={e['size']}B")

    cv = rep.get("carved") or []
    out.append(f"\n【特征雕刻】{len(cv)} 个文件")
    for c in cv[:20]:
        out.append(f"  - {c['type']}  offset={c['offset']}  {c['size']}B")

    tx = rep.get("texts") or []
    if do_text:
        out.append(f"\n【文本段】{len(tx)} 段")
        for t in tx[:5]:
            head = t["text"][:60].replace("\n", " ")
            out.append(f"  - offset={t['offset']} {t['size']}B: {head}…")

    total = len(de) + len(cv) + len(tx)
    out.append(f"\n合计可恢复线索 {total} 条。")
    if total:
        out.append("用 recovery_save 落盘（默认只存有实际数据的条目）。")
    else:
        out.append("没找到线索。可能原因：数据已被新写入覆盖；"
                   "或 max_mb 太小没扫到；或文件系统不是 FAT。")
    return "\n".join(out)


@tool("recovery_save",
      "把扫描结果落盘到本地目录。可指定只保存某类（jpg/文本等）。",
      {"source": {"type": "string"}, "types": {"type": "string"},
       "max_mb": {"type": "string"}, "outdir": {"type": "string"}},
      ["source"])
def _save(source, types="", max_mb="64", outdir=""):
    p, err = _resolve_source(source)
    if err:
        return err
    try:
        mb = max(1, min(int(str(max_mb)), 4096))
    except Exception:
        mb = 64
    only = {t.strip().lower() for t in str(types).split(",") if t.strip()}
    try:
        rep = _rec.scan_report(p, fat_scan=True, do_carve=True,
                              do_text=True, max_carve_mb=mb)
    except Exception as e:
        from ..quiet import note as _qnote
        _qnote(e, "recovery_tools:save.scan")
        return f"[错误] 扫描失败：{type(e).__name__}: {e}"

    dest = os.path.expanduser(str(outdir).strip()) if outdir else OUT_DIR
    items = []
    for c in rep.get("carved") or []:
        if only and c["type"] not in only:
            continue
        items.append(c)
    written = _rec.save_recovered(items, dest)

    # 文本段单独存（它们不是文件，是内容片段）
    tcount = 0
    if not only or "text" in only or "txt" in only:
        tdir = os.path.join(dest, "texts")
        os.makedirs(tdir, exist_ok=True)
        for i, t in enumerate(rep.get("texts") or []):
            fp = os.path.join(tdir, f"text_{i:04d}.txt")
            try:
                with open(fp, "w", encoding="utf-8") as f:
                    f.write(t["text"])
                tcount += 1
            except OSError as e:
                from ..quiet import note as _qnote
                _qnote(e, "recovery_tools:save.text")

    lines = [f"已恢复到 {dest}",
             f"  文件：{len(written)} 个",
             f"  文本段：{tcount} 个"]
    for w in written[:15]:
        lines.append(f"  - {os.path.basename(w['file'])}  {w['size']}B")
    if not written and not tcount:
        lines.append("  （没有可落盘的内容）")
    lines.append("提示：恢复出的文件先改名/校验再使用，"
                 "雕刻出的容器类型文件（zip/docx）可能不完整。")
    return "\n".join(lines)


@tool("recovery_howto",
      "数据恢复怎么做、为什么有些路走不通。第一次做恢复时先看这个。",
      {}, [])
def _howto():
    return "\n".join([
        "U 盘数据恢复（删了但扇区上还在）",
        "",
        "一、为什么不能直接复制挂载点",
        "   挂载点是**活文件系统视图**，已删文件的目录项没了、簇链也清了，",
        "   所以从挂载点看不到、也复制不出来。必须读原始扇区。",
        "",
        "二、本机的硬约束（实测）",
        "   * /dev 不可读 -> Termux 打不开块设备，不能直接 dd 整盘",
        "   * 无 /dev/fuse、内核无 exfat/ntfs -> 无法自己挂载",
        "   * 所以：要么用 Android 已挂载且 Termux 有权读的卷路径，",
        "     要么走 termux-usb 把设备 fd 交给恢复引擎。",
        "",
        "三、可行步骤",
        "   1. 插上 U 盘，等 Android 挂载好",
        "   2. recovery_targets   看有没有可读的卷/字节源",
        "   3. recovery_scan      只读扫描，先看有多少线索",
        "   4. recovery_save      落盘到 ~/.xlly_recovered",
        "",
        "四、重要：立刻停止写这个盘",
        "   恢复成功率跟「删了之后写了多少新数据」直接相关。",
        "   每写一个新文件，就可能覆盖掉想找回的内容。",
        "   如果数据重要，**先做整盘镜像**再对镜像操作。",
        "",
        "五、能恢复什么",
        "   * FAT 目录项还在 -> 文件名（首字符丢失）+ 大小可恢复",
        "   * 有特征头尾（jpg/png/pdf/zip/mp4…）-> 雕刻可恢复",
        "   * 纯文本（txt/csv/log）-> 按可打印段扫描恢复",
        "   * 已被覆盖 -> 无法恢复，任何工具都做不到",
    ])
