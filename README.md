# AutoLoginUESTC

电脑重启或校园网掉线后，AutoLoginUESTC 会检查成电校园网，发现需要认证时自动登录。

**Windows 11 x64** 稳定版支持有线与 Wi-Fi 分别登录、多个 Wi-Fi 按优先级切换。**Linux 和 macOS** 可用 [v0.8.0 源码试用版](#linux-和-macos)，先支持默认线路的单账号登录。

[下载 v0.8.0 安装包和校验文件](https://github.com/SanAntonio021/AutoLoginUESTC/releases/tag/v0.8.0) · [安装说明](#安装) · [更新记录](CHANGELOG.md)

本项目 Fork 自 [`b71db892/AutoLoginUESTC`](https://github.com/b71db892/AutoLoginUESTC)。
保留原项目名称和登录算法，增加中文界面、Windows 安装程序和开机自动登录。

## Linux 和 macOS

[下载 v0.8.0 源码](https://github.com/SanAntonio021/AutoLoginUESTC/archive/refs/tags/v0.8.0.zip)，解压后在终端进入源码目录。需要 Python 3.10 或更新版本，无需安装第三方 Python 包。校园网实机登录和断网恢复还待验证，第一次请在设备旁测试，保留其他远程访问方式。

**Linux 服务器和 ARM64 板卡**需要 systemd 250 或更新版本及 `systemd-creds`，例如 Ubuntu 24.04、Debian 12。在可信的源码目录运行以下命令，按提示输入账号和两次密码。输入时不显示字符。

```sh
sudo /usr/bin/python3 -I -B autologinuestc_unix.py install
```

安装后立即启动，重启后无需登录桌面。用 `systemctl status autologinuestc.service` 查后台状态。修改账号或更新版本时重新运行安装命令。[暂停和卸载](docs/technical-details.md#linux-服务管理)

**Mac** 请安装 [python.org 的 macOS 版 Python](https://www.python.org/downloads/macos/)，在终端运行下面的命令打开设置窗口，无需 sudo。

```sh
python3 -I -B autologinuestc_unix.py gui
```

填好账号和密码，点“保存并启用自动登录”。允许访问登录钥匙串后可以关闭窗口。以后每次登录 Mac 的桌面时自动启动，注销后停止。需要停用时在同一窗口点“停用并删除账号”。重启后停留在 FileVault 解锁页或系统登录界面时无法运行。

两个系统都可用 `python3 -I -B autologinuestc_unix.py status` 只查校园网状态。适用于教学区 `aaa.uestc.edu.cn`，使用系统默认线路。只填学号时默认补上 `@dx-uestc`，其他后缀请填完整账号。请先让系统连上网线或 Wi-Fi。认证被拒绝时程序会暂停，请核对账号和同时在线设备数后重新启用。

欢迎在 [GitHub Issues](https://github.com/SanAntonio021/AutoLoginUESTC/issues) 反馈系统版本、设备型号、联网方式和故障现象。请勿上传账号、密码、认证页面或完整日志。

## 为什么需要它

成电教学区的有线校园网，电脑每次重启后都要重新登录。人在电脑旁边时，打开网页登录
一次就行。电脑放在实验室，人在校外时，校园网会停在登录页面，ToDesk 也连不上。

AutoLoginUESTC 会在 Windows 开机后检查校园网。校园网还没登录时，程序会自动登录。
用户设置一次，之后交给后台任务运行。

插着网线时，电脑能上网，备用 Wi-Fi 却可能还停在认证页。拔掉网线才发现，远程连接就断了。配置两个不同的校园网账号后，程序会分别通过有线和无线网卡检查并登录。只有一个账号也可以继续使用原来的开机自动登录。

成电的[上网指南](https://netunion.org/2024/uestc-internet/)写着“重新启动电脑也必须重新
登录”。也有成电用户记录了寒假远程使用教研室电脑时，怎样设置开机自动连接校园网。
详细资料见[为什么需要自动登录](docs/background.md)。

## Windows 设置有线和备用 Wi-Fi

1. 首次打开时先保存有线主账号。连接校园 Wi-Fi 后点右上角“＋”，核对网络名，输入另一个学号和两次密码，再点“添加”。运营商后缀不同请填完整账号。
2. 添加其他 Wi-Fi 时，选择 Windows 已保存的网络。可选已有无线账号共用，也可选“填写或更改账号”单独设置。点击网络行可修改账号或移除 Wi-Fi。更新共用账号的密码会影响使用它的所有网络。
3. 上下拖动网络行，松开即保存，排在最上面的网络优先。也可选中一行后按 Alt 加上下方向键调整。首次添加无线账号时默认开启自动切换，已有配置保留原开关。
4. 在“设置”中可暂停自动切换、刷新网络、检测校园网、检查后台运行或导出诊断报告。暂停切换后仍会自动登录。移除 Wi-Fi 不会删除 Windows 的无线配置。移除最后一个 Wi-Fi 后，主账号恢复使用默认线路。

关闭设置窗口后，原有 Windows 开机任务继续运行。无线切换使用一张无线网卡及 Windows 已为所有用户保存的网络。切换会短暂中断无线连接。遇到列表外已连接的 Wi-Fi 时，程序不主动切走，也不提交无线账号。

把最常用、最稳定的 Wi-Fi 拖到其他 Wi-Fi 前面。即使当前 Wi-Fi 能上网，开启自动切换后，程序仍会尝试恢复排在它前面的网络。若只想自动登录，在“设置”中取消勾选“自动切换并恢复”。

安装包可以在多个 Wi-Fi 之间切换。有线和无线同时在线时，Windows 或代理软件决定上网流量走哪张网卡。列表中的有线位置只有配合另行配置的 ClashNetworkFailover 脚本才会影响 Clash 出口，该脚本未随安装包提供。详见[双网卡说明](docs/technical-details.md#双网卡自动登录)。

## 测试情况

Windows 版通过 113 项本地测试。本机升级后，有线和 Wi-Fi 均已登录。网络稳定时，两次确认在线的间隔分别为 61 秒和 65 秒。断线恢复和切换使用模拟测试，未实际断网、重启或唤醒。Linux 和 macOS 仍待校园网实机验证。

旧版 v0.4.0 的重启和掉线恢复实测见[验收记录](ACCEPTANCE.md)。

## 安装

从 [v0.8.0 发布页](https://github.com/SanAntonio021/AutoLoginUESTC/releases/tag/v0.8.0) 的 Assets 下载以下两个文件。

- `AutoLoginUESTC-v0.8.0-windows-x64-setup.exe` 是 Windows 安装程序。
- `SHA256SUMS.txt` 用来核对安装包是否完整。

先按照 [`SMARTSCREEN.md`](SMARTSCREEN.md) 核对文件，再运行安装程序。安装器会固定
使用下列位置，不支持选择其他目录：

```text
C:\Program Files\AutoLoginUESTC
```

公开 Release 不提供可直接运行的 Windows ZIP。GitHub 自动生成的 “Source code (zip)” 和
“Source code (tar.gz)” 是开源代码快照，不是 Windows 安装包。

从旧版升级后，打开 AutoLoginUESTC。如果显示“后台任务未启动”，点“启用自动登录”即可，无需重新填写已保存的账号。

## 第一次使用

1. 打开 AutoLoginUESTC。
2. 输入学号、密码和确认密码。
3. 点“保存并启用有线”。
4. 看到“自动登录已启用”后即可关闭窗口。

账号框通常只填学号。程序会自动补上校园网要求的 `@dx-uestc` 或 `@dx`。使用特殊账号
时，也可以直接填写完整账号。

## 开机后怎样运行

启用自动登录后，Windows 每次开机都会在后台启动检查任务。任务等待 30 秒，再检查
校园网是否已经登录。发现掉线后，程序会自动登录。

图形界面可以直接关闭，无需一直开着。Windows 后台任务会在网卡连接变化、切换 Wi-Fi 或电脑唤醒时检查校园网。网络稳定时默认每分钟复查一次，不需要安装 Clash。

ToDesk 等远程软件需要提前安装，并设置为随 Windows 自动启动。AutoLoginUESTC 负责
恢复校园网，Windows 登录和远程软件继续使用电脑原有的设置。

## 账号和密码

账号和密码在中文界面中手动输入。密码由 Windows 加密保存，存放在本机受保护的目录
中。状态文件和日志只记录运行结果，不记录账号、密码和客户端 IP。

卸载时可以选择同时删除账号和密码，也可以留给下次安装使用。

## 更多说明

- [为什么需要自动登录](docs/background.md)：学校资料、实际使用案例和相关项目。
- [技术说明](docs/technical-details.md)：后台任务、CLI、文件权限、更新和构建命令。
- [安全说明](SECURITY.md)：密码保存和日志处理方式。
- [Windows 安全提示](SMARTSCREEN.md)：安装包校验和 SmartScreen 说明。
- [v0.4.0 验收记录](ACCEPTANCE.md)：已经完成的实体机测试和后续兼容性检查。
- [更新记录](CHANGELOG.md)：版本差异与发布范围。

## Windows 源码运行

保留原项目的命令行入口，供开发和审查使用：

```powershell
py -3 .\uestc_autologin.py status
py -3 .\uestc_autologin.py once
py -3 .\uestc_autologin.py monitor
```

更多命令和构建方法见[技术说明](docs/technical-details.md)。
源码目录不用于创建 SYSTEM 开机任务；普通用户请使用 Release 中的安装程序。

## 许可与来源

项目使用 [`LICENSE`](LICENSE) 中的 MIT License。第三方来源和许可见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
