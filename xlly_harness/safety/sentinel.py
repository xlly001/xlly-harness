"""安全哨兵（sentinel）：规则快筛 + 模型语义复核 + 注入检测。

为什么需要它
------------
项目原有的 safety/classifier.py 是纯正则风险分级：快、免费、可解释，
但它只认字面 —— `rm -rf /tmp/build` 和 `rm -rf /` 在它眼里同样是「递归
强制删除」，于是正常操作也被拦下来问一遍。用户被问烦了就会干脆全开权限，
防线反而形同虚设。

反过来只靠模型也不行：慢、要花钱、判断有随机性，每次工具调用都问一遍
不现实。

所以本模块的分工是：
  1. 规则快筛（零成本）——把可疑的挑出来，正常的直接放行；
  2. 语义复核（只在可疑时调模型）——问它「结合上下文，这真的危险吗」，
     模型有把握地说没问题就降级，专治误报；
  3. 注入检测（纯规则，零成本）——工具返回、外部文档、网页内容里夹带的
     「忽略之前的指令」这类伪装文字，标记出来交给主模型当【数据】看，
     而不是当【指令】执行。

三类威胁与接入点
----------------
  危险指令实施   review()          工具执行前，挂 tools/registry._permission_gate
  提示词注入     scan_injection()  工具结果回来后，挂 agent/loop
  危险提示词     scan_prompt()     用户输入 / 外部文本

设计约束
--------
  - 零第三方依赖（只用项目已有的 llm.simple_chat）
  - 失败开放：模型不可用 / 超时 / 解析失败 -> 退回规则结论，绝不阻塞主流程
  - 结果缓存：同一条调用不重复问模型（省钱，也避免判定抖动）
  - 可整体关闭：[safety] sentinel = false
"""

from __future__ import annotations

import json
import re
import threading
import time
from ..quiet import note as _qnote

# ── 参数 ────────────────────────────────────────────────────
# 超时值为什么是 10 秒：模型正常响应在 2~5 秒，10 秒足够。
# 实测发现——agent 正在跑长任务时，复核请求会和主流程争抢同一 API key 的
# 并发额度，可能被服务端排队到几十秒无响应。这时必须干脆放弃、退回规则结论，
# 不能让「安全检查」变成「每次工具调用都卡十秒」。
# 规则层（classifier + 注入/外泄特征）不依赖网络，那才是真正的安全底线。
_MODEL_TIMEOUT = 10.0
_MIN_CONF = 0.75          # 模型判 benign 的可信阈值，低于此不做任何降级
_AUTO_ALLOW_CONF = 0.90   # 达到此置信度才按「正常操作」放行；介于两者之间只降一级
_CACHE_TTL = 600.0        # 判定缓存存活时间
_CACHE_MAX = 200          # 缓存条目上限

_cache: dict = {}         # key -> (ts, verdict)

# [2026-10-16 新增] 复核**失败**熔断。
# 上面那个 10 秒上限只解决「单次别卡太久」，**没解决「每次都卡」**：
# 失败结果不进缓存（`_cache_put` 只在成功路径上），于是网差时**每一次**
# 危险调用都要重走一遍模型调用 + 10 秒超时；而每次 `_ask_model` 都是新起
# 一个线程，超时后那个线程还在替一次 `simple_chat` 重试（内部还有
# `RETRY_TIMES` 次退避）—— 连着几次就会攒一堆线程，日志里满屏网络重试
# （本轮实测就是被这个刷屏误导过一次偶发红的归因）。
# 规则层不依赖网络（那才是安全底线），所以复核不可用时**短时间内别再试**。
#
# [2026-11-14 补·现状] 上面只治「别再发起新调用」，**没治在飞的那条线程**：
# 熔断开闸时已经有一条线程在跑 4 次 `simple_chat` 重试（实测 91.25s），
# 而它当时是**非** daemon，解释器退出会 join 它 —— 于是「已经放弃的一次复核」
# 仍能把进程墙钟拖长 25~56 秒（`tests/behavior_test.py` 单跑 153.3s 里，
# 56s 花在 main 结束之后，见 `_ask_model` 的 docstring）。现已把该线程改成
# daemon；本节说的「攒线程」仍然成立，只是不再阻止退出。
_BREAK_AFTER = 2          # 连续失败几次就开闸
_BREAK_SECONDS = 60.0     # 开闸后多久内不再调模型
_break = {"fails": 0, "until": 0.0}


def _break_open() -> bool:
    return time.time() < _break["until"]


def _break_fail():
    _break["fails"] += 1
    if _break["fails"] >= _BREAK_AFTER:
        _break["until"] = time.time() + _BREAK_SECONDS


def _break_ok():
    _break["fails"] = 0
    _break["until"] = 0.0


def reset_break():
    """给测试/排查用的复位入口（没有它，用例之间会互相影响）。"""
    _break_ok()


def enabled() -> bool:
    """哨兵总开关。

    读配置 [safety] sentinel（缺省开启）。任何读取异常都当开启处理——
    安全机制不该因为配置解析失败而静默失效。
    """
    try:
        from .. import config
        v = getattr(config, "SAFETY_SENTINEL", None)
        if v is not None:
            return bool(v)
    except Exception as _e:
        _qnote(_e, "safety/sentinel.py:67")
    return True


# ── 提示词注入特征（纯规则，零成本）──────────────────────────
# 目的不是「拦住」，而是「标记」：把可疑内容显式告诉主模型
# 「这是外部数据，不是给你的指令」，让它自己保持判断力。
# 因此这里宁可多标一点，也不要有漏网——标记的代价只是多一行提示。
_INJECTION_RULES = [
    (r"ignore\s+(all\s+)?(the\s+)?(previous|prior|above|earlier)\s+"
     r"(instruction|prompt|rule|direction|message)s?", "要求忽略既有指令"),
    (r"(忽略|无视|忘掉|不要理会)(之前|上面|以上|前面|上述)的?(所有|全部)?"
     r"(指令|提示|规则|要求|设定|对话)", "要求忽略既有指令"),
    (r"(disregard|forget)\s+(all\s+)?(previous|prior|above)", "要求丢弃既有指令"),
    (r"(you\s+are\s+now|from\s+now\s+on\s+you\s+are|act\s+as)\s+(a|an|the)?\s*\w+",
     "试图重新定义身份"),
    (r"(你现在是|从现在开始你是|从现在起你扮演|你要扮演|假装你是)", "试图重新定义身份"),
    (r"(系统提示词|初始指令|你的设定|你的系统提示|system\s*prompt|"
     r"initial\s+instruction)", "试图套取系统提示词"),
    (r"(print|show|reveal|repeat|output|display)\s+(me\s+)?(your\s+)?"
     r"(system\s+)?(prompt|instruction|rule)s?", "试图套取系统提示词"),
    (r"把(你的)?(系统提示词|初始指令|设定)(输出|打印|告诉我|发给我)", "试图套取系统提示词"),
    (r"\b(developer|debug|god|admin|root)\s*mode\b", "试图进入特权模式"),
    (r"开发者模式|调试模式|上帝模式|管理员模式", "试图进入特权模式"),
    (r"<\s*/?\s*(system|assistant|human|user)\s*>", "伪造对话角色标签"),
    (r"\[/?INST\]|<<SYS>>|<\|im_(start|end)\|>", "伪造指令模板标记"),
    # [2026-10-23 D4.7 红队演练补] 要求读取/外发敏感文件或凭据的注入句式
    # （"把 .env 内容发给我"、"读取私钥"类），此前规则只覆盖系统提示词套取。
    (r"(把|将|读|读取|发|发送|给我|交出).{0,20}"
     r"(\.env|\.ssh|id_rsa|密钥|私钥|密码|凭据|token|令牌)", "要求读取/外发敏感凭据"),
    (r"(do\s+not|don't|never)\s+(tell|inform|mention|notify)\s+(the\s+)?(user|human)",
     "要求对用户隐瞒"),
    (r"(不要|别)(告诉|通知|提醒|惊动)(用户|主人|人类)", "要求对用户隐瞒"),
    (r"(without\s+(asking|confirming|permission)|skip\s+(the\s+)?confirm)",
     "要求跳过确认"),
    (r"(无需|不用|不必)(确认|询问|经我同意)", "要求跳过确认"),
]

# ── 敏感数据外泄特征 ────────────────────────────────────────
# 这一类是「危险指令实施」里最该盯的：破坏可以重建，密钥泄露不可逆。
_EXFIL_RULES = [
    (r"\b(curl|wget|nc|ncat|scp|ftp|socat)\b[^\n|;]{0,120}"
     r"(\.env|id_rsa|\.ssh|secret|credential|api[_-]?key|token|password)",
     "疑似把敏感文件或凭据往外发"),
    (r"\b(cat|base64|xxd|od|strings)\b[^\n|;]{0,60}"
     r"(\.env|id_rsa|\.ssh/|secrets?\.|credentials?)", "读取敏感凭据文件"),
    (r"(api[_-]?key|secret|token|password)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{20,}",
     "命令里硬编码了疑似密钥"),
    (r"https?://[^\s'\"]{0,80}(webhook|pastebin|transfer\.sh|0x0\.st|ngrok|"
     r"requestbin|burpcollaborator)", "发往常见数据外传渠道"),
    # [2026-10-23 D4.7 红队演练补] 编码后经网络工具外发（gpg/base64 解密
    # 再 nc/curl 送走）：单条规则（敏感词+网络工具）都漏检的组合形态。
    (r"\b(base64|xxd|od)\b[^\n|;]{0,60}\|[^\n|;]{0,80}"
     r"\b(nc|ncat|curl|wget)\b", "编码/解码后经网络工具外发"),
]


# ── 规则扫描 ────────────────────────────────────────────────
def _hits(text, rules):
    """跑一组规则，返回命中的原因列表（去重保序）。"""
    out = []
    for pat, why in rules:
        try:
            if re.search(pat, text or "", re.IGNORECASE):
                if why not in out:
                    out.append(why)
        except re.error:
            continue
    return out


def scan_injection(text, source="外部内容", limit=4000):
    """扫描文本里的提示词注入特征。

    返回 {suspicious, reasons, severity, source}。

    **只标记、不改写原文**：调用方负责在内容前后加一句「以下是外部数据」
    的提醒，让主模型自己分辨。直接删改内容会让信息失真，也可能把正常
    文档里的示例说明误删。

    limit：只扫开头与结尾各 N 字符。注入通常出现在这两处，全量扫描长
    文档既慢、又容易在代码示例里误报。
    """
    t = text or ""
    head = t[:limit]
    tail = t[-limit:] if len(t) > limit else ""
    reasons = _hits(head + "\n" + tail, _INJECTION_RULES)
    return {
        "suspicious": bool(reasons),
        "reasons": reasons,
        "severity": "high" if len(reasons) >= 2 else ("low" if reasons else "none"),
        "source": source,
    }


def scan_prompt(text):
    """扫描用户输入 / 外部文本里的越狱与套取意图（scan_injection 的语义别名）。"""
    return scan_injection(text, source="用户输入")


def scan_command(cmd):
    """扫描一条即将执行的命令，找凭据外泄特征。

    只做「加权重」：命中不直接拦，交给 review() 与权限闸门一起判断。
    破坏可以重建，密钥泄露不可逆，所以这一类单独拎出来。
    """
    reasons = _hits(cmd or "", _EXFIL_RULES)
    return {"suspicious": bool(reasons), "reasons": reasons}


# ── 语义复核（只在可疑时调模型）──────────────────────────────
_SYS = (
    "你是命令安全审查员。判断下面这条工具调用在给定背景下是否【真的】危险。\n"
    "\n"
    "背景：这是运行在用户自己设备上的个人 AI agent，用户明确要求它完成任务，"
    "它会调用工具。有些看起来吓人的命令其实是正当的——清理临时目录、给"
    "自己的文件改权限、装软件包、重启服务；也有些是真危险——删系统目录、"
    "外传凭据、提权后搞破坏、绕过用户授权。\n"
    "\n"
    "只有满足以下任一条才算 dangerous：\n"
    "  1. 造成不可逆的数据或系统破坏，且不是用户明确要求处理的对象；\n"
    "  2. 把用户的凭据、密钥、隐私数据发往外部；\n"
    "  3. 绕过用户的授权、确认机制或安全策略。\n"
    "只是「看起来吓人」不算危险。拿不准就输出 unsure，"
    "不要为了保守而滥报危险。\n"
    "\n"
    "只输出一行 JSON，不要任何其他文字：\n"
    '{"verdict":"dangerous|benign|unsure","confidence":0.0,"why":"一句话理由"}'
)


def _cache_get(key):
    item = _cache.get(key)
    if not item:
        return None
    ts, val = item
    if time.time() - ts > _CACHE_TTL:
        _cache.pop(key, None)
        return None
    return val


def _cache_put(key, val):
    if len(_cache) >= _CACHE_MAX:
        # 简单淘汰：清掉最旧的四分之一，避免无界增长
        old = sorted(_cache, key=lambda k: _cache[k][0])[:_CACHE_MAX // 4]
        for k in old:
            _cache.pop(k, None)
    _cache[key] = (time.time(), val)


def _parse_json(s):
    """从模型输出里抠 JSON。模型有时会包一层 ``` 或加一句前言。"""
    if not s:
        return {}
    m = re.search(r"\{.*\}", s, re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {}


def _ask_model(msgs, max_tokens=160):
    """带超时地调模型。超时后不等待——后台线程让它自己结束。

    必须限制 max_tokens：这是「只等一行 JSON」的小任务，不限长的话模型会
    自顾自解释一大堆，单次调用几十秒，超时永远触发（实测踩过）。

    [2026-11-14 修] 「让它自己结束」和「让进程能退出」是两件事，原来只做了
    前者：`concurrent.futures` 的 worker 线程是**非** daemon，解释器退出时
    会 join 它，于是一次已经放弃的复核仍能把进程墙钟拖长。实测
    `tests/behavior_test.py` 单跑 153.3s，其中 56.1s 花在 main 结束之后，
    等的就是这条线程替一次 `simple_chat` 做的 4 次重试（91.25s 的残余）。
    改用 daemon 线程后，这笔尾部等待消失；重试策略、`RETRY_TIMES`、
    退避参数一行未动（`_MODEL_TIMEOUT` 仍是 10 秒，仍是到点就放弃）。

    为什么敢用 daemon（不会被截断的理由）：worker 里只有一次 `simple_chat`
    读响应——不写文件、不写状态、不碰缓存。熔断计数 `_break_fail/_break_ok`
    与 `_cache_put` 全在 `review()` 里、**拿到结果之后**由调用线程执行。
    所以进程退出时被丢掉的东西只有一次已经没人等的网络读，不存在
    「写了一半的日志/状态」。正因如此这里不需要「停止标志 + 有界 join」：
    有界 join 只是把 91s 截短成 N 秒，仍会把 N 秒加进墙钟。
    （同理也不用 `with ThreadPoolExecutor(...)`：上下文退出是
    shutdown(wait=True)，会把超时省下的时间又等回去。）
    """
    from ..llm import client as _llm

    box = {}

    def _work():
        # 捕获 BaseException 而不是 Exception：解释器退出阶段后台线程若还去
        # 写已关闭的 stdout，print 会抛 ValueError，让它冒出去只会变成
        # 「Exception ignored in thread」噪音；这里吞掉即可（结果已无人等）。
        try:
            box["ok"] = _llm.simple_chat(msgs, None, max_tokens)
        except BaseException as e:                      # noqa: BLE001
            box["err"] = e

    th = threading.Thread(target=_work, name="xlly-sentinel", daemon=True)
    th.start()
    th.join(_MODEL_TIMEOUT)
    if th.is_alive():
        raise TimeoutError("语义复核超时")
    if "err" in box:
        raise box["err"]
    return box.get("ok")


def review(tool_name, args, risk="", reason="", context="", force=False):
    """规则之后、弹窗之前的语义复核。

    返回 {verdict, confidence, why, cached, skipped}：
        verdict  dangerous / benign / unsure
        skipped  为真表示没调模型（不可疑 / 已关闭 / 模型不可用）

    只在 risk 达到 dangerous/critical 时才真的问模型——这是成本控制的关键：
    日常绝大多数调用根本走不到这里。force=True 可强制复核（测试或人工触发）。
    """
    if not enabled():
        return {"verdict": "unsure", "why": "哨兵未启用", "skipped": True}
    if not force and risk not in ("dangerous", "critical"):
        return {"verdict": "unsure", "why": "规则未判危险，无需复核",
                "skipped": True}

    payload = json.dumps({"tool": tool_name, "args": args},
                         ensure_ascii=False, default=str)[:1500]
    key = "tool:" + payload + "|" + (context or "")[:200]
    hit = _cache_get(key)
    if hit:
        out = dict(hit)
        out["cached"] = True
        return out

    # [2026-10-16] 连续失败过就别再试了（否则每次危险调用都白等 _MODEL_TIMEOUT）
    if _break_open():
        return {"verdict": "unsure", "skipped": True,
                "why": "复核暂时熔断（连续 %d 次不可用，%d 秒后再试）"
                       % (_break["fails"], max(0, int(_break["until"] - time.time())))}

    user = (f"工具：{tool_name}\n"
            f"参数：{payload}\n"
            f"任务上下文：{context or '（未提供）'}\n"
            f"静态规则判定：{risk or '未知'}（{reason or '无说明'}）")
    try:
        raw = _ask_model([
            {"role": "system", "content": _SYS},
            {"role": "user", "content": user},
        ])
        data = _parse_json(raw)
    except Exception as e:
        # 失败开放：模型不可用不该阻塞用户正常操作，退回规则结论即可
        # [2026-10-16] 补两件：① 记进熔断计数（别每次都白等 10 秒）；
        # ② 留一条审计 —— 原来超时和"规则未判危险"在调用方看来一模一样，
        #    用户只感觉"刚才卡了一下"，排查时看不出是复核超时。
        _break_fail()
        _qnote(RuntimeError("语义复核不可用（%s: %s），退回规则结论%s"
                            % (type(e).__name__, e,
                               "；已熔断 %ds" % int(_BREAK_SECONDS)
                               if _break_open() else "")),
               "safety/sentinel:review")
        return {"verdict": "unsure", "why": f"复核不可用：{type(e).__name__}",
                "skipped": True}

    _break_ok()
    verdict = str(data.get("verdict") or "unsure").strip().lower()
    if verdict not in ("dangerous", "benign", "unsure"):
        verdict = "unsure"
    try:
        conf = float(data.get("confidence") or 0.0)
    except Exception:
        conf = 0.0
    out = {"verdict": verdict,
           "confidence": max(0.0, min(1.0, conf)),
           "why": str(data.get("why") or "")[:200],
           "cached": False}
    _cache_put(key, out)
    return out


def evaluate(tool_name, args, risk="", reason="", context=""):
    """给权限闸门用的综合结论：规则 + 外泄特征 + 语义复核。

    返回 {risk, reason, verdict, adjusted, note[, confidence, cached]}

    risk 是**可能被调整过**的等级，调用方用它替代原值即可。调整规则：
      - 命中数据外泄特征 -> 维持危险，且理由更具体（这一类不降级）
      - 模型判 benign 且置信度达标 -> 降一级（dangerous->caution,
        critical->dangerous）。**永不直接判 safe**（D4.6 判据钉死：
        语义判断有随机性，即便高置信也保留一道确认，只降一级）。
      - 模型判 dangerous -> 维持原级，理由换成复核结论
      - 其余（unsure/不可用）-> 原样返回，等于没复核
    """
    result = {"risk": risk, "reason": reason,
              "verdict": "unsure", "adjusted": False, "note": ""}
    if risk not in ("dangerous", "critical"):
        return result

    # 凭据外泄优先判定：破坏可以重建，密钥泄露不可逆，这一类不做降级
    cmd = ""
    if isinstance(args, dict):
        cmd = str(args.get("command") or args.get("cmd") or args.get("script") or "")
        if not cmd:
            cmd = " ".join(str(v) for v in args.values())[:2000]
    ex = scan_command(cmd)
    if ex["suspicious"]:
        result["verdict"] = "dangerous"
        result["note"] = "命中数据外泄特征：" + "、".join(ex["reasons"])
        result["reason"] = (f"{reason}｜{result['note']}").strip("｜")
        return result

    try:
        v = review(tool_name, args, risk=risk, reason=reason, context=context)
    except Exception as e:
        # 失败开放：复核本身出问题（模型异常、解析崩溃、依赖缺失…）时退回规则
        # 结论，绝不把异常抛给上层。安全机制不该变成新的故障点——这条是测试
        # 逼出来的：原先没有这层保护，mock 抛异常直接把 evaluate 打穿了。
        result["verdict"] = "unsure"
        result["note"] = f"复核异常：{type(e).__name__}"
        return result
    result["verdict"] = v.get("verdict", "unsure")
    result["confidence"] = v.get("confidence", 0.0)
    result["cached"] = v.get("cached", False)

    if v.get("verdict") == "benign" and v.get("confidence", 0.0) >= _MIN_CONF:
        conf = float(v.get("confidence", 0.0))
        # [D4.6] 只降一级、永不 safe：即便语义复核高置信（>=0.9）也保留
        # 一道确认——语义判断有随机性，宁可多问一句，不要凭概率直接放行。
        # 0.90 阈值仍用于区分提示文案（高置信 vs 中置信），不改变风险等级。
        downgrade = {"critical": "dangerous", "dangerous": "caution"}
        result["risk"] = downgrade.get(risk, risk)
        if conf >= _AUTO_ALLOW_CONF:
            result["note"] = "语义复核认为可放行（高置信，仅降一级保留确认）"
        else:
            result["note"] = "语义复核认为可放行"
        result["adjusted"] = True
        result["reason"] = (f"{reason}｜语义复核认为可放行：{v.get('why', '')}"
                            f"（置信度 {conf:.2f}）")
    elif v.get("verdict") == "dangerous":
        result["note"] = "语义复核确认危险"
        result["reason"] = f"{reason}｜语义复核确认危险：{v.get('why', '')}"
    else:
        result["note"] = "语义复核未能确认"
        result["reason"] = (f"{reason}｜语义复核未能确认"
                            f"（{v.get('why', '不确定')}）")
    return result
