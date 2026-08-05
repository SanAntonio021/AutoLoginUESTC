# AutoLoginUESTC

Windows 11 x64 无人值守增强版。

本项目是 [`b71db892/AutoLoginUESTC`](https://github.com/b71db892/AutoLoginUESTC)
的 Fork。保留上游项目名称、Fork 关系、SRun 认证算法和源码使用方式；新增 Windows
图形向导、独立程序、受保护的开机任务和脱敏验收报告。项目没有 Logo。

## 当前状态

`v0.4.0` 代码和构建流程已实现，正式发布仍受两台实体电脑验收约束。当前已经确认：

- `https://aaa.uestc.edu.cn`、`ac_id=1` 的单次离线恢复通过。
- 自动发现同源门户、`CONFIG.acid`、客户端 IP、认证主机和账号域。
- 跨域跳转或跨域认证地址会在跟随前被拒绝。
- 源码单元测试和无特权构建检查可自动运行。

尚未完成的发布门槛：本机 SYSTEM 开机任务、真实重启恢复，以及第二台无 Python 的
Windows 11 x64 电脑验收。通过前，Draft PR 和 Draft Release 都不应转为正式发布。

## 安装与首次配置

从 Draft Release 下载同一版本的以下文件，并先按 [`SMARTSCREEN.md`](SMARTSCREEN.md)
核对 SHA-256：

- `AutoLoginUESTC-v0.4.0-windows-x64-setup.exe`
- `SHA256SUMS.txt`

安装程序请求管理员权限，默认安装到：

```text
C:\Program Files\AutoLoginUESTC
```

安装后打开无 Logo 中文向导，在同一区域输入学号、密码和确认密码，然后点击
“保存并启用自动登录”。门户检测、凭据保存、SYSTEM 自检和开机任务创建由程序依次
完成；成功后输入框自动收起，只显示“自动登录已启用”。

账号框通常只需填写学号。向导会从只读门户状态识别账号类型，并在后台补全门户要求的
`@dx-uestc` 或 `@dx`；界面不再单独显示容易误解的账号后缀。特殊账号仍可直接输入
完整形式。密码只在已提权向导进程中输入，不会通过命令行参数、环境变量、临时文件或
进程间消息传递。

门户地址、开机任务状态、后台检查和诊断报告位于折叠的“高级工具”中，普通首次设置
不需要操作这些项目。

向导不读取浏览器密码库、Cookie、LocalStorage 或保存的表单数据。

## 开机认证

启用后创建：

```text
\AutoLoginUESTC\Monitor
```

任务以 `SYSTEM`、`ServiceAccount`、最高权限运行；开机延迟 30 秒；不要求 Windows
先具备互联网；允许电池运行；程序崩溃后每 60 秒重启，最多 3 次；不设执行时限。
监控进程在线时每 10 秒检查一次门户，通常约 5 秒、最慢约 10 秒发现离线；使用全局
互斥量，并在登录失败后按 15 至 300 秒指数退避。

程序只恢复校园网门户认证。它不会：

- 登录 Windows；
- 安装或配置 ToDesk、Tailscale 等远控软件；
- 启用、禁用或重置网卡；
- 修改路由、DNS 或代理；
- 主动注销校园网。

ToDesk 等远控服务必须由用户提前安装并设置为 Windows 服务自动启动。

## 文件与权限

```text
C:\Program Files\AutoLoginUESTC\     程序和随包文档
C:\ProgramData\AutoLoginUESTC\      配置、凭据、状态和日志
```

`ProgramData` 私有目录关闭 ACL 继承，只允许 `SYSTEM` 和本机
`Administrators` 完全访问。机器级 DPAPI 仍依赖该 ACL：能够读取密文的本机主体可能在
同一电脑上调用 DPAPI 解密，因此不能单独依赖 DPAPI 文件格式。

`state.json` 只包含版本、时间、在线布尔值、最后动作、脱敏错误码和运行身份；不包含
账号、密码、客户端 IP 或完整门户响应。日志同样不记录这些字段。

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

兼容入口仍可使用：

```powershell
py -3 .\uestc_autologin.py status
py -3 .\uestc_autologin.py doctor
py -3 .\uestc_autologin.py once
py -3 .\uestc_autologin.py monitor
```

`status`、`doctor`、`discover` 和 SYSTEM `self-test` 不登录、不注销。`self-test` 会创建
一个短期 SYSTEM 任务，用该身份解密机器凭据并检查 status/challenge，完成后立即删除。
`once` 和 `monitor` 只在门户明确报告离线时发送登录请求。

没有注销命令。真实恢复测试由用户在网页点击“下线”后触发。

## 卸载与更新

卸载程序会明确询问是否删除机器凭据：

- 选择删除：移除任务、程序、配置、凭据、状态和日志。
- 选择保留：移除任务、程序、状态和日志，保留配置与凭据。

更新时，安装器先停止旧任务并保留配置与凭据；替换受保护程序后运行 SYSTEM 自检；
自检通过才恢复原任务。自检失败时任务保持停用，避免错误版本持续登录。

## 验收

当前电脑和第二台无 Python 的 Windows 11 x64 电脑都必须按
[`ACCEPTANCE.md`](ACCEPTANCE.md) 完成：安装、SYSTEM 自检、网页下线恢复、重启恢复、
卸载和脱敏报告检查。所有真实下线、计划任务安装和重启测试都需要用户当次明确执行。

## 源码测试与构建

```powershell
py -3 -m unittest discover -s tests -v
py -3 tools\security_scan.py
py -3 -m pip install -r requirements-build.txt
.\build\build_windows.ps1 -Clean
.\build\build_installer.ps1
```

构建固定使用 PyInstaller `6.21.0` 的 `onedir` 模式和 Inno Setup `6.7.3`。
GitHub Actions 运行单元测试、敏感信息扫描、独立程序构建、安装/卸载冒烟测试，并生成
`SHA256SUMS.txt`。第一版不签名，SmartScreen 处理方式见随包说明。

## 许可与来源

项目按 [`LICENSE`](LICENSE) 中的 MIT License 发布。上游与构建运行时来源见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)，完整第三方许可文本位于
[`licenses`](licenses)。
