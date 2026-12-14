# Windows AI Agent 工具生态调研报告

> 生成：2026-10-02　作者：xlly-harness（自主调研）
> **重要声明**：本次网络搜索工具连续无返回（bing 源结构变化），本报告基于模型已有知识撰写，
> **未经联网核实**。版本号、维护状态等时效性信息请在落地前复核。

---

## 一、市场现状：主流 AI Agent 在 Windows 上用什么

| 类型 | 代表 | Windows 侧做法 |
|---|---|---|
| 商业 computer-use | Claude Computer Use / OpenAI Operator | 云端 + 虚拟机；自研截图 + 坐标点击，不依赖本地工具库 |
| 开源桌面 Agent | Open Interpreter、AutoGen、Agent S | `pyautogui` + `pywinauto` + OCR，跑在真实桌面 |
| RPA 系 | UiPath、Power Automate Desktop、TagUI | UI Automation 树（非坐标），稳定但重 |
| MCP 生态 | 各类 MCP server | 把桌面能力封装成 MCP 工具，供任意 LLM 调用 |
| 浏览器专精 | Playwright MCP、Browser-use | 走浏览器协议，比像素级点击稳得多 |

**核心共识**：
1. **能用 UI Automation 就别用坐标点击**（分辨率/主题一变就废）。
2. **浏览器任务走协议层**（Playwright），不走像素。
3. **高风险动作必须 human-in-the-loop**，业界普遍做法。

---

## 二、候选工具库清单（按功能分类）

### A. 鼠标键盘
| 库 | 说明 | 备注 |
|---|---|---|
| `pyautogui` | 跨平台，坐标点击/拖拽/滚轮/按键 | 事实标准；带 `FAILSAFE` |
| `pydirectinput` | 走 DirectInput，能驱动游戏/部分受保护窗口 | pyautogui 的补充 |
| `keyboard` | 全局热键、按键捕获 | **需要管理员**（Windows 上钩子） |
| `pywinauto` | 基于 UIA/Win32 的控件级操作 | 比坐标稳，学习曲线陡 |

### B. 屏幕获取
| 库 | 说明 |
|---|---|
| `Pillow.ImageGrab` | 标准库级，够用，慢 |
| `mss` | 极快，多屏支持好，跨平台 |
| `dxcam` | DXGI 截屏，最快（游戏级），Windows 专属 |

### C. 窗口管理
| 库 | 说明 |
|---|---|
| `pygetwindow` | 简单：列出/激活/移动窗口 |
| `pywinauto` | 强：控件树、等待、菜单操作 |
| `win32gui` (pywin32) | 底层，控制力最强 |

### D. 浏览器
| 库 | 说明 |
|---|---|
| `Playwright` | **首选**：自带浏览器、等待机制好、支持多语言 |
| `Selenium` | 老牌，生态大，但需自己管 driver |
| `DrissionPage` | 国产，融合 requests + selenium，轻 |

### E. 系统管理
| 库 | 说明 |
|---|---|
| `psutil` | 跨平台进程/CPU/内存/磁盘；首选 |
| `pywin32` | Windows API 全家桶（注册表、服务、事件日志）|
| `wmi` | WMI 查询（硬件、系统信息） |

### F. OCR / 视觉
| 库 | 说明 |
|---|---|
| `pytesseract` | Tesseract 封装，轻；中文需额外语言包 |
| `PaddleOCR` | 中文最准；依赖重（paddlepaddle） |
| `RapidOCR` | ONNX 版 PaddleOCR，体积小很多 |
| `easyocr` | 上手简单，依赖 torch，重 |
| `opencv-python` | 模板匹配 `matchTemplate`，不依赖网络 |

### G. 剪贴板 / 通知 / 文件监控
| 用途 | 库 |
|---|---|
| 剪贴板 | `pyperclip`（简单）、`win32clipboard`（功能全） |
| 通知 | `win10toast`（老）、`winrt`（原生 Toast）、`plyer`（跨平台） |
| 文件监控 | `watchdog`（跨平台事实标准） |

---

## 三、对比评估（关键类目）

### 鼠标键盘：pyautogui vs pywinauto vs pydirectinput
| 维度 | pyautogui | pydirectinput | pywinauto |
|---|---|---|---|
| 精度 | 坐标级 | 坐标级 | **控件级** |
| 抗分辨率变化 | 差 | 差 | **好** |
| 上手难度 | 低 | 低 | 高 |
| 依赖 | 中（含 Pillow） | 小 | 大 |
| 适用 | 通用自动化 | 游戏/受保护窗口 | 表单、企业软件 |
| **结论** | MVP 用 | 备用 | 二期引入 |

### OCR：pytesseract vs PaddleOCR vs RapidOCR
| 维度 | pytesseract | PaddleOCR | RapidOCR |
|---|---|---|---|
| 中文准度 | 中 | **高** | 高 |
| 依赖体积 | **小** | 很大 | 中 |
| 安装难度 | 低（需装 exe） | 高 | **低** |
| **结论** | MVP 起步 | 备选 | **推荐**（准度/体积平衡最好） |

### 浏览器：Playwright vs Selenium
| 维度 | Playwright | Selenium |
|---|---|---|
| 等待/自动重试 | **内置** | 要手写 |
| 速度 | 快 | 中 |
| 安装 | 一条命令带浏览器 | 要管 driver |
| **结论** | **推荐** | 不推荐新项目 |

---

## 四、推荐方案

**MVP（第一/二优先级）**
```
pyautogui      鼠标键盘（坐标级）
mss            截图（比 Pillow 快）
pygetwindow    窗口列表/激活（轻）
RapidOCR       中文 OCR（体积与准度平衡最好）
opencv-python  模板匹配
pyperclip      剪贴板
```
理由：全部 `pip install` 即可，无 exe 依赖，体积可控，能跑通"记事本"闭环。

**二期（第三/四优先级）**
```
playwright     浏览器协议层操控
psutil         进程管理
watchdog       文件监控
winrt/plyer    系统通知
pywinauto      控件级操作（替代部分坐标点击）
```

**三期（自主决策层）**
```
自研：屏幕感知 / 任务规划 / 执行器 / 技能库
底层依赖：MVP + 二期的库
```

---

## 五、风险提示

| 风险 | 工具/动作 | 建议机制 |
|---|---|---|
| **系统级破坏** | 关机/重启/改注册表/删文件 | 强制二次确认 + 白名单 |
| **管理员权限** | `keyboard`、改服务、装软件 | 报告明确标注 `requires_admin` |
| **误操作用户桌面** | 所有坐标点击 | `pyautogui.FAILSAFE=True` + 快捷键急停 |
| **隐私泄露** | 截图/剪贴板/OCR | 截图先落盘到专用目录，不外发 |
| **依赖体积** | PaddleOCR/torch | 不作为默认依赖，按需可选 |
| **鼠标被抢占** | 长时自动化 | 提供「暂停/接管」开关，检测用户输入 |

**必须走 human-in-the-loop 的动作清单**：
关机、重启、删除文件、修改注册表、安装/卸载软件、发送消息、任何涉及支付/账号的操作。

---

## 六、与本项目的契合点

- 本项目**铁律是零第三方依赖**——引入上述库意味着**必须做成可选层**：
  依赖放 U 盘 `runtime/py-libs`，没装时工具自动隐藏/降级，核心不受影响。
- 现有 `capabilities/host/` 已有部分能力（apps/sysinfo/proc/notify/browser 等），
  需对比后决定「扩展」还是「新建 windows 子包」。
