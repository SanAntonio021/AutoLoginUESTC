# 技术说明

这份文档保存 AutoLoginUESTC 的运行参数和开发命令。普通用户按照 README 安装即可。

## Linux 服务管理

用 `sudo systemctl disable --now autologinuestc.service` 暂停并关闭开机启动。用 `sudo systemctl enable --now autologinuestc.service` 恢复。出现认证被拒绝时，核对账号后重新运行安装命令。用 `sudo journalctl -u autologinuestc.service -n 20` 在本机查看最近的状态变化。

彻底卸载时，先停用服务。确认下面是本工具安装的文件后，再删除程序和加密账号。请保留系统共用的凭据密钥。

```sh
sudo systemctl disable --now autologinuestc.service
sudo rm /etc/systemd/system/autologinuestc.service /etc/autologinuestc/campus.cred
sudo rm /usr/local/lib/autologinuestc/uestc_autologin.py /usr/local/lib/autologinuestc/autologinuestc_unix.py
sudo rmdir /etc/autologinuestc /usr/local/lib/autologinuestc
sudo systemctl daemon-reload
```

## macOS 登录项

启用后，程序把三个 Python 模块复制到 `~/Library/Application Support/AutoLoginUESTC`，并在 `~/Library/LaunchAgents` 注册 `com.github.SanAntonio021.AutoLoginUESTC.plist`。不要移除运行时使用的 Python。更新 Python 或程序后重新打开新版设置窗口并保存。停用并删除账号后，可移除上面的程序目录。

Linux 和 macOS 后台每 10 秒检查一次，网络错误时从 15 秒起逐步延长到 5 分钟。认证被拒绝时停止本次后台运行。当前使用教学区的 `ac_id=1`，不切换网络、不更改路由。

## 门户发现与登录

程序访问 `https://aaa.uestc.edu.cn`，读取同源跳转、`CONFIG.acid`、客户端 IP 和认证
主机。认证地址必须与门户同源。

当前教学区有线网使用 `ac_id=1`。程序会识别账号类型，并补全 `@dx-uestc` 或 `@dx`。
完整账号会直接使用。

`status`、`doctor` 和 `discover` 只读取状态。`once` 和 `monitor` 在门户报告离线后发送
登录请求。校园网下线仍在网页中操作。

## 双网卡自动登录

点击网络行可在下方展开账号设置。拖动行或使用 Alt 加上下方向键调整顺序，后台保存成功后刷新列表。保存前校验程序路径与开机任务。正常运行的任务继续使用，已就绪的任务会启动并检查运行状态。首次配置主账号或修复任务时才执行 SYSTEM 自检并注册任务。“设置”菜单中的后台检查和诊断报告用于排错。

双网卡模式下，仅当后台已确认校园网在线，且配套脚本在最近 15 秒内更新了出口状态、上次外网检测也显示该接口可用时，列表才区分“使用中”和“已就绪”。“使用中”表示 Clash 当前选择的出口。没有近期出口信息时只显示后台检查结果。非当前 Wi-Fi 显示“备用”，不代表已测试可用。

设置窗口每两秒读取本机最近一次后台检查的结果。Windows 后台默认在稳定时每 60 秒复查一次，界面在 90 秒未更新后显示检查已过期。未设置 Wi-Fi 账号时，主账号的状态来自默认线路。

在管理员设置窗口保存 Wi-Fi 账号后，现有 SYSTEM 监控任务收到本地文件变更通知后进入双网卡模式。任务已注册但未运行时，设置窗口会请求启动该任务。双网卡模式不依赖用户登录 Windows 后的浏览器窗口。无线网卡仍需由 Windows 连接到目标 Wi-Fi。

两条线路独立检查认证状态。程序按 Windows 接口类型、IPv4 地址和网关筛选网卡。某类网卡没有可用接口或有多张候选卡时，该线路等待下次检查，另一条线路继续运行。状态查询和登录请求均绑定接口索引和源地址，保留学校 HTTPS 域名和证书校验。有线线路连接失败时逐步延长重试间隔。启用 Wi-Fi 自动切换时，首次外网检查失败后约 5 秒复查。

仅在学校门户明确报告未认证时尝试登录。按 Windows 网络名称精确选择无线账号，提交前再次核对连接和凭据版本。账号被拒绝后，暂停重复提交该账号，直至重新保存配置或重启监控。服务器接受请求后仍通过原接口复查在线状态。无线结果写入受保护目录的 wifi-state.json。

无线配置的第 2 版格式将账号、名称映射、排序与自动切换开关一同加密。旧格式可直接读取，默认维持旧模式，启用自动切换或编辑后写入新版。降级前需恢复升级前的加密备份。

自动切换时，后台在无线接口上单独验证两个外网目标的 TLS 证书。任一成功即可判为可用。已连接的网络连续两轮失败才尝试其他网络。切换请求发出后等待关联，15 秒仍未完成时尝试恢复原可用网络。失败网络通常等待 180 秒再试，切换后至少等待 60 秒再尝试更高优先级。Windows 允许时先查缓存的可用网络，无法读取时尝试已授权的配置，单网卡可能短暂断流。

列表顺序由应用管理，不改 Windows 系统配置文件顺序。当前 Wi-Fi 排在有线之前且通过联网检查时，后台在 HKLM 下的 SOFTWARE\AutoLoginUESTC 更新 PreferWifiUntil，内容只有 45 秒内有效的截止时间。保持无线优先时，每 20 秒在本机续期一次，续期不触发联网检查。Windows 后台首次取得线路状态、发现认证掉线或线路可用性变化时，会在同一位置更新 `NetworkChange`。它只保存时间戳，不含账号和网络名称。通知写入失败不影响认证。

配套的 ClashNetworkFailover 收到网络、认证或 TUN 变化通知后，会独立检测两张网卡，只调整 Mihomo 运行时出口。网络稳定时，脚本每 10 秒刷新本地出口状态，每 60 秒复查外网，防止漏掉网线仍连接但上游中断的情况。自动登录程序可以独立运行。没有配套脚本时，有线和无线出口仍由系统或代理决定。

自动登录仅用于标准成电门户和已有的开机任务。独立的手动入口 `AutoLoginUESTC-WiFi.exe` 仍使用 Edge 打开无线认证页。加上 `--check` 只验证无线门户表单是否可用，不提交登录，也不启动浏览器。退出码 0 表示检测到表单，1 表示未检测到或检查失败，2 表示运行环境或参数不适用。

## 开机任务

启用自动登录后创建以下 Windows 计划任务：

```text
\AutoLoginUESTC\Monitor
```

任务参数：

- 以 `SYSTEM`、`ServiceAccount`、最高权限运行。
- 开机 30 秒后启动。
- 电池供电时也可以运行。
- 程序崩溃后每 60 秒重启，最多 3 次。
- 不设置执行时限。
- 启动条件不依赖现有互联网连接。

当前源码中的 Windows SYSTEM 任务启动时先检查一次。之后监听 IPv4 接口和地址变化、Windows 网络配置和联网状态、Wi-Fi 连接与断开、系统唤醒，以及本机账号配置的保存和删除。程序把半秒内的连续网络通知合并为一次检查。只有配置文件的修改时间变化才会触发设置检查，写入状态文件和日志不会造成循环检查。

网络正常时，校园网认证和已启用的无线联网检测默认每 60 秒复查一次。如果配置的 `check_interval_seconds` 更长，则沿用该值。某项通知不可用时会记录警告，定时检查仍然生效。如果校园网在连接保持正常时撤销认证，系统可能不发通知，需要等下一次复查才能发现。单账号登录失败后，重试间隔从 15 秒逐步增加到 300 秒。普通前台命令行监控仍按原配置计时。
全局命名互斥量用于阻止多个监控进程同时运行。

## 文件位置和权限

```text
C:\Program Files\AutoLoginUESTC\     程序和随包文档
C:\ProgramData\AutoLoginUESTC\      配置、凭据、状态和日志
```

`ProgramData` 私有目录关闭 ACL 继承，只允许 `SYSTEM` 和本机 `Administrators` 完全
访问。密码使用机器级 DPAPI 加密。DPAPI 和目录 ACL 共同保护凭据。

`state.json` 只保存版本、时间、在线状态、最后动作、错误码和运行身份。日志使用同样的
脱敏规则。账号、密码、客户端 IP 和完整门户响应不写入这些文件。

密码由已提权的图形向导直接保存，不经过命令行参数、环境变量、临时文件或进程间消息。
向导不读取浏览器密码库、Cookie、LocalStorage 和浏览器保存的表单数据。

## CLI

安装版：

```powershell
& 'C:\Program Files\AutoLoginUESTC\AutoLoginUESTC-CLI.exe' discover
& 'C:\Program Files\AutoLoginUESTC\AutoLoginUESTC-CLI.exe' status
& 'C:\Program Files\AutoLoginUESTC\AutoLoginUESTC-CLI.exe' doctor
& 'C:\Program Files\AutoLoginUESTC\AutoLoginUESTC-CLI.exe' startup status
& 'C:\Program Files\AutoLoginUESTC\AutoLoginUESTC-CLI.exe' startup self-test
& 'C:\Program Files\AutoLoginUESTC\AutoLoginUESTC-CLI.exe' acceptance-report --output .
```

源码入口：

```powershell
py -3 .\uestc_autologin.py status
py -3 .\uestc_autologin.py doctor
py -3 .\uestc_autologin.py once
py -3 .\uestc_autologin.py monitor
```

`startup self-test` 会创建一个短期 SYSTEM 任务，用该身份解密机器凭据并检查门户状态
和 challenge。检查结束后删除短期任务。

## 更新与卸载

卸载程序会询问是否删除机器凭据：

- 选择删除：移除任务、程序、配置、凭据、状态和日志。
- 选择保留：移除任务、程序、状态和日志，保留配置与凭据。

更新时，安装器先停止旧任务并保留配置与凭据，然后替换程序并运行 SYSTEM 自检。自检
通过后恢复原任务。自检失败时任务保持停用。

## 测试与构建

```powershell
py -3 -m unittest discover -s tests -v
py -3 tools\security_scan.py
py -3 -m pip install -r requirements-build.txt
.\build\build_windows.ps1 -Clean
.\build\build_installer.ps1
```

GitHub Actions 按推送或合并请求中改动的文件选择平台。Windows 客户端和安装包改动只运行 Windows 构建，Linux 服务文件只触发 Linux，Mac 客户端只触发 macOS。Linux 和 Mac 共用的代码与测试会触发这两个平台，公共认证模块和对应测试会触发三个平台。只更新说明文档和校验清单时不会占用 Mac 机器。

要单独补测 Apple 芯片 Mac，在 Actions 中打开 macOS，选择 Run workflow，保留 main 分支，架构选 `arm64`。可填发布标签（例如 `v0.8.0`）测试该版本的源码，留空则测试所选分支的代码。手动运行不受文件筛选限制。

构建使用 PyInstaller `6.21.0` 的 `onedir` 模式和 Inno Setup `6.7.3`。GitHub Actions
运行单元测试、敏感信息扫描、程序构建、安装和卸载检查，并生成 `SHA256SUMS.txt`。

第一版安装包没有代码签名。安装前按照 [`../SMARTSCREEN.md`](../SMARTSCREEN.md) 核对
SHA-256。

## 验收

发布前按照 [`../ACCEPTANCE.md`](../ACCEPTANCE.md) 完成两台 Windows 11 x64 电脑的
安装、SYSTEM 自检、网页下线恢复、重启恢复、卸载和脱敏报告检查。真实下线、计划任务
安装和重启测试由用户当次确认后执行。
