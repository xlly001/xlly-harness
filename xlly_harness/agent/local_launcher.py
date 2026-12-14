# -*- coding: utf-8 -*-
"""本地推理服务自启动 + 内存体检（2026-11-01）。

## 解决什么

当前模型指向本机端点（127.0.0.1 / localhost）时，如果推理服务没起，xlly 只会
收到"连接被拒绝"，用户得自己去开窗口。本模块在**第一次请求前**自动把它拉起来。

但"自动启动"比"手动启动"多一个风险：**没算内存就启动，会把系统换页打死**
（22GB 的模型 + 桌面上本来就占着的几个 GB，32GB 机器很容易爆）。所以启动前
必须做三件事：

  1. **量内存**：读真实可用物理内存（Windows 用 GlobalMemoryStatusEx，
     Linux 读 /proc/meminfo），不猜；
  2. **算预算**：可用内存里先扣掉给系统/前端的保留额，再扣 KV 缓存，
     剩下的才给专家缓存（--cache）；算出来低于下限就**拒绝启动**而不是硬上；
  3. **等就绪**：拉起后轮询 /v1/models，超时就带着日志尾巴报错。

## 配置（config.toml 的 [agent] 段，全部可选）

    local_auto_start      = true        # 总开关
    local_server_exe      = "…janas-server.exe"
    local_model_file      = "…\\qwen3.6-35b-a3b-q4km.jns"
    local_store_dir       = "…\\janas-store"
    local_model_name      = "qwen3.6-35b-a3b"
    local_reserve_gib     = 4           # 留给系统 + 前端的内存
    local_cache_min_gib   = 4           # 专家缓存下限（低于就不启动）
    local_cache_max_gib   = 13          # 专家缓存上限
    local_ctx_tokens      = 32768       # 上下文
    local_kv_gib_per_1k   = 0.1         # 每 1k 上下文约吃多少 GiB KV（Qwen3.6-35B-A3B 实测估值）
    local_start_timeout_s = 180         # 等就绪的上限

    # 下面几个是 2026-11 本机实测默认值（与 config_data.DEFAULTS["agent"] 同口径）；
    # 不写就用这些默认，写了可覆盖。走环境变量或命令行传给引擎：
    local_experts         = 8           # JANAS_EXPERTS：8 = 模型原生路由，草稿接受率高
    local_block_threads   = 0           # JANAS_BLOCK_THREADS：>0 固定提示词线程（会关掉引擎自动调优，8B 上实测慢 11 倍）
    local_draft_file      = ""          # --draft：同词表的小模型草案档（如 qwen3-0.6b），dense 模型提速用
    local_llama_exe       = ""          # .gguf 模型用 llama-server 跑；空 = 自动找 D:/LocalAI/tools/llamacpp
    local_llama_args      = ""          # 追加给 llama-server 的参数（空格分隔）
    local_head_bits       = 0           # JANAS_HEAD_BITS：0 = 保留文件自带精度；4 = 快 5% 有损
    local_kv_bits         = 16          # JANAS_KV：KV 精度，16 默认 / 8 省一半内存
    local_quality         = "high"      # --quality：high = 不降精度，草稿接受率更高
    local_reply_on_gpu    = false       # --reply-on gpu：默认不传，交给引擎自调（iGPU 对 dense 单 token 可能慢 2.7 倍）
    local_keep            = true        # --keep 1：多轮对话不重算提示词（关掉则省略该参数）

只依赖标准库（项目有 no_new_deps 测试）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

# [2026-11-03 修] 下面两处 except 里用 `_qnote` 记降级原因，但本模块从未绑定它
# （code_budget 的「_qnote 全部已绑定」守卫抓到）——真跑进 except 会 NameError。
from ..quiet import note as _qnote

#: 本机端点特征
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "0.0.0.0")

#: 健康检查成功后的缓存时长（秒）：避免每个请求都去敲一次 /models
_HEALTH_TTL = 60.0
#: 启动失败后的冷却（秒）：别在明显起不来的时候每个请求都重试一次
_FAIL_COOLDOWN = 30.0

_LAST_HEALTH = {"ts": 0.0, "ok": False}
_LAST_FAIL_TS = 0.0


# ── 配置读取 ───────────────────────────────────────────────────
def _cfg():
    try:
        from .. import config as _c
        return _c.CFG or {}
    except Exception:                                    # noqa: BLE001
        return {}


def _agent(key, default=None):
    try:
        return (_cfg().get("agent") or {}).get(key, default)
    except Exception:                                    # noqa: BLE001
        return default


def _flag(key, default):
    v = _agent(key, default)
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def _num(key, default, cast=float):
    v = _agent(key, default)
    try:
        if isinstance(v, (list, tuple)):
            v = v[0] if v else default
        return cast(v)
    except Exception:                                    # noqa: BLE001
        return default


def _base_url():
    try:
        return str((_cfg().get("openai") or {}).get("base_url") or "").rstrip("/")
    except Exception:                                    # noqa: BLE001
        return ""


def is_local_base(base=None):
    base = (base if base is not None else _base_url()).lower()
    return any(h in base for h in _LOCAL_HOSTS)


# ── 内存体检 ───────────────────────────────────────────────────
def available_bytes():
    """真实可用物理内存（字节）。取不到返回 0（调用方按"未知"保守处理）。

    [2026-11-03 平台集中度] 原来的 `if os.name == "nt"` 分支收进平台适配器
    （`BasePlatform.available_memory_bytes` / win adapter 的 GlobalMemoryStatusEx）：
    业务层不再判断平台，四个平台各自实现探内存。
    """
    try:
        from ..platforms import safe_get_platform_adapter
        ad = safe_get_platform_adapter()
        if ad is not None:
            return int(ad.available_memory_bytes() or 0)
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "agent/local_launcher:available_bytes")
    return 0


def plan_memory(avail_bytes=None):
    """按可用内存算一份启动预算。

    返回 dict：
      ok       是否可以启动
      reason   不行时的原因（给人看的中文）
      cache_gib / ctx / reserve_gib / avail_gib / kv_gib
    """
    avail = avail_bytes if avail_bytes is not None else available_bytes()
    avail_gib = avail / float(1 << 30) if avail else 0.0
    reserve = _num("local_reserve_gib", 4.0)
    # 上下文以**客户端**配置为准：model_params.context_window 是它认为可用的
    # 窗口。服务端开小了会 400，开大了白占 KV —— 两边必须一致。
    ctx = int(_num("local_ctx_tokens", 0, int)) or 0
    if not ctx:
        try:
            ctx = int((_cfg().get("model_params") or {}).get("context_window") or 0)
        except Exception:                                # noqa: BLE001
            ctx = 0
    if not ctx:
        ctx = 32768
    kv_rate = _num("local_kv_gib_per_1k", 0.1)
    cmin = _num("local_cache_min_gib", 4.0)
    cmax = _num("local_cache_max_gib", 13.0)
    kv_gib = (ctx / 1000.0) * kv_rate

    out = {"ok": False, "reason": "", "cache_gib": 0.0, "ctx": ctx,
           "reserve_gib": reserve, "avail_gib": round(avail_gib, 1),
           "kv_gib": round(kv_gib, 1), "cmin": cmin, "cmax": cmax}

    if avail <= 0:
        out["reason"] = ("读不到可用内存，为安全起见不自动启动推理服务；"
                         "请手动启动，或在 config.toml 设 local_auto_start = false")
        return out

    budget = avail_gib - reserve - kv_gib
    cache = min(cmax, budget)
    out["cache_gib"] = round(cache, 1)

    if cache < cmin:
        out["reason"] = (
            "可用内存只有 %.1f GiB，扣掉系统保留 %.1f GiB 和上下文 %.1f GiB 后"
            "只剩 %.1f GiB（专家缓存下限 %.1f GiB）—— 现在启动大概率把系统换页打死，"
            "已拒绝自动启动。关掉些程序再试，或调小 local_reserve_gib。"
            % (avail_gib, reserve, kv_gib, max(cache, 0), cmin))
        return out

    out["ok"] = True
    return out


# ── 健康检查 / 启动 ────────────────────────────────────────────
def is_healthy(base=None, timeout=1.5, use_cache=True):
    base = (base if base is not None else _base_url()).rstrip("/")
    if not base:
        return False
    now = time.time()
    if use_cache and _LAST_HEALTH["ok"] and now - _LAST_HEALTH["ts"] < _HEALTH_TTL:
        return True
    try:
        with urllib.request.urlopen(base + "/models", timeout=timeout) as r:
            ok = 200 <= int(getattr(r, "status", 200)) < 300
    except Exception:                                    # noqa: BLE001
        ok = False
    _LAST_HEALTH["ts"] = now
    _LAST_HEALTH["ok"] = ok
    return ok


def _log_path():
    try:
        from .. import config as _c
        d = os.path.join(_c.ROOT_DIR, "logs")
    except Exception:                                    # noqa: BLE001
        d = os.path.join(os.getcwd(), "logs")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "local-model.log")


def _default_store():
    """默认专家缓存目录：跟着数据根走（便携），不写死任何盘符。"""
    try:
        from .. import config as _c
        return os.path.join(_c.ROOT_DIR, "local-store")
    except Exception:                                    # noqa: BLE001
        return ""


def _extra_args():
    """引擎的调优参数：默认是本机实测的一组，config.toml 的 [agent] 段可覆盖。"""
    args = ["--quality", str(_agent("local_quality", "high"))]
    if _flag("local_keep", True):
        args += ["--keep", "1"]
    args += ["--keep-memory", "1"]
    if _flag("local_reply_on_gpu", False):
        args += ["--reply-on", "gpu"]
    return args


def _extra_env():
    """环境变量形式的调优项（命令行没有对应开关）。"""
    env = {}
    env["JANAS_EXPERTS"] = str(_num("local_experts", 8, int))
    # [2026-11-07 修] 只有显式给正数才固定；0 = 不传，让引擎自己量线程。
    # 传了 >0 会把 tuner 切成固定线程（janas model_tune.c），本机 8B 因此
    # 从 9.2 掉到 0.8 tok/s —— 这是"8B 这么慢"的根因。
    _bt = _num("local_block_threads", 0, int)
    if _bt > 0:
        env["JANAS_BLOCK_THREADS"] = str(_bt)
    # 0 = 保留文件自带的头精度（质量更好）；4 会重新量化，快约 5% 但有精度损失
    _hb = _num("local_head_bits", 0, int)
    if _hb in (4, 6):
        env["JANAS_HEAD_BITS"] = str(_hb)
    env["JANAS_KV"] = str(_num("local_kv_bits", 16, int))
    return env


def _first_existing(cands):
    """第一个存在的路径；都不在就返回 None。"""
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


# ── 本地模型清单（2026-11-07 · 启动菜单「切换模型」用）────────────
#: 文件名里的量化后缀：推导服务名时去掉（服务名只用于显示与 --name）。
#: 只去**量化**标记，不去 -flat / -derived-tied / -mtp 这类"变体"标记 ——
#: 同名变体各自有文件，名字必须能区分，否则菜单里会出现两行一样的。
#: [2026-11-07] 补 GGUF 的 llama.cpp 命名（Q4_K_M / Q8_0 / IQ4_XS …）。
_QUANT_SUFFIXES = (
    "-q4km", "-q5km", "-q6km", "-q8km", "-q2km", "-q3km", "-q6k",
    "-q4_k_m", "-q5_k_m", "-q4_k_s", "-q5_k_s", "-q6_k", "-q3_k_m",
    "-q3_k_s", "-q2_k", "-q8_0", "-q4_0", "-q4_1", "-q5_1", "-q5_0",
    "-iq4_xs", "-iq4_nl", "-iq3_s", "-iq3_m", "-iq2_xs", "-iq1_s",
    "-q8", "-q6", "-q5", "-q4", "-q3", "-q2",
)


def model_name_from_path(path):
    """`…/qwen3.6-35b-a3b-q4km.jns` / `…/LFM2.5-8B-A1B-Q4_K_M.gguf` -> 服务名。

    为什么要有这个：janas-server 的 `--name` 决定 `/v1/models` 里看到的名字，
    而配置里的 `local_model_name` 必须跟它一致（否则界面显示和服务端对不上）。
    文件名是唯一事实来源 —— 不靠手写、不猜。

    [2026-11-07] 支持 .gguf：llama.cpp 的模型也用同一套名字推导。
    """
    raw = str(path or "").replace("\\", "/")
    base = raw.rsplit("/", 1)[-1]
    original = base
    lowering = base.lower()
    for suf in (".jns", ".gguf"):
        if lowering.endswith(suf):
            base = base[:len(base) - len(suf)]
            break
    changed = True
    while changed and base:
        changed = False
        for suf in _QUANT_SUFFIXES:
            if base.lower().endswith(suf):
                base = base[:len(base) - len(suf)]
                changed = True
    return base or original


def model_engine(path):
    """本地模型用哪个引擎跑：`.jns` -> janas，`.gguf` -> llama.cpp。"""
    return "llamacpp" if str(path or "").lower().endswith(".gguf") else "janas"


def _default_llama_exe():
    """llama.cpp 的 server 在哪：LLAMA_SERVER_EXE > D:/LocalAI/tools/llamacpp > 仓库 tools/。"""
    env = os.environ.get("LLAMA_SERVER_EXE", "")
    proj = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return _first_existing([
        env,
        os.path.join("D:\\LocalAI", "tools", "llamacpp", "llama-server.exe"),
        os.path.join(proj, "tools", "llamacpp", "llama-server.exe"),
    ]) or ""


def local_model_dirs(cfg=None):
    """扫 .jns / .gguf 的目录（存在的、去重后的绝对路径）。

    顺序 = 优先级：环境变量指定的文件所在目录 > 配置里 local_model_file 的目录
    > D:/LocalAI/models（既有默认开发机布局）> 仓库旁 models/。
    这些只是**候选**：换机器时前两个为空、后两个不存在，返回空表而不是报错。
    """
    c = cfg if isinstance(cfg, dict) else _cfg()
    cands = []
    env_file = os.environ.get("JANAS_MODEL_FILE", "")
    if env_file:
        cands.append(os.path.dirname(os.path.abspath(env_file)))
    try:
        cfg_file = str(((c.get("agent") or {}).get("local_model_file") or "")).strip()
    except Exception:                                        # noqa: BLE001
        cfg_file = ""
    if cfg_file:
        cands.append(os.path.dirname(os.path.abspath(cfg_file)))
    proj = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cands.append(os.path.join("D:\\LocalAI", "models"))
    cands.append(os.path.join(proj, "models"))
    out = []
    for d in cands:
        try:
            p = os.path.abspath(d)
        except Exception:                                    # noqa: BLE001
            continue
        if p and os.path.isdir(p) and p not in out:
            out.append(p)
    return out


def local_models(cfg=None):
    """本机可用的本地模型：[{name, path, size, engine}]，按目录顺序、文件名排序。

    只列**真的存在**的文件（大小取自 stat）；同一路径只算一次。支持两种格式：
    `.jns`（janas 引擎）与 `.gguf`（llama.cpp 引擎，2026-11-07 新增 —— 8B 级 MoE
    如 LFM2.5-8B-A1B 只有 GGUF，janas 不支持它的架构）。读不到某目录就跳过。
    """
    out = []
    seen = set()
    for d in local_model_dirs(cfg):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in names:
            low = fn.lower()
            if not (low.endswith(".jns") or low.endswith(".gguf")):
                continue
            p = os.path.join(d, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            if not os.path.isfile(p):
                continue
            key = os.path.normcase(os.path.abspath(p))
            if key in seen:
                continue
            seen.add(key)
            out.append({"name": model_name_from_path(p), "path": p,
                        "size": int(st.st_size), "engine": model_engine(p)})
    return out


def loaded_model_name(base=None, timeout=2.0):
    """本地服务当前装着的模型名（读 /v1/models 的第一条 id）；没起/取不到返回空串。

    用途：切换 .jns 后判断「服务里跑的还是不是旧模型」——janas 不支持热换模型，
    名字不一致就必须重启，不能静默让请求打到旧模型上。
    """
    base = (base if base is not None else _base_url()).rstrip("/")
    if not base:
        return ""
    try:
        with urllib.request.urlopen(base + "/models", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except Exception:                                        # noqa: BLE001
        return ""
    items = []
    if isinstance(data, dict):
        items = data.get("data") or data.get("models") or []
    if isinstance(items, list) and items and isinstance(items[0], dict):
        return str(items[0].get("id") or items[0].get("name") or "")
    return ""


def _default_exe():
    """推理程序在哪：JANAS_SERVER_EXE > D:/LocalAI > 项目旁边。"""
    env = os.environ.get("JANAS_SERVER_EXE", "")
    proj = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return _first_existing([
        env,
        os.path.join("D:\\LocalAI", "janas", "janas", "janas-server.exe"),
        os.path.join(proj, "janas", "janas", "janas-server.exe"),
    ]) or ""


def _default_model():
    """模型文件在哪：JANAS_MODEL_FILE > D:/LocalAI/models > 项目旁边 models/。"""
    env = os.environ.get("JANAS_MODEL_FILE", "")
    proj = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    direct = _first_existing([
        env,
        os.path.join("D:\\LocalAI", "models", "qwen3.6-35b-a3b-q4km.jns"),
        os.path.join(proj, "models", "qwen3.6-35b-a3b-q4km.jns"),
    ])
    if direct:
        return direct
    # 最后再扫一遍 models 目录，挑一个 35B 的 .jns
    for d in (os.path.join("D:\\LocalAI", "models"), os.path.join(proj, "models")):
        try:
            for fn in sorted(os.listdir(d)):
                if fn.endswith(".jns") and "35" in fn:
                    return os.path.join(d, fn)
        except OSError:
            continue
    return ""


def _build_llama_cmd(plan, model):
    """llama.cpp 的启动命令（GGUF 模型用，2026-11-07 新增）。

    为什么另一条腿：8B 级 MoE（LFM2.5-8B-A1B 等）只有 GGUF，janas 不支持它们的
    架构；盘上已有 llama.cpp 的 llama-server.exe，OpenAI 兼容，XLLY 的客户端不用改。

    线程：默认 4（这台 Ryzen 的性能核数；llama.cpp -t 20 同样会因大小核调度变慢），
    用户可用 `[agent] local_block_threads` 显式覆盖。
    """
    exe = str(_agent("local_llama_exe", "")) or _default_llama_exe()
    base = _base_url() or "http://127.0.0.1:8080/v1"
    port = "8080"
    try:
        hostpart = base.split("//", 1)[1].split("/", 1)[0]
        if ":" in hostpart:
            port = hostpart.rsplit(":", 1)[1]
    except Exception:                                    # noqa: BLE001
        pass
    threads = int(_num("local_block_threads", 0, int)) or 4
    batch = max(threads, min(8, threads * 2))
    cmd = [
        exe, "-m", model,
        "--host", "127.0.0.1", "--port", str(port),
        "-c", str(int(plan.get("ctx") or 4096)),
        "-t", str(threads), "-tb", str(batch),
        "-ngl", "0",              # 核显共享内存，别把层放上去（实测反而慢）
        "--jinja",                # 用模型自带 chat template（工具调用靠它）
        "--no-webui",
    ]
    extra = str(_agent("local_llama_args", "") or "").strip()
    if extra:
        cmd += extra.split()
    return cmd


def _build_cmd(plan):
    # [2026-11-03 便携修复] 这里原来写死 `D:\LocalAI\...` 当默认值 ——
    # 换机器就是"找不到推理程序"。默认空 = 未配置，让报错如实说需要配置什么。
    exe = str(_agent("local_server_exe", "")) or _default_exe()
    model = str(_agent("local_model_file", "")) or _default_model()
    # [2026-11-07] 引擎按后缀选：.gguf -> llama.cpp，其余（.jns）-> janas。
    if model_engine(model) == "llamacpp":
        return _build_llama_cmd(plan, model)
    store = str(_agent("local_store_dir", "") or _default_store())
    name = str(_agent("local_model_name", "qwen3.6-35b-a3b"))
    base = _base_url() or "http://127.0.0.1:8080/v1"
    port = "8080"
    try:
        hostpart = base.split("//", 1)[1].split("/", 1)[0]
        if ":" in hostpart:
            port = hostpart.rsplit(":", 1)[1]
    except Exception:                                    # noqa: BLE001
        pass
    cmd = [
        exe, model,
        "--host", "127.0.0.1", "--port", str(port),
        "--ctx", str(int(plan["ctx"])),
        "--cache", ("%g" % max(1.0, float(plan["cache_gib"]))),
        "--mode", "max",
        # [2026-11-07 修·实跑发现] 这里原来还传 `--top-p 0.95`。盘上的
        # janas-server v2026.10.30.1 不认识这个选项，一启动就退出：
        #   `janas-server: --top-p is not an option`
        # 于是"切换模型 → 重启本地服务"永远起不来（日志里只有这一行）。
        # 采样参数本来就由客户端每个请求发（llm/client.py 从 [model_params]
        # 读 temperature/top_p），服务端不需要再写死；删掉更兼容各版本引擎。
        "--reasoning-budget", str(int(_num("local_reasoning_budget", 512, int))),
        "--name", name,
        "--store", store,
    ]
    # [2026-11-07 新增·dense 提速] 同词表草案档：janas 的 --draft 投机解码。
    # 文件不在就当没配（如实忽略，不让启动失败）；dense 模型受益，MoE 收益小。
    draft = str(_agent("local_draft_file", "") or "").strip()
    if draft and os.path.exists(draft):
        cmd += ["--draft", draft]
    return cmd + _extra_args()


def start_server(plan, wait=True):
    """按预算启动；返回 (ok, 消息)。"""
    cmd = _build_cmd(plan)
    model = str(_agent("local_model_file", "") or _default_model())
    if not cmd or not os.path.exists(cmd[0]):
        return False, "找不到推理程序：%s" % (cmd[0] if cmd else "(空)")
    if not os.path.exists(model):
        return False, "找不到模型文件：%s" % model
    engine = model_engine(model)
    logp = _log_path()
    try:
        logf = open(logp, "ab", buffering=0)
    except Exception:                                    # noqa: BLE001
        logf = subprocess.DEVNULL
    # [2026-11-03 平台集中度] 无窗口/独立进程组这类差异收进平台适配器：
    # 业务层只调 foreground_kwargs()，不再写 `if os.name == "nt"`。
    _spawn_kw = {}
    try:
        from ..platforms import safe_get_platform_adapter
        _adapter = safe_get_platform_adapter()
        if _adapter is not None:
            _spawn_kw = _adapter.foreground_kwargs() or {}
    except Exception as _e_kw:                               # noqa: BLE001
        _qnote(_e_kw, "agent/local_launcher:spawn_kwargs")
        _spawn_kw = {}
    try:
        _env = dict(os.environ)
        _env.update(_extra_env())
        subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, close_fds=True, env=_env,
                         **_spawn_kw)
    except Exception as e:                               # noqa: BLE001
        return False, "启动失败：%s" % e
    finally:
        # [2026-11-03 健康检查] 子进程已 dup 了 stdout 句柄，父进程这份必须关：
        # 否则 fd_leak 守卫报「赋值型 open 未关闭」，长时间运行还会持续泄漏 fd。
        try:
            if logf is not subprocess.DEVNULL:
                logf.close()
        except Exception:                                # noqa: BLE001
            pass

    if engine == "llamacpp":
        msg = ("已启动 llama.cpp 本地服务：ctx=%s 线程=%s 日志 %s"
               % (plan.get("ctx"), int(_num("local_block_threads", 0, int)) or 4,
                  logp))
    else:
        msg = ("已启动本地推理服务：ctx=%s cache=%.1fGiB（可用 %.1fGiB，保留 %.1fGiB）日志 %s"
               % (plan["ctx"], plan["cache_gib"], plan["avail_gib"],
                  plan["reserve_gib"], logp))
    if not wait:
        return True, msg

    timeout = int(_num("local_start_timeout_s", 180, int))
    t0 = time.time()
    last_print = 0.0
    while time.time() - t0 < timeout:
        if is_healthy(use_cache=False):
            return True, msg + "（就绪用了 %.0f 秒）" % (time.time() - t0)
        now = time.time()
        if now - last_print > 10:
            last_print = now
            try:
                print("  [本地模型] 启动中…… %ds（日志：%s）"
                      % (int(now - t0), logp))
            except Exception:                            # noqa: BLE001
                pass
        time.sleep(2.0)
    tail = ""
    try:
        with open(logp, "r", encoding="utf-8", errors="replace") as f:
            tail = "".join(f.readlines()[-8:]).strip()
    except Exception:                                    # noqa: BLE001
        pass
    return False, ("等了 %d 秒服务仍未就绪。日志尾巴：\n%s"
                   % (timeout, tail or "(空)"))


def ensure_local_server():
    """请求前调用：本机端点 + 没起服务 → 体检内存后自动拉起。

    任何异常都不向外抛（最坏情况=维持原来的"连接被拒绝"），但会在终端说明原因。
    """
    global _LAST_FAIL_TS

    if not _flag("local_auto_start", True):
        return False
    base = _base_url()
    if not is_local_base(base):
        return False                     # 云端模型：完全不碰
    if is_healthy(base):
        return False                     # 已经在跑
    if time.time() - _LAST_FAIL_TS < _FAIL_COOLDOWN:
        return False                     # 刚失败过，别每轮都撞

    plan = plan_memory()
    if not plan["ok"]:
        _LAST_FAIL_TS = time.time()
        try:
            print("\n  [!!] 本地模型未启动：%s\n" % plan["reason"])
        except Exception:                                # noqa: BLE001
            pass
        return False

    try:
        print("\n  [本地模型] 未运行，按内存预算自动启动："
              "可用 %.1f GiB → 专家缓存 %.1f GiB，上下文 %s"
              % (plan["avail_gib"], plan["cache_gib"], plan["ctx"]))
    except Exception:                                    # noqa: BLE001
        pass

    ok, msg = start_server(plan)
    if ok:
        _LAST_HEALTH["ts"] = time.time()
        _LAST_HEALTH["ok"] = True
    else:
        _LAST_FAIL_TS = time.time()
    try:
        print("  [本地模型] %s\n" % msg)
    except Exception:                                    # noqa: BLE001
        pass
    return ok
