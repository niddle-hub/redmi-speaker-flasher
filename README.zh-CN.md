# Redmi PC Speaker Flasher

[English](README.md) | [Русский](README.ru.md) | **中文**

一个透明、小巧的 Windows 工具，用于关闭（或恢复）**Redmi 电脑音箱**（小米 USB/蓝牙桌面音箱，**MV-Silicon BP10**
芯片）响亮的**开机提示音**。无需 Zadig，无需安装驱动，无需管理员权限。

> 普通用户只需一个窗口、点一下鼠标；AI 代理和脚本使用带 JSON 输出的命令行界面。
> 完整的通信协议见 [docs/protocol.md](docs/protocol.md)（英文）。

> **非官方项目**，与小米、Redmi、MV-Silicon 无关。本仓库不包含任何厂商二进制文件或固件镜像：工具会自行从
> 小米官方服务器下载压缩包，并在刷写前校验 **SHA-256**。

---

## 功能

* **一键操作**：运行 `RedmiSpeakerFlasher-GUI.exe`，选择“无开机提示音（官方）”，点击 **FLASH**，约 1 分 45 秒完成。
* **无需 Zadig**：Windows 10/11 会为引导模式（`0000:2244`）自动加载 HidUsb 驱动，工具直接通过它通信；
  如果之前用 Zadig 装过 WinUSB，也仍然可用。
* **只用官方固件**：从 `ics-resources.xiaomi.com` 下载官方压缩包，校验压缩包和固件的 SHA-256 / CRC16 后
  才刷写，并缓存到本地；也可以指定自己的 `.mvax` 文件。
* **完全透明**：每个 USB 数据包都会写入日志文件（界面中可展开查看），出错信息支持英文和俄文。
* **安全**：引导加载区 FlashBoot 永远不会被擦除或重写；即使中途断开，重新执行一次刷写即可。
* **Windows 重命名**：修改音箱在 Windows 声音设置中的显示名称（无需管理员权限，重新插拔后生效）。

**支持的硬件：** Redmi 电脑音箱 / Redmi PC Speaker，USB ID `2717:5086`，引导模式 `0000:2244`，固件容器
MVAX。其他小米音箱**未经测试**，风险自负。**系统要求：** Windows 10 / 11 (x64)。

---

## 快速开始（普通用户）

1. 从 Releases 页面下载 `RedmiSpeakerFlasher-GUI.exe` 并运行。
2. 用支持数据传输的 USB 线把音箱连接到电脑。状态栏变绿后，选择 **Without startup voice (official)**
   （无开机提示音），点击 **FLASH** 并确认。
3. 刷写过程中不要拔线，音箱会静音约两分钟。完成后音箱会回到音频模式。
4. 如果提示重新插拔 USB 线：固件其实已经写入成功，只是音箱没有自动重启，拔插一次即可。

想恢复出厂提示音，选择 **With startup voice (factory)** 再刷一次即可。

### 从源码运行

```powershell
python -m pip install -e .
redmi-flasher-gui          # 图形界面
redmi-flasher --help       # 命令行
```

---

## 命令行（CLI）

```powershell
redmi-flasher detect --json
redmi-flasher fw-info --firmware noremind --json
redmi-flasher diag --jump --json
redmi-flasher flash --firmware noremind --json       # 关闭开机提示音
redmi-flasher restore-voice --json                   # 恢复出厂提示音
redmi-flasher flash --file C:\path\to\custom.mvax --json
redmi-flasher rename --name "Desk Speaker" --json
```

`--json` 表示在标准输出逐行输出 JSON 对象（`log` / `progress` / `result` / `error` 事件）。`detect --json`
只输出一个扁平的状态对象，即使没找到音箱也以退出码 0 结束。`--json` 和 `--lang en|ru` 可以写在子命令前后。

| 退出码 | 含义 |
|---|---|
| 0 | 成功 |
| 1 | 其他错误（协议错误、FlashBoot 保护、参数错误、用户中断） |
| 2 | 未找到音箱 |
| 3 | 驱动或权限问题 |
| 4 | 固件文件错误（不是 MVAX、CRC/SHA-256 不匹配、下载失败） |
| 5 | 写入时音箱从 USB 消失——可以安全地重新执行 `flash` |
| 6 | 固件已写入，但音箱 30 秒内没有启动——请重新插拔 USB 线，然后运行 `detect` |

面向 AI 代理的完整约定（字段、事件、流程）见 [AGENTS.md](AGENTS.md)。

---

## 官方固件

| 项目 | 值 |
|---|---|
| 压缩包 | `https://ics-resources.xiaomi.com/ics-resources/others/668620d50fb9e85d4a50355f.zip` |
| 压缩包 SHA-256 | `5F75AFD640A36AFF10B04824E9241C896BD57CDB47E9B23A223C2FDDE15775B6` |
| `noremind`（无提示音） | `YM_BT983(N_REMIND)_E08_20240628_V39_1048B2_0x7331.MVAX` · SHA-256 `06F8E6A1662F3C7C5940F1B2189067AA8EE8DA6BC3668567D396E96AFC7F9329` · CRC16 `0x0141` |
| `remind`（出厂提示音） | `YM_BT983_E08_20240621_V39_1048B2_0xD4E2.MVAX` · SHA-256 `CC553A19C02095950409DE509B0806BE24351052A827090EECE6AD7A086DE7D3` · CRC16 `0x2a88` |

压缩包内的文件按**内容哈希**匹配，而不是按文件名。缓存、日志和状态保存在
`%LOCALAPPDATA%\redmi-speaker-flasher\`（可用 `REDMI_FLASHER_DATA_DIR` 修改）。

---

## 开发

```powershell
python -m pip install -e ".[dev]"
python -m pytest -q                      # 离线测试（Windows）
powershell -ExecutionPolicy Bypass -File packaging\build.ps1   # 生成 release\*.exe
```

协议细节、逆向过程与验证状态见 [docs/protocol.md](docs/protocol.md) 和
[docs/reverse-engineering.md](docs/reverse-engineering.md)。许可证：MIT。
