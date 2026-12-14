"""调用 Android 原生文件/相册选择器。

修复说明：
  旧实现误用 `termux-dialog -t file`，但 termux-dialog 并不支持 file 类型，
  实际会弹出文本输入框并返回空，被当成"用户取消"。
  正确方式是 `termux-storage-get`：它会拉起系统文件选择器，
  用户选中的文件内容被复制到指定路径，之后即可正常读取。
"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import json
import os
import re
import shutil
import subprocess
import time

MIME_MAP = {
    "image": "image/*",
    "video": "video/*",
    "audio": "audio/*",
    "pdf":   "application/pdf",
    "text":  "text/*",
    "any":   "*/*",
}

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".heif"}

PICK_DIR = os.path.join(os.path.expanduser("~"), "storage", "shared",
                        "Download", "xlly_picked")


def available():
    """本平台能不能弹系统文件选择器。

    [2026-10-02 跨平台] 原来只看 termux-storage-get —— Windows 上永远
    返回 False，工具层于是直接报「缺少 termux-api」，选择器根本走不到。
    现在按平台判断：Windows 看有没有 PowerShell（它带 WinForms）。
    """
    if os.name == "nt":
        return bool(shutil.which("powershell") or shutil.which("pwsh"))
    return shutil.which("termux-storage-get") is not None


def _ensure_dir():
    try:
        os.makedirs(PICK_DIR, exist_ok=True)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/media_picker:38")
    return PICK_DIR


# [2026-09-28] 此处原有旧版 _storage_get（timeout=180），已被下方同名新函数
# （timeout=300）覆盖，属死代码（lint 报 "redefinition of unused"）。已删除。
# 新函数逻辑更完整：轮询等待 API 应用写入 + 搬回 Termux 内，请以它为准。


def _sniff_ext(path):
    """按文件头判断真实扩展名。"""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except Exception:
        return None
    # 图片
    if head[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[:2] == b"BM":
        return ".bmp"
    if head[4:12].find(b"ftyp") != -1:
        return ".heic"
    # 文档与压缩
    if head[:4] == b"%PDF":
        return ".pdf"
    if head[:4] == b"PK\x03\x04" or head[:4] == b"PK\x05\x06":
        return ".zip"
    if head[:2] == b"\x1f\x8b":
        return ".gz"
    if head[:4] == b"Rar!":
        return ".rar"
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return ".7z"
    # 音视频（常见容器）
    if head[4:8] == b"ftyp":
        return ".mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".mkv"
    if head[:4] == b"OggS":
        return ".ogg"
    if head[:3] == b"ID3" or head[:2] == b"\xff\xfb":
        return ".mp3"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav"
    # 文本类粗判
    try:
        sample = head[:16]
        if sample and all(9 <= b < 127 or b in (10, 13) for b in sample):
            return ".txt"
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/media_picker:95")
    return None


def _finalize(raw_path, prefix="picked"):
    """按文件头把临时文件改成正确扩展名。返回最终路径。"""
    ext = _sniff_ext(raw_path)
    if not ext:
        return raw_path
    base = raw_path
    # 去掉中转用的 .raw 后缀，避免出现 xxx.raw.jpg
    if base.lower().endswith(".raw"):
        base = base[:-4]
    if base.lower().endswith(ext):
        if base != raw_path:
            try:
                os.replace(raw_path, base)
            except Exception:
                return raw_path
        return base
    final = base + ext
    try:
        os.replace(raw_path, final)
        return final
    except Exception:
        return raw_path


try:
    from .. import config as _cfg
    UPLOAD_DIR = os.path.join(_cfg.ROOT_DIR, "uploads")
except Exception:
    UPLOAD_DIR = os.path.join(os.path.expanduser("~"), ".xlly_harness", "uploads")
# 选择器由 com.termux.api 应用写文件，它无权写 Termux 私有目录，
# 因此先用共享存储做中转，再由 Termux 搬进 uploads。
STAGE_DIR = "/storage/emulated/0/Download/xlly_picked"


def _ensure_upload_dir():
    try:
        os.makedirs(UPLOAD_DIR, exist_ok=True)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/media_picker:133")
    return UPLOAD_DIR


def _ensure_stage_dir():
    try:
        os.makedirs(STAGE_DIR, exist_ok=True)
        return True
    except Exception:
        return False


def _toast(msg):
    try:
        subprocess.run(["termux-toast", "-s", msg],
                       capture_output=True, timeout=6,
                       stdin=subprocess.DEVNULL)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/media_picker:151")


def _storage_get(out_path, timeout=300):
    """拉起 Android 原生文件选择器，把选中文件写到 out_path。

    关键点（这也是旧版一直返回空的原因）：
      - termux-storage-get 会把目标路径通过广播交给 com.termux.api 应用，
        由该应用把选中文件写进去。该应用是独立 APK，写不了
        /data/data/com.termux/ 私有目录，所以目标必须放在共享存储。
      - 命令本身不阻塞，实际写入由 API 应用在用户选完后完成，需轮询等待。
      这里做两步：先让选择器写进共享存储临时区，再搬回 Termux 内。
    返回 (ok, info)：ok=True 时 info 为最终路径，否则为错误说明。
    """
    if not available():
        return False, "缺少 termux-storage-get（请执行 pkg install termux-api）"

    if not _ensure_stage_dir():
        return False, (f"共享存储不可写：{STAGE_DIR}\n"
                       "请确认 Termux 已获取存储权限（termux-setup-storage）。")

    ts = time.strftime("%Y%m%d_%H%M%S")
    stage = os.path.join(STAGE_DIR, f"picked_{ts}.raw")
    for p in (stage,):
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "cli/media_picker:179")

    _toast("请在系统选择器里选择文件")
    try:
        subprocess.Popen(["termux-storage-get", stage],
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL)
    except Exception as e:
        return False, f"调用失败：{e}"

    # 轮询等待 API 应用把文件写入共享存储
    deadline = time.time() + max(30, int(timeout))
    while time.time() < deadline:
        if os.path.isfile(stage) and os.path.getsize(stage) > 0:
            break
        time.sleep(0.5)
    else:
        # 兜底：若 API 应用直接把文件写到了 Termux 侧
        if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
            return True, out_path
        return False, ("选择器未返回文件（用户取消，或 Termux:API 应用"
                       "缺少存储权限）")

    # 从共享存储搬回 Termux 私有目录
    _ensure_upload_dir()
    final_raw = os.path.join(UPLOAD_DIR, f"picked_{ts}.raw")
    try:
        shutil.move(stage, final_raw)
    except Exception:
        # 搬不动就直接用共享存储里的文件
        try:
            shutil.copy2(stage, final_raw)
            os.remove(stage)
        except Exception:
            return True, stage
    return True, final_raw


def pick_native(kind="file", timeout=300):
    """打开系统选择器选一个文件，返回 (path, error)。

    Windows：走 PowerShell + WinForms，直接用原路径（不做搬运——
    电脑上文件本来就在本地，没有 Android 那套共享存储的中转问题）。
    Android：走 termux-storage-get，存到 ~/.xlly_harness/uploads/。
    """
    if os.name == "nt":
        try:
            paths = _pick_windows(multi=False, kind=kind)
        except RuntimeError as e:
            return None, str(e)
        if not paths:
            return None, "用户取消"
        p = paths[0]
        try:
            size = os.path.getsize(p)
        except Exception:
            # [2026-10-02] 路径拿到但读不了——区分开说，别和「取消」混在一起
            return None, "拿到的路径无法读取：%s" % p
        if size <= 0:
            return None, "选中的文件是 0 字节：%s" % p
        return p, None
    ts = time.strftime("%Y%m%d_%H%M%S")
    raw = os.path.join(UPLOAD_DIR, f"picked_{ts}.raw")
    ok, info = _storage_get(raw, timeout=timeout)
    if not ok:
        return None, info
    final = _finalize(info, prefix="picked")
    try:
        size = os.path.getsize(final)
    except Exception:
        size = 0
    if size <= 0:
        return None, "选择器返回了空文件"
    return final, None


def pick_image(multi=True, max_n=5):
    """打开系统选择器选图片，返回路径列表。

    [2026-10-02 跨平台] Windows 走 PowerShell + WinForms，
    过滤条件限定为图片后缀；Android 仍走 termux-storage-get。
    """
    if os.name == "nt":
        try:
            return _pick_windows(multi=multi, kind="image")
        except RuntimeError as e:
            raise RuntimeError(str(e))
    _ensure_dir()
    picked = []
    limit = max_n if multi else 1
    for i in range(limit):
        ts = time.strftime("%Y%m%d_%H%M%S")
        raw = os.path.join(PICK_DIR, f"img_{ts}_{i}.raw")
        if os.path.exists(raw):
            try:
                os.remove(raw)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "cli/media_picker:251")
        ok, info = _storage_get(raw)
        if not ok:
            if not picked and info and info != "已取消":
                raise RuntimeError(info)
            break
        final = _finalize(raw, prefix="img")
        picked.append(final)
        if not multi:
            break
        # 多选：本轮继续弹，用户直接取消即结束
    return picked


def _powershell_available():
    return shutil.which("powershell") or shutil.which("pwsh")


def _pick_windows(multi=True, kind="any"):
    """Windows 原生文件选择器（PowerShell + WinForms OpenFileDialog）。

    [2026-10-02 新增] 此前电脑版完全没有选文件能力：pick_file 走的是
    Termux 的 termux-storage-get，Windows 上直接失灵。

    为什么不用 tkinter：便携运行时是 python.org 的 embeddable 版，
    默认不带 tcl/tk，import tkinter 会失败。Windows 必带 PowerShell
    和 .NET，走它最稳。

    为什么加 -STA：WinForms 的对话框要求 STA 线程模型，
    MTA 下 ShowDialog 会直接抛异常。
    """
    import base64
    import tempfile
    import time as _t
    exe = _powershell_available()
    if not exe:
        raise RuntimeError("这台机器没有 PowerShell，无法打开文件选择器")
    if kind in ("image", "img", "photo"):
        flt = ("图片|*.png;*.jpg;*.jpeg;*.gif;*.bmp;*.webp;*.tif;*.tiff|"
               "所有文件|*.*")
    else:
        flt = "所有文件|*.*|图片|*.png;*.jpg;*.jpeg;*.gif;*.bmp;*.webp"
    # [2026-10-02 修 · 「选了却报取消」] 结果走临时文件，不读 stdout。
    # 原因：PowerShell 在输出被重定向时会把返回对象序列化成 CLIXML
    # （<Objs ...><S>C:\路径</S></Objs>），路径被包在标签里；下游按行过滤
    # 时这些行会被当作「杂音」丢掉——用户明明选了，程序却报「用户取消」。
    # 写文件让 PowerShell 自己落盘，绕开整套序列化。
    out_file = os.path.join(
        tempfile.gettempdir(),
        "xlly_pick_%d_%d.txt" % (os.getpid(), int(_t.time())))
    try:
        if os.path.exists(out_file):
            os.remove(out_file)
    except Exception as _e:
        _qnote(_e, "cli/media_picker.py:349")
    script = (
        "$ProgressPreference='SilentlyContinue';"
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$dlg = New-Object System.Windows.Forms.OpenFileDialog;"
        "$dlg.Multiselect = $%s;" % ("true" if multi else "false") +
        "$dlg.Title = 'XLLY 选择文件';"
        "$dlg.Filter = '%s';" % flt +
        "if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {"
        "  $dlg.FileNames | Out-File -LiteralPath %s -Encoding UTF8"
        "}" % ("'" + out_file.replace("'", "''") + "'")
    )
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        subprocess.run([exe, "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
                        "-EncodedCommand", enc],
                       capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise RuntimeError("选择器等待超时（用户未操作）")
    except Exception as e:
        raise RuntimeError("无法打开文件选择器：%s: %s" % (type(e).__name__, e))

    picked = []
    if os.path.exists(out_file):
        try:
            raw = open(out_file, "rb").read()
            text = None
            for _enc in ("utf-8-sig", "utf-8", "gbk"):   # PS 的 UTF8 带 BOM
                try:
                    text = raw.decode(_enc)
                    break
                except Exception:
                    continue
            if text is None:
                text = raw.decode("utf-8", "replace")
            for ln in text.splitlines():
                s = ln.strip()
                if s and os.path.exists(s):
                    picked.append(s)
        except Exception as _e:
            _qnote(_e, "cli/media_picker.py:389")
        try:
            os.remove(out_file)
        except Exception as _e:
            _qnote(_e, "cli/media_picker.py:393")
    return picked


def pick_file(multi=True, kind="any"):
    """打开系统文件选择器选文件，返回路径列表。

    Android：走 termux-storage-get（与 pick_image 同一套机制，
    所以不存在"只打开不选中"的问题）。
    Windows：走 PowerShell + WinForms（见 _pick_windows）。
    """
    if os.name == "nt":
        return _pick_windows(multi=multi, kind=kind)
    _ensure_dir()
    picked = []
    limit = 9 if multi else 1
    for i in range(limit):
        ts = time.strftime("%Y%m%d_%H%M%S")
        raw = os.path.join(PICK_DIR, f"file_{ts}_{i}.raw")
        if os.path.exists(raw):
            try:
                os.remove(raw)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "cli/media_picker:281")
        ok, info = _storage_get(raw)
        if not ok:
            if not picked and info and info != "已取消":
                raise RuntimeError(info)
            break
        # 按文件头修正扩展名（旧版漏了这一步，会残留 .raw）
        final = _finalize(raw, prefix="file")
        picked.append(final)
        if not multi:
            break
    return picked


def open_gallery():
    """打开系统文件选择器（SAF 选择界面）。

    注意：这是"选择"界面，不是相册浏览界面。相册浏览模式下点图只会预览，
    不会返回结果。真正的选中返回仍由 termux-storage-get 完成。
    """
    candidates = [
        # SAF 文档选择器：能真正选中文件
        ["am", "start", "-a", "android.intent.action.OPEN_DOCUMENT",
         "-c", "android.intent.category.OPENABLE",
         "-t", "image/*"],
        ["am", "start", "-a", "android.intent.action.GET_CONTENT",
         "-c", "android.intent.category.OPENABLE",
         "-t", "image/*"],
    ]
    last = ""
    for cmd in candidates:
        if not shutil.which(cmd[0]):
            continue
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            out = (r.stdout or "") + (r.stderr or "")
            if r.returncode == 0 and "Error" not in out and "Exception" not in out:
                return True, " ".join(cmd[2:4])
            last = out.strip()[:120]
        except Exception as e:
            last = str(e)
            continue
    return False, last or "无法打开选择器"


_IMG_DIRS = [
    "/storage/emulated/0/DCIM",
    "/storage/emulated/0/Pictures",
    "/storage/emulated/0/Download",
    "/storage/emulated/0/Screenshots",
    "/storage/emulated/0/Download/xlly_picked",
]


def list_recent_images(limit=20, dirs=None):
    """列出手机里最近的图片，按修改时间倒序。返回 [{path,size,mtime}]。"""
    scan = dirs or _IMG_DIRS
    found = []
    for d in scan:
        if not os.path.isdir(d):
            continue
        for dp, dn, fn in os.walk(d):
            # 跳过深目录，避免太慢
            depth = dp[len(d):].count(os.sep)
            if depth > 3:
                dn[:] = []
                continue
            dn[:] = [x for x in dn if not x.startswith(".")]
            for f in fn:
                if os.path.splitext(f)[1].lower() in IMAGE_EXT:
                    p = os.path.join(dp, f)
                    try:
                        st = os.stat(p)
                    except Exception:
                        continue
                    found.append({"path": p, "size": st.st_size,
                                  "mtime": st.st_mtime})
    found.sort(key=lambda x: x["mtime"], reverse=True)
    return found[:limit]


_FILE_DIRS = [
    "/storage/emulated/0/Download",
    "/storage/emulated/0/Documents",
    "/storage/emulated/0/DCIM",
    "/storage/emulated/0/Pictures",
    "/storage/emulated/0/Music",
    "/storage/emulated/0/Movies",
]

_FILE_EXT = {
    "image": IMAGE_EXT,
    "video": {".mp4", ".mkv", ".avi", ".mov", ".webm", ".3gp", ".flv", ".m4v"},
    "audio": {".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".opus"},
    "pdf":   {".pdf"},
    "text":  {".txt", ".md", ".json", ".log", ".csv", ".xml", ".py", ".js",
              ".html", ".css", ".yaml", ".yml", ".ini", ".conf", ".toml"},
}


def list_recent_files(limit=20, kind="any", dirs=None):
    """列出手机里最近的文件，按修改时间倒序。

    kind: image/video/audio/pdf/text/any，用于筛选扩展名。
    """
    scan = dirs or _FILE_DIRS
    exts = _FILE_EXT.get(str(kind).lower())
    found = []
    for d in scan:
        if not os.path.isdir(d):
            continue
        for dp, dn, fn in os.walk(d):
            depth = dp[len(d):].count(os.sep)
            if depth > 3:
                dn[:] = []
                continue
            dn[:] = [x for x in dn if not x.startswith(".")
                     and x != "xlly_picked"]
            for f in fn:
                if f.startswith("."):
                    continue
                ext = os.path.splitext(f)[1].lower()
                if exts is not None and ext not in exts:
                    continue
                if exts is None and ext in (".pyc", ".log", ".tmp"):
                    continue
                p = os.path.join(dp, f)
                try:
                    st = os.stat(p)
                except Exception:
                    continue
                found.append({"path": p, "size": st.st_size,
                              "mtime": st.st_mtime})
    found.sort(key=lambda x: x["mtime"], reverse=True)
    return found[:limit]


def build_input(original_text, paths):
    """把选中的文件拼进用户输入，发给 agent。"""
    lines = [original_text, "", "用户选择的文件："]
    for p in paths:
        lines.append(f"- {p}")
    return "\n".join(lines)


def is_image(path):
    """判断是否为图片文件（按扩展名）。"""
    return os.path.splitext(path)[1].lower() in IMAGE_EXT
