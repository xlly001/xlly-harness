import json
import os
import subprocess
import tempfile
import time
from .. import config, logger
from ..state import STATE
import sys
from ..quiet import note as _qnote

JOBS = {}

# ── 持久化索引 + 实时流（2026-10-08 新增 · 重启不丢任务）──────────────
# 为什么要有 index.json：JOBS 只在内存里，xlly 一重启，之前 run_shell_bg /
# run_shell 超时接管起的进程就**彻底失联**——查不到（注册表空了），也回收
# 不了（连 pid 都不知道），只能靠人去任务管理器里翻。输出日志 data/jobs/*.log
# 明明还留在盘上，却没有任何入口能读。
# 现在把「任务摘要」写进 JOB_DIR/index.json：只存元数据（cmd/name/out/pid/
# started/adopted），**不存 Popen 句柄**（存不了也没意义）；内存里的 JOBS
# 依旧是活句柄的唯一事实源，API 语义不变。
_INDEX_FILE = "index.json"
_INDEX_SCHEMA = 1

# 实时输出订阅者：fn(jid, chunk_text)。None = 关闭。
# 为什么放模块级：CLI 与 Web 都可能要订阅，而前台 _exec_auto 与后台
# run_shell_bg 写的是同一类输出文件，收口在这里才能一处注册、两处生效。
_STREAM_SINK = None


def _out(jid):
    return os.path.join(config.JOB_DIR, f"{jid}.log")


def _cwd():
    """取工作目录，失效则回退 HOME。

    目录被改名/删除后，老进程 STATE 里存的还是死路径，
    subprocess 直接 chdir 会抛 FileNotFoundError，后台任务就起不来。
    """
    c = STATE.get("cwd")
    try:
        if c and os.path.isdir(c):
            return c
    except Exception:
        _qnote(sys.exc_info()[1], "storage/jobs:26")
        pass
    return os.path.expanduser("~")


def index_path():
    """索引文件路径。**每次现算**，不缓存。

    测试会把 config.JOB_DIR 指到临时目录；一旦缓存，测试就会写进真实
    data/ —— 那是活数据，绝不能碰。
    """
    try:
        d = config.JOB_DIR
    except Exception:
        d = None
    if not d:
        d = os.path.join(os.path.expanduser("~"), ".xlly_harness", "jobs")
    return os.path.join(d, _INDEX_FILE)


def _read_index():
    """读索引；任何异常都退化成空索引，绝不把错误抛给调用方。"""
    try:
        with open(index_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("jobs"), dict):
            return {"schema": int(data.get("schema") or _INDEX_SCHEMA),
                    "jobs": data["jobs"]}
    except FileNotFoundError:
        pass
    except Exception as e:
        # 索引损坏不能连累正在跑的任务：当空处理，下次写入自然重建。
        # [2026-10-15 修·实跑发现] 但"当空处理"之前**不留档**，而紧接着的
        # `_persist` 会拿只含新任务条的字典整份 replace —— 其他在跑任务的
        # pid 记录就这样被抹掉，重启后再也列不出、也回收不了。
        # 现在先把坏索引改名留档（与 tasks/token_stats/reflector 同口径）。
        try:
            import time as _t
            bad = index_path() + ".corrupt-" + _t.strftime("%Y%m%d%H%M%S")
            os.replace(index_path(), bad)
            _qnote(RuntimeError("作业索引损坏，已留档到 %s：%s" % (bad, e)),
                   "storage/jobs:_read_index-corrupt")
        except Exception as _e2:
            _qnote(_e2, "storage/jobs:_read_index-rename")
        _qnote(e, "storage/jobs:_read_index")
    return {"schema": _INDEX_SCHEMA, "jobs": {}}


def _write_index(data):
    """原子写索引：同目录 mkstemp + os.replace。

    为什么不用固定名 .tmp：并发/崩溃会互相踩；为什么不用符号链接：
    FAT32 不支持（本项目的仓库就在 L: 这种 FAT32 可移动盘上）。
    mkstemp 在同目录给唯一临时名，os.replace 同卷原子替换——读者要么看到
    旧索引、要么看到新索引，永远不会读到写了一半的文件。
    """
    try:
        d = os.path.dirname(index_path())
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".index-", suffix=".tmp", dir=d)
    except Exception as e:
        _qnote(e, "storage/jobs:_write_index")
        return False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e:
                _qnote(_e, "storage/jobs.py:103")
        os.replace(tmp, index_path())
        return True
    except Exception as e:
        _qnote(e, "storage/jobs:_write_index")
        try:
            os.remove(tmp)
        except Exception as _e:
            _qnote(_e, "storage/jobs.py:111")
        return False


def _persist(jid, entry):
    """登记/更新一条持久化摘要（start / adopt 时调用）。失败只记日志。"""
    try:
        data = _read_index()
        rec = dict(entry or {})
        rec["jid"] = jid
        data["jobs"][jid] = rec
        return _write_index(data)
    except Exception as e:
        _qnote(e, "storage/jobs:_persist")
        return False


def _unpersist(jid):
    """删除一条持久化摘要（poll 完成 / kill 成功后调用）。

    只在真的删掉了东西时才写盘：poll 是热路径，避免无谓的磁盘写。
    """
    try:
        data = _read_index()
        if jid in data["jobs"]:
            del data["jobs"][jid]
            return _write_index(data)
    except Exception as e:
        _qnote(e, "storage/jobs:_unpersist")
    return False


def _pid_alive(pid):
    """pid 是否还活着——纯探测，绝不发信号、绝不误杀。

    Windows：os.kill 在 Windows 上没有「空信号」语义（除 CTRL_C_EVENT /
    CTRL_BREAK_EVENT 外的信号会被当成 TerminateProcess，传 0 直接报错），
    所以优先委托平台适配层的 process_alive（OpenProcess +
    GetExitCodeProcess，纯内核调用、不起子进程）；适配层不可用时退回
    tasklist 的 CSV 输出精确比对 PID 列。注意**不能**用
    `str(pid) in stdout`：内存列（"1,234 K"）里也可能出现同样的数字，
    会把死进程判成活的。
    POSIX：委托平台适配层的 process_alive；os.kill(pid, 0) 只做存在性/
    权限检查，对已退出未回收的僵尸进程仍会成功，因此适配层还看
    /proc/<pid>/stat 的 Z/X 状态，避免把僵尸当成活进程。

    探测工具本身失败时**保守判活**：宁可把活着的报成「失联」（只报告、
    不动作），也不能把在跑的任务误判成死、把索引删掉。
    """
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        # 优先用平台适配层：OpenProcess + GetExitCodeProcess 是纯内核调用，
        # 不起子进程。list_all/reap 每条记录都要探活，tasklist 的开销会累积。
        try:
            from ..platforms import get_platform_adapter
            return bool(get_platform_adapter().process_alive(pid))
        except Exception as e:
            _qnote(e, "storage/jobs:_pid_alive")
            # 适配层不可用（极早期启动）才退回 tasklist
        try:
            r = subprocess.run(
                ["tasklist", "/FI", "PID eq %d" % pid, "/NH", "/FO", "CSV"],
                capture_output=True, timeout=8)
            # 不写 text=True：本仓库控制台是 GBK，测试又常带 -X utf8，
            # 让 subprocess 自己按 locale 解码会随机 UnicodeDecodeError。
            # 收字节交给仓库统一的解码器（UTF-8 -> GBK 退让）。
            from ..utils import os_compat as osc
            out = osc.decode_bytes(r.stdout or b"")
            import csv as _csv
            import io as _io
            for row in _csv.reader(_io.StringIO(out)):
                if len(row) > 1 and str(row[1]).strip() == str(pid):
                    return True
            return False
        except Exception as e:
            _qnote(e, "storage/jobs:_pid_alive")
            return True
    try:
        from ..platforms import get_platform_adapter
        return bool(get_platform_adapter().process_alive(pid))
    except Exception as e:
        _qnote(e, "storage/jobs:_pid_alive")
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True      # 进程在，只是没权限给它发信号
    except Exception as e:
        _qnote(e, "storage/jobs:_pid_alive")
        return True


def _out_path(jid):
    """任务输出文件路径：内存登记优先，其次持久化记录，最后按 id 推算。

    [0.28 扩展] 被接管的进程输出写在 inline-*.log；重启后内存里没有记录，
    只能靠 index.json 里存的 out 字段——重新推算 _out(jid) 会指向另一个
    文件，然后谎报「无输出」。
    """
    info = JOBS.get(jid)
    if isinstance(info, dict) and info.get("out"):
        return info["out"]
    try:
        ent = _read_index()["jobs"].get(jid) or {}
        if isinstance(ent, dict) and ent.get("out"):
            return ent["out"]
    except Exception as e:
        _qnote(e, "storage/jobs:_out_path")
    return _out(jid)


def _kill_pid_tree(pid):
    """只按 pid 收整棵树——重启后没有 Popen 句柄时唯一能用的手段。

    [2026-11-06 WP4] 平台事实下沉到 `platforms`：win 走 `taskkill /F /T`
    （没有 SIGTERM 等价物，直接强杀整树），posix 走进程组
    SIGTERM → grace → 仍在则 SIGKILL（后台任务用 start_new_session 起，
    pgid == pid）。业务层不再出现 `os.name` 分支；适配器不可用（无法识别
    平台）时如实失败，不退回 POSIX 硬杀（AGENTS：禁止平台命令字面量兜底）。
    """
    try:
        from ..platforms import get_platform_adapter
        return bool(get_platform_adapter().kill_tree(int(pid), grace=0.4))
    except Exception as e:
        _qnote(e, "storage/jobs:_kill_pid_tree")
        return False


def set_stream_sink(fn):
    """注册实时输出回调 fn(jid, chunk_text)；传 None 关闭。返回旧回调。

    回调异常只会被记录（见 emit_stream），绝不影响命令本身——订阅者
    （Web 推送 / CLI 进度条）写坏了不能把用户的命令搞挂。

    [2026-10-16 审计更正·**目前没有任何订阅者**] `tools/shell.py` 确实会在
    长命令运行时调 `emit_stream`，但**全仓没有一处调用 `set_stream_sink`**
    （既没有 Web SSE，也没有 CLI 进度条去注册）—— 所以 `_STREAM_SINK` 恒为 None、
    `emit_stream` 恒返回 False，**这条实时推送链是断的**。
    这是"设计意图未落地"（不是坏了）：要接就写消费者注册进来；
    不接就按死代码处理（见 `scripts/orphan_audit.py` 的 D1/D2 清单与 HANDOFF §30）。
    """
    global _STREAM_SINK
    old = _STREAM_SINK
    _STREAM_SINK = fn if callable(fn) else None
    return old


def stream_enabled():
    """当前是否有订阅者（前台轮询用它早退，省掉无谓的读盘）。

    [2026-10-16] 同上：目前**永远返回 False**（没人注册 sink），所以那句
    "前台轮询用它早退"还没有任何调用者 —— 想省掉无谓的读盘，得先在轮询处
    调它（`getattr(jobs, "stream_enabled")()` 这种松耦合写法即可）。
    """
    return _STREAM_SINK is not None


def emit_stream(jid, chunk):
    """把一段新输出推给订阅者。未注册 sink 时静默返回 False。"""
    fn = _STREAM_SINK
    if fn is None or not chunk:
        return False
    try:
        fn(jid, chunk)
        return True
    except Exception as e:
        _qnote(e, "storage/jobs:emit_stream")
        return False


def _decode_chunk(raw):
    """解码一段输出字节，返回 (文本, 需要回退的字节数)。

    与 tools/shell._smart_decode 同口径（UTF-8 优先，GBK 退让）；这里不
    import shell，避免循环依赖（shell 反过来 import jobs）。

    为什么要回退：按 0.2s 轮询时，末尾很可能正好切在一个多字节字符中间。
    严格解码失败就退 1~3 字节留给下一次读，而不是把半个字符解成乱码。
    """
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc), 0
        except UnicodeDecodeError:
            continue
    for skip in (1, 2, 3):
        if skip >= len(raw):
            break
        for enc in ("utf-8", "gbk"):
            try:
                return raw[:-skip].decode(enc), skip
            except UnicodeDecodeError:
                continue
    return raw.decode("utf-8", "replace"), 0


def adopt(proc, command, name=None, fh=None, out_path=None):
    """接管一个**已经在跑**的进程，纳入后台任务管理。

    用途：run_shell 同步等待超时后，不杀掉命令，而是把它转成后台任务。
    旧实现超时直接 kill 并回一句「请用 run_shell_bg」，模型只能重跑一遍——
    重复安装、重复下载、重复写文件都是真实副作用；已经跑掉的那几十秒也白费。

    fh / out_path：调用方已经把进程的 stdout/stderr 导到某个文件了，这里接过来
    继续当它的输出文件用（不能重新打开覆盖，否则前半段输出会丢）。
    """
    import uuid
    jid = uuid.uuid4().hex[:8]
    try:
        out = out_path or _out(jid)
        JOBS[jid] = {"proc": proc, "cmd": command,
                     "out": out,
                     "name": name or command[:40],
                     "file": fh, "adopted": True}
        # 持久化摘要：重启后仍能列出/回收这条任务，pid 是唯一的线索
        _persist(jid, {"cmd": command, "name": name or command[:40],
                       "out": out, "pid": getattr(proc, "pid", 0),
                       "started": time.time(), "adopted": True})
        logger.log(f"JOB {jid} (已接管): {command}")
        return jid
    except Exception as e:
        return None, str(e)


def start(command, name=None):
    import uuid
    jid = uuid.uuid4().hex[:8]
    try:
        f = open(_out(jid), "w", encoding="utf-8")
        # [2026-10-02 跨平台] 后台进程启动分平台：POSIX 用 start_new_session，
        # Windows 用 CREATE_NEW_PROCESS_GROUP；shell 调用分平台 + utf-8。
        from ..utils import os_compat as osc
        _argv, _use_shell = osc.shell_popen(command)
        _pkw = osc.popen_platform_kwargs()
        proc = subprocess.Popen(_argv, shell=_use_shell, stdout=f,
                                stderr=subprocess.STDOUT, cwd=_cwd(),
                                text=True, encoding="utf-8", errors="ignore",
                                **_pkw)
        JOBS[jid] = {"proc": proc, "cmd": command, "out": _out(jid),
                     "name": name or command[:40], "file": f}
        _persist(jid, {"cmd": command, "name": name or command[:40],
                       "out": _out(jid), "pid": getattr(proc, "pid", 0),
                       "started": time.time(), "adopted": False})
        logger.log(f"JOB {jid}: {command}")
        return jid
    except Exception as e:
        # [2026-10-18 修·句柄泄漏] 启动中途失败时，日志句柄与 JOBS 登记可能已经建好；
        # 不清就是"fd 泄漏 + JOBS 里留一条没有进程的僵尸记录"（之后 poll 会 KeyError 或卡住）。
        try:
            _f_bad = locals().get("f")
            if _f_bad is not None:
                _f_bad.close()
        except Exception as _e_close:                            # noqa: BLE001
            _qnote(_e_close, "storage/jobs:start:close-on-fail")
        JOBS.pop(jid, None)
        return None, str(e)


def poll(jid):
    if jid not in JOBS:
        return None
    p = JOBS[jid]["proc"]
    code = p.poll()
    if code is None:
        return {"status": "running", "pid": p.pid}
    try:
        JOBS[jid]["file"].close()
    except Exception as _e:
        _qnote(_e, "storage/jobs:poll")
    # 结束即销账：index.json 里留着已结束的 pid 只会变成噪音；而且 pid 会
    # 被系统复用，留得越久越容易把别人的进程误判成「失联的活任务」。
    _unpersist(jid)
    return {"status": "done", "exit": code}


def tail(jid, lines=40):
    # [2026-10-01 fix] 用登记时记下的输出路径，不要重新推算 _out(jid)。
    # 被接管的进程（run_shell 超时转后台）输出写在 inline-*.log，
    # 而 _out(jid) 算出来是 <jid>.log —— 两者不一致，旧代码会去读一个
    # 不存在的文件，然后谎报「无输出」，其实命令早就正常跑完并写了日志。
    # [0.28] 路径统一交给 _out_path：它还会查 index.json，重启之后
    # job_tail 也能读到老任务留下的日志。
    p = _out_path(jid)
    if not os.path.exists(p):
        return "(无输出)"
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            all_l = f.readlines()
        return "".join(all_l[-lines:]) or "(空)"
    except Exception as e:
        return f"[错误] {e}"


def kill(jid):
    """终止任务：统一走 `platforms` 适配器的 `kill_tree`（整棵树）。

    [2026-11-06 WP4] 迁移前这里按 `os.name` 分成 taskkill / killpg 两支，
    与适配器里的实现逐条重复。现在只有一条路径：win 的 `kill_tree` 就是
    `taskkill /F /T`，posix 的 `kill_tree` 是「进程组 SIGTERM → grace →
    SIGKILL」。适配器收树失败时才退回 Popen 单进程终止（至少收掉直接子进程）。
    """
    jid = str(jid or "")
    info = JOBS.get(jid)
    if not isinstance(info, dict):
        # 重启后内存里没有句柄：只能用 index.json 里的 pid 收树。
        ent = {}
        try:
            ent = _read_index()["jobs"].get(jid) or {}
        except Exception as e:
            _qnote(e, "storage/jobs:kill")
        if not isinstance(ent, dict) or not ent:
            return False, "任务不存在"
        pid = ent.get("pid")
        if not _pid_alive(pid):
            _unpersist(jid)
            return True, "已结束"
        if _kill_pid_tree(pid):
            _unpersist(jid)
            return True, "已终止"
        return False, "终止失败：进程仍在运行"
    p = info["proc"]
    if p.poll() is not None:
        _unpersist(jid)
        return True, "已结束"
    try:
        pid = p.pid
        if _kill_pid_tree(pid):
            _unpersist(jid)
            return True, "已终止"
        # 适配器收树失败（taskkill 不可用 / 权限不足 / 进程不是组长）：
        # 退回直接子进程终止，至少把 Popen 这一层收掉。
        p.terminate()
        time.sleep(0.5)
        if p.poll() is None:
            p.kill()
        _unpersist(jid)
        return True, "已终止"
    except Exception as e:
        return False, str(e)


def running():
    return [(j, d) for j, d in JOBS.items() if d["proc"].poll() is None]


def cleanup_done():
    """回收内存里已经结束的任务：关句柄、销索引，返回 [(jid,name,exit)]。

    [2026-10-08 修] 旧实现**零调用者**——任务跑完也永远留在 JOBS 里，
    句柄与索引一起烂着；跑过的进程越多，list_all 越吵、内存越涨。
    现在 reap_orphans() 每次都会调它，它不再是死代码。
    """
    done = []
    for jid in list(JOBS.keys()):
        st = poll(jid)
        if st and st["status"] == "done":
            done.append((jid, JOBS[jid]["name"], st["exit"]))
    return done


def reap_orphans():
    """把 index.json 与实际进程对一遍：回收僵尸、报告失联任务。

    三种情况分开处理，**绝不「一律杀掉」**：
      · pid 已死            -> 记 dead 并从索引里删除（这就是回收僵尸）
      · pid 活着且内存里有句柄 -> 交给 poll 走正常流程，不算孤儿
      · pid 活着但内存里没有   -> 记 alive，**只报告不杀**：可能是别的
        xlly 实例 / 子 agent 正在跑的任务，误杀是真实副作用

    返回 {"checked","dead","alive","done"}，任何时候都不抛异常。
    """
    summary = {"checked": 0, "dead": [], "alive": [], "done": []}
    try:
        data = _read_index()
        entries = dict(data.get("jobs") or {})
        changed = False
        for jid, ent in list(entries.items()):
            summary["checked"] += 1
            if jid in JOBS:
                continue
            ent = ent if isinstance(ent, dict) else {}
            pid = ent.get("pid")
            info = {"jid": jid, "cmd": ent.get("cmd", ""),
                    "name": ent.get("name", ""), "pid": pid,
                    "out": ent.get("out", "")}
            if _pid_alive(pid):
                summary["alive"].append(info)
            else:
                summary["dead"].append(info)
                del entries[jid]
                changed = True
        if changed:
            data["jobs"] = entries
            _write_index(data)
        # 顺手回收内存里已结束的（旧实现没人调，等于没有）
        summary["done"] = cleanup_done()
        # [2026-10-10 新增] 一并做日志体积治理（单文件封顶 + 过期清理 +
        # 总量封顶）。挂这里是因为 reap_orphans 已在 run_agent 首轮被一次性
        # 调用（见 agent/turn_prep.py 的 _REAPED_JOBS 守卫；[R143-S2] 从
        # agent/loop.py 下沉，loop 为重导出），一处挂接覆盖所有入口。
        summary["logs"] = prune_logs()
    except Exception as e:
        _qnote(e, "storage/jobs:reap_orphans")
    return summary


def tail_from(jid, offset=0):
    """从字节偏移增量读输出，返回 (新增文本, 新偏移)。**永不抛异常**。

    jid 既可以是任务 id，也可以直接是日志文件的绝对路径——前台 run_shell
    的 inline 任务还没登记 id 时，调用方本来就知道自己的日志文件在哪。

    为什么按字节偏移而不是行号：前台每 0.2s 轮询一次，按行号要么每次重读
    整个文件（大日志会拖慢），要么在「最后一行还没写完」时漏掉内容。
    """
    try:
        off = int(offset or 0)
    except Exception:
        off = 0
    if off < 0:
        off = 0
    try:
        s = str(jid or "")
        if os.sep in s or "/" in s:
            path = s
        else:
            path = _out_path(s)
        if not path or not os.path.exists(path):
            return "", off
        with open(path, "rb") as f:
            f.seek(off)
            raw = f.read()
            new_off = f.tell()
        if not raw:
            return "", new_off
        text, back = _decode_chunk(raw)
        return text, new_off - back
    except Exception as e:
        _qnote(e, "storage/jobs:tail_from")
        return "", off


def list_all():
    """内存 + 持久化 的合并视图（重启后也能列出老任务）。

    返回 [{jid,cmd,name,pid,status(running|dead|done),started,out,adopted}]。
    内存里的活句柄优先：它的 status 是实时的；持久化记录只是重启前的快照，
    只能靠 pid 探活区分 running / dead。
    """
    out = {}
    for jid, d in list(JOBS.items()):
        if not isinstance(d, dict):
            continue
        proc = d.get("proc")
        try:
            code = proc.poll()
        except Exception:
            code = None
        out[jid] = {"jid": jid, "cmd": d.get("cmd", ""),
                    "name": d.get("name", ""),
                    "pid": getattr(proc, "pid", 0),
                    "status": "running" if code is None else "done",
                    "started": d.get("started"),
                    "out": d.get("out", ""),
                    "adopted": bool(d.get("adopted"))}
    try:
        for jid, ent in (_read_index().get("jobs") or {}).items():
            if jid in out or not isinstance(ent, dict):
                continue
            pid = ent.get("pid")
            out[jid] = {"jid": jid, "cmd": ent.get("cmd", ""),
                        "name": ent.get("name", ""), "pid": pid,
                        "status": "running" if _pid_alive(pid) else "dead",
                        "started": ent.get("started"),
                        "out": ent.get("out", ""),
                        "adopted": bool(ent.get("adopted"))}
    except Exception as e:
        _qnote(e, "storage/jobs:list_all")
    try:
        return sorted(out.values(),
                      key=lambda e: (e.get("started") or 0, e.get("jid") or ""))
    except Exception:
        return list(out.values())

# ── 任务日志体积治理（[2026-10-10 新增 · P0]）─────────────────────────
# 背景：任务日志是子进程 stdout **直接重定向**写的（tools/shell.py 的
# open(path,"w") + Popen(stdout=fh)），全项目既没有体积上限，也没有保留
# 策略。实测 data/jobs 已 3.54 GB，两个 inline-*.log 各 1811 MB（一条
# find 扫盘，4 分钟写出）——本盘是 FAT32，单文件上限 4 GB，撞上就是写失败；
# 盘被写满则 SQLite 也会一起写不动。
#
# 这里补三件事：单文件封顶（cap_log）、过期清理、总量封顶（prune_logs）。
# 边界要说清：只做「事后」治理，**正在跑的任务的日志一律不动**；因此单条
# 长命令在运行期间仍可能把日志写到 4 GB。要根治得把 Popen(stdout=fh) 改成
# 管道 + 限流泵——那是执行热路径的改动（trace 里 run_shell 有 7745 次），
# 需要单独的回归网，不在这里顺手改。
JOB_LOG_MAX_BYTES = 16 * 1024 * 1024   # 单文件上限 16 MB
JOB_LOG_TAIL_KEEP = 256 * 1024         # 截断时保留的尾部字节
JOB_LOG_KEEP_DAYS = 7                  # 日志保留天数（0 = 不按时间删）
JOB_LOG_TOTAL_MB = 512                 # JOB_DIR 日志总量上限（0 = 不限）


def _log_files():
    """JOB_DIR 下的任务日志，返回 [(path, size, mtime)]（按 mtime 升序）。"""
    out = []
    try:
        d = os.path.dirname(index_path())
        if not os.path.isdir(d):
            return out
        for name in os.listdir(d):
            if not name.lower().endswith(".log"):
                continue
            p = os.path.join(d, name)
            try:
                if not os.path.isfile(p):
                    continue
                st = os.stat(p)
            except OSError:
                continue
            out.append((p, int(st.st_size), float(st.st_mtime)))
    except Exception as e:
        _qnote(e, "storage/jobs:_log_files")
    try:
        out.sort(key=lambda t: t[2])
    except Exception as _e:
        _qnote(_e, "storage/jobs.py:652")
    return out


def _protected_log_paths():
    """正在运行的任务的日志路径（规范化），这些文件绝不能动。

    为什么：日志是子进程自己持着句柄在写。截断正在写的文件会让 tail/流式
    读到空洞；Windows 上 rename/replace 一个被打开的文件直接报共享冲突。
    所以治理只针对「已结束」的日志。判活口径与 list_all 一致：内存里的
    Popen.poll() 优先，其次索引里的 pid。
    """
    prot = set()
    try:
        for jid, d in list(JOBS.items()):
            if not isinstance(d, dict):
                continue
            try:
                proc = d.get("proc")
                if proc is not None and proc.poll() is not None:
                    continue
            except Exception as _e:
                _qnote(_e, "storage/jobs.py:674")
            p = d.get("out") or _out_path(jid)
            if p:
                prot.add(os.path.normcase(os.path.abspath(p)))
    except Exception as e:
        _qnote(e, "storage/jobs:_protected_log_paths")
    try:
        for jid, ent in (_read_index().get("jobs") or {}).items():
            if jid in JOBS or not isinstance(ent, dict):
                continue
            if _pid_alive(ent.get("pid")):
                p = ent.get("out") or _out(jid)
                if p:
                    prot.add(os.path.normcase(os.path.abspath(p)))
    except Exception as e:
        _qnote(e, "storage/jobs:_protected_log_paths")
    return prot


def cap_log(path, max_bytes=None, tail_keep=None):
    """单文件封顶：超限就重写成「头 + 省略说明 + 尾」。返回是否截断过。

    为什么头尾都留：头有命令启动信息与早期报错，尾是最终结果——只看一半
    都可能丢掉定位问题的关键行。中间插一行显式说明省略了多少字节，
    不静默丢信息。
    同目录 mkstemp + os.replace 原子替换（本项目的盘是 FAT32，不支持符号
    链接，索引那边也是同一套做法）。任何异常都吞掉：治理失败不能影响任务。
    """
    try:
        limit = int(max_bytes or JOB_LOG_MAX_BYTES)
        keep_tail = int(tail_keep or JOB_LOG_TAIL_KEEP)
    except Exception:
        limit, keep_tail = JOB_LOG_MAX_BYTES, JOB_LOG_TAIL_KEEP
    try:
        if limit <= 0:
            return False
        size = os.path.getsize(path)
        if size <= limit:
            return False
        keep_tail = max(min(keep_tail, limit // 2), 1)
        keep_head = max(limit - keep_tail, 1)
        with open(path, "rb") as f:
            head = f.read(keep_head)
            try:
                f.seek(max(size - keep_tail, 0))
            except Exception:
                f.seek(0, 2)
            tail = f.read()
        mark = ("\n[...任务日志超过上限 %d 字节，中间省略 %d 字节"
                "（已保留头部 %d + 尾部 %d 字节）；需要完整输出请重跑命令"
                "并自行重定向到文件...]\n"
                % (limit, max(size - len(head) - len(tail), 0),
                   len(head), len(tail))).encode("utf-8")
        d = os.path.dirname(path) or "."
        fd, tmp = tempfile.mkstemp(prefix=".cap-", suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(head)
                f.write(mark)
                f.write(tail)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception as _e:
                    _qnote(_e, "storage/jobs.py:738")
            os.replace(tmp, path)
        except Exception:
            try:
                os.remove(tmp)
            except Exception as _e:
                _qnote(_e, "storage/jobs.py:744")
            raise
        return True
    except Exception as e:
        _qnote(e, "storage/jobs:cap_log")
        return False


def prune_logs(keep_days=None, max_total_mb=None, max_bytes=None):
    """任务日志治理：单文件封顶 → 过期删除 → 总量封顶（旧的先删）。

    返回统计字典；永不抛异常；正在跑的任务的日志一律跳过（见
    _protected_log_paths）。0 表示对应维度不限制。
    """
    stat = {"capped": [], "expired": [], "overflow": [],
            "freed_bytes": 0, "kept": 0, "skipped_live": 0}
    try:
        try:
            days = int(JOB_LOG_KEEP_DAYS if keep_days is None else keep_days)
        except Exception:
            days = JOB_LOG_KEEP_DAYS
        try:
            total_cap = int(JOB_LOG_TOTAL_MB if max_total_mb is None
                            else max_total_mb) * 1024 * 1024
        except Exception:
            total_cap = JOB_LOG_TOTAL_MB * 1024 * 1024
        try:
            one_cap = int(max_bytes or JOB_LOG_MAX_BYTES)
        except Exception:
            one_cap = JOB_LOG_MAX_BYTES

        prot = _protected_log_paths()
        files = []
        for p, size, mtime in _log_files():
            if os.path.normcase(os.path.abspath(p)) in prot:
                stat["skipped_live"] += 1
                continue
            files.append((p, size, mtime))

        # 1) 单文件封顶
        for p, size, _m in list(files):
            if one_cap > 0 and size > one_cap and cap_log(p, one_cap):
                try:
                    new = os.path.getsize(p)
                except OSError:
                    new = 0
                stat["capped"].append(os.path.basename(p))
                stat["freed_bytes"] += max(size - new, 0)

        # 2) 过期删除
        cutoff = time.time() - days * 86400
        keep = []
        for p, size, mtime in files:
            if days > 0 and mtime < cutoff:
                try:
                    os.remove(p)
                    stat["expired"].append(os.path.basename(p))
                    stat["freed_bytes"] += size
                    continue
                except Exception as e:
                    _qnote(e, "storage/jobs:prune_logs:expire")
            keep.append((p, size, mtime))

        # 3) 总量封顶：从最旧的开始删，直到落回上限之内
        total = 0
        for p, _s, _m in keep:
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
        if total_cap > 0 and total > total_cap:
            for p, _s, _m in sorted(keep, key=lambda t: t[2]):
                if total <= total_cap:
                    break
                try:
                    cur = os.path.getsize(p)
                except OSError:
                    continue
                try:
                    os.remove(p)
                    total -= cur
                    stat["overflow"].append(os.path.basename(p))
                    stat["freed_bytes"] += cur
                except Exception as e:
                    _qnote(e, "storage/jobs:prune_logs:overflow")
        stat["kept"] = len(_log_files())
    except Exception as e:
        _qnote(e, "storage/jobs:prune_logs")
    return stat

