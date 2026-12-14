"""架构层（Arch）基类、上下文与注册表。

[2026-10-11 新增] 把 XLLY 从"单推理架构"升级为**多架构可切换**。

与 modes/ 的关系（正交，不是同一层）：
  modes/   决定"这一轮允不允许动手"—— 工具拦截、审批门、提示扩展、优先级叠加
  arch/    决定"这一轮**怎么想**"—— 一次 ReAct？先规划再执行？自评重来？多方辩论？
  叠加时 **模式优先**：模式先拦截（写权限/审批），架构再决定用什么推理形态去跑。

铁律：
  · 默认架构 react = 现有 agent/loop.run_agent 的**同一份行为**（本层只是转发），
    未显式选择时逐字节不变；
  · 各架构必须有真实差异（提示词/轮次/调用次数/收敛方式），不许换皮；
  · 零新依赖：只用 stdlib 与现有模块；不写 print，日志走 logger。

用法：
    from xlly_harness.arch import run_arch
    res = run_arch("debate", "给这个缓存方案找漏洞", ctx=ArchContext(history=[]))
"""

import contextlib
import sys
import threading
import time
from abc import ABC, abstractmethod
from ..quiet import note as _qnote

# 默认架构：react（= 现状）
ARCH_DEFAULT = "react"

# 架构层的成本闸默认值（可被 config.ARCH_MAX_ROUNDS / ARCH_MAX_TOKENS 覆盖）
ARCH_MAX_ROUNDS = 3
ARCH_MAX_TOKENS = 150_000


def _cfg(name, default):
    """读配置，读不到就回退默认（0 视为未配置）。"""
    try:
        from .. import config as _c
        v = getattr(_c, name, default)
        if v in (None, ""):
            return default
        return v
    except Exception:
        return default


def _cfg_int(name, default):
    try:
        return int(_cfg(name, default) or default)
    except (TypeError, ValueError):
        return default


def _log(msg, tag="arch", level="info"):
    """统一日志出口（架构层不写 print）。"""
    try:
        from .. import logger
        getattr(logger, level, logger.info)(str(msg), tag=tag)
    except Exception as _e:
        _qnote(_e, "arch/base.py:59")


# ── 工具函数：真实用量快照 ────────────────────────────────
def token_snapshot() -> dict:
    """当前**真实用量**快照（process 级累计，来自厂商 usage 的 track_usage）。

    为什么用它：react 走的是现有 agent/loop.run_agent（不许改它的行为/签名），
    拿不到 _usage_sink，但每一次真实调用都会进 state.STATE["tokens"]。
    前后一减就是这一段推理的真实 token —— 不用改主循环，也不编数。
    """
    try:
        from ..state import STATE
        t = (STATE.get("tokens") or {})
        return {"prompt": int(t.get("prompt") or 0),
                "completion": int(t.get("completion") or 0),
                "total": int(t.get("total") or 0),
                "calls": int(t.get("calls") or 0)}
    except Exception:
        return {"prompt": 0, "completion": 0, "total": 0, "calls": 0}


def token_delta(before: dict) -> dict:
    now = token_snapshot()
    out = {}
    for k in ("prompt", "completion", "total", "calls"):
        out[k] = max(0, int(now.get(k) or 0) - int((before or {}).get(k) or 0))
    return out


# ── 提问/审批通道（tools.ask_tools.HOOK）───────────────────────
# [2026-10-11 修·"根本用不了"] 架构的 ReAct 子循环此前调 run_agent 时**没传
# interactive**，而 run_agent 的默认是 False —— 它会在开头 `clear_hook()`，
# 把整条"用户拍板"通道撤掉。后果：架构内部任何需要审批的动作（例如 run_shell
# 命中开发方向规则）都拿到「无交互通道，按最保守处理：拒绝」，
# 用户看到的就是一屏「run_shell 被拒」。下面这组小函数把通道妥管起来。
def _hook_get():
    try:
        from ..tools import ask_tools as _a
        return _a.HOOK.get("fn")
    except Exception:                                            # noqa: BLE001
        return None


def _hook_set(fn, turn_id=None):
    try:
        from ..tools import ask_tools as _a
        _a.set_hook(fn, turn_id=turn_id)
        return True
    except Exception:                                            # noqa: BLE001
        return False


def _hook_restore(fn):
    """还原调用前的通道：原来是空就清掉，原来有就装回去（不留脏 hook）。"""
    try:
        from ..tools import ask_tools as _a
        if fn is None:
            _a.clear_hook()
        else:
            _a.set_hook(fn)
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "arch/base.py:121")


class ArchContext:
    """一次架构运行的上下文。

    可注入点（测试全部离线跑的关键）：
      runner       子 agent 跑一个角色任务：spec -> (tid, text) 或 text
      loop_runner  ReAct 循环：run_agent(user_input, history, hook=..., max_steps=...)
    两者都不传时按默认惰性解析（orchestrator.run_one / agent.loop.run_agent）。
    """

    def __init__(self, goal: str = "", history=None, hook=None, on_step=None,
                 runner=None, loop_runner=None, max_steps=None, max_rounds=None,
                 max_tokens=None, debaters=None, workspace="default",
                 session="main", data=None, interactive=None, **kw):
        self.goal = str(goal or "")
        self.history = history if isinstance(history, list) else []
        self.hook = hook
        self.on_step = on_step
        self._runner = runner
        self._loop = loop_runner
        # [2026-10-11 修·交互通道] 这一轮架构运行**有没有前端在等**。
        #   True/False = 调用方明确声明；None（默认）= 自己看 stdin 是不是 TTY。
        # 为什么必须声明：run_agent(interactive=False) 会 clear_hook()，
        # 撤掉审批/提问通道 -> 需要用户拍板的工具全部被保守拒绝
        # （实测症状：/arch xlly 一跑就是满屏「run_shell 被拒：无交互通道」）。
        # [2026-10 修·无 stdin 崩溃] sys.stdin 在 pythonw / 服务 / 后台作业里是
        # None，原先直接 .isatty() 会 AttributeError 把 ArchContext 整个构造打崩
        # （实测症状：scripts/xlly_cost_digest.py 生成决策页时崩在 base.py:150，
        #  导致"成本决策页"自检项永远失败）。无 stdin 按"没有前端在等"处理。
        if interactive is None:
            try:
                self.interactive = bool(sys.stdin.isatty())
            except (AttributeError, ValueError):
                self.interactive = False
        else:
            self.interactive = bool(interactive)
        self.max_steps = max_steps
        self.max_rounds = int(max_rounds or _cfg_int("ARCH_MAX_ROUNDS", ARCH_MAX_ROUNDS))
        self.max_tokens = int(max_tokens or _cfg_int("ARCH_MAX_TOKENS", ARCH_MAX_TOKENS))
        self.debaters = list(debaters or [])
        self.workspace = str(workspace or "default")
        self.session = str(session or "main")
        self.data = dict(data or {})
        self.usage = {"prompt": 0, "completion": 0, "total": 0, "calls": 0,
                      "source": ""}
        # [2026-10-11 线安全] 并发推进 lane 时，records/usage/spec 编号是三处会被
        # 多线程同时写的地方 —— 一把 RLock 护住数据。emit 不加锁：它调外部 hook，
        # 第三方代码不归我们保证；并发模式下 hook 会被多线程调用（已在 union 文档写明）。
        self._lock = threading.RLock()
        self.records = []          # 每个架构自己往里塞"这一步干了什么"
        self.rounds = 0
        self._t0 = time.time()
        self.extra = dict(kw)

    # ── 进度回调 ──────────────────────────────────────
    def emit(self, kind: str, data=None):
        """把进度同时喂给 hook（行内渲染）与 on_step（外部收集）。失败静默。"""
        payload = data if isinstance(data, dict) else {"text": str(data or "")}
        if self.hook:
            try:
                self.hook(kind, payload)
            except Exception as _e:
                _qnote(_e, "arch/base.py:176")
        if self.on_step:
            try:
                self.on_step(kind, payload)
            except Exception as _e:
                _qnote(_e, "arch/base.py:181")
        try:
            from .. import logger
            logger.debug("arch %s: %s" % (kind, str(payload.get("text") or "")[:160]),
                         tag="arch")
        except Exception as _e:
            _qnote(_e, "arch/base.py:187")

    def note(self, what, detail=""):
        """记一条执行记录（返回给调用方，供证据/测试断言）。"""
        rec = {"t": time.strftime("%H:%M:%S"), "what": str(what)[:80],
               "detail": str(detail)[:300]}
        with self._lock:
            self.records.append(rec)
        return rec

    # ── 执行器 ────────────────────────────────────────
    def get_runner(self):
        if self._runner is not None:
            return self._runner
        from ..agents.orchestrator import run_one
        return run_one

    def get_loop(self):
        if self._loop is not None:
            return self._loop
        from ..agent import loop as _loop
        return _loop.run_agent

    def hook_fn(self):
        """给 run_agent 用的 hook（事件直通 ctx.emit）。"""
        def _h(event_type, data):
            self.emit(event_type, data if isinstance(data, dict) else {"text": data})
        return _h

    @contextlib.contextmanager
    def channel(self):
        """跑子循环/子 agent 期间**保证有提问通道**，跑完还原。

        规则：
          · `interactive=False`（后台/无人值守/测试）-> 什么都不装，保持原来的
            保守语义（审批一律拒绝），绝不假装有人在前端；
          · 当前**已经有** hook（外层主循环装的）-> 不覆盖它，用完也不动它；
          · 当前没有 hook 且 `interactive=True` -> 注入本 ctx 的 hook
            （事件流向 ctx.emit -> 前端），退出时还原成"没有"。
        """
        prev = _hook_get()
        installed = False
        if self.interactive and prev is None:
            installed = _hook_set(self.hook_fn())
        try:
            yield
        finally:
            if installed:
                _hook_restore(prev)

    # ── 两种调用面 ────────────────────────────────────
    def ask(self, role: str, task: str, system_prompt=None, pin=False,
            history=None, model=None) -> str:
        """跑一个角色子 agent（专家团同一套 runner 契约），用量并入本 ctx。

        [2026-10-11 改·能力对齐] 子 Agent 不是"被编排的零件"，是跟主 Agent 一样
        干活的 agent。所以这里**不再**做三件事：
          · 不再用专家模板覆盖系统提示（除非调用方显式给 system_prompt）——
            角色身份交给 orchestrator 的标准角色提示（role 字段）；
          · 不再塞 allowed_tools —— 拿到的是与主 Agent 相同的工具面；
          · 不再把它和对话历史隔开：默认把本 ctx 的历史一并带上
            （task_spec["history"]，orchestrator 会洗成可安全拼接的文本轮次）。
        架构层只决定"编排形态"（谁先谁后 / 要不要自评 / 要不要多方收敛），
        不决定子 Agent 该怎么干活。
        """
        text = ""
        sink = {}
        with self._lock:                    # 编号要在锁内取，否则并发下会重号
            _n = len(self.records) + 1
        spec = {"id": "arch-%s-%d" % (role, _n),
                "role": role, "task": task, "_usage_sink": sink}
        if system_prompt:
            spec["system_prompt"] = system_prompt
        # [2026-10-11 按调用切模型] 给了就当"这条子任务用哪个模型"传下去
        # （orchestrator 会读 task_spec["model"] 并透传到 stream_completion）。
        if model:
            spec["model"] = str(model)
        hist = self.history if history is None else history
        if isinstance(hist, list) and hist:
            spec["history"] = hist
        try:
            with self.channel():          # 子 agent 里要能弹审批/提问（interactive 时）
                out = self.get_runner()(spec)
            text = out[1] if isinstance(out, tuple) and len(out) == 2 else out
        except Exception as e:                                   # noqa: BLE001
            text = "[失败] %s: %s" % (type(e).__name__, e)
        self.absorb_usage(sink)
        return str(text or "")

    def supports_model(self) -> bool:
        """注入的 loop（或默认 run_agent）**是否接受 model 参数**。

        为什么要有这个：架构层不许假装"切了模型"。主循环的 run_agent 已被多处包装成
        `wrapped(*a, **kw)`（能接 model），但测试/自定义注入的 loop 往往只有四个参数
        —— 对它们传 model 会直接 TypeError，所以这里先问清楚再传。
        """
        return self.supports_kw("model")

    def supports_kw(self, name: str) -> bool:
        """注入的 loop（或默认 run_agent）是否接受某个关键字参数。

        用途同 supports_model：`interactive` 这类参数只有真 run_agent（或用 **kw 包装过的）
        才吃，测试注入的四参数假 loop 传了会 TypeError —— 而异常会被吞成"[失败]"，
        于是"功能静默失效"。宁可先问清楚。
        """
        import inspect
        try:
            fn = self._loop
            if fn is None:
                from ..agent import loop as _l
                fn = _l.run_agent
            sig = inspect.signature(fn)
            if name in sig.parameters:
                return True
            return any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values())
        except Exception:                                    # noqa: BLE001
            return False

    def run_loop(self, task: str, history=None, max_steps=None, model=None) -> str:
        """走 ReAct 循环（默认就是现有 run_agent），返回它的输出。"""
        h = history if isinstance(history, list) else self.history
        kw = {}
        if model:
            if self.supports_model():
                kw["model"] = str(model)
            else:
                self.note("model-ignored",
                          "要求用 %s，但注入的 loop 不接受 model（本次用默认模型）"
                          % model)
        # [2026-10-11 修·交互通道] 只在被调方**真接受** interactive 时才传：
        # 真 run_agent 接受 -> 这一轮才有审批/提问通道；假 loop 不接受 -> 不硬传。
        if self.supports_kw("interactive"):
            kw["interactive"] = bool(self.interactive)
        # 显式架构（/arch plan_execute、fleet、union…）自己就是编排层，
        # 不允许 run_agent 内核再套一层单机自编排；否则会重复规划、重复验收。
        if self.supports_kw("orchestrate"):
            kw["orchestrate"] = False
        try:
            with self.channel():
                out = self.get_loop()(task, h, hook=self.hook_fn(),
                                      max_steps=max_steps or self.max_steps, **kw)
        except Exception as e:                                   # noqa: BLE001
            out = "[失败] %s: %s" % (type(e).__name__, e)
        return str(out or "")

    def absorb_usage(self, sink: dict) -> dict:
        """把一次调用的 usage sink 并进本 ctx（与 goal_mode 同一口径）。"""
        if not isinstance(sink, dict) or not sink:
            return self.usage
        with self._lock:                    # 并发 lane 会同时回流用量
            for k in ("prompt", "completion", "total", "calls"):
                try:
                    self.usage[k] = int(self.usage.get(k) or 0) + int(sink.get(k) or 0)
                except (TypeError, ValueError):
                    pass
            src = str(sink.get("source") or "").strip()
            if src:
                self.usage["source"] = src
        return self.usage

    # ── 结算 ─────────────────────────────────────────
    def usage_source(self) -> str:
        """用量来源：provider / mock / unknown（与 goal_mode 账本同一套词）。"""
        src = str(self.usage.get("source") or "").strip()
        if src:
            return src
        if int(self.usage.get("total") or 0) > 0:
            return "provider"        # ask() 的 sink 有数但没标来源 = 厂商回流
        return "unknown"

    def tokens(self) -> int:
        return int(self.usage.get("total") or 0)

    def elapsed(self) -> float:
        return round(time.time() - self._t0, 2)

    def over_budget(self) -> str:
        """成本闸：轮次或 token 超限就返回原因（空串=还可以继续）。"""
        if int(self.rounds or 0) >= int(self.max_rounds or 0) > 0:
            return "达到最大轮次 %d" % self.max_rounds
        if self.max_tokens and self.tokens() >= int(self.max_tokens):
            return "达到架构 token 上限 %d" % int(self.max_tokens)
        return ""


class ArchBase(ABC):
    """架构基类。子类必须实现 run()。"""

    name: str = ""
    desc: str = ""
    priority: int = 50
    #: 需要哪些注入点（describe() 输出，供 /arch 展示）
    needs: tuple = ()

    @abstractmethod
    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        """跑一次架构。返回 make_result() 造出来的 dict。"""

    def limits(self) -> dict:
        return {"max_rounds": _cfg_int("ARCH_MAX_ROUNDS", ARCH_MAX_ROUNDS),
                "max_tokens": _cfg_int("ARCH_MAX_TOKENS", ARCH_MAX_TOKENS)}

    def describe(self) -> dict:
        return {"name": self.name, "desc": self.desc, "priority": self.priority,
                "needs": list(self.needs), "limits": self.limits()}


def make_result(name: str, ok: bool, output: str = "", **kw) -> dict:
    """统一结果体：各架构返回同一套字段，调用方不必分支。"""
    out = {"ok": bool(ok), "arch": str(name), "output": str(output or ""),
           "steps": [], "rounds": 0, "tokens": 0, "usage_source": "unknown",
           "reason": "", "elapsed": 0.0, "records": []}
    out.update(kw)
    return out


class ArchRegistry:
    """架构注册表：名字 -> 实例。默认注册 react（未显式选择时行为不变）。"""

    def __init__(self):
        self._archs = {}

    def register(self, arch, force: bool = False) -> bool:
        name = str(getattr(arch, "name", "") or "").strip().lower()
        if not name or not isinstance(arch, ArchBase):
            return False
        if name in self._archs and not force:
            return False
        self._archs[name] = arch
        return True

    def get(self, name) -> ArchBase:
        return self._archs.get(str(name or "").strip().lower())

    def has(self, name) -> bool:
        return self.get(name) is not None

    def names(self) -> list:
        return sorted(self._archs)

    def all(self) -> list:
        return [self._archs[n] for n in self.names()]

    def default_name(self) -> str:
        """默认架构：临时选择（mode_state.arch）> config.ARCHITECTURE > react。

        [2026-10-11] 两个来源都必须是**运行时**读的：
          · `/arch debate` 之后立刻生效（写进 mode_state，跨进程/重启仍在）
          · config.toml 的 architecture 是初始默认
        非法值一律回退 react —— 配置写错不该让对话跑不起来。
        """
        sticky = _sticky_name()
        if sticky and self.has(sticky):
            return sticky
        want = str(_cfg("ARCHITECTURE", ARCH_DEFAULT) or ARCH_DEFAULT).strip().lower()
        return want if self.has(want) else ARCH_DEFAULT


REGISTRY = ArchRegistry()
_registered = False


# ── 临时选择（/arch <name>）：落在 mode_state 里，跨进程/重启仍在 ──────
def _sticky_name() -> str:
    """读"临时选择"的架构名（写在 modes/state 的 current_mode_state.json）。

    为什么借用模式状态文件而不是另开一个：架构与模式是同一层的两个正交选择，
    用户看到的"当前状态"应该是一份；多一份状态文件就多一处不同步。
    """
    try:
        from ..modes import state as _ms
        return str((_ms.load_mode_state() or {}).get("arch") or "").strip().lower()
    except Exception:
        return ""


def set_sticky(name: str) -> str:
    """设置临时架构。reset/default/空 -> 清除（回到配置默认）。

    未知名字**不改动**任何状态（只记日志），返回当前生效的名字 ——
    手滑打错一个架构名不该把用户原来的选择悄悄清掉。
    """
    register_defaults()
    n = str(name or "").strip().lower()
    if n in ("", "reset", "default", "默认"):
        val = ""
    elif REGISTRY.has(n):
        val = n
    else:
        _log("未知架构名 %r：不改变当前选择" % name, level="warn")
        return REGISTRY.default_name()
    try:
        from ..modes import state as _ms
        st = _ms.load_mode_state()
        st["arch"] = val
        _ms.note(st, "架构切换：%s" % (val or "(默认)"))
        _ms.save_mode_state(st)
    except Exception as e:                                       # noqa: BLE001
        _log("设置架构失败：%s" % e, level="warn")
    return val or REGISTRY.default_name()


def clear_sticky() -> str:
    return set_sticky("reset")


def current_name() -> str:
    register_defaults()
    return REGISTRY.default_name()


def register_defaults(force: bool = False) -> list:
    """注册内置架构（幂等，现为十二个）。返回实际注册成功的名字。"""
    global _registered
    if _registered and not force:
        return REGISTRY.names()
    done = []
    for mod_name, cls_name in (("react", "ReactArch"),
                               ("plan_execute", "PlanExecuteArch"),
                               ("reflexion", "ReflexionArch"),
                               ("debate", "DebateArch"),
                               ("union", "UnionArch"),       # [2026-10-11] 第五个架构
                               ("probe", "ProbeArch"),       # [2026-10-11] 第六个：取证式
                               ("port", "PortArch"),         # [2026-10-11] 第七个：跨平台
                               ("frugal", "FrugalArch"),     # [2026-10-11] 第八个：节用
                               ("cascade", "CascadeArch"),   # [2026-10-11] 第九个：分层升级
                               ("tournament", "TournamentArch"),   # [2026-10-11] 第十个：多角度+代码裁定
                               # [2026-10-11] 第十一个：XLLY 专属融合架构（按特征编排前十个）
                               #   注意：它**不代替**默认架构，默认仍是 react
                               #   （config.ARCHITECTURE 或 /arch xlly 才切过去）
                               ("xlly", "XllyArch"),
                               # [2026-10-17 v2 M4] 第十二个：编队协作（跨设备扇出 +
                               #   本机汇判；ARCH_FLEET_PEERS 为空时如实报「编队不可用」，
                               #   默认架构仍是 react，只有显式 /arch fleet 才跑）
                               ("fleet", "FleetArch")):
        try:
            import importlib
            mod = importlib.import_module(".%s" % mod_name, __package__)
            cls = getattr(mod, cls_name)
            if REGISTRY.register(cls(), force=force):
                done.append(REGISTRY.get(getattr(cls, "name", "")).name)
        except Exception as e:                                   # noqa: BLE001
            _log("架构 %s 注册失败：%s" % (mod_name, e), level="warn")
    _registered = True
    return done or REGISTRY.names()


def available() -> list:
    register_defaults()
    return [a.describe() for a in REGISTRY.all()]


def get_arch(name) -> ArchBase:
    """按名字取架构；名字为空/非法时回退默认（react），绝不返回 None。"""
    register_defaults()
    a = REGISTRY.get(name)
    if a is not None:
        return a
    return REGISTRY.get(REGISTRY.default_name()) or REGISTRY.get(ARCH_DEFAULT)


def run_arch(name: str, goal: str, ctx: ArchContext = None, on_step=None,
             **ctx_kw) -> dict:
    """跑指定架构。name 为空时用默认架构（react = 现状行为）。"""
    register_defaults()
    arch = get_arch(name)
    ctx = ctx or ArchContext(goal=goal, **ctx_kw)
    if not ctx.goal:
        ctx.goal = str(goal or "")
    if on_step is not None:
        ctx.on_step = on_step
    before = token_snapshot()
    try:
        res = arch.run(goal, ctx, on_step=ctx.on_step)
    except Exception as e:                                       # noqa: BLE001
        _log("架构 %s 运行异常：%s" % (getattr(arch, "name", "?"), e), level="error")
        res = make_result(getattr(arch, "name", "?"), False, "",
                          reason="%s: %s" % (type(e).__name__, e))
    if not isinstance(res, dict):
        res = make_result(arch.name, False, str(res), reason="架构返回了非 dict")
    res.setdefault("arch", arch.name)
    # 用量结算：架构自己拿到的 sink 优先；没拿到就用 process 级真实用量差值
    if not int(res.get("tokens") or 0):
        delta = token_delta(before)
        if delta.get("total"):
            res["tokens"] = int(delta["total"])
            res["usage_delta"] = delta
            if str(res.get("usage_source") or "unknown") == "unknown":
                res["usage_source"] = "provider"
    if res.get("usage_source") in (None, ""):
        res["usage_source"] = ctx.usage_source()
    # make_result() 会预置 records/rounds/elapsed 的零值；架构没显式给的时候
    # 用 ctx 的真实记录补上（否则"证据"永远是空的 —— 实测踩过这个坑）。
    if not res.get("records"):
        res["records"] = list(ctx.records)
    if not res.get("rounds"):
        res["rounds"] = int(ctx.rounds or 0)
    if not res.get("elapsed"):
        res["elapsed"] = ctx.elapsed()
    return res


# ── 前缀解析（/arch <name>），供 CLI 与模式叠加共用 ──────────────
def parse_arch_prefix(line: str):
    """从行首剥离 `/arch <name>`。返回 (name|None, rest)。

    只认**行首**（可以是/plan /arch debate 这种叠加里的第二段，由调用方
    先剥模式前缀再调本函数）。名字必须是已注册的架构，否则不当前缀处理
    （避免把 `/arch 随便什么` 当成架构名吞掉用户正文）。
    """
    register_defaults()
    s = str(line or "").strip()
    low = s.lower()
    if not low.startswith("/arch"):
        return None, s
    rest = s[len("/arch"):].lstrip()
    if not rest:
        return "", ""                      # `/arch` 单独一条：查询/展示
    head, _, tail = rest.partition(" ")
    name = head.strip().lower()
    if name in ("reset", "default", "默认"):
        return "reset", tail.strip()
    if not REGISTRY.has(name):
        return None, s
    return name, tail.strip()