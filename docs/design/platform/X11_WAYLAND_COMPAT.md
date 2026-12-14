# X11 / Wayland 兼容性设计文档

> 配套：《Linux 自主桌面操作能力清单》
> 目标：同一套工具代码，在 X11 上全功能、在 Wayland 上自动降级，**绝不让用户碰到崩溃**

---

## 一、核心矛盾

Linux 桌面有两条技术路线，能力差异极大：

| 维度 | X11 | Wayland |
|---|---|---|
| 跨进程控制（模拟输入） | 允许（xdotool 随便用） | **默认禁止**（安全设计） |
| 全局坐标 | 有 | 无（合成器不暴露） |
| 读取其他窗口内容 | 可以 | 基本不行 |
| 截图 | scrot / maim / import | grim / gnome-screenshot |
| 剪贴板 | xclip / xsel | wl-clipboard |
| 模拟输入 | xdotool | ydotool（需 root）/ wtype（仅键盘） |

**结论：X11 优先做全功能；Wayland 只做「能做的部分」，其余明确告知用户不可用，而不是假装支持。**

---

## 二、环境检测（第一步，必须最先做）

```python
# xlly_harness/tools/linux/display_server.py

def detect() -> dict:
    """一次性探测显示服务器与桌面环境，结果缓存到进程内。"""
```

探测顺序与判据：

1. **是否无头**：`DISPLAY` 与 `WAYLAND_DISPLAY` 都不存在 → `headless`（浏览器走 headless）
2. **Wayland 判定**：`XDG_SESSION_TYPE=wayland` 或 `WAYLAND_DISPLAY` 非空
3. **X11 判定**：`XDG_SESSION_TYPE=x11` 或 `DISPLAY` 非空
4. **XWayland 兼容层**：Wayland 下但 `DISPLAY` 也在 → 部分 X11 工具（xdotool）**可能**能用，需实测
5. **桌面环境**：`XDG_CURRENT_DESKTOP`（GNOME / KDE / XFCE / …）
6. **可用命令**：逐个 `shutil.which()` 探测 xdotool / wmctrl / scrot / maim / grim / xclip / wl-copy / ydotool / wtype / notify-send / amixer / pactl / wpctl

探测结果形如：

```json
{
  "server": "x11",           // x11 | wayland | headless
  "desktop": "GNOME",
  "xwayland": false,
  "tools": {
    "xdotool": "/usr/bin/xdotool",
    "grim": null,
    "wl-copy": null
  },
  "capabilities": {
    "mouse": true, "keyboard": true, "screenshot": true,
    "clipboard": true, "window_ctl": true
  }
}
```

**所有上层工具都先查 `capabilities`，false 的直接不注册（工具不出现在列表里），而不是注册了再报错。**

---

## 三、分能力降级矩阵

| 能力 | X11 实现 | Wayland 实现 | 都不可用时 |
|---|---|---|---|
| 鼠标 | `xdotool mousemove/click` | `ydotool`（需 root，探测不到就关） | 工具不注册 + 一次性提示原因 |
| 键盘 | `xdotool type/key` | `wtype`（仅键盘） | 同上 |
| 截图 | `scrot` → `maim` → `import` 依次尝试 | `grim` → `gnome-screenshot` | 工具不注册 |
| 剪贴板 | `xclip` → `xsel` | `wl-copy` / `wl-paste` | 纯内存兜底（进程内可用） |
| 窗口管理 | `wmctrl` + `xdotool` | GNOME: `gdbus` 调 Shell<br>KDE: `qdbus` | 只读（能列不能控） |
| 前台窗口感知 | `xdotool getactivewindow` + `xprop` | GNOME 扩展 / 不支持 | 返回 unknown |
| 音量 | `pactl` → `amixer` | `wpctl` → `pactl` | 工具不注册 |
| 电源 | `systemctl` / `loginctl` | 同（走 polkit） | 需 sudo 交互 |

---

## 四、桌面环境差异

| 事项 | GNOME | KDE | XFCE | 统一策略 |
|---|---|---|---|---|
| 通知 | notify-send | notify-send | notify-send | **统一 notify-send**（都支持） |
| 文件对话框 | zenity | kdialog | zenity | 优先 zenity，KDE 检测到再 kdialog |
| 窗口控制 | gdbus + Shell 扩展 | qdbus | wmctrl | X11 下一律 wmctrl 优先 |
| 截图 | gnome-screenshot | spectacle | xfce4-screenshooter | 只作兜底，优先 scrot/grim |

**优先级：X11 全平台通用方案 > 桌面环境专属方案 > 不可用。**

---

## 五、D-Bus 集成

Linux 桌面大量能力经 D-Bus 暴露，是绕过 Wayland 限制的一条正路：

| 用途 | 目标 | 备注 |
|---|---|---|
| 通知 | `org.freedesktop.Notifications` | notify-send 底层就是它 |
| 媒体 | `org.mpris.MediaPlayer2.*` | 播放/暂停/切歌 |
| 电源 | `org.freedesktop.login1` | 关机/重启/挂起（触发 polkit） |
| 网络 | `org.freedesktop.NetworkManager` | 连接/断开 |

实现选择：
- **命令调用**：`dbus-send`（零依赖，最稳，优先）
- Python 库：`pydbus` / `dbus-python`（可选，装了才用）

---

## 六、sudo 与权限（安全生死线）

| 规则 | 落地方式 |
|---|---|
| 禁止硬编码密码 | 代码里不出现任何密码字段 |
| 高风险操作二次确认 | 先 `ask_user` 确认，再执行 |
| 需要提权时 | 走 `sudo -A`（图形 askpass）或弹终端；**绝不静默 sudo** |
| polkit 优先 | 能用 polkit 的（systemctl/loginctl）就让系统弹授权框 |
| 全量日志 | `~/.xlly_harness/logs/actions/YYYY-MM-DD.jsonl`，含时间/命令/结果/是否 sudo |

高风险白名单（必须二次确认）：
`systemctl`、`shutdown`、`reboot`、`apt/dnf/pacman` 装删、改写 `/etc/**`、
`rm -rf`、`chmod/chown` 系统路径、`dd`。

---

## 七、代码结构（建议）

```
xlly_harness/tools/linux/
├── __init__.py
├── display_server.py     # 环境探测（本文件第三节）—— 唯一入口
├── registry.py           # 按 capabilities 注册工具
├── base.py               # 命令调用封装（subprocess + 超时 + 日志）
├── desktop/
│   ├── mouse.py          # A1
│   ├── keyboard.py       # A2
│   ├── screen.py         # A3（含 OCR/模板匹配入口）
│   └── window.py         # A7
├── dbus/
│   ├── notification.py   # B7
│   ├── media.py
│   └── power.py          # A9（高风险）
├── browser/
│   └── playwright_driver.py   # C1-C7（可选依赖）
├── system/
│   ├── process.py        # B3（psutil）
│   ├── clipboard.py      # A6
│   └── package.py        # 高风险
├── perception/
│   ├── ocr.py
│   └── template_match.py
└── safety/
    ├── sudo_manager.py
    ├── human_in_loop.py
    └── action_logger.py
```

**接入方式**：`registry.py` 在 import 时做一次探测，
按 `capabilities` 决定注册哪些 `@tool`——和现有「按需解锁」机制天然契合。

---

## 八、开发顺序（X11 优先）

| 批次 | 内容 | 说明 |
|---|---|---|
| MVP | display_server + base + 截图 + 剪贴板 + 进程/系统信息 | 只读为主，零风险，先跑通链路 |
| 第二批 | 鼠标 + 键盘 + 窗口管理 | 开始"能操作"，配 FAILSAFE |
| 第三批 | 通知 + 音量 + 电源（高风险，走确认） | 引入 sudo_manager |
| 第四批 | OCR + 模板匹配 | 形成「截图→识别→操作」闭环 |
| 第五批 | 浏览器（playwright，可选依赖） | 最后做，依赖最重 |

---

## 九、验收标准

1. 在 X11 + GNOME 上：鼠标/键盘/截图/剪贴板/窗口 五项全通
2. 在 Wayland + GNOME 上：**不崩溃**，不可用的能力明确提示原因，可用的（截图/剪贴板/通知）能跑
3. 在无桌面服务器上：自动 headless，桌面工具不注册，浏览器走 headless
4. 高风险操作：全部先确认；日志完整落盘
5. 不依赖任何第三方库也能启动（工具少但仍可用）
