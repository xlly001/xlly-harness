"""目标模式运行账本（Run Ledger）。

[2026-10-11 新增] 一次端到端 /goal 验证暴露的问题：跑完 500k 熔断之后，
**没有任何可信的账单** —— token 明细是 1000/250/999999 这种整数假数据，
run_start 重复出现，另一份 run 只有片段、没有 manifest 也没有 run_end。
换句话说：熔断触发了，但没人能证明这些数字是从厂商真 usage 来的。

本模块把「一次 /goal 运行」变成一份可核对的账本：

  一次 run 一份账（<run_id>.json，原子写）
    run_id     唯一（时间戳 + uuid）
    manifest   这次 run 是什么：目标、计划步骤、阈值、策略、创建时间
    start      run_start，**幂等**：同一 run_id 重复调用不会产生第二条
    end        run_end，**幂等**：第一次写死，之后只读不改
  每个 attempt 一行账（<run_id>.steps.jsonl，追加写）
    run_id / step_id / attempt / prompt_tokens / completion_tokens /
    total_tokens / usage_source / status / started_at / ended_at
  另有两类决策记录（同一份 steps.jsonl 里，kind=reroute / gate）：
    换路的原因、旧目标、新目标、预算余量。

铁律（可被测试直接验）：
  1. token 一律**优先取厂商真实 usage**（usage_source="provider"）；
  2. 取不到就写 null 并把 usage_source 记成 "unknown"，**绝不用 1000/250/999999
     这类整数冒充真实用量**；估算值只能进 estimated_tokens 字段；
  3. 只要有一个 attempt 的 usage_source 不是 provider，
     verified_budget_claim() 就返回 False —— 不许声称「预算闸已验证」。
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from ..quiet import note as _qnote

LEDGER_VERSION = 1
RUN_DIR_NAME = "goal_runs"

# 用量来源：provider=厂商真实 usage；mock=测试注入；unknown=没拿到
SOURCE_PROVIDER = "provider"
SOURCE_MOCK = "mock"
SOURCE_UNKNOWN = "unknown"
VALID_SOURCES = (SOURCE_PROVIDER, SOURCE_MOCK, SOURCE_UNKNOWN)

# 明确禁止冒充真实用量的"整数假数据"（历史事故里出现过的值）
FAKE_USAGE_VALUES = (1000, 250, 999999)


def _root() -> str:
    """账本根目录：与 goal_state 同一数据根。"""
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", "")
        if root:
            return root
    except Exception as _e:
        _qnote(_e, "goal_mode/ledger.py:56")
    return os.path.expanduser("~/.xlly_harness")


def runs_dir() -> str:
    d = os.path.join(_root(), RUN_DIR_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def _safe(run_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(run_id or ""))[:80]


def run_path(run_id: str) -> str:
    return os.path.join(runs_dir(), _safe(run_id) + ".json")


def steps_path(run_id: str) -> str:
    return os.path.join(runs_dir(), _safe(run_id) + ".steps.jsonl")


# ── [2026-10-20 新增] 运行级哈希链：让账本历史**防篡改** ──────────────────
# 背景（§104.5 技术债）：runlog 有逐行哈希链，但 ledger（"预算闸唯一凭据"）
# 本身没有 —— 有人改了 `<run_id>.json` 或 `.steps.jsonl`，没有任何独立记录能发现。
# 做法：每次 `end_run` 把该 run 的**文件指纹**追加进一条 append-only 哈希链
# （`goal_runs/chain.jsonl`），一行一个 run，`hash` 链上一行。
# 之后 `verify_chain()` 可以同时验两件事：
#   ① 链本身没被改动（断链/缺口/伪造追加）；
#   ② 链里登记的 run 文件**至今仍与当时一致**（改过就报哪一份）。
CHAIN_NAME = "chain.jsonl"

#: 封链功能上线时刻（本地时区）。早于此时间结束的 run **本来就没有链** ——
#: 那是"封链之前的旧数据"，不是"有人删掉了一笔"。没有这条下限，任何有历史数据的
#: 机器上 `/goal verify` 都会把旧 run 全判成篡改（实测：本机真实数据根 8 个旧 run 全红）。
#: 有链时用**链上第一笔的时间**当纪元（更精确：第一笔之前的 run 不可能被封过）。
SEAL_EPOCH_ISO = "2026-10-18 00:00:00"


def _parse_dt(s) -> float:
    """把 'YYYY-mm-dd HH:MM:SS' 解析成 epoch；解析不了返回 0。"""
    try:
        return time.mktime(time.strptime(str(s or "").strip(), "%Y-%m-%d %H:%M:%S"))
    except Exception:                                            # noqa: BLE001
        return 0.0


def _seal_epoch(lines=None) -> float:
    """封链纪元：有链取第一笔时间，否则取功能上线下限。"""
    lines = lines or []
    if lines:
        t = _parse_dt(lines[0].get("at"))
        if t:
            return t
    return _parse_dt(SEAL_EPOCH_ISO)


def _end_at(doc) -> float:
    try:
        return float(((doc or {}).get("end") or {}).get("at") or 0)
    except Exception:                                            # noqa: BLE001
        return 0.0


def chain_path() -> str:
    return os.path.join(runs_dir(), CHAIN_NAME)


def _sha256_file(path: str) -> str:
    try:
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(65536), b""):
                h.update(blk)
        return h.hexdigest()
    except Exception:                                            # noqa: BLE001
        return ""


def _chain_hash(prev: str, payload: dict) -> str:
    """规范 JSON + 前驱哈希 -> sha256。与 runlog 用同一套算法（可互相理解）。"""
    try:
        from .runlog import _chain_hash as _rl_hash
        return _rl_hash(prev, payload)
    except Exception:                                            # noqa: BLE001
        import hashlib
        import json as _json
        raw = _json.dumps({"prev": prev, "body": payload}, ensure_ascii=False,
                          sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _chain_lines() -> list:
    p = chain_path()
    out = []
    if not os.path.isfile(p):
        return out
    try:
        with open(p, encoding="utf-8") as f:
            for raw in f:
                raw = raw.strip()
                if raw:
                    out.append(json.loads(raw))
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "goal_mode/ledger:_chain_lines")
    return out


def seal_run(run_id: str) -> dict:
    """把一次 run 的指纹追加进哈希链（幂等：同一 run_id 只封一次）。"""
    rid = str(run_id or "").strip()
    if not rid:
        return {}
    rp, sp = run_path(rid), steps_path(rid)
    if not os.path.isfile(rp):
        return {}
    try:
        for old in _chain_lines():
            if str(old.get("run_id") or "") == rid:
                return old
    except Exception:                                            # noqa: BLE001
        pass
    doc = load_run(rid)
    prev = "0" * 64
    try:
        old = _chain_lines()
        if old:
            prev = str(old[-1].get("hash") or prev)
    except Exception:                                            # noqa: BLE001
        pass
    payload = {
        "run_id": rid,
        "goal_id": str((doc or {}).get("goal_id") or ""),
        "at": _fmt(_now()),
        "state": str(((doc or {}).get("end") or {}).get("state") or ""),
        "records": len(_read_step_lines(rid)),
        "run_sha256": _sha256_file(rp),
        "steps_sha256": _sha256_file(sp) if os.path.isfile(sp) else "",
    }
    line = dict(payload)
    line["seq"] = len(_chain_lines())
    line["prev"] = prev
    line["hash"] = _chain_hash(prev, payload)
    try:
        os.makedirs(os.path.dirname(chain_path()), exist_ok=True)
        with open(chain_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:                                    # noqa: BLE001
                pass
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "goal_mode/ledger:seal_run:append")
        return {}
    return line


# ── [2026-10-20 新增] 链尾**锚点**：对付"整条链被重造" ─────────────────────
# 运行级哈希链只能发现"链被改动/截断"，但攻击者若把 chain.jsonl 整个删掉、
# 再用内部自洽的方式重造一份，链自己验得过 —— 这就是 §105.6 记的"没有外部锚"。
# 锚点的作用：在某个时刻把 `(links, tail_hash, chain_sha256)` 另存到**另一个文件**
# （chain.anchors.jsonl）。要掩盖历史，攻击者必须同时改/删锚点；把锚点定期外发
# （拷走/发到另一台机器）之后，本地重造的链就对不上外部那份锚了。
ANCHOR_NAME = "chain.anchors.jsonl"


def anchor_path() -> str:
    return os.path.join(runs_dir(), ANCHOR_NAME)


def load_anchors() -> list:
    p = anchor_path()
    if not os.path.isfile(p):
        return []
    out = []
    try:
        with open(p, encoding="utf-8") as f:
            for raw in f:
                raw = raw.strip()
                if raw:
                    out.append(json.loads(raw))
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "goal_mode/ledger:load_anchors")
    return out


def anchor_chain(note: str = "") -> dict:
    """给当前链打一个锚点（append-only，锚点之间也串哈希）。返回锚点行。"""
    lines = _chain_lines()
    prev_a = "0" * 64
    try:
        olds = load_anchors()
        if olds:
            prev_a = str(olds[-1].get("hash") or prev_a)
    except Exception:                                            # noqa: BLE001
        pass
    payload = {
        "at": _fmt(_now()),
        "at_epoch": int(_now()),
        "links": len(lines),
        "tail_hash": str(lines[-1].get("hash") or "") if lines else "",
        "chain_sha256": _sha256_file(chain_path()),
        "note": str(note or "")[:200],
    }
    row = dict(payload)
    row["seq"] = len(load_anchors())
    row["prev"] = prev_a
    row["hash"] = _chain_hash(prev_a, payload)
    try:
        os.makedirs(os.path.dirname(anchor_path()), exist_ok=True)
        with open(anchor_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:                                    # noqa: BLE001
                pass
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "goal_mode/ledger:anchor_chain")
        return {}
    return row


def _check_anchors(lines: list) -> dict:
    """用最新锚点核对当前链：链比锚点短 / 同位置哈希不一致 -> 链被截断或重造。"""
    out = {"count": 0, "ok": True, "broken": [], "latest": {}}
    try:
        anchors = load_anchors()
    except Exception as e:                                       # noqa: BLE001
        return {"count": 0, "ok": False, "broken": ["读锚点失败：%s" % e],
                "latest": {}}
    out["count"] = len(anchors)
    if not anchors:
        return out
    last = anchors[-1]
    out["latest"] = {k: last.get(k) for k in ("at", "links", "tail_hash", "note")}
    want_links = int(last.get("links") or 0)
    want_tail = str(last.get("tail_hash") or "")
    if want_links > 0:
        if len(lines) < want_links:
            out["ok"] = False
            out["broken"].append(
                "链比锚点短：锚点记 %d 笔，现在只有 %d 笔（被截断/重建）"
                % (want_links, len(lines)))
        else:
            got = str(lines[want_links - 1].get("hash") or "")
            if want_tail and got != want_tail:
                out["ok"] = False
                out["broken"].append(
                    "锚点与链不一致：锚点第 %d 笔是 %s…，现在的第 %d 笔是 %s…"
                    "（链被重造）" % (want_links, want_tail[:10],
                                      want_links, got[:10]))
    return out


# ── [2026-10-20 新增] 锚点**外发**：一条能贴进聊天/邮件的最小凭据 ──────────
# 锚点文件留在本机时，攻击者可以把"链 + 锚点"一起删了重造（§106.5 的边界）。
# 真正的闭合靠"外发"：把人能抄走的一小段文本存到别处（聊天、邮件、另一台机器），
# 之后用 `verify_against_anchor()` 拿这段文本核对当前链 —— 本地重造就对不上。
# 凭据格式（约 70 字符，可肉眼抄写）：
#     xly1:<笔数>:<链尾前16位>:<链文件sha256前16位>:<epoch秒>
ANCHOR_TOKEN_PREFIX = "xly1"


def anchor_token(row: dict = None) -> str:
    """把一条锚点压成外发凭据（不传 row 就用最新锚点；没有锚点则先打一个）。"""
    if not isinstance(row, dict) or not row:
        rows = load_anchors()
        row = rows[-1] if rows else anchor_chain("自动锚点（外发用）")
    if not row:
        return ""
    try:
        return "%s:%d:%s:%s:%d" % (
            ANCHOR_TOKEN_PREFIX, int(row.get("links") or 0),
            str(row.get("tail_hash") or "")[:16],
            str(row.get("chain_sha256") or "")[:16],
            int(float(row.get("at_epoch") or 0)))
    except Exception:                                            # noqa: BLE001
        return ""


def parse_anchor_token(tok: str) -> dict:
    """解析外发凭据。格式不对就返回 {}（调用方如实报错，不猜）。"""
    t = str(tok or "").strip()
    parts = t.split(":")
    if len(parts) != 5 or parts[0] != ANCHOR_TOKEN_PREFIX:
        return {}
    try:
        return {"links": int(parts[1]), "tail16": parts[2],
                "sha16": parts[3], "epoch": int(parts[4])}
    except Exception:                                            # noqa: BLE001
        return {}


def verify_against_anchor(tok: str) -> dict:
    """用**外发凭据**核对当前链。返回 {ok, reason, chain_links, token}。

    允许"链变长"（锚点之后又跑了新 run，这是正常追加）；不允许：
      · 现在比锚点短（截断/重建）；
      · 第 links 笔的哈希前 16 位对不上（第 links 笔被改/整条重造）；
      · 链文件 sha256 前 16 位对不上 **且** 链长度没有增长（整条被重造）。
    最后一条的"且"很重要：追加新 run 本来就会改变整文件 sha，不该误报警。
    """
    want = parse_anchor_token(tok)
    if not want:
        return {"ok": False, "reason": "凭据格式不对（应形如 xly1:<笔数>:<链尾16>:<sha16>:<epoch>）",
                "chain_links": 0, "token": str(tok or "")[:120]}
    lines = _chain_lines()
    n = len(lines)
    want_links = int(want.get("links") or 0)
    if n < want_links:
        return {"ok": False,
                "reason": "链比凭据短：凭据记 %d 笔，现在只有 %d 笔（被截断/重建）"
                          % (want_links, n),
                "chain_links": n, "token": anchor_token_from_want(want)}
    got_tail = str(lines[want_links - 1].get("hash") or "") if want_links > 0 else ""
    if want_links > 0 and got_tail[:16] != str(want.get("tail16") or ""):
        return {"ok": False,
                "reason": "第 %d 笔哈希前 16 位对不上：凭据是 %s…，现在是 %s…（这一笔被改/整链重造）"
                          % (want_links, str(want.get("tail16") or ""),
                             got_tail[:16]),
                "chain_links": n, "token": anchor_token_from_want(want)}
    if n == want_links:
        got_sha = _sha256_file(chain_path())[:16]
        if got_sha != str(want.get("sha16") or ""):
            return {"ok": False,
                    "reason": "链长度没变但整文件 sha256 对不上（凭据 %s…，现在 %s…；整条链被重造）"
                              % (str(want.get("sha16") or ""), got_sha),
                    "chain_links": n, "token": anchor_token_from_want(want)}
    return {"ok": True,
            "reason": "与凭据一致（凭据 %d 笔，现在 %d 笔；之后新增 %d 笔属正常追加）"
                      % (want_links, n, max(0, n - want_links)),
            "chain_links": n, "token": anchor_token_from_want(want)}


def anchor_token_from_want(want: dict) -> str:
    """把解析后的凭据还原成文本（回显用）。"""
    try:
        return "%s:%d:%s:%s:%d" % (
            ANCHOR_TOKEN_PREFIX, int(want.get("links") or 0),
            str(want.get("tail16") or ""), str(want.get("sha16") or ""),
            int(want.get("epoch") or 0))
    except Exception:                                            # noqa: BLE001
        return ""


def verify_chain(limit: int = 0) -> dict:
    """校验账本哈希链：链完整 + 每个已封 run 的文件至今未变。

    返回 {"ok", "links", "broken":[原因...], "changed":[run_id...],
          "unsealed": [未入链的 run_id...]}。任何异常都如实返回 ok=False。
    """
    out = {"ok": True, "links": 0, "broken": [], "changed": [], "unsealed": [],
           "unsealed_closed": [], "legacy": [], "epoch": "",
           "anchors": {"count": 0, "ok": True, "broken": [], "latest": {}}}
    try:
        lines = _chain_lines()
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "links": 0, "broken": ["读链失败：%s" % e],
                "changed": [], "unsealed": []}
    prev = "0" * 64
    for i, rec in enumerate(lines, 1):
        got = str(rec.get("hash") or "")
        body = {k: v for k, v in rec.items() if k not in ("hash", "prev", "seq")}
        if str(rec.get("prev") or "") != prev:
            out["broken"].append("第 %d 行 prev 断裂" % i)
        elif _chain_hash(prev, body) != got:
            out["broken"].append("第 %d 行哈希不匹配" % i)
        prev = got or prev
        rid = str(rec.get("run_id") or "")
        if not rid:
            out["broken"].append("第 %d 行缺少 run_id" % i)
            continue
        # ① run 文档
        rp = run_path(rid)
        if not os.path.isfile(rp):
            out["changed"].append(rid + "（run 文件不见了）")
        elif _sha256_file(rp) != str(rec.get("run_sha256") or ""):
            out["changed"].append(rid + "（run 文件被改）")
        # ② 明细
        sp = steps_path(rid)
        want = str(rec.get("steps_sha256") or "")
        got_s = _sha256_file(sp) if os.path.isfile(sp) else ""
        if want != got_s:
            out["changed"].append(rid + "（明细被改/被删）")
    out["links"] = len(lines)
    # 未入链的 run：分三类。
    #   · **legacy**：在封链纪元之前就结束的 run —— 本来就没有链，属正常历史数据
    #     （不加这条，任何有历史数据的机器上 verify 都会红，实测本机 8 个旧 run 全中）；
    #   · 有 end、结束时点 >= 纪元、却没有链、也没记 chain_error -> **可疑**：多半是
    #     append-only 链的**链尾被截断**（链自身验不出截断，只能靠这个矛盾发现）；
    #   · 没有 end（未正常收口）-> 只是未封，不算篡改。
    out["unsealed_closed"] = []
    out["legacy"] = []
    _epoch = _seal_epoch(lines)
    out["epoch"] = _fmt(_epoch) if _epoch else ""
    try:
        sealed = {str(r.get("run_id") or "") for r in lines}
        for d in list_runs(limit=limit or 200):
            rid = str(d.get("run_id") or "")
            if not rid or rid in sealed:
                continue
            if d.get("end") and not d.get("chain_error"):
                _at = _end_at(d)
                if _epoch and _at and _at < _epoch:
                    out["legacy"].append(rid)
                else:
                    out["unsealed_closed"].append(rid)
            else:
                out["unsealed"].append(rid)
    except Exception:                                            # noqa: BLE001
        pass
    # ③ 锚点核对：链是否被"整条重造"（内部自洽但与外发/留存过的锚点对不上）
    try:
        anc = _check_anchors(lines)
        out["anchors"] = anc
        out["broken"].extend(anc.get("broken") or [])
    except Exception as _e:                                      # noqa: BLE001
        out["anchors"] = {"count": 0, "ok": False, "broken": [str(_e)], "latest": {}}
        out["broken"].append("锚点核对失败：%s" % _e)
    out["ok"] = (not out["broken"] and not out["changed"]
                 and not out["unsealed_closed"])
    return out


def new_run_id() -> str:
    """唯一 run_id：时间戳 + uuid 后缀（同一秒并发也不会撞）。"""
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]


def _atomic_write_json(path: str, obj: dict) -> None:
    """[2026-10-13 修] 改走 state 的统一原子写（补 fsync，且失败不留 tmp）。

    账本是"预算闸到底可不可信"的唯一凭据，半截 JSON 比没有账本更坏。
    """
    from .state import atomic_write_json
    atomic_write_json(path, obj, indent=1)


def load_run(run_id: str) -> dict:
    p = run_path(run_id)
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _now() -> float:
    return time.time()


def _fmt(ts) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))
    except Exception:
        return ""


def normalize_usage(prompt=None, completion=None, total=None,
                    source: str = "") -> dict:
    """把一次调用的用量归一成账本口径。

    · 三个数都没给 = 没拿到用量 -> 全部 None 且来源 unknown；
    · 来源不明但有数 -> provider；来源显式给 mock -> mock；
    · prompt 缺失就写 None，不写 0（0 与"没拿到"是两件事）。
    """
    src = str(source or "").strip().lower()
    if src not in VALID_SOURCES:
        src = SOURCE_PROVIDER if (prompt is not None or completion is not None
                                  or total is not None) else SOURCE_UNKNOWN

    def _int_or_none(v):
        if v is None or v == "":
            return None
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    p, c, t = _int_or_none(prompt), _int_or_none(completion), _int_or_none(total)
    if t is None and (p is not None or c is not None):
        t = int(p or 0) + int(c or 0)
    if p is None and c is None and t is None:
        src = SOURCE_UNKNOWN
    return {"prompt_tokens": p, "completion_tokens": c, "total_tokens": t,
            "usage_source": src}


def start_run(goal_id: str, goal: str = "", steps=None, limits=None,
              policy=None, run_id: str = "", resumed: bool = False) -> dict:
    """写 manifest + run_start。**幂等**：同一 run_id 重复调用只留一条 start。

    返回账本 doc（已落盘）。第二次调用返回的是同一份 doc，start 字段原样不动，
    只把 start_hits 计数 +1（用于测试与审计"确实没有重复写入"）。
    """
    rid = str(run_id or "").strip() or new_run_id()
    doc = load_run(rid)
    if doc and doc.get("manifest") and doc.get("start"):
        doc["start_hits"] = int(doc.get("start_hits") or 1) + 1
        _atomic_write_json(run_path(rid), doc)
        return doc

    steps = list(steps or [])
    planned = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            continue
        planned.append({"idx": int(s.get("idx", i)), "title": str(s.get("title") or ""),
                        "role": str(s.get("role") or "general"),
                        "depends_on": list(s.get("depends_on") or [])})
    t0 = _now()
    doc = {
        "version": LEDGER_VERSION,
        "run_id": rid,
        "goal_id": str(goal_id or ""),
        "manifest": {
            "goal": str(goal or "")[:400],
            "steps_planned": planned,
            "steps_planned_count": len(planned),
            "limits": dict(limits or {}),
            "policy": dict(policy or {}),
            "created_at": t0,
            "created": _fmt(t0),
            "resumed": bool(resumed),
        },
        "start": {"at": t0, "at_str": _fmt(t0), "resumed": bool(resumed)},
        "end": None,
        "start_hits": 1,
    }
    _atomic_write_json(run_path(rid), doc)
    return doc


def _read_step_lines(run_id: str) -> list:
    p = steps_path(run_id)
    if not os.path.exists(p):
        return []
    out = []
    try:
        with open(p, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    d = json.loads(ln)
                except Exception:
                    continue
                if isinstance(d, dict):
                    out.append(d)
    except Exception:
        return out
    return out


def _same_key(rec: dict, step_id, attempt, phase) -> bool:
    return (str(rec.get("kind") or "attempt") == "attempt"
            and str(rec.get("step_id")) == str(step_id)
            and int(rec.get("attempt") or 0) == int(attempt or 0)
            and str(rec.get("phase") or "") == str(phase or ""))


def _append_line(run_id: str, rec: dict) -> None:
    # [2026-10-14 修·审计发现] 这是「预算闸唯一凭据」的逐步明细 append，原来无
    # flush/fsync：掉电丢尾行 -> verified_budget_claim 判定失真。补同步。
    p = steps_path(run_id)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception:                                    # noqa: BLE001
            pass


def record_step(run_id: str, rec: dict) -> dict:
    """记一条 attempt（幂等：同 step_id+attempt+phase 只写一次）。

    rec 里没有的用量字段一律按 unknown 处理 —— 不补零、不猜数。
    """
    if not run_id:
        return {}
    step_id = rec.get("step_id")
    attempt = int(rec.get("attempt") or 0)
    phase = str(rec.get("phase") or "exec")
    for old in _read_step_lines(run_id):
        if _same_key(old, step_id, attempt, phase):
            return old

    u = normalize_usage(rec.get("prompt_tokens"), rec.get("completion_tokens"),
                        rec.get("total_tokens"), rec.get("usage_source") or "")
    est = rec.get("estimated_tokens")
    try:
        est = int(est) if est not in (None, "") else None
    except (TypeError, ValueError):
        est = None
    t0 = rec.get("started_at") or _now()
    t1 = rec.get("ended_at") or _now()
    out = {
        "kind": "attempt",
        "run_id": str(run_id),
        "step_id": step_id,
        "step_title": str(rec.get("step_title") or "")[:120],
        "attempt": attempt,
        "phase": phase,
        "prompt_tokens": u["prompt_tokens"],
        "completion_tokens": u["completion_tokens"],
        "total_tokens": u["total_tokens"],
        "usage_source": u["usage_source"],
        "estimated_tokens": est,
        "status": str(rec.get("status") or "unknown"),
        "note": str(rec.get("note") or "")[:300],
        "started_at": t0,
        "ended_at": t1,
        "started": _fmt(t0),
        "ended": _fmt(t1),
    }
    _append_line(run_id, out)
    return out


def record_decision(run_id: str, rec: dict) -> dict:
    """记一条决策（换路 / 闸门）。kind=reroute|gate。"""
    if not run_id:
        return {}
    out = dict(rec or {})
    out["run_id"] = str(run_id)
    out.setdefault("kind", "decision")
    out.setdefault("at", _now())
    out.setdefault("at_str", _fmt(out["at"]))
    _append_line(run_id, out)
    return out


def end_run(run_id: str, state: str = "", reason: str = "", totals=None) -> dict:
    """写 run_end。**幂等**：已经有 end 就原样返回，绝不覆盖第一次的结论。"""
    doc = load_run(run_id)
    if not doc:
        return {}
    if doc.get("end"):
        return doc
    t1 = _now()
    doc["end"] = {"at": t1, "at_str": _fmt(t1), "state": str(state or ""),
                  "reason": str(reason or "")[:400],
                  "totals": dict(totals or {})}
    _atomic_write_json(run_path(run_id), doc)
    # [2026-10-20 新增] 收口即封链：把这次 run 的文件指纹追加进哈希链。
    # 失败不拖垮收口（end 已经落盘），但**如实记进 run 文档**，别让人以为封过了。
    try:
        _sealed = seal_run(run_id)
        if not _sealed:
            doc["chain_error"] = "封链失败（未写入 chain.jsonl）"
            _atomic_write_json(run_path(run_id), doc)
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "goal_mode/ledger:end_run:seal")
        doc["chain_error"] = "封链异常：%s: %s" % (type(_e).__name__, _e)
        try:
            _atomic_write_json(run_path(run_id), doc)
        except Exception:                                        # noqa: BLE001
            pass
    return doc


def load_steps(run_id: str) -> list:
    return _read_step_lines(run_id)


def list_runs(limit: int = 20) -> list:
    """所有 run（按创建时间倒序）。"""
    out = []
    try:
        d = runs_dir()
        for fn in os.listdir(d):
            if not fn.endswith(".json") or fn.endswith(".manifest.json"):
                continue
            doc = load_run(fn[:-5])
            # 防御：账本文档必须有自己的 run_id 与 manifest。别的模块的 *.json
            # （例如 runlog 的 manifest）万一同目录也不会被当成账本 —— 2026-10-18。
            if doc and doc.get("run_id") and doc.get("manifest"):
                out.append(doc)
    except Exception:
        return out
    out.sort(key=lambda r: float((r.get("start") or {}).get("at") or 0), reverse=True)
    return out[:max(1, int(limit or 20))]


def run_summary(run_id: str) -> dict:
    """账本体检：次数 / 来源分布 / 闸门与换路决策 / 自相矛盾检查。"""
    doc = load_run(run_id)
    steps = load_steps(run_id)
    attempts = [s for s in steps if s.get("kind") == "attempt"]
    srcs = {}
    tokens = 0
    unknown = 0
    inconsistent = []
    for a in attempts:
        src = str(a.get("usage_source") or SOURCE_UNKNOWN)
        srcs[src] = srcs.get(src, 0) + 1
        if a.get("total_tokens") is None:
            unknown += 1
        else:
            tokens += int(a["total_tokens"])
            p, c = a.get("prompt_tokens"), a.get("completion_tokens")
            if p is not None and c is not None and int(p) + int(c) != int(a["total_tokens"]):
                # 账本自相矛盾（历史 bug：total 把验证调用并进来，prompt/completion 没并）
                inconsistent.append({"step_id": a.get("step_id"),
                                     "attempt": a.get("attempt"),
                                     "prompt": p, "completion": c,
                                     "total": a.get("total_tokens")})
    return {
        "run_id": run_id,
        "has_manifest": bool(doc.get("manifest")),
        "has_start": bool(doc.get("start")),
        "has_end": bool(doc.get("end")),
        "start_hits": int(doc.get("start_hits") or 0),
        "goal_id": doc.get("goal_id", ""),
        "attempts": len(attempts),
        "retries": sum(1 for a in attempts if int(a.get("attempt") or 0) > 1),
        "usage_sources": srcs,
        "tokens_recorded": tokens,
        "attempts_without_usage": unknown,
        "inconsistent_totals": inconsistent,
        "gates": [s for s in steps if s.get("kind") == "gate"],
        "reroutes": [s for s in steps if s.get("kind") == "reroute"],
        "end": doc.get("end"),
    }


def verified_budget_claim(run_id: str) -> dict:
    """能不能说「预算闸已验证」。

    只有**每一步的用量都来自厂商真实 usage** 时才算验证过。拿不到真实 usage
    （usage_source=unknown）或只有 mock 注入，一律 False —— 这条是硬规矩：
    在真实用量采集修复前不许声称闸门已验证。
    """
    steps = [s for s in load_steps(run_id) if s.get("kind") == "attempt"]
    if not steps:
        return {"verified": False, "reason": "账本里没有任何 attempt 记录，无从验证"}
    bad = [s for s in steps
           if str(s.get("usage_source")) != SOURCE_PROVIDER
           or s.get("total_tokens") is None]
    if bad:
        return {"verified": False,
                "reason": ("%d/%d 条 attempt 的用量不是厂商真实 usage"
                           "（来源：%s）" % (
                               len(bad), len(steps),
                               ",".join(sorted({str(b.get("usage_source"))
                                                for b in bad}))))}
    return {"verified": True, "reason": "全部 attempt 均为厂商真实 usage"}


def looks_like_fake_usage(value) -> bool:
    """这个数是不是历史事故里那种"整数假数据"。"""
    try:
        v = int(value)
    except (TypeError, ValueError):
        return False
    return v in FAKE_USAGE_VALUES