import os, queue, sys, time
# 路径不许硬编码：按本文件位置推仓库根，两端（Windows / Linux）都能跑
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
os.environ.setdefault("XLLY_QUIET", "1")
os.environ["PYTHONIOENCODING"] = "utf-8"

from xlly_harness.cli.tui_loop import App


class St:
    composer = ""
    cur = 0


class Fake:
    def __init__(self):
        self.st = St()
        self._paste_store = {}
        self._paste_seq = 0
        self._last_paste_at = 0.0
        self._last_paste_key = None
        self.dirty = False
        self.notices = []

    def _edit(self, kind, value=""):
        c = str(self.st.composer or "")
        i = int(self.st.cur or 0)
        if kind == "char":
            self.st.composer = c[:i] + value + c[i:]
            self.st.cur = i + len(value)
        elif kind == "backspace" and i > 0:
            self.st.composer = c[:i - 1] + c[i:]
            self.st.cur = i - 1
        return self.st.composer, self.st.cur, True

    def _notice(self, text, seconds=2.2):
        self.notices.append(text)

    _insert_paste = App._insert_paste
    _expand_pastes = App._expand_pastes

    def send(self):
        """模拟发送：内容进入对话，输入框清空。"""
        self.st.composer = ""
        self.st.cur = 0
        self._last_paste_key = None


A = "行" * 1500
B = "列" * 1500
ok = True


def chk(name, cond, extra=""):
    global ok
    print(f"  {'[通过]' if cond else '[失败]'} {name} {extra}")
    ok &= bool(cond)


print("=== 1. 终端拆块：两次大段（间隔 50ms）===")
f = Fake()
f._insert_paste(A)
time.sleep(0.05)
f._insert_paste(B)
keys = list(f._paste_store)
chk("只生成 1 个占位符", len(keys) == 1, f"实际 {len(keys)}")
chk("占位符文本", f.st.composer.startswith("[粘贴"), f.st.composer[:40])
chk("展开后内容完整且有序", f._expand_pastes(f.st.composer) == A + B)

print("\n=== 2. 间隔很久但没发出去：仍应合并（有意为之）===")
g = Fake()
g._insert_paste(A)
time.sleep(0.6)
g._insert_paste(B)
chk("仍是 1 个占位符", len(g._paste_store) == 1, f"实际 {len(g._paste_store)}")
chk("时长累计正确", len(list(g._paste_store.values())[0]) == len(A + B))

print("\n=== 3. 发送后再粘：必须另起一个占位符（不串）===")
h = Fake()
h._insert_paste(A)
h.send()
h._insert_paste(B)
chk("2 个占位符", len(h._paste_store) == 2, f"实际 {len(h._paste_store)}")
chk("当前输入框只有第二段", h.st.composer == list(h._paste_store)[1])

print("\n=== 4. 小段粘贴保留换行、不折叠 ===")
i = Fake()
i._insert_paste("第一行\n第二行\n第三行")
chk("换行保留", i.st.composer.count("\n") == 2, repr(i.st.composer))
chk("不生成占位符", not i._paste_store)

print("\n=== 5. 小段 + 大段：各走各的 ===")
j = Fake()
j._insert_paste("abc")
time.sleep(0.05)
j._insert_paste(B)
chk("只有大段折叠成 1 个占位符", len(j._paste_store) == 1)
chk("小段内容仍在", j.st.composer.startswith("abc"), j.st.composer[:30])

# ══════════════════════════════════════════════════════
# G4：三条读键路径的离线回归（不依赖真 TTY / 真控制台）
#
# 清点文档 D7 的口径是「Windows 以外的 POSIX 分支没有实跑证据」。
# 这里把三条路径拆成可离线复现的用例，Windows 上也能跑 POSIX 分支：
#   · VT 路径      readers.read_key_win(_vt_in=True)
#   · Windows 控制台 readers.win_console_keys（纯函数，不碰句柄）
#   · POSIX 路径   readers.read_key_posix（真实管道 fd + 打桩可读判定）
# 每条路径都钉「首行不被当成 Enter 提交」这一条用户可见行为。
# ══════════════════════════════════════════════════════
from xlly_harness.cli.tui.terminal import readers as R


class _FdOut:
    """read_key_posix 只需要一个能给出 fd 的 out。"""

    def __init__(self, fd):
        self._fd = fd

    def fileno(self):
        return self._fd


class TermState:
    """读循环需要的最小状态机（字段名与 Terminal / InputState 一致）。"""

    def __init__(self, fd=None):
        self._buf = b""
        self._esc_t = 0.0
        self._drop_seq = False
        self._torn = False
        self._pending = b""
        self._in_enc = "utf-8"
        self._vt_in = True
        self._vt_stop = False
        self._vt_q = queue.Queue()
        self.out = _FdOut(fd) if fd is not None else None

    def _escape_timed_out(self):
        return R.escape_timed_out(self)

    def _strip_torn_seq(self, data):
        return R.strip_torn_seq(self, data)


print("\n=== 6. VT 路径：整段一次到齐（两行以上）===")
_vt = TermState()
_vt._vt_q.put("第一行\r\n第二行\r\n".encode("utf-8"))
_ev = R.read_key_win(_vt, 0.2)
chk("整段到齐返回 paste", isinstance(_ev, tuple) and _ev[0] == "paste",
    repr(_ev))
chk("首行没有被当成 Enter 提交", _ev != "enter", repr(_ev))

print("\n=== 7. VT 路径：首块只剩 \\r，余下文本紧接着到达 ===")
_vt2 = TermState()
_vt2._buf = b"\r"                       # 前面字符已逐键消费，只剩回车
_vt2._vt_q.put("第二行\r\n".encode("utf-8"))
_ev2 = R.read_key_win(_vt2, 0.2)
chk("突发探测把 \\r 并回 paste", isinstance(_ev2, tuple)
    and _ev2[0] == "paste", repr(_ev2))
chk("紧随的文本没丢", isinstance(_ev2, tuple) and "第二行" in _ev2[1],
    repr(_ev2))

print("\n=== 8. VT 路径：真回车仍返回 enter ===")
_vt3 = TermState()
_vt3._buf = b"\r"                       # 后面没有突发字节 = 用户手敲回车
_ev3 = R.read_key_win(_vt3, 0.2)
chk("单独回车仍是 enter", _ev3 == "enter", repr(_ev3))


def _ch(ch, down=True, repeat=1):
    """伪造一条 KEY_EVENT 记录（与 read_console_events 的元组同形）。"""
    return (down, repeat, 0, ch, 0)


print("\n=== 9. Windows 控制台批量事件：首行不被提交 ===")
_ev = R.win_console_keys([_ch("l"), _ch("1"), _ch("\r"),
                          _ch("l"), _ch("2")])
chk("两行同批返回 paste", isinstance(_ev, tuple) and _ev[0] == "paste",
    repr(_ev))
chk("首行与次行顺序正确", isinstance(_ev, tuple) and _ev[1] == "l1\nl2",
    repr(_ev))
chk("单敲回车仍是 enter",
    R.win_console_keys([_ch("\r")]) == ["enter"],
    R.win_console_keys([_ch("\r")]))
_crlf = R.win_console_keys([_ch("a"), _ch("\r"), _ch("\n"),
                            _ch("b"), _ch("\r"), _ch("\n")])
chk("CRLF 只算一个换行", isinstance(_crlf, tuple) and _crlf[1] == "a\nb\n",
    repr(_crlf))

print("\n=== 10. Windows 控制台：一次装不下的大粘贴跨批次合并 ===")
# 控制台一个批次最多 256 条事件；大粘贴会被切成多次 ReadConsoleInputW。
# 这里打桩 read_console_events，验证 _drain_console_batch 把批次并成一批，
# 首行的 \r 不会因为「本批只看到它」而被单独当成 Enter。
_old_rce, _old_api = R.read_console_events, R._console_api
_seq = [[_ch("l"), _ch("1"), _ch("\r")], [_ch("l"), _ch("2")], []]
R.read_console_events = lambda timeout_ms, max_events=256: (
    _seq.pop(0) if _seq else [])
R._console_api = lambda: {"probe": True}     # 只要求「控制台可用」这一事实
try:
    _wt = TermState()
    _wt._vt_in = False                       # 走非 VT 的 KEY_EVENT 分支
    _ev = R.read_key_win(_wt, 0.2)
    chk("跨批次仍然整段返回 paste", isinstance(_ev, tuple)
        and _ev[0] == "paste" and _ev[1] == "l1\nl2", repr(_ev))
finally:
    R.read_console_events, R._console_api = _old_rce, _old_api

print("\n=== 11. POSIX 路径：成批到达的多行整段走 paste ===")
_old_wait = R._posix_wait_readable
_rfd, _wfd = os.pipe()
try:
    os.write(_wfd, "第一行\n第二行\n第三行\n".encode("utf-8"))
    _pt = TermState(_rfd)
    R._posix_wait_readable = lambda fd, timeout: True
    _ev = R.read_key_posix(_pt, 0.1)
    chk("整段多行返回 paste", isinstance(_ev, tuple) and _ev[0] == "paste",
        repr(_ev))
    chk("三行内容都在", isinstance(_ev, tuple)
        and "第一行" in _ev[1] and "第三行" in _ev[1], repr(_ev))
finally:
    R._posix_wait_readable = _old_wait
    os.close(_rfd)
    os.close(_wfd)

print("\n=== 12. POSIX 路径：bracketed paste 被拆成两次 read ===")
_rfd, _wfd = os.pipe()
try:
    os.write(_wfd, b"\x1b[200~pad")
    _pt2 = TermState(_rfd)
    R._posix_wait_readable = lambda fd, timeout: True
    try:
        _first = R.read_key_posix(_pt2, 0.1)
        os.write(_wfd, b"ding\x1b[201~")
        _second = R.read_key_posix(_pt2, 0.1)
    finally:
        R._posix_wait_readable = _old_wait
    chk("半截 paste 先等后续字节", _first is None, repr(_first))
    chk("补齐后整段返回 paste", isinstance(_second, tuple)
        and _second[0] == "paste" and _second[1] == "padding", repr(_second))
finally:
    os.close(_rfd)
    os.close(_wfd)

print("\n=== 13. POSIX 路径：真回车仍返回 enter ===")
_rfd, _wfd = os.pipe()
try:
    os.write(_wfd, b"\r")
    _pt3 = TermState(_rfd)
    R._posix_wait_readable = lambda fd, timeout: True
    try:
        _ev = R.read_key_posix(_pt3, 0.1)
    finally:
        R._posix_wait_readable = _old_wait
    chk("单独回车仍是 enter", _ev == "enter", repr(_ev))
finally:
    os.close(_rfd)
    os.close(_wfd)

# ══════════════════════════════════════════════════════
# G4 ③：tui_copy._copy_text 的失败回退是否存在递归 / 重复写
#
# 历史缺陷（0.44.2 第二十五刀）：原实现里写 `return bool(self._copy_text(...))`，
# 在自身内部调用自身 → RecursionError 被 except 吞成 False。
# 现在的契约（2026-11-08 ③ 起是三态）：
#   · `_copy_text` = `_copy_text_ex(...) == "ok"`（OSC 52 的 "sent" 不算成功）；
#   · 没有 TerminalServices 剪贴板 → 回退模块级 `write_clipboard_ex`，且只写一次；
#   · TerminalServices 抛异常        → 回退 `write_clipboard_ex`，且只写一次；
#   · TerminalServices 正常返回 False → 不再写第二次（两条路径底层是同一个
#     剪贴板实现，再回退等于重复写）。
# ══════════════════════════════════════════════════════
print("\n=== 14. tui_copy 失败回退：无递归、无重复写 ===")
from xlly_harness.cli import tui_copy as C


class _Clip:
    def __init__(self, ret=None, boom=False):
        self.ret = ret
        self.boom = boom
        self.calls = 0

    def copy(self, text):
        self.calls += 1
        if self.boom:
            raise RuntimeError("clipboard down")
        return self.ret


class _Services:
    def __init__(self, clip):
        self.clipboard = clip


class _CopyHost:
    """假宿主：剪贴板入口按真实 Mixin 实现委托（三态契约不另写一份）。"""

    _copy_text_ex = C.CopyMixin._copy_text_ex

    def __init__(self, services):
        self.services = services


_wb_calls = {"n": 0}
_old_wb_ex = C.write_clipboard_ex
_wb_ret = {"status": "ok"}


def _fake_wb_ex(text):
    _wb_calls["n"] += 1
    return _wb_ret["status"]


C.write_clipboard_ex = _fake_wb_ex
try:
    _wb_calls["n"] = 0
    _ok = C.CopyMixin._copy_text(_CopyHost(None), "x")
    chk("无 services 时回退一次并成功", _ok is True and _wb_calls["n"] == 1,
        (_ok, _wb_calls["n"]))

    _wb_calls["n"] = 0
    _bad = _Clip(boom=True)
    _ok = C.CopyMixin._copy_text(_CopyHost(_Services(_bad)), "x")
    chk("services 抛异常时回退一次并成功",
        _ok is True and _bad.calls == 1 and _wb_calls["n"] == 1,
        (_ok, _bad.calls, _wb_calls["n"]))

    _wb_calls["n"] = 0
    _no = _Clip(ret=False)
    _ok = C.CopyMixin._copy_text(_CopyHost(_Services(_no)), "x")
    chk("services 返回失败时不再重复写",
        _ok is False and _no.calls == 1 and _wb_calls["n"] == 0,
        (_ok, _no.calls, _wb_calls["n"]))

    # [2026-11-08 ③ 三态契约] OSC 52 兜底只能「已发送、无法回读」，不算复制成功；
    # `_copy_text` 是布尔版，必须把它判成 False（否则界面会谎报「已复制」）。
    _wb_calls["n"] = 0
    _wb_ret["status"] = "sent"
    _ok = C.CopyMixin._copy_text(_CopyHost(None), "x")
    chk("OSC52 兜底 sent 不算复制成功",
        _ok is False and _wb_calls["n"] == 1, (_ok, _wb_calls["n"]))
    _wb_ret["status"] = "ok"
finally:
    C.write_clipboard_ex = _old_wb_ex

# ══════════════════════════════════════════════════════
# [2026-11-12] 折叠占位符被用户编辑：字面量绝不能当正文发出去
#
# 缺陷：`_expand_pastes` 原来只做 `out.replace(key, full)`。粘贴后顺手按一下
# 退格（光标就在占位符末尾）就会删掉 `]`，替换落空，而 `_paste_store` 照旧
# `clear()` —— 发出去的是 `[粘贴 #1 · 121 行 · 1440 字符` 这种假文本，
# 上千字正文凭空消失。修复后身份用会话内唯一序号 `#N` 认领，见
# `tui_composer.py::_expand_pastes`。
# ══════════════════════════════════════════════════════
BIG = "".join("第%04d行：粘贴正文\n" % i for i in range(120))   # 1440 字才折叠

print("\n=== 15. 占位符被编辑后不得把字面量当正文 ===")
_e = Fake()
_e._insert_paste(BIG)
_key = list(_e._paste_store)[0]
_e._edit("backspace")                       # 用户按一次退格：删掉占位符末尾 `]`
chk("前置：占位符确实被改坏", _e.st.composer != _key, repr(_e.st.composer))
_got = _e._expand_pastes(_e.st.composer)
chk("退格后仍还原全文", _got == BIG, repr(_got[:48]))
chk("不含占位符字面量", "[粘贴" not in _got, repr(_got[:48]))

_f = Fake()
_f._insert_paste(BIG)
_f.st.cur = 3                               # 光标进到 "[粘贴" 之后，误触插一个字符
_f._edit("char", "X")
_got2 = _f._expand_pastes(_f.st.composer)
chk("中间插字后仍还原全文", _got2 == BIG, repr(_got2[:48]))

print("\n=== 16. 未被编辑：仍按原文逐字还原（防回归）===")
_u = Fake()
_u._insert_paste(BIG)
chk("占位符原样在输入框", _u.st.composer == list(_u._paste_store)[0],
    _u.st.composer)
chk("逐字节还原", _u._expand_pastes(_u.st.composer) == BIG)

print("\n=== 17. 改到连序号骨架都认不出：拦下、不静默、记录不清 ===")
_g = Fake()
_g._insert_paste(BIG)
_g.st.composer = _g.st.composer.replace("粘贴", "粘帖")   # 残段还在，骨架已坏
_n = len(_g.notices)
_blocked = _g._expand_pastes(_g.st.composer)
chk("返回空串（submit 走既有空输入提前返回）", _blocked == "", repr(_blocked))
chk("复用既有提示「已取消」，未新增文案",
    _g.notices[_n:] == ["已取消"], _g.notices[_n:])
chk("记录未清，改回后仍能还原", len(_g._paste_store) == 1, _g._paste_store)

print("\n=== 18. 两个占位符只改一个：另一个仍按原文展开，顺序不乱 ===")
# 这是「按序号认领」与「整串 replace」最本质的差别：两段同时挂着时，先算 span、
# 再按位置从后往前拼接；顺序错一个就会串位（把 #2 的原文塞进 #1 的位置）。
_p = Fake()
_p._insert_paste(BIG)
_p._last_paste_key = None       # 断开合并链，模拟两次独立粘贴事件（合并行为见 §1/§2）
SECOND = "".join("副%04d行：第二段\n" % i for i in range(120))
_p._insert_paste(SECOND)
_keys = list(_p._paste_store)
chk("两个占位符并存", len(_keys) == 2, _keys)
chk("输入框里两段都在",
    _keys[0] in _p.st.composer and _keys[1] in _p.st.composer, _p.st.composer)
# 只改 #1：光标放到 #1 末尾、退格删掉它的 `]`；#2 原样不动
_p.st.cur = _p.st.composer.index(_keys[0]) + len(_keys[0])
_p._edit("backspace")
chk("前置：#1 被改坏、#2 原样",
    _keys[0] not in _p.st.composer and _keys[1] in _p.st.composer,
    _p.st.composer)
_n = len(_p.notices)
_both = _p._expand_pastes(_p.st.composer)
chk("两段都还原且顺序正确", _both == BIG + SECOND, repr(_both[:48]))
chk("#1 找回原文", _both.startswith(BIG), repr(_both[:16]))
chk("#2 按原文展开", _both.endswith(SECOND), repr(_both[-16:]))
chk("不含任何占位符字面量", "[粘贴" not in _both, repr(_both[:48]))
chk("没有被误拦", _p.notices[_n:] == [], _p.notices[_n:])

print("\n=== 19. 像占位符但 store 里没有这个序号：拦下，不当正文发出去 ===")
# 「容忍」不能变成「误认」：手打/别处粘来的 `[粘贴 #9 …]` 没有原文可还原，
# 原样发出去就是一段假文本。空 store 与「真记录共存」两条路径都必须拦。
FAKE = "[粘贴 #9 · 12 行 · 30 字符]"

_v = Fake()
_v.st.composer = FAKE
_n = len(_v.notices)
_blocked = _v._expand_pastes(_v.st.composer)
chk("空 store：返回空串（走既有 fail-safe 取消）", _blocked == "", repr(_blocked))
chk("空 store：提示「已取消」", _v.notices[_n:] == ["已取消"], _v.notices[_n:])

_w = Fake()
_w._insert_paste(BIG)
_w.st.composer = _w.st.composer + "\n" + FAKE   # 真记录 + 手打的假占位符
_n = len(_w.notices)
_blocked2 = _w._expand_pastes(_w.st.composer)
chk("真记录共存时也拦下（不把 #9 当正文）", _blocked2 == "", repr(_blocked2))
chk("真记录共存时同样提示「已取消」",
    _w.notices[_n:] == ["已取消"], _w.notices[_n:])
chk("记录未被清掉（改回后可重发）", len(_w._paste_store) == 1, _w._paste_store)

print("\n=== 总判定 ===")
print("  全部通过" if ok else "  有失败项")
# 退出码必须反映判定：以前无论成败都退出 0，等于没有门槛。
sys.exit(0 if ok else 1)
