# R144 GREEN 原始输出（31 项断言通过）

> 原文：`green-target.log`；SHA256：`3E17F83F3C000DFB658795BB367A0D47F5FAA2942E8C7828EBD973F810780577`。由原日志逐字包入代码块，未改写输出。

```text
TUI 工具刷屏回归：等待心跳原地刷新 + 长输出折叠

[T1] 9 拍看门狗心跳只占 1 行（原地刷新）
  [ok] 9 拍心跳只产生 1 张工具卡  1
  [ok] 历史消息总数 = 1（心跳不追加）  1
  [ok] 秒数取最后一拍（43.1）  43.1
  [ok] 步号取心跳上报（11）  11
  [ok] 卡内「等待」行数 = 1（旧实现为 9）  ['   ←∩ 修改 config.py · 等待 43 秒（第 11 步）']
  [ok] 等待行带最后一拍秒数与步号  ['   ←∩ 修改 config.py · 等待 43 秒（第 11 步）']

[T2] 结果回填：同一张卡变结果行，中间态不留历史
  [ok] pending 清零
  [ok] 等待字段全部清零  (0.0, 0, '')
  [ok] 结果不新增消息（仍 1 条）  1
  [ok] 卡内不再出现「等待」     ←∩ 修改 config.py · 3 行 · 43.4s
     ↳ a
       b
       c
  [ok] 同一行转成结果行（· 3 行）     ←∩ 修改 config.py · 3 行 · 43.4s
     ↳ a
       b
       c

[T3] 长输出折叠：3 行 + 「共 30 行」，Ctrl+O 展开看全
  [ok] 折叠态只显示 3 行  3
  [ok] 折叠提示带总行数「共 30 行」  ['     … 还有 27 行（共 30 行）· Ctrl+O 展开']
  [ok] 折叠提示带「Ctrl+O 展开」  ['     … 还有 27 行（共 30 行）· Ctrl+O 展开']
  [ok] 阈值可配：设 8 行就显示 8 行  8
  [ok] Ctrl+O 打开了工具详情  True
  [ok] 展开后 30 行全部可见  30

[T4] shell / 命令类走独立阈值（ui.tool_preview_lines_cmd）
  [ok] 命令类默认折叠 10 行  10
  [ok] 命令类阈值可配：设 5 行就显示 5 行  5

[T5] 7 个新 key × 10 语种：无缺译、无残留占位符
  [ok] 10 语种 × 7 key 全部有译文且占位符已替换
  [ok] zh 等待文案可读  等待 8 秒（第 11 步）
  [ok] zh 折叠文案带总行数  … 还有 27 行（共 30 行）· Ctrl+O 展开

[T6] 非 live 的普通 note 仍进对话（守卫不被一刀切）
  [ok] 普通 note 进对话  [Msg(kind='notice', text='普通系统提示', name='', args={}, preview='', ok=True, elapsed=0.0, lines_n=0, chars_n=0, tcid='', expanded=False, ts=0.0, meta='', mode='', pending=False, wait_s=0.0, wait_step=0, wait_text='', full='')]

[T7] Ctrl+O 展开用事件 full；旧事件缺 full 时回退 preview
  [ok] 折叠态仍只显示 preview，不提前铺全文     →∕ 读取 big.log · 1 行 · 1.2s
     ↳ [截断预览] 只保留头部
  [ok] 展开态显示 full 的全部 24 行（旧实现只显示 preview）  可见完整行数=24
  [ok] 展开态不再把截断 preview 当成正文  [截断预览] 只保留头部
  [ok] 旧事件没有 full 时仍展开 preview（向后兼容）     →∕ 读取 old.log · 1 行 · 0.2s
     path  old.log
   │ 旧服务端只有 preview

[T8] full 同样清理控制序列；等长全文变化也必须使渲染缓存失效
  [ok] 消息级渲染使用 full     →∕ 读取 cache.log                                                                                
     path  cache.log                                                                                
   │ FULL-A                                                                                         
  [ok] 等长 full 更新后不命中旧缓存     →∕ 读取 cache.log                                                                                
     path  cache.log                                                                                
   │ FULL-B                                                                                         
  [ok] full 中的清屏 ESC 序列被清除（与 preview 同一入口）  '0m\n\x1b[48;2;11;15;21m   \x1b[38;2;110;231;160;2m│\x1b[0m\x1b[48;2;11;15;21m \x1b[38;2;147;161;181m第二行\x1b[0m\x1b[48;2;11;15;21m                                                                                         \x1b[0m'
  [ok] full 清理后正文仍保留       
   │ 危险输出                                                                                       
   │ 第二行                                                                                         

----------------------------------------------
[ok] 全部通过（31 项断言）

```