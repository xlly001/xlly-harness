"""数据恢复引擎：从原始扇区/镜像里找回已删除的文件（2026-09-30）。

为什么需要它：
    U 盘上"删了"的文件，数据其实还在扇区里。挂载点只能看到活文件系统视图，
    看不到已删内容。要恢复必须**绕过文件系统读原始扇区**，然后：
      1. 解析 FAT/exFAT 目录表，找标记为已删除（0xE5 / 未分配）的条目
      2. 对没有目录记录的，用特征雕刻（file carving）按文件头尾找回来
    本模块实现这两条，纯标准库，无第三方依赖（Termux 里装不了 photorec 等工具）。

设计：输入可以是**文件路径**（镜像/设备节点）或**已打开的文件对象**，
      所以同一套逻辑既能跑磁盘镜像，也能跑 termux-usb 传进来的设备 fd。
"""
import json
import os
import sys

# ── 常见文件类型的特征（头/尾）用于雕刻 ──────────
SIGNATURES = [
    ("jpg",  b"\xff\xd8\xff", b"\xff\xd9", 0),
    ("png",  b"\x89PNG\r\n\x1a\n", b"IEND\xaeB`\x82", 0),
    ("gif",  b"GIF89a", b"\x00\x3b", 0),
    ("gif",  b"GIF87a", b"\x00\x3b", 0),
    ("pdf",  b"%PDF-", b"%%EOF", 0),
    ("zip",  b"PK\x03\x04", b"PK\x05\x06", 0),
    ("docx", b"PK\x03\x04", b"PK\x05\x06", 0),   # zip 容器
    ("rar",  b"Rar!\x1a\x07", None, 0),
    ("7z",   b"7z\xbc\xaf\x27\x1c", None, 0),
    ("mp3",  b"ID3", None, 0),
    ("mp4",  b"\x00\x00\x00\x18ftyp", None, 0),
    ("text", None, None, 0),                       # 文本靠启发式，单独处理
]


def open_source(path):
    """打开镜像/设备为可读写二进制对象。设备节点需要 r+b，镜像文件也是。"""
    p = os.path.expanduser(str(path))
    if not os.path.exists(p):
        raise FileNotFoundError(p)
    return open(p, "r+b")


# ── FAT12/16/32 解析 ────────────────────────────

class Fat:
    """最小 FAT 解析器，够用来列目录和读簇。"""

    def __init__(self, fh):
        self.fh = fh
        self.fh.seek(0)
        bs = self.fh.read(512)
        if len(bs) < 512 or bs[510:512] != b"\x55\xaa":
            raise ValueError("不是有效的 FAT 卷（缺 0x55AA 引导签名）")
        self.bytes_per_sector = int.from_bytes(bs[11:13], "little")
        self.sectors_per_cluster = bs[13]
        self.reserved_sectors = int.from_bytes(bs[14:16], "little")
        self.num_fats = bs[16]
        self.root_entries = int.from_bytes(bs[17:19], "little")
        total16 = int.from_bytes(bs[19:21], "little")
        fatsz16 = int.from_bytes(bs[22:24], "little")
        total32 = int.from_bytes(bs[32:36], "little")
        fatsz32 = int.from_bytes(bs[36:40], "little")
        root_cluster = int.from_bytes(bs[44:48], "little")   # FAT32 专用
        self.fat_size = fatsz32 or fatsz16
        total = total32 or total16
        if self.bytes_per_sector == 0 or self.sectors_per_cluster == 0:
            raise ValueError("FAT 引导扇区字段异常")
        self.fat_start = self.reserved_sectors * self.bytes_per_sector
        self.root_start = (self.reserved_sectors
                           + self.num_fats * self.fat_size) * self.bytes_per_sector
        self.root_sectors = ((self.root_entries * 32)
                             + self.bytes_per_sector - 1) // self.bytes_per_sector
        self.data_start = self.root_start + self.root_sectors * self.bytes_per_sector
        if total:
            self.cluster_count = (total - (self.root_start // self.bytes_per_sector)
                                  - self.root_sectors) // self.sectors_per_cluster
        else:
            self.cluster_count = 0
        # [2026-09-30 fix] FAT32 没有固定根目录区：根目录是一条从
        # root_cluster 开始的簇链。原来按 FAT12/16 的固定区去读，导致
        # 合成镜像上"根目录解析到 0 个条目"。判据用 root_entries==0。
        self.is_fat32 = (self.root_entries == 0)
        self.root_cluster = root_cluster if self.is_fat32 else 0
        self.fat_type = 32 if self.is_fat32 else \
            (16 if self.cluster_count >= 4085 else 12)
        self.cluster_size = self.bytes_per_sector * self.sectors_per_cluster

    def cluster_offset(self, cluster):
        return self.data_start + (cluster - 2) * self.cluster_size

    def read_cluster(self, cluster):
        self.fh.seek(self.cluster_offset(cluster))
        return self.fh.read(self.cluster_size)

    def fat_entry(self, cluster):
        if self.fat_type == 32:
            off = self.fat_start + cluster * 4
            self.fh.seek(off)
            v = int.from_bytes(self.fh.read(4), "little")
            return v & 0x0FFFFFFF
        if self.fat_type == 16:
            off = self.fat_start + cluster * 2
            self.fh.seek(off)
            return int.from_bytes(self.fh.read(2), "little")
        # FAT12
        off = self.fat_start + cluster + cluster // 2
        self.fh.seek(off)
        v = int.from_bytes(self.fh.read(2), "little")
        return (v >> 4) if (cluster & 1) else (v & 0x0FFF)

    def read_chain(self, start, max_clusters=4096):
        """顺着簇链读数据。"""
        out = bytearray()
        c = start
        seen = set()
        while 2 <= c < 0x0FFFFFF0 and c not in seen:
            seen.add(c)
            out += self.read_cluster(c)
            if len(seen) > max_clusters:
                break
            c = self.fat_entry(c)
        return bytes(out)

    def iter_root(self):
        """产出**根目录**的 32 字节目录项。

        FAT32：根目录是一条簇链（从 root_cluster 开始）。
        FAT12/16：根目录在固定区域（root_start / root_sectors）。
        """
        if self.is_fat32:
            if not 2 <= self.root_cluster < 0x0FFFFFF0:
                return []
            data = self.read_chain(self.root_cluster)
            return [data[i:i + 32] for i in range(0, len(data), 32)]
        self.fh.seek(self.root_start)
        raw = self.fh.read(self.root_sectors * self.bytes_per_sector)
        return [raw[i:i + 32] for i in range(0, len(raw), 32)]

    def iter_subdir(self, cluster):
        data = self.read_chain(cluster)
        return [data[i:i + 32] for i in range(0, len(data), 32)]


def _lfn_parts(entry):
    """从 LFN 目录项提取一段 UTF-16 字符。"""
    seq = entry[1:11] + entry[14:26] + entry[28:32]
    try:
        return seq.decode("utf-16-le", "ignore").rstrip("\x00\uffff")
    except Exception:
        return ""


def parse_deleted(entries, _depth=0):
    """从目录项序列里解析出所有条目，标记已删除的。

    FAT 里删除文件是把首字节改成 0xE5，簇链在 FAT 表里被清零——
    所以**文件名还能恢复，但簇链丢了**。这正是为什么还需要 carving。
    """
    out = []
    lfn = []           # 待拼接的长文件名片段
    for e in entries:
        if not e or len(e) < 32:
            continue
        first = e[0]
        attr = e[11]
        if first == 0x00:
            break                      # 目录结束
        if attr == 0x0F:               # LFN 片段
            lfn.append((e[0], _lfn_parts(e)))
            continue
        if attr & 0x08:                # 卷标，跳过
            lfn = []
            continue
        deleted = (first == 0xE5)
        # 删除时首字节被改成 0xE5，**第一个字符不可恢复**。老实显示成 ?
        # 而不是把 0xE5 当成 latin-1 解码出一个假字符（会显示成 "å"）。
        name_b = bytearray(e[:8])
        ext_b = bytearray(e[8:11])
        if deleted:
            name_b[0:1] = b"?"
            if not bytes(name_b).strip(b"? "):
                name_b[0:1] = b"_"
        name = bytes(name_b).decode("latin-1").rstrip(" ")
        ext = bytes(ext_b).decode("latin-1").rstrip(" ")
        short = (name + ("." + ext if ext else ""))
        long_name = ""
        if lfn:
            parts = sorted(lfn, key=lambda x: x[0] & 0x3F)
            long_name = "".join(p for _, p in parts).strip()
        lfn = []
        cluster = (int.from_bytes(e[26:28], "little") << 16
                   | int.from_bytes(e[20:22], "little"))
        size = int.from_bytes(e[28:32], "little")
        out.append({
            "name": long_name or short,
            "short": short,
            "deleted": deleted,
            "dir": bool(attr & 0x10),
            "cluster": cluster,
            "size": size,
            "first_byte": first,
        })
    return out


# ── 特征雕刻（carving）：不依赖文件系统 ──────────

def carve(chunks, sigs=None, max_size=64 * 1024 * 1024, min_size=64):
    """在字节流里按特征找回文件。

    chunks: 可迭代的 bytes（分块读，避免整盘载入内存）
    返回: [(ext, offset, data_bytes)]
    """
    sigs = sigs or [s for s in SIGNATURES if s[1] and s[2]]
    buf = bytearray()
    base_off = 0
    found = []
    for ch in chunks:
        buf += ch
        # 在缓冲区里找头
        progressed = True
        while progressed and len(buf) >= 2:
            progressed = False
            best = None
            for ext, head, tail, _ in sigs:
                i = buf.find(head)
                if i >= 0 and (best is None or i < best[0]):
                    best = (i, ext, head, tail)
            if best is None:
                # 保留最后一段防止特征跨块
                if len(buf) > 64:
                    base_off += len(buf) - 32
                    del buf[:-32]
                break
            i, ext, head, tail = best
            ti = buf.find(tail, i + len(head))
            if ti < 0:
                if len(buf) - i > max_size:      # 超限，放弃这个头
                    base_off += i + 1
                    del buf[:i + 1]
                    progressed = True
                break
            end = ti + len(tail)
            size = end - i
            if size >= min_size:
                found.append((ext, base_off + i, bytes(buf[i:end])))
                base_off += end
                del buf[:end]
            else:
                base_off += i + 1
                del buf[:i + 1]
            progressed = True
    return found


def carve_text(chunks, min_len=64, encoding="utf-8", max_results=200):
    """扫描可打印文本段——恢复没有任何特征头的已删文本。

    为什么单独做：纯文本（.txt/.csv/.log/配置）没有魔数，特征雕刻抓不到。
    而"删了但数据还在"的场景里，文本恰恰最常见。按连续可打印字节的
    长度阈值来切段，再按 UTF-8 解码验证，能捞回大部分。
    """
    out = []
    cur = bytearray()

    def flush():
        if len(cur) >= min_len:
            try:
                txt = bytes(cur).decode(encoding, "strict")
            except UnicodeDecodeError:
                try:
                    txt = bytes(cur).decode(encoding, "replace")
                except Exception:
                    txt = ""
            if txt.strip():
                out.append({"offset": cur_start[0], "size": len(cur),
                            "text": txt})
        cur.clear()

    cur_start = [0]
    pos = 0
    for ch in chunks:
        for b in ch:
            if b in (9, 10, 13) or 32 <= b < 127 or b >= 0x80:
                if not cur:
                    cur_start[0] = pos
                cur.append(b)
            else:
                flush()
            pos += 1
            if len(out) >= max_results:
                return out
    flush()
    return out[:max_results]


def iter_file_chunks(fh, offset=0, length=None, chunk=1024 * 1024):
    fh.seek(offset)
    remaining = length
    while True:
        n = chunk if remaining is None else min(chunk, remaining)
        if n <= 0:
            break
        b = fh.read(n)
        if not b:
            break
        yield b
        if remaining is not None:
            remaining -= len(b)


def scan_report(path, fat_scan=True, do_carve=True, do_text=True,
                max_carve_mb=64, progress=None):
    """一站式扫描：FAT 已删条目 + 特征雕刻 + 文本段扫描。返回结构化结果。"""
    res = {"path": str(path), "deleted_entries": [], "carved": [],
           "texts": [], "errors": [], "note": ""}
    with open_source(path) as fh:
        total = _size(fh)
        limit = max_carve_mb * 1024 * 1024
        scan_len = min(limit, total) if total else limit
        if fat_scan:
            try:
                fat = Fat(fh)
                res["fs"] = {
                    "type": f"FAT{fat.fat_type}",
                    "bytes_per_sector": fat.bytes_per_sector,
                    "cluster_size": fat.cluster_size,
                    "clusters": fat.cluster_count,
                }
                ents = parse_deleted(fat.iter_root())
                res["deleted_entries"] = [e for e in ents if e["deleted"]
                                          and not e["dir"]]
                res["all_entries"] = ents
            except Exception as e:
                res["errors"].append(f"FAT 解析失败：{type(e).__name__}: {e}")
                res["fs"] = None
        if do_carve:
            fh.seek(0)
            for ext, off, data in carve(iter_file_chunks(fh, 0, scan_len)):
                res["carved"].append({"type": ext, "offset": off,
                                      "size": len(data), "_data": data})
        if do_text:
            fh.seek(0)
            res["texts"] = carve_text(iter_file_chunks(fh, 0, scan_len))
    if progress:
        progress(res)
    return res


def _size(fh):
    try:
        cur = fh.tell()
        fh.seek(0, os.SEEK_END)
        n = fh.tell()
        fh.seek(cur)
        return n
    except Exception:
        return None


def save_recovered(items, outdir):
    """把雕刻结果落盘，返回写入的文件列表。"""
    os.makedirs(outdir, exist_ok=True)
    written = []
    for i, it in enumerate(items):
        data = it.get("_data")
        if not data:
            continue
        name = f"recovered_{i:04d}.{it['type']}"
        p = os.path.join(outdir, name)
        with open(p, "wb") as f:
            f.write(data)
        written.append({"file": p, "size": len(data), "offset": it["offset"]})
    return written
