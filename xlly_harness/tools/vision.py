
import os
import base64
import subprocess
import shutil
from .registry import tool
from .shell import abs_path
from .. import config


def _encode(path):
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode()


def _see(path, question):
    p = abs_path(path)
    if not os.path.exists(p):
        return f"[错误] 文件不存在：{p}"
    ext = os.path.splitext(p)[1].lower().lstrip(".")
    if ext not in ("jpg", "jpeg", "png", "gif", "webp"):
        return f"[错误] 不支持的图片格式：{ext}"
    try:
        from ..llm.client import vision_chat
        return vision_chat(_encode(p), ext, question)
    except Exception as e:
        return f"[错误] {e}"


@tool("see_image", "查看本地图片并描述内容。",
      {"path": {"type": "string"}, "question": {"type": "string"}}, ["path"])
def _see_image(path, question="这张图片里有什么？"):
    return _see(path, question)


@tool("take_photo_and_see", "拍照并立刻用视觉模型分析。",
      {"question": {"type": "string"}, "camera_id": {"type": "integer"}},
      ["question"])
def _photo_see(question, camera_id=0):
    import uuid
    if not shutil.which("termux-camera-photo"):
        return "[错误] 请 pkg install termux-api"
    tmp = os.path.join(config.JOB_DIR, f"photo_{uuid.uuid4().hex[:6]}.jpg")
    try:
        subprocess.run(["termux-camera-photo", "-c", str(camera_id), tmp],
                       check=False, timeout=20)
        if not os.path.exists(tmp):
            return "[错误] 拍照失败"
        return _see(tmp, question)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/vision:53")
