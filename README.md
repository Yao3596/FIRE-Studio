# AULA FIRE-100 Inspector

检查 FIRE-100 连接接口和原厂软件保存的配置，并提供显式启用的有线灯效与亮度往返测试。适用于 Windows 10/11、Python 3.9+，无需安装第三方 Python 包。

## 运行

在此目录打开 PowerShell：

```powershell
python run.py
python run.py --json
python plan_lighting.py --brightness 4
```

如果原厂程序安装在其他位置，可指定数据库与语言文件：

```powershell
python run.py --db 'D:\path\AULA FIRE-100_datav1.db' --language 'D:\path\2052.lan'
```

运行测试：

```powershell
python -B -m unittest discover -s tests -v
```

## 数据来源与边界

- 连接信息来自 Windows PnP。工具按原厂 `config.xml` 识别有线 `0C45:800A MI_00` 和 2.4G `05AC:024F MI_03`。检测到 2.4G 接收器，不等于已经确认键盘正在与它通信。
- 配置来自原厂软件的 SQLite 数据库，默认位于 `%LOCALAPPDATA%\AULA FIRE-100 Driver Files\db\AULA FIRE-100_datav1.db`。它是软件保存的状态，不能保证与键盘内存完全一致。
- `run.py` 只读数据库和 Windows 设备信息，不发送 HID 报文；`plan_lighting.py` 只生成离线计划。只有显式运行 `trial_brightness.py --trial` 或 `trial_mode.py --trial` 才会向键盘发送灯效报文。所有命令都不写原厂数据库，也不启动、关闭或替换原厂程序。
- 目前没有经过验证的 FIRE-100 设备端灯效、按键或档案回读命令，因此这一版不显示“设备实时配置”。
- `plan_lighting.py` 仅根据原厂数据库生成有线灯效报文计划。`--brightness 4` 只改变计划中的数值，不向键盘发送报文，也不修改数据库。

## 有线亮度往返测试

测试程序会先将亮度设为目标值，停留 3 秒，再发送原厂数据库中保存的原亮度。它不会修改数据库。先运行离线计划并确认原值，再保存并正常退出原厂 `DeviceDriver.exe`，保持 USB 有线连接：

```powershell
python plan_lighting.py --brightness 4
python trial_brightness.py --trial --brightness 4
```

没有 `--trial` 时，测试程序不会访问硬件；原厂程序仍运行时也会拒绝发送。当前保存的“单点亮”灯效需要按键才容易观察，测试的 3 秒内可按几下键。设备返回 ACK 不能单独证明灯光效果正确；即使恢复报文未报错，也请目视确认最终亮度。如果程序提示恢复失败，重新打开原厂软件并应用原配置。

## 有线灯效切换测试

当前原厂数据库保存的活动灯效是 mode 2“单点亮”，mode 1“静态恒亮”的其他灯效参数与其相同。下面的实验命令会切到静态恒亮 5 秒，再尝试恢复单点亮；只支持这对已核对的模式。测试前正常退出原厂软件，并确认键盘通过 USB 数据线连接：

```powershell
python trial_mode.py --trial --mode 1
```

若 2.4G 接收器也插着，先暂时拔下，并确认键盘仍可通过 USB 输入。目视确认是否曾持续亮灯，以及最终是否回到原来的单点亮。ACK 成功只能说明设备回应，不等于灯效已变化。

## 本机检查结果（2026-11-29）

本机检测到 2.4G 接收器；用户随后接入 USB 数据线并切到有线档，工具也检测到有线接口。原厂数据库的启用档案为 1，启用灯效代码 `522`，中文名称为“单点亮”。这些是检查时的快照，后续运行结果以程序实时输出为准。接口细节见 [协议证据](docs/protocol-evidence.md)。
