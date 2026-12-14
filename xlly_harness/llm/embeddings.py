
import hashlib
import math
import os
import json
from .. import config

CACHE_FILE = os.path.join(config.ROOT_DIR, "embed_cache.json")
_CACHE = None
_MAX_CACHE = 5000


def _load_cache():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                _CACHE = json.load(f)
                return _CACHE
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "llm/embeddings:21")
    _CACHE = {}
    return _CACHE


def _save_cache():
    if _CACHE is None:
        return
    if len(_CACHE) > _MAX_CACHE:
        keys = list(_CACHE.keys())[-_MAX_CACHE // 2:]
        for k in list(_CACHE.keys()):
            if k not in keys:
                del _CACHE[k]
    try:
        # [2026-10-13 修·审计发现] 原来是 `open(CACHE_FILE,"w")` 直接截断重写：
        # 写一半被中断 -> 半截 JSON -> 下次 `_load_cache` 解析失败 -> `_CACHE={}`
        # 把既有缓存**整体作废**（只是变慢，不报错，最难察觉）。
        # 改走 utils.io.save_json（tmp + fsync + replace）。
        # 注意：`_qnote` 在本模块没有顶层绑定，必须在这里显式导入
        # （否则 except 分支里引用它会 UnboundLocalError —— 同一类坑今天刚在
        #  routes_chat 修过一次）。
        from ..quiet import note as _qnote
        from ..utils import io as _uio
        _ok, _why = _uio.save_json(CACHE_FILE, _CACHE, backup=False)
        if not _ok:
            _qnote(RuntimeError("嵌入缓存写入失败：%s" % _why),
                   "llm/embeddings:save")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "llm/embeddings:38")


def _cache_key(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


# [0.28 新增] 强制本地嵌入开关。
# 用途：CKG（项目代码向量检索）承诺「不上传源码到云端」，建库/检索期间必须
# 硬保证不走远端；也支持用 config.toml 的 [embed] local_only = true 全局禁止外传。
_LOCAL_ONLY = False


def set_local_only(flag=None):
    """打开/关闭「只许本地嵌入」。

    flag=None 表示按 config.EMBED_LOCAL_ONLY 取值（配置驱动）；
    传 True/False 则显式覆盖（CKG 建库时临时强制，结束后还原）。
    返回设置后的状态，方便调用方保存并恢复原值。
    """
    global _LOCAL_ONLY
    if flag is None:
        _LOCAL_ONLY = bool(getattr(config, "EMBED_LOCAL_ONLY", False))
    else:
        _LOCAL_ONLY = bool(flag)
    return _LOCAL_ONLY


def is_local_only():
    """当前是否处于「绝不外传」模式：显式开关或配置项任一为真。"""
    try:
        return bool(_LOCAL_ONLY or getattr(config, "EMBED_LOCAL_ONLY", False))
    except Exception:                                   # noqa: BLE001
        return bool(_LOCAL_ONLY)


def _hash_embed(text, dim=384):
    vec = [0.0] * dim
    tokens = list(text) + [text[i:i+2] for i in range(len(text) - 1)]
    for tok in tokens:
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _remote_embed(text):
    """尝试调用 /embeddings 端点。失败返回 None。"""
    if not config.API_KEY:
        return None
    try:
        import json as _j
        import urllib.request
        url = config.BASE_URL.rstrip("/") + "/embeddings"
        body = _j.dumps({"model": "text-embedding-3-small", "input": text}).encode("utf-8")
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {config.API_KEY}"},
            method="POST")
        with urllib.request.urlopen(req, timeout=20) as r:
            data = _j.loads(r.read().decode("utf-8", errors="replace"))
        return data["data"][0]["embedding"]
    except Exception:
        return None


def embed(text):
    if not text:
        return [0.0] * 384

    local = is_local_only()
    # [0.28] 缓存 key 带上模式前缀：远端 1536 维与本地 384 维不能互相污染
    # （cosine 按 min(len) 截断，混用会算出无意义的相似度）。
    key = ("L:" if local else "R:") + _cache_key(text)
    cache = _load_cache()
    if key in cache:
        return cache[key]

    if local:
        # 强制本地：连尝试都不尝试，保证源码不出本机。
        vec = _hash_embed(text)
    else:
        vec = _remote_embed(text)
        if vec is None:
            vec = _hash_embed(text)

    cache[key] = vec
    _save_cache()
    return vec


def cosine(a, b):
    if not a or not b:
        return 0.0
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return dot / (na * nb)
