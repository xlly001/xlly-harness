"""agent 侧媒体选择工具。

只使用 Android 系统自带的文件选择器（termux-storage-get 拉起），
不使用任何自定义的勾选框。

关于多选：从 Termux 命令行启动的系统选择器无法接收"一次勾选多个"的
返回结果（安卓回调拿不到），因此采用"循环多选"——每次弹系统选择器选
一个，选完自动再弹下一个，用户点取消即结束。整个过程都是系统原生界面。

选完后：终端打印选中路径；路径写入 STATE 并拼进工具返回，
agent 据此即可用 see_image / read_file 读取。
"""

import os
import sys

from .registry import tool


def _inject_picked(paths):
    """把选中的文件记入全局状态，并在 stderr 打印回显。"""
    try:
        from ..state import STATE
        STATE["_picked_files"] = list(paths)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/media_picker:24")
    try:
        print(f"\n{'=' * 44}", file=sys.stderr)
        print(f"已选择 {len(paths)} 个文件：", file=sys.stderr)
        for i, p in enumerate(paths, 1):
            print(f"  {i}. {p}", file=sys.stderr)
        print("已注入 agent 上下文，可直接读取。", file=sys.stderr)
        print(f"{'=' * 44}\n", file=sys.stderr)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/media_picker:33")


@tool("pick_media",
      "打开 Android 系统文件选择器（原生界面），让用户挑选图片或文件。"
      "用户说'帮我选张图''让我选个文件''打开相册挑'时用。\n"
      "kind 可选 image/video/audio/pdf/text/any。\n"
      "多选为循环式：每选一个文件，系统选择器会自动再弹出让你选下一个，"
      "点取消即结束（这是系统原生选择器，非自制界面）。\n"
      "选中文件复制到 Download/xlly_picked/ 并修正扩展名；"
      "终端会打印所有选中路径，并注入上下文供 agent 读取。",
      {"kind": {"type": "string",
                "description": "image/video/audio/pdf/text/any"},
       "multi": {"type": "boolean",
                 "description": "是否循环多选（每选一个再弹一次），默认 true"},
       "max_n": {"type": "integer",
                 "description": "最多选几个，默认 image 5 / 其他 9"}},
      [])
def _pick_media(kind="any", multi=True, max_n=None):
    from ..cli import media_picker

    if not media_picker.available():
        return ("[错误] 缺少 termux-storage-get，无法打开系统选择器。\n"
                "请先执行：pkg install termux-api，并确认已安装 Termux:API 应用。")

    k = (kind or "any").lower()
    limit = int(max_n) if max_n else (5 if k in
                                      ("image", "img", "photo", "pic") else 9)
    try:
        if k in ("image", "img", "photo", "pic"):
            paths = media_picker.pick_image(multi=multi, max_n=limit)
        else:
            paths = media_picker.pick_file(multi=multi, kind=k)
    except RuntimeError as e:
        return f"[错误] 打开系统选择器失败：{e}"

    if not paths:
        return ("(用户取消了选择)\n"
                "提示：若系统选择器没有弹出或选不中，可改用 "
                "list_images 列出编号后直接报号读取。")

    _inject_picked(paths)
    lines = [f"用户已通过系统选择器选中 {len(paths)} 个文件："]
    for i, p in enumerate(paths, 1):
        lines.append(f"{i}. {p}")
    lines.append("")
    lines.append("路径已注入上下文，agent 可直接用 see_image / read_file 读取。")
    return "\n".join(lines)


@tool("pick_file",
      "打开系统原生文件选择器让用户选文件（图片/文档/任意文件）。"
      "用户说'选一张图''选个文件''打开相册挑'时必须用这个工具，"
      "不要让用户手输路径，也不要列目录让用户报编号。\n"
      "Android 上弹出系统 SAF 选择器，Windows 上弹出资源管理器风格"
      "的系统打开对话框。\n"
      "选中的文件返回绝对路径；用户取消或超时会返回失败原因。\n"
      "拿到图片路径后应立即用 see_image 或 image_ocr 分析，不要再让用户操作。",
      {"kind": {"type": "string",
                "description": "image/video/audio/pdf/text/file，默认 file"},
       "timeout": {"type": "integer",
                   "description": "等待用户选择的秒数，默认 300"}},
      [])
def _pick_file_tool(kind="file", timeout=300):
    from ..cli import media_picker

    if not media_picker.available():
        return ("[失败] 本机无法打开系统文件选择器。\n"
                "Android：需要 pkg install termux-api 且已装 Termux:API 应用。\n"
                "Windows：需要 PowerShell（系统自带，被精简掉的话就没了）。")

    k = (kind or "file").strip().lower()
    path, err = media_picker.pick_native(kind=k, timeout=timeout)
    if not path:
        # [2026-10-02 修 · 平台串台] 原来这里把提示写死了「Termux:API 应用
        # 缺存储权限」，还建议用 list_images 兜底——那两条都是 Android 专属。
        # 在 Windows 上看着就很莫名：用户明明在电脑上，程序却在说 Termux。
        # 现在按平台给不同的说明。
        import os as _os
        _hint = "常见原因：用户取消；选择器没弹出来。"
        if _os.name == "nt":
            _hint += ("\n替代办法：直接把文件路径发给 agent（例如 L:\\xxx\\图片.png），"
                      "或者告诉 agent 文件所在目录让它自己找。")
        else:
            _hint += ("\n替代办法：可用 list_images 列出图片让用户报编号，"
                      "或直接把路径发给 agent。")
        return f"[失败] 未获取到文件：{err}\n{_hint}"

    try:
        size = os.path.getsize(path)
    except Exception:
        size = 0
    ext = os.path.splitext(path)[1].lower()
    is_img = ext in (".jpg", ".jpeg", ".png", ".gif", ".webp",
                     ".bmp", ".heic", ".heif")
    lines = [
        f"[成功] 已选文件：{path}",
        f"大小：{size} 字节",
    ]
    if is_img:
        lines.append("这是图片，请立即用 see_image 分析该路径。")
    else:
        lines.append("请用 read_file 或相应工具处理该路径。")
    return "\n".join(lines)


@tool("list_images",
      "列出手机里最近的图片（相册/截图/下载），按时间倒序。"
      "这是最稳的选图兜底方式：先列出编号，用户报编号（可报多个，"
      "如'1 3 5'）后，再用 see_image 逐个读取对应路径。",
      {"limit": {"type": "integer", "description": "最多列出几张，默认 15"},
       "dir": {"type": "string", "description": "可选，指定扫描目录"},
       "keyword": {"type": "string", "description": "可选，按文件名关键词过滤"}},
      [])
def _list_images(limit=15, dir=None, keyword=None):
    from ..cli import media_picker
    import time as _t
    try:
        imgs = media_picker.list_recent_images(
            limit=int(limit or 15), dirs=[dir] if dir else None)
    except Exception as e:
        return f"[错误] 扫描失败：{e}"
    if keyword:
        kw = str(keyword).lower()
        imgs = [x for x in imgs if kw in x["path"].lower()]
    if not imgs:
        return "没有找到图片（可能未授权存储，或相册为空）。"
    lines = [f"找到 {len(imgs)} 张最近图片："]
    for i, x in enumerate(imgs, 1):
        ts = _t.strftime("%m-%d %H:%M", _t.localtime(x["mtime"]))
        kb = x["size"] / 1024
        lines.append(f"{i}. {x['path']}  ({kb:.0f}KB, {ts})")
    lines.append("")
    lines.append("报编号即可读取（可多个，如：读第 1 3 5 张）。")
    return "\n".join(lines)
