import sys, threading, time
sys.path.insert(0, '.')
import xlly_harness.tools.ask_tools as A
from xlly_harness.tools.registry import TOOL_MAP, TOOLS

R = []
def rec(k, *v): R.append((k, *v))

# [2026-10-01 P4] 环境前置检查：全部权限档位下 ask_user 不会真的停下来等用户，
# 下面 4_* 那几项「等待 -> 提交 -> 唤醒」的断言前提不成立，直接跳过。
from xlly_harness.safety import permission as _perm
if _perm.get_level() == "full":
    print("=" * 50)
    print("[跳过] 当前权限档位为「全部权限」（full）：")
    print("       ask_user 被设计为直接返回、不打扰用户，")
    print("       本测试的等待/提交断言不适用。")
    print("=" * 50)
    sys.exit(0)

# 1) 工具注册与 schema
sc = None
for t in TOOLS:
    if t.get('function', {}).get('name') == 'ask_user':
        sc = t['function']
rec('1_in_TOOLS', bool(sc))
if sc:
    rec('1_params', list(sc['parameters']['properties'].keys()),
        sc['parameters'].get('required'))
rec('1_in_TOOL_MAP', 'ask_user' in TOOL_MAP)

# 2) 无交互通道（后台场景）
A.clear_hook()
rec('2_no_hook', A.ask_user('测试', 'A|B')[:46])

# 3) 边界与参数解析
rec('3_empty_question', A.ask_user('', 'A|B'))
rec('3a_num_opt', A._norm_options('1. 继续|2) 暂停|3 换个方案'))
rec('3b_cn_sep', A._norm_options('继续；暂停、换方案'))
rec('3c_comma', A._norm_options('a,b,c'))
rec('3d_full_9', A._norm_options('|'.join('选项%d' % i for i in range(1, 15))))
rec('3e_fullwidth', A._norm_options('甲｜乙｜丙'))
rec('3f_truthy', [A._truthy(v) for v in (True, False, None, '0', 'no', 'yes')])

# 4) 端到端：事件 -> 阻塞 -> 回数字唤醒
ev = []
def hook(*a, **k): ev.append((a, k))
A.set_hook(hook, turn_id='T-42')
box = {}
def w(): box['r'] = A.ask_user('测试提问功能，选一个喵', '继续|暂停|换个方案', True, 30)
th = threading.Thread(target=w, daemon=True); th.start()
time.sleep(1.0)
rec('4_event_type', [str(x[0][0]) if x[0] else list(x[1].keys()) for x in ev])
rec('4_pending', A.pending_info() and A.pending_info()['question'], A.is_waiting())
rec('4_submit_ok', A.submit_answer('2'))
th.join(5)
rec('4_return', box.get('r'))
rec('4_waiting_after', A.is_waiting())
rec('4_dup_submit', A.submit_answer('3'))

# 5) 自由输入（无选项）
A.set_hook(hook)
box2 = {}
def w2(): box2['r'] = A.ask_user('随便说点什么，主人喵', None, True, 20)
t2 = threading.Thread(target=w2, daemon=True); t2.start()
time.sleep(0.6)
A.submit_answer('今天天气不错')
t2.join(5)
rec('5_free_input', box2.get('r'), A.pending_info())

# 6) 手动取消
box3 = {}
def w3(): box3['r'] = A.ask_user('会被取消的问题', '是|否', False, 20)
t3 = threading.Thread(target=w3, daemon=True); t3.start()
time.sleep(0.6)
A.cancel_wait()
t3.join(5)
rec('6_cancel', box3.get('r'))

# 7) 超时（1 秒）
A.set_hook(hook)
box4 = {}
def w4(): box4['r'] = A.ask_user('会超时的问题', 'A|B', True, 1)
t4 = threading.Thread(target=w4, daemon=True); t4.start()
t4.join(6)
rec('7_timeout', box4.get('r'))

# 8) hook 抛异常 -> 降级不崩
def bad_hook(*a, **k): raise RuntimeError('前端炸了')
A.set_hook(bad_hook)
rec('8_bad_hook', A.ask_user('异常测试', 'A|B')[:60])
A.clear_hook()

# 9) resolve_choice：选项解析的三种出口
RC = A.resolve_choice
rec('9a_digit', RC('2', ['甲', '乙', '丙']))
rec('9b_fullwidth', RC('２', ['甲', '乙', '丙']))
rec('9c_dot', RC('3.', ['甲', '乙', '丙']))
rec('9d_cn', RC('第2项', ['甲', '乙', '丙']))
rec('9e_echo', RC('乙', ['甲', '乙', '丙']))
rec('9f_oob', RC('5', ['甲', '乙', '丙']))
rec('9g_free', RC('我觉得可以用别的办法', ['甲', '乙', '丙']))
rec('9h_zero', RC('0', ['甲', '乙', '丙']))
rec('9i_empty', RC('   ', ['甲', '乙', '丙']))
rec('9j_noopts', RC('随便说', []))

# 10) 带选项时，用户不选、自己打字
A.set_hook(hook)
box5 = {}
def w5(): box5['r'] = A.ask_user('选个方案喵', '方案A|方案B', True, 20)
t5 = threading.Thread(target=w5, daemon=True); t5.start()
time.sleep(0.6)
A.submit_answer('我自己想的：直接改配置')
t5.join(5)
rec('10_free_with_opts', box5.get('r'))

# 11) allow_input=False 时用户硬打字
A.set_hook(hook)
box6 = {}
def w6(): box6['r'] = A.ask_user('只能选喵', '是|否', False, 20)
t6 = threading.Thread(target=w6, daemon=True); t6.start()
time.sleep(0.6)
A.submit_answer('我不想选，我要加一条')
t6.join(5)
rec('11_noinput_free', box6.get('r'))

# 12) 回数字 -> 用户选择第 N 项
A.set_hook(hook)
box7 = {}
def w7(): box7['r'] = A.ask_user('再选一次喵', '继续|暂停', True, 20)
t7 = threading.Thread(target=w7, daemon=True); t7.start()
time.sleep(0.6)
A.submit_answer('2')
t7.join(5)
rec('12_choice', box7.get('r'))

# 13) 越界回数字
A.set_hook(hook)
box8 = {}
def w8(): box8['r'] = A.ask_user('越界测试喵', 'A|B', True, 20)
t8 = threading.Thread(target=w8, daemon=True); t8.start()
time.sleep(0.6)
A.submit_answer('9')
t8.join(5)
rec('13_oob', box8.get('r'))

# 14) 复述选项文字也算选中
A.set_hook(hook)
box9 = {}
def w9(): box9['r'] = A.ask_user('复述测试喵', '继续|暂停', True, 20)
t9 = threading.Thread(target=w9, daemon=True); t9.start()
time.sleep(0.6)
A.submit_answer('继续')
t9.join(5)
rec('14_echo_choice', box9.get('r'))
A.clear_hook()

# 15) 输入分流矩阵：等答案期间的输入绝不能投成插话
from xlly_harness.cli import repl as _R
def _st(opts, allow=True, active=True):
    return {'active': active, 'question': 'q',
            'options': opts, 'allow_input': allow}

m = []
# 15a 选项里就叫「取消」时，回「取消」必须当选项，不能被中断吞掉
m.append(('15a_abort_as_opt',
          _R._route_input('取消', _st(['取消', '继续跑']))[0]))
# 15a2 选项是「取消这次任务」这类长文案时，回「取消」不对上，
#     走逃生口中断（resolve_choice 只认精确/数字，不做模糊匹配）
m.append(('15a2_abort_partial',
          _R._route_input('取消', _st(['取消这次任务', '继续跑']))[0]))
# 15b 不在选项里的中断词才当逃生用中断
m.append(('15b_abort_escape', _R._route_input('取消', _st(['甲', '乙']))[0]))
# 15c 不在提问态时，中断词才走中断
m.append(('15c_stop_idle', _R._route_input('停', _st([], active=False))[0]))
# 15d 数字 -> 翻译成选项文字
m.append(('15d_num_answer', _R._route_input('2', _st(['甲', '乙']))))
# 15e 自定义输入 -> 答案，不是插话
m.append(('15e_free_answer',
          _R._route_input('我觉得换个思路', _st(['甲', '乙']))[0]))
# 15f 只许选不许打字
m.append(('15f_locked',
          _R._route_input('随便说说', _st(['甲', '乙'], allow=False))[0]))
# 15g 无选项 -> 自由输入也是答案
m.append(('15g_noopt', _R._route_input('就这样吧', _st([]))[0]))
# 15h 不在提问态 -> 才是插话
m.append(('15h_steer',
          _R._route_input('顺便看下电量', _st([], active=False))[0]))
# 15i 空行忽略
m.append(('15i_noop', _R._route_input('   ', _st(['甲']))[0]))
for k, *v in m:
    rec(k, *v)

# 16) 提问框渲染：问题在上、选项在下
_box = _R._ask_box('选哪个方案喵', ['方案A', '方案B'], True)
rec('16_has_question', '选哪个方案喵' in _box)
rec('16_has_opts', '1) 方案A' in _box and '2) 方案B' in _box)
rec('16_has_hint', '回数字选一个' in _box)

# 17) [2026-10-16] 通道归属：嵌套的非交互 run_agent 不许抹掉外层"用户拍板通道"
#     背景：HOOK 是进程级单一全局，而 run_agent(interactive=False) 一进来就
#     clear_hook() —— 于是外层有意装好的通道会被静默抹掉，审批退化成
#     「无交互通道 → 保守拒绝」（偶发，依赖嵌套/时序）。
A.clear_hook()
_seen17 = []


def _h17(ev, data):
    _seen17.append(ev)
    if ev == 'ask_user':
        A.submit_answer('在')                      # 模拟前端真的答了


A.set_hook(_h17)                                   # 外部有意装（owner=None）
A.clear_hook(require_owner='run_agent')            # 模拟"嵌套的非交互 run_agent"
rec('17_outer_kept', A.HOOK.get('fn') is _h17)     # 必须还在
_s17, _a17 = A.ask_raw('还在吗', ['在', '不在'], True, 2)
rec('17_still_asks', _s17 == 'ok' and _a17 == '在')   # 而且真的还能问到人

A.set_hook(_h17, owner='run_agent')                # 主循环自己装的
A.clear_hook(require_owner='run_agent')            # 它自己撤 —— 应该清掉
rec('17_owner_cleared', A.HOOK.get('fn') is None)

A.set_hook(_h17)
A.clear_hook()                                     # 老的无限定调用仍要能清（兼容）
rec('17_plain_clear', A.HOOK.get('fn') is None)
A.clear_hook()

# 18) [2026-10-16] 中断要能**立刻**打断"等待回答"，且说法必须是"中断"而不是"空回复"
#     背景：cancel_wait() 的文档写着"用户点停止时让工具尽快返回"，但全仓只有
#     demo 与测试调它 —— 产品代码从没接线。于是用户按 Ctrl-C 后回合仍卡在等待里
#     （ask_user 默认 180s），而界面已显示「已中断」；更糟的是原先状态被当成
#     "empty"，翻译成「用户没有给出选择（空回复）。请按最合理的默认方案继续…」
#     —— 用户说的是"停"，模型听到的是"你看着办"。
A.clear_hook()
_s18 = []


def _h18(ev, data):
    if ev == 'ask_user':
        _s18.append(ev)
        threading.Timer(0.3, A.cancel_wait).start()      # 模拟"用户点了停止"


A.set_hook(_h18)
_t18 = time.time()
_st18, _an18 = A.ask_raw('要不要继续', ['继续', '停'], True, 30)
_el18 = time.time() - _t18
rec('18_state_is_cancelled', _st18)
rec('18_returns_fast', _el18 < 5.0)
rec('18_not_empty_timeout', _st18 not in ('empty', 'timeout'))
A.clear_hook()


def _h18b(ev, data):
    if ev == 'ask_user':
        A.cancel_wait()                                   # 同步取消


A.set_hook(_h18b)
_m18 = A.ask_user('要不要继续', '继续|停', True, 30)
rec('18_msg_says_interrupt', '中断' in _m18)
rec('18_msg_no_guess_hint', '默认方案' not in _m18)
A.clear_hook()

# 反例：正常"空回复"仍要说空回复（别把两种情况混成一谈）
A.set_hook(hook)
box18 = {}


def _w18b():
    box18['r'] = A.ask_user('空回复测试', '是|否', True, 20)


t18b = threading.Thread(target=_w18b, daemon=True); t18b.start()
time.sleep(0.6)
A.submit_answer('')
t18b.join(5)
rec('18_empty_still_empty',
    ('空回复' in str(box18.get('r'))) or ('没有给出选择' in str(box18.get('r'))))
A.clear_hook()

# 18b) 对端（CLI）：中断时**本地提问态**必须一起清掉。
#      不改的话服务端提问已作废，本地还把后续输入当"回答"投出去，
#      失败分支又会把提问态置回 True —— 用户被卡在"回答模式"里。
#      这里用源码级守卫（同一风格：lineedit_shared_test 也是读文件查接线）。
import io as _io18
import os as _os18
import re as _re18
_p18 = _os18.path.join(_os18.path.dirname(_os18.path.abspath(__file__)),
                       '..', 'xlly_harness', 'cli', 'session_loop.py')
_t18s = _io18.open(_p18, encoding='utf-8', errors='replace').read()
_m18s = _re18.search(r'if _act == "interrupt":(.{0,500}?)return', _t18s, _re18.S)
rec('18_cli_clears_ask_on_interrupt',
    bool(_m18s) and '_ASK_STATE' in _m18s.group(1))
rec('18_server_wired_cancel_wait',
    'cancel_wait' in _io18.open(
        _os18.path.join(_os18.path.dirname(_p18), '..', 'server', 'routes_chat.py'),
        encoding='utf-8', errors='replace').read())

for x in R:
    print('%-18s' % x[0], *x[1:])

# [2026-10-01 P4] 退出码判定：只能盯「断言型」条目。
# 注意 R 里既有断言结果也有输出值（如 3f_truthy 打印的就是 _truthy 的
# 返回列表，天生含 False），盲统计整张表会误报，所以这里只认关键项。
_CRITICAL = {"4_pending", "4_submit_ok", "4_event_type",
             "17_outer_kept", "17_still_asks", "17_owner_cleared", "17_plain_clear",
             "18_state_is_cancelled", "18_returns_fast", "18_not_empty_timeout",
             "18_msg_says_interrupt", "18_msg_no_guess_hint", "18_empty_still_empty",
             "18_cli_clears_ask_on_interrupt", "18_server_wired_cancel_wait"}
_bad = sum(1 for x in R
           if x[0] in _CRITICAL and any(v is False or v is None for v in x[1:]))
print("结果：%d 项检查，关键项失败 %d 项" % (len(R), _bad))
sys.exit(1 if _bad else 0)
