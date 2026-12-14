"""Goal Mode 逐步执行日志 + 真实 token 计量采集（可校验明细）。

[2026-10-10 新增·前置] 为 /goal 提供"不依赖估算"的计量落盘：

  · 明细：$XLLY_DATA/goal_runs/<goal_id>-<started>.jsonl
      每行一条 JSON（run_start / step_start / step_done / step_failed /
      step_skipped / run_end），含 每步耗时、入 token、出 token、合计、
      模型调用次数、尝试轮次、状态。
  · 汇总：同名 .manifest.json
      总步数 / 成功 / 失败 / 跳过 / 累计 token / 墙钟耗时 + sha256 明文校验值。

数据源是 orchestrator 从厂商响应读到的**真实 usage**（prompt/completion/total），
经 autopilot 累加进 step["tokens_in" / "tokens_out" / "tokens"]；本模块只落盘，
绝不用"文本长度 / 1.5"这类估算糊数。拿不到真实用量时相应字段留 0 并置
"est": true，保证"是真是估"在明细里一眼可辨。

可校验：每行带哈希链 —— hash_i = sha256(prev_hash || 规范化(payload_i))。
离线 verify() 可检出篡改或截断；manifest 另存整文件 sha256。
"""
from __future__ import annotations

import hashlib
import json
import os
import time

from .state import _root
from ..quiet import note as _qnote

RUN_DIRNAME = "goal_runlogs"
# [2026-10-18 修·交叉污染] 原来也叫 "goal_runs"，与 ledger 的账本目录**同名**：
# 自续开始写 runlog 之后，`ledger.list_runs()` 会把 runlog 的 `.manifest.json`
# 当成账本读进来（这些 doc 没有 run_id/start），账本数瞬间翻倍、`has_end` 全 False，
# `/goal ledger` 直接乱掉。给 runlog 独立目录，两边互不干扰。


def runs_dir() -> str:
    return os.path.join(_root(), RUN_DIRNAME)


def _safe(gid: str) -> str:
    return "".join(ch for ch in str(gid or "") if ch.isalnum() or ch in "-_") or "goal"


def _canon(obj: dict) -> str:
    """规范 JSON：键排序、紧凑、不转义非 ASCII —— 保证跨机重算哈希一致。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _chain_hash(prev: str, payload: dict) -> str:
    h = hashlib.sha256()
    h.update(prev.encode("utf-8"))
    h.update(_canon(payload).encode("utf-8"))
    return h.hexdigest()


class RunLog:
    """一次目标运行的逐步明细写入器。任何异常都吞掉，绝不拖垮主流程。"""

    def __init__(self, goal_id: str, goal_text: str = "", run_id: str = ""):
        self.goal_id = str(goal_id or "")
        # 记下它对应的 ledger run_id（追溯用：日志 <-> 账本双向能对上）
        self.run_id = str(run_id or "")
        ts = time.strftime("%Y%m%d-%H%M%S")
        base = "%s-%s" % (_safe(self.goal_id), ts)
        # [2026-10-18 补·接线时发现] 文件名原来只精确到秒：同一秒内开两次 run
        # （长跑压测里 resume 连发就会发生）会**追加进同一个文件**，而每份日志都从
        # prev="0"*64 起链 → 哈希链立刻断裂、verify 直接判坏。
        # 有 ledger run_id 时带上它的**尾 8 位**（run_id 形如
        # `20261018-041412-5a8d064a`，前 8 位是日期，同一天全会撞；随机段在尾部）。
        if run_id:
            _rid = _safe(str(run_id))
            base += "-" + (_rid[-8:] if len(_rid) >= 8 else _rid)
        self.dir = runs_dir()
        self.path = os.path.join(self.dir, base + ".jsonl")
        self.manifest_path = os.path.join(self.dir, base + ".manifest.json")
        self.goal = str(goal_text or "")[:200]
        self.prev = "0" * 64
        self.seq = 0
        self.steps = 0
        self.done = 0
        self.failed = 0
        self.skipped = 0
        self.t_in = 0
        self.t_out = 0
        self.t_total = 0
        self.calls = 0
        self.started_at = time.time()
        self.closed = False
        try:
            os.makedirs(self.dir, exist_ok=True)
        except Exception as _e:
            _qnote(_e, "goal_mode/runlog.py:78")

    # ── 写一行（挂哈希链）─────────────────────────────────
    def _emit(self, event: str, **fields) -> dict:
        payload = {
            "seq": self.seq,
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "epoch": round(time.time(), 3),
            "event": str(event),
            "goal_id": self.goal_id,
        }
        payload.update(fields)
        h = _chain_hash(self.prev, payload)
        line = dict(payload)
        line["prev"] = self.prev
        line["hash"] = h
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
                # [2026-10-14 修·审计发现] 明细 JSONL 原来无 fsync：掉电丢尾行，
                # 哈希链尾与 manifest 对不上。manifest 那边早已 fsync，这里对齐。
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:                            # noqa: BLE001
                    pass
        except Exception as _e:
            _qnote(_e, "goal_mode/runlog.py:98")
        self.prev = h
        self.seq += 1
        return line

    def run_start(self, total_steps: int = 0):
        self._emit("run_start", goal=self.goal, total_steps=int(total_steps or 0))

    def step(self, kind: str, step: dict):
        """落一步事件。step 由 autopilot 逐步补全（含真实 in/out 与耗时）。"""
        step = step if isinstance(step, dict) else {}
        status = str(step.get("status") or "")
        t_in = int(step.get("tokens_in") or 0)
        t_out = int(step.get("tokens_out") or 0)
        t_tot = int(step.get("tokens") or 0) or (t_in + t_out)
        calls = int(step.get("llm_calls") or 0)
        elapsed = step.get("elapsed_s")
        est = (t_tot > 0 and not (t_in or t_out))
        # 显式声明"这个总量是真实值、只是没有 in/out 拆分"时别误标成估算
        # （自续从 provider 拿到的是 total，不是估算）。
        if step.get("est") is not None:
            est = bool(step.get("est"))
        if kind == "step_start":
            self.steps += 1
        elif status == "done":
            self.done += 1
        elif status == "failed":
            self.failed += 1
        elif status == "skipped":
            self.skipped += 1
        self.t_in += t_in
        self.t_out += t_out
        self.t_total += t_tot
        self.calls += calls
        self._emit(kind, idx=step.get("idx"), title=str(step.get("title") or "")[:80],
                   status=status, elapsed_s=elapsed,
                   tokens_in=t_in, tokens_out=t_out, tokens_total=t_tot,
                   llm_calls=calls, attempt=step.get("attempts"),
                   est=bool(est), error=str(step.get("error") or "")[:200])

    def run_end(self, state: str = "", reason: str = "", status: str = ""):
        wall = round(time.time() - self.started_at, 3)
        self._emit("run_end", state=state, status=status,
                   reason=str(reason or "")[:300], wall_s=wall,
                   tokens_in=self.t_in, tokens_out=self.t_out,
                   tokens_total=self.t_total, llm_calls=self.calls)
        self.close(state=state, reason=reason, status=status)

    def close(self, state: str = "", reason: str = "", status: str = ""):
        if self.closed:
            return self.manifest
        self.closed = True
        man = {
            "goal_id": self.goal_id,
            "run_id": self.run_id,
            "goal": self.goal,
            "started": time.strftime("%Y-%m-%d %H:%M:%S",
                                     time.localtime(self.started_at)),
            "state": state, "status": status, "reason": str(reason or "")[:300],
            "records": self.seq,
            "steps": self.steps, "done": self.done,
            "failed": self.failed, "skipped": self.skipped,
            "tokens_in": self.t_in, "tokens_out": self.t_out,
            "tokens_total": self.t_total, "llm_calls": self.calls,
            "wall_s": round(time.time() - self.started_at, 3),
            "tail_hash": self.prev,
            "detail_sha256": _file_sha256(self.path),
            "detail": self.path,
        }
        self.manifest = man
        try:
            tmp = self.manifest_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(man, f, ensure_ascii=False, indent=1)
                # [2026-10-13 修·审计发现] 补 flush + fsync（原来只有 tmp + replace）。
                # 这份 manifest 是 run 账本"这次跑了多少、tail_hash 对不对得上"的
                # 核对依据；掉电留下空文件后，账本会把这一 run 当成"没有记录"，
                # `verified_budget_claim` 也就无从判定。
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception as _e_fsync:                    # noqa: BLE001
                    _qnote(_e_fsync, "goal_mode/runlog:manifest:fsync")
            os.replace(tmp, self.manifest_path)
        except Exception as _e:
            _qnote(_e, "goal_mode/runlog.py:169")
        return man


def _file_sha256(path: str) -> str:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(65536), b""):
                h.update(blk)
        return h.hexdigest()
    except Exception:
        return ""


def new_run(goal_id: str, goal_text: str = "", total_steps: int = 0,
            run_id: str = "") -> RunLog:
    log = RunLog(goal_id, goal_text, run_id=run_id)
    log.run_start(total_steps)
    return log


def verify(path: str) -> dict:
    """离线校验一份明细：重算哈希链 + 对齐 manifest 的整文件 sha256。

    返回 {"ok":bool, "records":int, "tail_hash":str, "reason":str}。
    """
    out = {"ok": False, "records": 0, "tail_hash": "", "reason": ""}
    try:
        prev = "0" * 64
        n = 0
        with open(path, encoding="utf-8") as f:
            for ln, raw in enumerate(f, 1):
                raw = raw.strip()
                if not raw:
                    continue
                rec = json.loads(raw)
                got = rec.pop("hash", "")
                rec_prev = rec.pop("prev", "")
                if rec_prev != prev:
                    out["reason"] = "第 %d 行 prev 断裂" % ln
                    return out
                want = _chain_hash(prev, rec)
                if want != got:
                    out["reason"] = "第 %d 行哈希不匹配" % ln
                    return out
                prev = got
                n += 1
        out.update(ok=True, records=n, tail_hash=prev)
    except FileNotFoundError:
        out["reason"] = "文件不存在"
    except Exception as e:                                   # noqa: BLE001
        out["reason"] = "%s: %s" % (type(e).__name__, e)
    # 有 manifest 就对一下整文件 sha256
    try:
        mp = path[:-6] + ".manifest.json" if path.endswith(".jsonl") else path + ".manifest.json"
        if os.path.exists(mp):
            with open(mp, encoding="utf-8") as f:
                man = json.load(f)
            if man.get("detail_sha256") and man["detail_sha256"] != _file_sha256(path):
                out["ok"] = False
                out["reason"] = "整文件 sha256 与 manifest 不符"
            elif man.get("tail_hash") and man["tail_hash"] != out["tail_hash"]:
                out["ok"] = False
                out["reason"] = "链尾与 manifest 不符"
    except Exception as _e:
        _qnote(_e, "goal_mode/runlog.py:234")
    return out


def list_runs(limit: int = 20) -> list:
    """最近的运行明细（按 mtime 倒序）。"""
    out = []
    try:
        d = runs_dir()
        if not os.path.isdir(d):
            return out
        for fn in os.listdir(d):
            if not fn.endswith(".manifest.json"):
                continue
            p = os.path.join(d, fn)
            try:
                with open(p, encoding="utf-8") as f:
                    m = json.load(f)
                m["manifest_path"] = p
                out.append(m)
            except Exception:
                continue
        out.sort(key=lambda r: os.path.getmtime(r.get("manifest_path", "")),
                 reverse=True)
    except Exception:
        return out
    return out[:max(1, int(limit or 20))]
