
import json
import re
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from .model import Step
from .. import logger


class WorkflowContext:
    def __init__(self, trigger_data=None):
        self.data = {"trigger": trigger_data or {}}
        self._lock = threading.Lock()

    def set(self, key, value):
        with self._lock:
            self.data[key] = value

    def get(self, key, default=None):
        return self.data.get(key, default)

    def resolve(self, template):
        if not isinstance(template, str):
            return template

        def repl(m):
            path = m.group(1)
            parts = path.split(".")
            cur = self.data
            for p in parts:
                if isinstance(cur, dict) and p in cur:
                    cur = cur[p]
                else:
                    return m.group(0)
            if isinstance(cur, (dict, list)):
                return json.dumps(cur, ensure_ascii=False)
            return str(cur)

        return re.sub(r"\{([\w.]+)\}", repl, template)

    def resolve_deep(self, obj):
        if isinstance(obj, str):
            return self.resolve(obj)
        if isinstance(obj, dict):
            return {k: self.resolve_deep(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.resolve_deep(x) for x in obj]
        return obj


class StepResult:
    def __init__(self, step_id, status, output, error=None, duration_ms=0):
        self.step_id = step_id
        self.status = status
        self.output = output
        self.error = error
        self.duration_ms = duration_ms

    def to_dict(self):
        return {
            "step_id": self.step_id, "status": self.status,
            "output": (self.output[:1000] if isinstance(self.output, str)
                       else str(self.output)[:1000]),
            "error": self.error, "duration_ms": self.duration_ms,
        }


def _topo_layers(steps):
    step_map = {s.id: s for s in steps}
    done = set()
    layers = []
    remaining = set(step_map.keys())
    while remaining:
        layer = []
        for sid in list(remaining):
            s = step_map[sid]
            deps = set(s.depends_on or [])
            if deps.issubset(done):
                layer.append(sid)
        if not layer:
            raise ValueError(f"检测到循环依赖：{remaining}")
        layers.append(layer)
        done.update(layer)
        remaining -= set(layer)
    return layers


def _run_step(step, ctx):
    from .actions import run_action
    t0 = time.time()
    attempt = 0
    max_attempts = 1 + (step.retry if step.on_error == "retry" else 0)
    while attempt < max_attempts:
        attempt += 1
        try:
            params = ctx.resolve_deep(step.params)
            output = run_action(step.action, params, ctx, timeout=step.timeout)
            dur = int((time.time() - t0) * 1000)
            return StepResult(step.id, "ok", output, None, dur)
        except Exception as e:
            if attempt < max_attempts:
                logger.log(f"WF step {step.id} 第 {attempt} 次失败：{e}，重试")
                time.sleep(1)
                continue
            dur = int((time.time() - t0) * 1000)
            return StepResult(step.id, "failed", None, str(e), dur)
    return StepResult(step.id, "failed", None, "unreachable", 0)


class WorkflowRun:
    def __init__(self, workflow_id, trigger_data=None):
        self.workflow_id = workflow_id
        self.run_id = f"{workflow_id}-{int(time.time())}"
        self.started = datetime.now().isoformat()
        self.finished = None
        self.status = "running"
        self.results = []
        self.trigger_data = trigger_data or {}

    def to_dict(self):
        return {
            "run_id": self.run_id,
            "workflow_id": self.workflow_id,
            "started": self.started,
            "finished": self.finished,
            "status": self.status,
            "trigger": self.trigger_data,
            "results": [r.to_dict() for r in self.results],
        }


def run_workflow(wf, trigger_data=None, parallel=True, max_workers=3):
    run = WorkflowRun(wf.id, trigger_data)
    ctx = WorkflowContext(trigger_data)

    try:
        steps = [Step.from_dict(s) if isinstance(s, dict) else s
                 for s in wf.steps]
        layers = _topo_layers(steps)
    except Exception as e:
        run.status = "failed"
        run.finished = datetime.now().isoformat()
        run.results.append(StepResult("_topo", "failed", None, str(e), 0))
        return run

    step_map = {s.id: s for s in steps}
    aborted = False

    for layer in layers:
        if aborted:
            for sid in layer:
                run.results.append(StepResult(sid, "skipped", None, "上游失败"))
            continue

        if parallel and len(layer) > 1:
            with ThreadPoolExecutor(max_workers=min(max_workers, len(layer))) as pool:
                futures = {pool.submit(_run_step, step_map[sid], ctx): sid
                           for sid in layer}
                for fut in as_completed(futures):
                    sid = futures[fut]
                    try:
                        res = fut.result()
                    except Exception as e:
                        res = StepResult(sid, "failed", None, str(e), 0)
                    run.results.append(res)
                    if res.status == "ok":
                        ctx.set(step_map[sid].output_key, res.output)
                    else:
                        step = step_map[sid]
                        if step.on_error == "abort":
                            aborted = True
                        elif step.on_error == "continue":
                            ctx.set(step.output_key, f"[失败] {res.error}")
        else:
            for sid in layer:
                res = _run_step(step_map[sid], ctx)
                run.results.append(res)
                if res.status == "ok":
                    ctx.set(step_map[sid].output_key, res.output)
                else:
                    step = step_map[sid]
                    if step.on_error == "abort":
                        aborted = True
                        break
                    elif step.on_error == "continue":
                        ctx.set(step.output_key, f"[失败] {res.error}")

    run.status = "failed" if aborted else "ok"
    run.finished = datetime.now().isoformat()
    _persist_run(run)
    return run


def _persist_run(run):
    import os
    from .. import config
    d = os.path.join(config.ROOT_DIR, "wf_runs")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{run.run_id}.json")
    try:
        # [2026-10-18 修·非原子写] 运行记录半截 = 历史里出现"坏档"。
        from ..utils.io import save_json
        save_json(path, run.to_dict(), backup=False)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "workflow/engine:204")


def list_runs(workflow_id=None, limit=30):
    import os
    from .. import config
    d = os.path.join(config.ROOT_DIR, "wf_runs")
    if not os.path.isdir(d):
        return []
    files = sorted(os.listdir(d), reverse=True)
    out = []
    for f in files[:limit]:
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, f), "r", encoding="utf-8") as fp:
                r = json.load(fp)
            if workflow_id and r.get("workflow_id") != workflow_id:
                continue
            out.append(r)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "workflow/engine:225")
    return out
