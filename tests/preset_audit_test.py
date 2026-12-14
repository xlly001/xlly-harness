# -*- coding: utf-8 -*-
"""参数体系审计的回归测试（把 2026-10-05 的修复钉住）。

覆盖：
  A. 预设单调性          —— 防止「越高档越不能想」这类倒挂再出现
  B. 每步思考预算一致    —— reasoning_max_chars / max_steps 应恒定
  C. 无死配置            —— DEFAULTS 的键都要有消费者
  D. _minimal_cfg        —— save() 只写差异（P0 的根）
  E. preset_drift        —— 漂移检测，且不误报平台缩放键
  F. resync_preset       —— 一键对齐
  G. 默认值一致          —— config.py 的 apply 兜底 / 类级初值 == DEFAULTS
"""
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

from xlly_harness import config_loader as CL  # noqa: E402

ORDER = ["low", "mid", "high", "xhigh", "ultra", "max"]
fails = []


def check(name, got, want):
    ok = got == want
    print("  %-52s %-16r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


H = os.path.join(ROOT, "xlly_harness")

print("=== A) 预设单调性 ===")
# agent 段：除 step_guard（全 0）与语义为「不限」的 0 外，其余应单调非递减
ALLOW_ZERO = {"step_guard", "reasoning_max_chars", "self_doubt_step_limit",
              "self_doubt_think_chars"}
akeys = set()
for p in ORDER:
    akeys |= set((CL.PRESETS[p].get("agent") or {}).keys())
bad = []
for k in sorted(akeys):
    vals = [(CL.PRESETS[p].get("agent") or {}).get(k) for p in ORDER]
    nums = [v for v in vals if isinstance(v, (int, float))
            and not isinstance(v, bool)]
    if len(nums) != len(vals) or len(nums) < 3:
        continue
    if k in ALLOW_ZERO:
        continue
    if not all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1)):
        bad.append((k, nums))
check("agent 段无非单调（排除「不限」语义）", bad, [])

mkeys = set()
for p in ORDER:
    mkeys |= set((CL.PRESETS[p].get("model_params") or {}).keys())
badm = []
for k in sorted(mkeys):
    vals = [(CL.PRESETS[p].get("model_params") or {}).get(k) for p in ORDER]
    nums = [v for v in vals if isinstance(v, (int, float))
            and not isinstance(v, bool)]
    if len(nums) != len(vals) or len(nums) < 3:
        continue
    inc = all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1))
    dec = all(nums[i] >= nums[i + 1] for i in range(len(nums) - 1))
    if not (inc or dec):
        badm.append((k, nums))
check("model_params 段要么单调增要么单调减", badm, [])

print()
print("=== B) 每步思考预算恒定（这是最主要的设计意图）===")
for p in ORDER[:-1]:                        # max 是不限，跳过
    a = CL.PRESETS[p]["agent"]
    ms, rmc = a["max_steps"], a["reasoning_max_chars"]
    per = rmc / ms if ms else 0
    check_true("%-6s 每步 %.0f 字（应在 150~300）" % (p, per),
               150 <= per <= 300, "预算 %d / 步数 %d" % (rmc, ms))
check("max 档思考不限", CL.PRESETS["max"]["agent"]["reasoning_max_chars"], 0)

print()
print("=== C) 无死配置 ===")
SKIP_FILES = {"config_loader.py"}
SHOWCASE = {"setup.py", "menu.py"}
consumers = {}
for dp, dn, fn in os.walk(H):
    dn[:] = [d for d in dn if d != "__pycache__"]
    for f in fn:
        if not f.endswith(".py"):
            continue
        rel = os.path.relpath(os.path.join(dp, f), H).replace(os.sep, "/")
        if os.path.basename(rel) in (SKIP_FILES | SHOWCASE):
            continue
        consumers[rel] = io.open(os.path.join(dp, f), encoding="utf-8",
                                 errors="replace").read()

dead = []
for sec, val in CL.DEFAULTS.items():
    if not isinstance(val, dict):
        continue
    for k in val:
        if not any(re.search(r"\b%s\b" % re.escape(k), t)
                   for t in consumers.values()):
            dead.append("%s.%s" % (sec, k))
# [2026-10-26] 这 4 个键原本是「已知且有意保留」的未接线键（2026-10-05 因零消费者
# 从设置界面摘掉）。本轮已全部接线并把开关放回界面：
#   notify.on_done            -> tui_loop._ring(done=True)
#   vault.auto_prompt         -> server/app.py 启动解锁提示
#   perception.auto_copy_code -> perception/notify_watch._handle_one
#   perception.auto_vibrate   -> perception/notify_watch._handle_one
# 所以保留集清空：界面上的每个键都必须有真实消费者。
RESERVED_UNWIRED = set()
check("无「非预期的」死配置", sorted(set(dead) - RESERVED_UNWIRED), [])
check("已知未接线键恰好是那批保留键", sorted(set(dead)), sorted(RESERVED_UNWIRED))
# 从界面摘掉的，就不该出现在设置项里；反之**放回界面的必须已接线**。
# 这里守的是同一意图：界面上的键要么有消费者，要么不许出现。
ssrc = io.open(os.path.join(H, "cli", "setup.py"), encoding="utf-8").read()
still = [k for k in RESERVED_UNWIRED
         if re.search(r'\(\s*"\w+",\s*"%s"' % re.escape(k.split(".")[-1]), ssrc)]
check("未接线键已不在设置界面", still, [])
# 本轮接线的 4 个键：必须既在界面上、又不在 dead 里
# 设置项形如 ("notify", "on_done", "完成时提醒", "bool", ...)
# 注意本文件 check 的签名是 (name, got, want)。
for _k in ("on_done", "auto_prompt", "auto_copy_code", "auto_vibrate"):
    check("已接线键在界面上：%s" % _k,
          bool(re.search(r'\(\s*"\w+",\s*"%s",' % re.escape(_k), ssrc)), True)
check("已接线键无死键残留", sorted(set(dead) & {"notify.on_done",
                                          "vault.auto_prompt",
                                          "perception.auto_copy_code",
                                          "perception.auto_vibrate"}), [])

print()
print("=== D) _minimal_cfg：save() 只写差异 ===")
full = CL.load()
mini = CL._minimal_cfg(full)
check_true("最小化后比完整配置小", len(mini) <= len(full),
           "%d -> %d 段" % (len(full), len(mini)))
# DEFAULTS 里的键若值未变，不应出现在最小化结果里
unexpected = []
for sec in ("agent", "model_params"):
    d = CL.DEFAULTS.get(sec) or {}
    for k, v in (mini.get(sec) or {}).items():
        if k in d and v == d[k]:
            unexpected.append("%s.%s" % (sec, k))
check("值等于 DEFAULTS 的键不落盘", unexpected, [])
# DEFAULTS 没有的键要保留
t = dict(full)
t["my_custom_section"] = {"hello": 1}
mini2 = CL._minimal_cfg(t)
check("DEFAULTS 没有的段被保留", (mini2.get("my_custom_section") or {}).get("hello"), 1)
# 敏感字段必须被排除（save 前会先清空，这里模拟）
c2 = CL._deep_copy(full)
for sec, key in CL.SENSITIVE_PATHS:
    if sec in c2 and key in c2[sec]:
        c2[sec][key] = ""
mini3 = CL._minimal_cfg(c2)
check("清空后的 api_key 不落盘", "api_key" in (mini3.get("openai") or {}), False)

print()
print("=== E) preset_drift ===")
# 用**合成**配置，别依赖盘上真实的 config.toml（它的值和预设的改动无关）
import copy as _copy  # noqa: E402
cfg = _copy.deepcopy(CL.DEFAULTS)
CL.apply_preset(cfg, "high")
check_true("刚套完预设 -> 无漂移", CL.preset_drift(cfg) == [],
           CL.preset_drift(cfg))
# 人为制造两处漂移（模拟"全量落盘"留下的 DEFAULTS 残留）
cfg["agent"]["reasoning_max_chars"] = 4000
cfg["agent"]["dup_limit"] = 3
# 平台缩放键不应被算作漂移
cfg["agent"]["max_steps"] = 84
d = CL.preset_drift(cfg)
keys = sorted(k for _s, k, _g, _w in d)
check("只报真正漂移的 2 项", keys, ["dup_limit", "reasoning_max_chars"])
check_true("平台缩放键 max_steps 未被误报", "max_steps" not in keys, keys)
check("无 current_preset 时不报漂移",
      CL.preset_drift({"agent": {"max_steps": 1}}), [])

print()
print("=== F) resync_preset（不落盘，用内存副本验语义）===")
import copy  # noqa: E402
c3 = copy.deepcopy(cfg)
ok, msg = CL.apply_preset(c3, "high")
check_true("apply_preset 成功", ok, msg[:60])
check("对齐后 reasoning_max_chars", c3["agent"]["reasoning_max_chars"],
      CL.PRESETS["high"]["agent"]["reasoning_max_chars"])
check("对齐后 dup_limit", c3["agent"]["dup_limit"],
      CL.PRESETS["high"]["agent"]["dup_limit"])
check("对齐后漂移归零", CL.preset_drift(c3), [])

print()
print("=== G) 默认值一致性 ===")
src = io.open(os.path.join(H, "config.py"), encoding="utf-8").read()
PAIRS = [("MAX_STEPS", "agent", "max_steps"),
         ("SHELL_TIMEOUT", "agent", "shell_timeout"),
         ("COMPACT_THRESHOLD", "agent", "compact_threshold"),
         ("KEEP_RECENT", "agent", "keep_recent"),
         ("SUBAGENT_MAX_STEPS", "agent", "subagent_max_steps"),
         ("MAX_WORKERS", "agent", "max_workers"),
         ("SUBAGENT_TIMEOUT", "agent", "subagent_timeout")]
mis = []
for const, sec, key in PAIRS:
    want = CL.DEFAULTS[sec][key]
    # apply 兜底
    m = re.search(r'%s\s*=\s*[^\n]*?\.get\(\s*"%s"\s*,\s*(\d+)'
                  % (re.escape(const), re.escape(key)), src)
    if m and int(m.group(1)) != want:
        mis.append("%s apply兜底 %s != %s" % (const, m.group(1), want))
    # 类级初值
    m2 = re.search(r"^%s\s*=\s*(\d+)" % re.escape(const), src, re.M)
    if m2 and int(m2.group(1)) != want:
        mis.append("%s 初值 %s != %s" % (const, m2.group(1), want))
check("config.py 的默认值与 DEFAULTS 一致", mis, [])

print()
print("=== H) step_scaling 两处兜底一致 ===")
check("DEFAULTS 与 DEFAULT_STEP_SCALING 相同",
      CL.DEFAULTS["step_scaling"], CL.DEFAULT_STEP_SCALING)

print()
print("=== J) 设置界面 ↔ DEFAULTS 的 schema 一致 ===")
from xlly_harness.cli.setup import _ALL_SETTINGS  # noqa: E402


def _flatten(d, prefix=""):
    out = set()
    for k, v in (d or {}).items():
        p = ("%s.%s" % (prefix, k)) if prefix else k
        if isinstance(v, dict):
            out |= _flatten(v, p)
        else:
            out.add(p)
    return out


flat = _flatten(CL.DEFAULTS)
exposed = set()
dups = {}
for _name, _items in _ALL_SETTINGS:
    for _t in _items:
        p = ("%s.%s" % (_t[0], _t[1])) if _t[0] else _t[1]
        if p in exposed:
            dups[p] = _name
        exposed.add(p)
check("界面没有暴露 DEFAULTS 里不存在的键", sorted(exposed - flat), [])
check("界面没有重复项", sorted(dups), [])
UNEXPOSED_OK = {
    "model_meta.ctx", "model_meta.id", "model_meta.name", "model_meta.out",
    "model_meta.provider", "model_meta.source", "model_meta.vision",
    "notify.on_done", "perception.auto_copy_code", "perception.auto_vibrate",
    "vault.auto_prompt",
    # TUI 轻量目标模式内部键：由 tui_goal 读取，暂不暴露到设置界面。
    "agent.goal_light", "agent.goal_light_max_rounds",
    # [2026-10-28 空壳清理] 四项写配置没有行为消费者，已从设置界面
    # （cli/setup.py schema）移除；DEFAULTS 保留只为老配置兼容：
    # 分页实际读 STATE["pager"/"pager_lines"]（/pager 命令），颜色读
    # ui.color_mode，插件启停靠 .py↔.bak 文件态。
    "ui.pager", "ui.pager_lines", "ui.color", "plugin.state_enabled",
    # [2026-10-31 补登记] 两个内部键故意不进设置界面：
    # ui.language 走 `/language` 命令或 XLLY_LANG（2026-10-29 G9）；
    # context.summary_replay_prefix 是压缩请求的缓存前缀开关（2026-10-30），
    # 属内部实现细节，普通用户无需在面板里调。
    "ui.language", "context.summary_replay_prefix",
    # [2026-10-31] 记忆默认按需查库（不每轮自动注入）。这是**行为策略**开关，
    # 普通用户不需要在面板里调；要旧行为就改 config.toml 的
    # [memory].auto_inject = true。
    "memory.auto_inject",
    # [2026-11-03] 近期新增能力的**高级调优/内部开关**：只走 config.toml 与
    # XLLY_* 环境变量，故意不进设置面板 —— 改错会直接影响并发/回收/预算，
    # 普通用户没有判断依据（对齐 ui.language / memory.auto_inject 的处理）。
    "agent.ctx_cache_max_mb", "agent.retrieval_budget_chars",
    "agent.working_budget_ratio", "agent.max_concurrent_turns",
    "agent.scheduler_max_workers", "agent.subagent_lease_ttl",
    "agent.watchdog_stall_seconds", "agent.event_proactive_enabled",
   # [2026-11-03 主动渠道] 可选 webhook：只走 config.toml / XLLY_PROACTIVE_WEBHOOK，
   # 属「接外部系统」的高级配置，设置面板不暴露（改错不影响本机行为，只是外送失败）。
   "agent.proactive_webhook",
    # [2026-11-03 补登记·历史既有] 本地模型启动器参数（agent/local_launcher 读取）
    # 与「简单模式」开关：都由启动器/内部逻辑消费，设置面板从未暴露；
    # 之前本用例红就是因为这批键没登记。
    "agent.simple_mode",
    "agent.local_auto_start", "agent.local_cache_max_gib",
    "agent.local_cache_min_gib", "agent.local_ctx_tokens",
    "agent.local_kv_gib_per_1k", "agent.local_model_file",
    "agent.local_model_name", "agent.local_reasoning_budget",
    "agent.local_reserve_gib", "agent.local_server_exe",
    "agent.local_start_timeout_s", "agent.local_store_dir",
    # [2026-11-05 补登记] 上一轮在 DEFAULTS 登记的引擎调优键（环境变量转给
    # janas-server，见 agent/local_launcher.py）。属实测出来的本机参数，
    # 设置面板不暴露 —— 与上面那组 local_* 同口径。
    "agent.local_experts", "agent.local_block_threads",
    "agent.local_head_bits", "agent.local_kv_bits",
    "agent.local_quality", "agent.local_reply_on_gpu", "agent.local_keep",
    # [2026-11-08 补登记·G 批遗留] GGUF 走 llama.cpp 的三项启动器参数
    # （agent/local_launcher.py 消费；技能/模型切换写，设置面板不暴露）：
    # 与上面那组 local_* 同口径，属「改错会直接让本机模型起不来」的底层开关。
    "agent.local_draft_file", "agent.local_llama_exe", "agent.local_llama_args",
    # [2026-11-09 补登记·实跑审计 H10] 自续空转止损阈值。登记进 DEFAULTS 是为了
    # 它进配置单一事实源（止损旋钮不该只存在于代码常量里）；但**故意不进设置
    # 面板**：调到 1 会误杀合法的单轮思考，调到很大等于放弃止损，普通用户没有
    # 判断依据。要改就写 config.toml 的 [agent] goal_selfdrive_idle_rounds。
    "agent.goal_selfdrive_idle_rounds",
}
check("未暴露的键都在已知清单内", sorted(flat - exposed - UNEXPOSED_OK), [])
_ok = True
for _name, _items in _ALL_SETTINGS:
    for _t in _items:
        if len(_t) != 6 or _t[3] not in ("bool", "int", "float", "str",
                                        "choice", "list", "secret"):
            _ok = False
check_true("每组条目都是 6 元组且类型合法", _ok)

print()
print("=== K) 文案准确性守卫 ===")
ssrc2 = io.open(os.path.join(H, "cli", "setup.py"), encoding="utf-8").read()
m = re.search(r'\("agent",\s*"compact_threshold",\s*"([^"]+)",\s*"int",\s*None,\s*'
              r'\n?\s*"([^"]*)"\)', ssrc2)
check_true("compact_threshold 有设置项", bool(m))
if m:
    check_true("其说明提到「消息条数」而不是「轮」",
               ("消息" in m.group(2)) and ("轮" not in m.group(2)), m.group(2))

print()
print("=== I) apply_preset 幂等（步数键不能复合缩放）===")
# 病根：scale_steps 是就地乘。预设没声明的步数键会拿"已缩放的值"再乘一遍，
# 反复切预设就指数放大（实测 subagent_max_steps 200 -> 280 -> 392）。
for plat, scale in (("desktop", 1.4), ("termux", 0.7)):
    c = _copy.deepcopy(CL.DEFAULTS)
    c["step_scaling"] = {"desktop": scale, "termux": scale}
    snaps = []
    for _ in range(4):
        CL.apply_preset(c, "high")
        snaps.append({k: (c.get("agent") or {}).get(k)
                      for k in CL.PLATFORM_STEP_KEYS})
    check_true("%s(x%s) 连切 4 次步数键稳定" % (plat, scale),
               all(s == snaps[0] for s in snaps), snaps[0])
# 子代理步数不应超过父步数
for p in ORDER:
    a = CL.PRESETS[p]["agent"]
    check_true("%-6s subagent(%s) <= max_steps(%s)"
               % (p, a.get("subagent_max_steps"), a.get("max_steps")),
               (a.get("subagent_max_steps") or 0) <= (a.get("max_steps") or 0))

# ── [2026-10-18] 配置文件带 UTF-8 BOM 时不得被**整份忽略** ─────────────
# 由来（真缺陷）：Windows 记事本保存 config.toml 会写 EF BB BF，而 tomllib
# 遇到 BOM 直接抛 TOMLDecodeError；三处读取都把它吞成 `{}`，于是用户改的每一项
# 都静默失效（实测：配置写 goal_selfdrive=true，服务端仍报 false）。
print()
print("BOM 容错：带 BOM 的配置必须照常生效")
print("-" * 62)
import tempfile as _tf
import os as _os
import tomllib as _toml

_bom_dir = _tf.mkdtemp(prefix="xlly_bom_")
_bom_cfg = _os.path.join(_bom_dir, "config.toml")
with open(_bom_cfg, "wb") as _f:
    _f.write(b"\xef\xbb\xbf[agent]\ngoal_selfdrive = true\n"
             b"goal_selfdrive_max_rounds = 7\n")

# 前提：裸 tomllib 确实拒解析 BOM（否则这条测试没有意义，说明上游已修）
try:
    with open(_bom_cfg, "rb") as _f:
        _toml.load(_f)
    _raw_rejected = False
except Exception:
    _raw_rejected = True
check_true("前提：裸 tomllib 拒解析 BOM", _raw_rejected)

_bom = CL._toml_load_path(_bom_cfg)
_ag = _bom.get("agent") or {}
check("带 BOM 也读到 goal_selfdrive", _ag.get("goal_selfdrive"), True)
check("带 BOM 也读到轮数上限", _ag.get("goal_selfdrive_max_rounds"), 7)

# 对照：无 BOM 必须一样（不能为兼容 BOM 而改坏正常文件）
_ok_cfg = _os.path.join(_bom_dir, "plain.toml")
with open(_ok_cfg, "wb") as _f:
    _f.write(b"[agent]\ngoal_selfdrive = true\n")
check("无 BOM 正常读取", (CL._toml_load_path(_ok_cfg).get("agent") or {})
      .get("goal_selfdrive"), True)

# ── [2026-10-18] 配置**解析失败**不许静默：必须留下可见告警 ────────────────
# 由来（真机实测）：`[budget]` 段写重复 -> tomllib 报错 -> 整份配置静默回默认
# （goal_selfdrive=False、轮数上限 20、daily_usd=0），白跑了 265 秒才发现走的是老链。
print()
print("配置解析失败必须可见（不许静默回默认）")
print("-" * 62)
del CL._LOAD_WARNINGS[:]
_bad_cfg = _os.path.join(_bom_dir, "bad.toml")
with open(_bad_cfg, "w", encoding="utf-8", newline="\n") as _f:
    _f.write("[budget]\ndaily_usd = 0.0\n\n[budget]\ndaily_usd = 1.0\n")
_got_bad = CL._toml_load_path(_bad_cfg)
check("坏配置读成空（只能回默认）", _got_bad, {})
_w = CL.load_warnings()
check_true("坏配置留下告警", len(_w) >= 1, _w[:1])
check_true("告警说清『设置不生效』", any("不生效" in x for x in _w), _w[:1])
# 干净配置不产生告警（避免噪音）
del CL._LOAD_WARNINGS[:]
CL._toml_load_path(_ok_cfg)
check("干净配置没有告警", len(CL.load_warnings()), 0)

# ── [2026-11-05] 简易模式跟预设走：任何模型都能用，本地也能用各档 ───────────
# 用户口径原话：「任何模型都可以使用这个模式，本地也能使用各个预设。」
# 钉住三件事：
#   ① local 档声明简易模式，其余档声明关闭；
#   ② mode() 以预设声明为准 —— config.toml 里的旧值不许把云端模型锁在简易档；
#   ③ 端点判断只在预设没声明时兜底（老配置仍能用 auto）。
print()
print("=== L) simple_mode 跟预设走（任何模型 / 本地互通）===")
from xlly_harness.agent import simple_mode as SM  # noqa: E402

check("local 档声明简易模式",
      (CL.PRESETS["local"]["agent"] or {}).get("simple_mode"), "on")
check("high 档声明关闭",
      (CL.PRESETS["high"]["agent"] or {}).get("simple_mode"), "off")
check("max 档声明关闭",
      (CL.PRESETS["max"]["agent"] or {}).get("simple_mode"), "off")

# 云端模型 + local 预设 -> 简易模式（"任何模型都可以使用这个模式"）。
# config 里故意留 off 的旧值，验证预设声明优先。
_cloud_local = {"current_preset": "local",
                "agent": {"simple_mode": "off"},
                "openai": {"base_url": "https://api.deepseek.com/v1"},
                "model_meta": {"provider": "deepseek"}}
check("云端模型 + local 档 -> on", SM.mode(_cloud_local), "on")
check_true("云端模型 + local 档 -> enabled", SM.enabled(_cloud_local))

# 本机端点 + high 预设 -> 关闭（"本地也能使用各个预设"）。
# config 里故意留 on 的旧值，模拟「本地档残留把工具锁死」的现场。
_local_high = {"current_preset": "high",
               "agent": {"simple_mode": "on"},
               "openai": {"base_url": "http://127.0.0.1:8080/v1"},
               "model_meta": {"provider": "janas"}}
check("本机端点 + high 档 -> off", SM.mode(_local_high), "off")
check_true("本机端点 + high 档 -> enabled 为假", not SM.enabled(_local_high))

# 预设没声明时才看 config / 端点（auto 兜底路径必须还活着）
_no_preset = {"agent": {"simple_mode": "auto"},
              "openai": {"base_url": "http://127.0.0.1:8080/v1"},
              "model_meta": {"provider": "janas"}}
check_true("无预设 + 本机端点 -> auto 兜底开", SM.enabled(_no_preset))

# "lite" 是 agent-lite（5 个紧凑工具），不是纯聊天（0 工具）——
# 之前 "lite" 被归到 chat 组，用户设 lite 后模型面前一个工具都没有。
_lite_cfg = {"agent": {"simple_mode": "lite"}}
check("lite 归一成 lite 档（不是 chat）", SM.mode(_lite_cfg), "lite")
check_true("lite 档发 5 个紧凑工具", SM.lite_only(_lite_cfg))
check_true("lite 档不是纯聊天", not SM.chat_only(_lite_cfg))

# apply_preset 必须真把 simple_mode 写进配置：切档即生效，不靠手改文件
_pcfg = _copy.deepcopy(CL.DEFAULTS)
CL.apply_preset(_pcfg, "local")
check("切 local 档后 simple_mode=on", _pcfg["agent"].get("simple_mode"), "on")
CL.apply_preset(_pcfg, "high")
check("切 high 档后 simple_mode=off", _pcfg["agent"].get("simple_mode"), "off")

# load() 补齐时必须按预设把旧残留盖回来（用户手上有 current_preset=high +
# simple_mode=lite 的现场，不盖的话云端模型重启后还是简易档）
_stale = {"current_preset": "high", "agent": {"simple_mode": "lite"}}
CL._fill_from_preset(_stale, {"agent": {"simple_mode": "lite"}})
check("load 补齐时预设盖过旧残留", _stale["agent"].get("simple_mode"), "off")

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("参数体系审计测试全部通过")
