"""视觉描述：调用视觉模型分析图片。"""
import os, json, base64, urllib.request
import sys
from ...quiet import note as _qnote

def is_image(p):
    if not p or not os.path.exists(p): return False
    return p.lower().rsplit(".", 1)[-1] in ("jpg","jpeg","png","webp","bmp","gif")

def info(p):
    try:
        from PIL import Image
        with Image.open(p) as im:
            return {"path": p, "size": os.path.getsize(p),
                    "w": im.width, "h": im.height, "format": im.format}
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/vision/describe:14")
        return {"path": p, "size": os.path.getsize(p) if os.path.exists(p) else 0}

def _to_jpeg(p, max_w=1600, q=85):
    try:
        from PIL import Image
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/vision/describe:20")
        return p
    try:
        import tempfile
        with Image.open(p) as im:
            im = im.convert("RGB")
            if im.width > max_w:
                r = max_w / im.width
                im = im.resize((max_w, int(im.height * r)))
            o = tempfile.mktemp(suffix=".jpg")
            im.save(o, "JPEG", quality=q)
            return o
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/vision/describe:32")
        return p

def _mime(p):
    ext = p.rsplit(".", 1)[-1].lower()
    return {"jpg":"image/jpeg","jpeg":"image/jpeg","png":"image/png",
            "webp":"image/webp","gif":"image/gif"}.get(ext, "image/jpeg")

def describe(path, prompt="请详细描述这张图片的内容", max_tokens=800):
    try:
        from .... import config
        key = config.API_KEY
        model = getattr(config, "VISION_MODEL", None) or config.MODEL
        # [2026-09-29 fix] 配置里存的是正式名（DeepSeek-V4.1-Flash），
        # 请求体必须发接口 id，否则 404。这里显式转换一次。
        model = config.to_api_model(model)
        ep = (config.BASE_URL or "").rstrip("/") + "/chat/completions"
    except Exception as e:
        return {"error": f"config 加载失败: {e}"}
    if not key:
        return {"error": "API Key 未配置"}
    p2 = _to_jpeg(path)
    try:
        b64 = base64.b64encode(open(p2, "rb").read()).decode()
    except Exception as e:
        return {"error": f"读图失败: {e}"}
    body = {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{_mime(p2)};base64,{b64}"}}
        ]}],
        "max_tokens": max_tokens
    }
    req = urllib.request.Request(ep, data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        return {"text": d["choices"][0]["message"]["content"], "usage": d.get("usage")}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}
