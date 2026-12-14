"""USB 原始扇区读取：SCSI over USB Mass Storage（2026-09-30）。

为什么需要它（实测结论）：
    * Android 会把 U 盘挂到 /mnt/media_rw/<UUID>，但 **Termux 读不了那个挂载点**
      （实测 可读=False，属主 root + fuse/sdcardfs）
    * /dev 对 Termux 不可读 -> 不能直接 dd 块设备
    * 于是唯一能拿到**原始扇区**的通道是 termux-usb：
      它把 USB 设备 fd 交给子进程（-E 放进 TERMUX_USB_FD），
      我们再对 fd 做 USB Mass Storage Bulk-Only Transport —— 自己发 SCSI READ(10)。

**本模块只实现"读"。刻意不实现写。** 恢复场景绝不该向目标盘写任何东西，
少一个写函数就少一次误写的机会。

可验证性说明（重要）：
    * 报文组包（CBW/CSW/READ10）是**纯函数**，已用规范字段逐项断言验证。
    * 真正的 bulk 传输需要 fcntl.ioctl(USBDEVFS_BULK) + 真实 U 盘，
      **没有硬件无法验证**。这部分代码明确标注 UNVERIFIED，不要当成已测过。
"""
import os
import struct
import subprocess

# USB Mass Storage 类常量（USB MSC BOT 规范）
CBW_SIGN = 0x43425355      # "USBC"
CSW_SIGN = 0x53425355      # "USBS"

SCSI_READ10 = 0x28
SCSI_INQUIRY = 0x12
SCSI_READ_CAPACITY10 = 0x25

# Linux usbfs ioctl
USBDEVFS_BULK = 0xC0185502

DEFAULT_EP_IN = 0x81
DEFAULT_EP_OUT = 0x02


class UsbMassStorageError(Exception):
    pass


# ── 报文组包（纯函数，已验证）────────────────────

def build_cbw(cdb, data_len, direction_in=True, lun=0, tag=0x584C4C59):
    """组 Command Block Wrapper（31 字节，规范 5.1 节）。

    dCBWSignature 4 | dCBWTag 4 | dCBWDataTransferLength 4 |
    bmCBWFlags 1 | bCBWLUN 1(低4位) | bCBWCBLength 1(低5位) | CBWCB 16
    """
    cdb = bytes(cdb)
    if len(cdb) > 16:
        raise UsbMassStorageError("CDB 最长 16 字节")
    flags = 0x80 if direction_in else 0x00
    return struct.pack(
        "<IIIBBB", CBW_SIGN, tag, data_len,
        flags, lun & 0x0F, len(cdb)) + cdb.ljust(16, b"\x00")


def build_read10(lba, blocks, block_size=512, lun=0, tag=0x584C4C59):
    """SCSI READ(10)，操作码 0x28。字段按规范 SBC 排列。"""
    if blocks < 1:
        raise UsbMassStorageError("blocks 至少为 1")
    cdb = bytes([
        SCSI_READ10, 0,
        (lba >> 24) & 0xFF, (lba >> 16) & 0xFF,
        (lba >> 8) & 0xFF, lba & 0xFF,
        0,                                   # group number
        (blocks >> 8) & 0xFF, blocks & 0xFF,  # transfer length
        0,
    ])
    return build_cbw(cdb, blocks * block_size, True, lun, tag)


def build_inquiry(allocation_len=36, lun=0, tag=0x584C4C59):
    cdb = bytes([SCSI_INQUIRY, 0, 0, 0, allocation_len & 0xFF, 0])
    return build_cbw(cdb, allocation_len, True, lun, tag)


def build_read_capacity(lun=0, tag=0x584C4C59):
    cdb = bytes([SCSI_READ_CAPACITY10, 0, 0, 0, 0, 0, 0, 0, 0, 0])
    return build_cbw(cdb, 8, True, lun, tag)


def parse_csw(raw):
    """解析 Command Status Wrapper（13 字节），返回 (status, residue)。

    dCSWSignature 4 | dCSWTag 4 | dCSWDataResidue 4 | bCSWStatus 1
    status: 0=成功, 1=命令失败, 2=阶段错误
    """
    if len(raw) < 13:
        raise UsbMassStorageError(f"CSW 太短：{len(raw)} 字节")
    sign, tag, residue, status = struct.unpack("<IIIB", raw[:13])
    if sign != CSW_SIGN:
        raise UsbMassStorageError(f"CSW 签名错误：{sign:#010x}（期望 {CSW_SIGN:#010x}）")
    return status, residue


def parse_read_capacity(data):
    """解析 READ CAPACITY(10) 的 8 字节响应 -> (总扇区数, 扇区大小)。"""
    if len(data) < 8:
        raise UsbMassStorageError("READ CAPACITY 响应不足 8 字节")
    last_lba, block_len = struct.unpack(">II", data[:8])
    return last_lba + 1, block_len


# ── 传输层（UNVERIFIED：需要真实 U 盘）──────────

def bulk_transfer(fd, ep, buf, direction_in=True, timeout_ms=5000):
    """USBDEVFS_BULK ioctl 单次传输。

    ⚠️ 未用真实设备验证过。参数结构按 Linux usbdevice_fs.h：
       struct usbdevfs_bulktransfer {
           unsigned int ep; unsigned int len;
           unsigned int timeout; void *data;
       }
    """
    import array
    try:
        import fcntl
    except Exception:
        # [2026-10-02 win] fcntl 是 POSIX 专属。usb_scsi 本身面向 Linux/Android
        # 的 usbdevice_fs，Windows 上调用它是逻辑错误——这里给出明确报错，
        # 而不是抛一个让人摸不着头脑的 ModuleNotFoundError。
        raise RuntimeError(
            "usb_scsi 需要 POSIX 的 fcntl（仅 Linux/Android 可用），当前平台不支持"
        )
    d = array.array("B", bytes(buf))
    arg = struct.pack("<III", ep, len(buf), timeout_ms) + \
        struct.pack("<P", d.buffer_info()[0])
    n = fcntl.ioctl(fd, USBDEVFS_BULK, arg)
    return bytes(d[:n])


def read_sectors(fd, lba, blocks, block_size=512,
                 ep_in=DEFAULT_EP_IN, ep_out=DEFAULT_EP_OUT,
                 tag=0x584C4C59):
    """对已打开的 usb fd 读若干扇区。⚠️ 未用真实设备验证。"""
    cbw = build_read10(lba, blocks, block_size, tag=tag)
    bulk_transfer(fd, ep_out, cbw, direction_in=False)
    data = bulk_transfer(fd, ep_in, bytes(blocks * block_size), True)
    csw = bulk_transfer(fd, ep_in, bytes(13), True)
    status, residue = parse_csw(csw)
    if status != 0:
        raise UsbMassStorageError(f"SCSI READ 失败，CSW status={status}")
    return data


def probe_device(device, ep_in=DEFAULT_EP_IN, ep_out=DEFAULT_EP_OUT):
    """通过 termux-usb 起子进程，对设备做 INQUIRY 探测。

    ⚠️ 未用真实设备验证。需要 U 盘插上，且 termux-usb 能列出它。
    返回 (ok, 描述)
    """
    if subprocess.run(["sh", "-c", "command -v termux-usb"],
                      capture_output=True, timeout=5).returncode != 0:
        return False, "缺少 termux-usb（pkg install termux-api）"
    path = _helper_path()
    try:
        r = subprocess.run(
            ["termux-usb", "-E", "-e", f"{_python()} {path}",
             str(device), str(ep_in), str(ep_out)],
            capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return False, "termux-usb 超时（可能在等授权弹窗，请点允许）"
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    return r.returncode == 0, out


def _python():
    import shutil
    return shutil.which("python3") or "python3"


def _helper_path():
    try:
        from .. import config as _cfg
        root = _cfg.ROOT_DIR
    except Exception:
        root = os.path.expanduser("~/.xlly_harness")
    path = os.path.join(root, "usb_probe.py")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    src = '''"""termux-usb 子进程：对 TERMUX_USB_FD 做 SCSI INQUIRY 探测。⚠️未验证"""
import os, sys, struct, fcntl

USBDEVFS_BULK = 0xC0185502
CBW_SIGN, CSW_SIGN = 0x43425355, 0x53425355

def bulk(fd, ep, buf, timeout_ms=5000):
    import array
    d = array.array("B", bytes(buf))
    arg = struct.pack("<III", ep, len(buf), timeout_ms) + \\
        struct.pack("<P", d.buffer_info()[0])
    n = fcntl.ioctl(fd, USBDEVFS_BULK, arg)
    return bytes(d[:n])

def cbw(cdb, dlen):
    return struct.pack("<IIIBBB", CBW_SIGN, 0x41424344, dlen, 0x80, 0, len(cdb)) \\
        + bytes(cdb).ljust(16, b"\\x00")

def try_eps(fd, ep_in, ep_out):
    # INQUIRY
    bulk(fd, ep_out, cbw([0x12,0,0,0,36,0], 36))
    data = bulk(fd, ep_in, bytes(36))
    cswr = bulk(fd, ep_in, bytes(13))
    sign, tag, res, st = struct.unpack("<IIIB", cswr[:13])
    if sign != CSW_SIGN:
        raise OSError("CSW 签名错")
    if st != 0:
        raise OSError("INQUIRY status=%d" % st)
    vend = data[8:16].decode("latin-1", "replace").strip()
    prod = data[16:32].decode("latin-1", "replace").strip()
    # READ CAPACITY
    bulk(fd, ep_out, cbw([0x25,0,0,0,0,0,0,0,0,0], 8))
    cap = bulk(fd, ep_in, bytes(8))
    bulk(fd, ep_in, bytes(13))
    last, blen = struct.unpack(">II", cap[:8])
    print("OK ep_in=%#x ep_out=%#x" % (ep_in, ep_out))
    print("vendor=%r product=%r" % (vend, prod))
    print("sectors=%d block=%d bytes" % (last + 1, blen))

def main():
    fd = int(os.environ.get("TERMUX_USB_FD", "0"))
    ep_in = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0x81
    ep_out = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x02
    try:
        try_eps(fd, ep_in, ep_out)
        return 0
    except OSError as e:
        print("FAILED ep_in=%#x ep_out=%#x: %s" % (ep_in, ep_out, e))
        return 1

sys.exit(main())
'''
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    return path
