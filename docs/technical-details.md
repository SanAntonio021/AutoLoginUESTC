# 技术说明

这份文档保存 AutoLoginUESTC 的运行参数和开发命令。普通用户按照 README 安装即可。

## 门户发现与登录

程序访问 `https://aaa.uestc.edu.cn`，读取同源跳转、`CONFIG.acid`、客户端 IP 和认证
主机。认证地址必须与门户同源。

当前教学区有线网使用 `ac_id=1`。程序会识别账号类型，并补全 `@dx-uestc` 或 `@dx`。
完整账号会直接使用。

`status`、`doctor` 和 `discover` 只读取状态。`once` 和 `monitor` 在门户报告离线后发送
登录请求。校园网下线仍在网页中操作。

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

监控进程每 10 秒检查一次门户。登录失败后，重试间隔从 15 秒逐步增加到 300 秒。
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

构建使用 PyInstaller `6.21.0` 的 `onedir` 模式和 Inno Setup `6.7.3`。GitHub Actions
运行单元测试、敏感信息扫描、程序构建、安装和卸载检查，并生成 `SHA256SUMS.txt`。

第一版安装包没有代码签名。安装前按照 [`../SMARTSCREEN.md`](../SMARTSCREEN.md) 核对
SHA-256。

## 验收

发布前按照 [`../ACCEPTANCE.md`](../ACCEPTANCE.md) 完成两台 Windows 11 x64 电脑的
安装、SYSTEM 自检、网页下线恢复、重启恢复、卸载和脱敏报告检查。真实下线、计划任务
安装和重启测试由用户当次确认后执行。
