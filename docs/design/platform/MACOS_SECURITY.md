# macOS 权限与安全机制设计文档

> 生成：2026-10-02
> 配套：《macOS 自主桌面操作能力清单》(MACOS_CAPABILITIES.md)

---

## 一、TCC 权限（这是 macOS 自动化的第一道生死线）

macOS 的 TCC（Transparency, Consent, and Control）会在**首次调用**某类能力时弹窗。
关键在于：**弹窗只能由用户点，程序既不能代点、也不能绕过**；而一旦用户点了"不允许"，
系统会**记住这个拒绝**，之后**不再弹窗**，调用直接失败。这是新手最容易卡死的地方。

### 四类权限

| 权限 | 用途 | 谁需要 | 检测方式 |
|---|---|---|---|
| **辅助功能 Accessibility** | 模拟鼠标键盘、读控件树 | A1 A2 A7 B6 | `AXIsProcessTrustedWithOptions`（pyobjc） |
| **屏幕录制 Screen Recording** | 截图、录屏 | A3 A4 A5 D3 D4 | 调用 `screencapture` 后校验产出不是黑图/空图 |
| **自动化 Automation** | 控制其他 App（AppleScript） | B2 B4 B5 B7 | 实际发一条 AppleScript，看是否返回 `-1743` 错误 |
| **完全磁盘访问 FDA** | 读写受保护目录 | 少数路径 | 试探性读取目标路径 |

### 检测与引导（必须实现）

```python
# 伪代码：权限探测的统一样子
def check_accessibility() -> bool:
    try:
        import ApplicationServices as AS
        return bool(AS.AXIsProcessTrusted())
    except Exception:
        return False

def check_screen_recording() -> bool:
    # 最可靠的办法：真截一张，看是不是纯黑/尺寸为 0
    # 没有 SR 权限时，screencapture 仍会"成功"，但产出是黑图或空白
    ...

def check_automation(app="System Events") -> bool:
    # 发一条最轻的 AppleScript；被拒会带 -1743 (errAEEventNotPermitted)
    ...
```

**引导话术（照抄即可）**：

> 需要「辅助功能」权限才能控制鼠标键盘。
> 请打开：系统设置 → 隐私与安全性 → 辅助功能 → 勾选 <你的终端/App>
> 勾选后**需要重启程序**才生效。

> 需要「屏幕录制」权限才能截图。
> 请打开：系统设置 → 隐私与安全性 → 屏幕录制 → 勾选 <你的终端/App>
> 授权后可能需要**退出并重开终端**。

> 需要「自动化」权限才能控制其他应用。
> 首次调用会弹窗，请点"好"。若曾误点"不允许"，
> 去：系统设置 → 隐私与安全性 → 自动化 → 勾回来。

### 铁律

1. **每次高风险操作前检查权限**，不要等失败了才报错。
2. 权限缺失时**给引导**，不要只抛异常。
3. **绝不能**尝试绕过 TCC（改数据库、注入等）——那会导致签名失效、被系统隔离。
4. 权限状态**缓存**，但给一个"重新检测"入口（用户可能刚去设置里勾上）。

---

## 二、SIP（System Integrity Protection）

SIP 保护 `/System`、`/usr`（`/usr/local` 除外）、`/bin`、`/sbin` 等。
受保护目录**即使用 root 也写不进去**。

约束：
- 工具**绝不能**尝试写系统目录；所有数据写 `~/.xlly_harness/` 或用户指定路径。
- 不做进程注入、不做调试器附加（现代 macOS 下需要额外 entitlement，且属于危险操作）。
- 需要改系统级设置时（如 `defaults write`），**只改用户域**（`~/Library/Preferences`），
  系统域会失败；且这类操作一律归为高风险，要二次确认。

---

## 三、AppleScript / JXA 集成

macOS 原生自动化方案，通过 `osascript` 从 Python 调用。

```bash
osascript -e 'tell application "Safari" to activate'
osascript -l JavaScript -e 'Application("Finder").activate()'
```

封装要点：
1. **统一走一个 `run_osascript(script, lang="applescript", timeout=)`**，统一超时、统一错误翻译。
2. 错误码翻译：
   - `-1743` → 自动化权限被拒（给引导）
   - `-600` → 目标应用没在运行
   - `-1728` → 对象不存在（App 不支持该脚本接口）
3. **超时必设**：AppleScript 卡住会拖着整个 agent 不动（默认给 30s）。
4. 优先 AppleScript 做 App 控制；复杂逻辑用 JXA。

---

## 四、沙盒与签名

- **开发阶段**：Python 直接跑，无需签名。权限授予给"终端 App"（如 iTerm / Terminal）。
- **将来打包 .app**：必须考虑 App Sandbox。沙盒下想做桌面自动化，需要：
  - `com.apple.security.automation.apple-events`（AppleScript）
  - 辅助功能无法在沙盒里直接申请 → 通常**不开启沙盒**，改为开发者签名 + 公证。
- 结论：**现阶段不打包**，避免把自己锁死。

---

## 五、安全机制（生死线，必须实现）

### 1. 高风险操作二次确认
以下操作**必须**走 `ask_user` 确认，且默认选"否"：
关机 / 重启 / 注销 / 删除文件 / 发送消息（邮件、IM）/ 任何涉及支付的操作 /
修改系统设置 / 关闭应用但可能丢未保存内容。

### 2. 操作日志（可回放）
每次操作记录到 `~/.xlly_harness/logs/actions/YYYYMMDD.jsonl`：

```json
{"ts": "...", "tool": "mac_mouse_click", "args": {"x": 100, "y": 200},
 "result": "ok", "duration_ms": 120, "shot_before": "a1.png", "shot_after": "a2.png"}
```
截图存同目录 `shots/`，便于事后回放与排错。**日志不含剪贴板内容明文、不含密码类输入**。

### 3. 紧急停止
- `pyautogui.FAILSAFE = True`：鼠标甩到屏幕左上角即中止（用户的手动刹车）。
- 再提供一个「停止」入口：检测 `~/.xlly_harness/STOP` 文件，存在则立即中断当前任务。

### 4. 防死循环
- 单任务**最大步数 50**
- 单任务**最大时长 10 分钟**
- 连续同一操作重复 3 次无状态变化 → 判定卡死，中止并报告

### 5. 输入内容保护
- 涉及密码框（检测到 secure text field）**拒绝自动输入**，交还用户。
- 剪贴板操作后可选**自动清空**（避免敏感内容残留）。

### 6. 平台隔离（重要）
- macOS 工具**只能在 macOS 上注册与调用**；在其他平台（Termux / Windows / Linux）
  **不注册**，或注册但调用时立即返回"当前平台不支持"。
- **禁止在 Termux 里测试 macOS 工具**——命令不存在会直接炸。

---

## 六、降级与容错

| 情况 | 行为 |
|---|---|
| 非 macOS 平台 | 工具不注册 / 调用即返回不支持 |
| 缺第三方库（如 pyobjc 没装） | 该工具标记不可用，其余照常 |
| 缺 TCC 权限 | 返回明确引导文本，不抛异常 |
| AppleScript 超时 | 杀掉子进程，返回超时错误 |
| 截图是黑图 | 判定为缺屏幕录制权限，给引导 |
| OCR 识别不到 | 返回空 + 建议改用模板匹配或让用户指路 |

---

## 七、开发前必须确认的三件事

1. **谁来授予权限**：终端 App？还是未来打包的 .app？这决定文档写法与用户体验。
2. **要不要接管用户已开的浏览器**：Playwright 是独立实例（推荐）；接管现有窗口风险高。
3. **是否接受引入 pyobjc / playwright 等依赖**：项目铁律是零依赖，
   这套必须做成**可选增强层**（装了才启用），不能进核心。
