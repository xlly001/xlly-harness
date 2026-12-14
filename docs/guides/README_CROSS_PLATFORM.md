# XLLY 跨平台运行说明

> 适用：Windows CMD / PowerShell、Linux、macOS、Android(Termux)
> 原则：**零第三方依赖**，不需要 pip install 任何包；配置一律明文。

---

## 一、装 Python

| 平台 | 做法 |
|---|---|
| Windows | 官网装 Python 3.10+，安装时勾选 **Add python.exe to PATH**；装了 U 盘便携版的话会自动用盘上的 `runtime/winpython`，无需装 |
| Linux | `sudo apt install python3`（Debian/Ubuntu）/ `sudo dnf install python3`（Fedora） |
| macOS | `xcode-select --install`，或 `brew install python3` |
| Android | 装 Termux 后 `pkg install python` |

版本要求 **3.10 或更高**（启动时会自检，低了会提示）。

---

## 二、配置 API Key（明文，严禁加密）

编辑 `data/secrets.toml`（没有就手动建）：

```toml
[openai]
api_key = "sk-你的key"

[providers]
[providers.deepseek]
api_key = ""
base_url = "https://api.deepseek.com/v1"

[providers.xiaomi]
api_key = ""
base_url = "https://api.xiaomimimo.com/v1"
```

- **明文存放**，不做任何加密/解密。这是有意为之：U 盘换机器、换系统都能直接读。
- 文件不存在时，首次启动会交互式引导你填 base_url 和 key，填完写回。
- 因为明文，**别把 U 盘借人**；U 盘文件系统也存不了 600 权限。

---

## 三、启动

| 平台 | 命令 |
|---|---|
| Windows | 双击 `xlly.bat`（或根目录的 `启动-Windows.bat`） |
| Linux / macOS | `bash xlly.sh` |
| Android/Termux | `bash 启动-Termux.sh` |

启动脚本都会：
- 设 `chcp 65001` / `PYTHONUTF8=1`（防中文乱码）
- 设 `PYTHONPATH`，让 `xlly_harness` 包能被找到
- 出错时 `pause`（Windows），防止窗口一闪而过看不到报错

---

## 四、动画与配色开关

| 环境变量 | 作用 |
|---|---|
| `XLLY_ANIM=off` | 关掉所有动画（管道、CI、录屏推荐） |
| `XLLY_ANIM_FPS=30` | 手动指定帧率（4~30） |
| `XLLY_ANIM_FRAMES=ascii` | 强制 ASCII 帧集（老终端字形缺失时用） |
| `NO_COLOR=1` | 通用约定：不上色 |

系统会自动判断：非 TTY、管道、`TERM=dumb` 一律降级为纯文本，**绝不因为终端不支持就崩**。
可用 `python3 scripts/verify_degrade.py` 自测降级是否正常。

---

## 五、跨平台兼容层

所有系统差异都收口在 `xlly_harness/utils/os_compat.py`，业务代码不要各自 `import platform`：

| 函数 | 用途 |
|---|---|
| `is_windows()` / `is_android()` / `system_name()` | 系统判定 |
| `get_terminal_width()` | 安全取宽度（替代裸调 `os.get_terminal_size`） |
| `get_temp_dir()` / `normalize_path()` | 临时目录与路径归一（不要硬编码 `/tmp`） |
| `shell_popen()` | Windows 走 `cmd.exe /c`，POSIX 走 shell |
| `popen_platform_kwargs()` | Windows `CREATE_NEW_PROCESS_GROUP`，POSIX `start_new_session` |
| `enable_windows_vt()` | 打开 cmd 的 ANSI 支持 |
| `init()` | 启动时调一次 |

---

## 六、常见问题

**双击没反应？**
exFAT/FAT32 没有执行位，U 盘上的脚本要用 `bash xxx.sh` 显式调用。

**中文乱码？**
`.bat` 已 `chcp 65001`；若仍乱码，把系统区域设置的「Beta: 使用 Unicode UTF-8」打开。

**颜色变成 `←[36m` 这种？**
cmd 没开 VT 支持，`os_compat.enable_windows_vt()` 会自动尝试；不行就用 Windows Terminal。

**报错一闪而过？**
启动脚本末尾有 `pause`，若手动跑 `python -m` 则不会停，看控制台输出。
