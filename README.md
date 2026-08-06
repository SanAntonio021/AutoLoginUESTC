# AutoLoginUESTC

适用于 Windows 11 x64 的成电校园网自动登录工具。

本项目 Fork 自 [`b71db892/AutoLoginUESTC`](https://github.com/b71db892/AutoLoginUESTC)。
保留原项目名称和登录算法，增加中文界面、Windows 安装程序和开机自动登录。

## 为什么需要它

成电教学区的有线校园网，电脑每次重启后都要重新登录。人在电脑旁边时，打开网页登录
一次就行。电脑放在实验室，人在校外时，校园网会停在登录页面，ToDesk 也连不上。

AutoLoginUESTC 会在 Windows 开机后检查校园网。校园网还没登录时，程序会自动登录。
用户设置一次，之后交给后台任务运行。

成电的[上网指南](https://netunion.org/2024/uestc-internet/)写着“重新启动电脑也必须重新
登录”。也有成电用户记录了寒假远程使用教研室电脑时，怎样设置开机自动连接校园网。
详细资料见[为什么需要自动登录](docs/background.md)。

## 当前进度

`v0.4.0` 的程序和安装包已经做完。目前已确认：

- 可以在 `aaa.uestc.edu.cn`、`ac_id=1` 的校园网环境中重新登录。
- 中文设置界面、密码保存、后台检查和安装程序可以正常运行。
- 源码测试和安装包构建检查可以自动运行。

正式发布前还要完成两项测试：

- 电脑重启后，用户还没登录 Windows 时，校园网已经恢复。
- 在第二台没有安装 Python 的 Windows 11 x64 电脑上完成安装、重启和卸载。

这两项测试通过后，再把 GitHub PR 和 Release 从草稿改成正式发布。

## 安装

从 Draft（测试版）Release 下载：

- `AutoLoginUESTC-v0.4.0-windows-x64-setup.exe`
- `SHA256SUMS.txt`

先按照 [`SMARTSCREEN.md`](SMARTSCREEN.md) 核对文件，再运行安装程序。默认安装位置是：

```text
C:\Program Files\AutoLoginUESTC
```

## 第一次使用

1. 打开 AutoLoginUESTC。
2. 输入学号、密码和确认密码。
3. 点击“保存并启用自动登录”。
4. 看到“自动登录已启用”后即可关闭窗口。

账号框通常只填学号。程序会自动补上校园网要求的 `@dx-uestc` 或 `@dx`。使用特殊账号
时，也可以直接填写完整账号。

## 开机后怎样运行

启用自动登录后，Windows 每次开机都会在后台启动检查任务。任务等待 30 秒，再检查
校园网是否已经登录。发现掉线后，程序会自动登录。

图形界面可以直接关闭，无需一直开着。后台任务在线时每 10 秒检查一次校园网。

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
- [验收步骤](ACCEPTANCE.md)：发布前需要完成的测试。

## 源码运行

保留原项目的命令行入口：

```powershell
py -3 .\uestc_autologin.py status
py -3 .\uestc_autologin.py once
py -3 .\uestc_autologin.py monitor
```

更多命令和构建方法见[技术说明](docs/technical-details.md)。

## 许可与来源

项目使用 [`LICENSE`](LICENSE) 中的 MIT License。第三方来源和许可见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
