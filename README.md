# AutoLoginUESTC

Windows 本地增强版。

本项目是 [`b71db892/AutoLoginUESTC`](https://github.com/b71db892/AutoLoginUESTC)
的 Fork。保留上游 SRun 认证算法，重写 Windows 本地运行层，适配电子科技大学
当前深澜认证接口。

## 当前能力

- `setup`：读取当前在线状态中的账号，脱敏显示并由用户确认；密码在终端隐藏输入两次。
- `status`：只读取并脱敏显示在线状态。
- `doctor`：检查 Windows、状态接口和 challenge 接口，不登录、不注销。
- `once`：仅当门户明确报告离线时尝试一次登录。
- `monitor`：持续检查在线状态，离线时按指数退避尝试恢复登录。
- `test-recovery`：等待用户手动断开认证后，在限时窗口内确认并尝试一次重新登录。
- `credentials`：检查、更新或删除 Windows DPAPI 加密凭据。

没有注销命令。当前版本不会安装计划任务或 Windows 服务。

## 系统要求

- Windows 10 或 Windows 11
- Python 3.10 或更高版本
- 能访问电子科技大学校园网认证网关

只使用 Python 标准库，无需安装第三方 Python 包。

## 首次配置

下载或克隆仓库后，双击 `setup.cmd`，或在 PowerShell 中运行：

```powershell
py -3 .\uestc_autologin.py setup
```

如果电脑当前已登录校园网，向导会通过 `/cgi-bin/rad_user_info` 识别当前账号，
只显示脱敏结果。确认账号后，在终端输入两次密码。密码不会显示，也不会写入
`config.json`；完整账号和密码会保存到当前 Windows 用户可解密的
`credentials.dpapi`。

向导不会读取 Chrome 或 Edge 的密码库、Cookie、LocalStorage，也不会发送登录或
注销请求。无法识别在线账号时，可手动输入账号；未带运营商后缀的账号会使用
`config.json` 中的 `domain`。

## 无登录检查

双击 `run-status.cmd`、`run-doctor.cmd`，或运行：

```powershell
py -3 .\uestc_autologin.py status
py -3 .\uestc_autologin.py doctor
py -3 .\uestc_autologin.py credentials check
```

这些命令不会发送登录或注销请求。`doctor` 会调用 challenge 接口检查兼容性，但
不会提交凭据。

## 登录命令

以下命令可能发送真实登录请求：

```powershell
py -3 .\uestc_autologin.py once
py -3 .\uestc_autologin.py monitor
```

`once` 和 `monitor` 都先读取状态。门户报告在线时不会登录；门户报告离线时才读取
DPAPI 凭据并尝试登录。`monitor` 只在当前终端进程运行期间有效。

## 受控重登录测试

人在电脑前时，可运行 `test-recovery.cmd`，或：

```powershell
py -3 .\uestc_autologin.py test-recovery --timeout 180 --poll-seconds 10
```

测试不需要拔网线。你可以让 Windows 网络连接暂时断开，或在门户中断开校园网认证；
程序会等待网关恢复可访问。程序不会调用注销接口；用户先输入 `y` 授权本次测试最多
登录一次，随后程序仅在检测到门户离线时发送该请求。测试结束后自动退出，不会变成
长期后台进程。详细步骤见
[`TEST_RECOVERY.md`](TEST_RECOVERY.md)。

程序只负责校园网认证，不负责恢复 Windows 底层网络连接。网络连接保持
`Disconnected` 时，任何客户端都无法访问认证网关；连接恢复后测试才会继续。

## 关于电脑重启

本版本先提供本地客户端和安全配置流程，尚未自动创建开机计划任务。因此，只有在
用户登录 Windows 并启动 `monitor` 后，程序才会持续工作。将它用于无人值守远控前，
还需要单独设计并验证开机启动方式；当前项目不会自行修改系统配置。

## 配置

默认 `config.json`：

- 网关：`https://aaa.uestc.edu.cn`
- `ac_id=1`
- 默认域：`@dx-uestc`
- 检查周期：30 秒
- 登录失败重试：15 秒起，最多 300 秒

不同校区、楼宇或运营商可能使用不同网关、`ac_id` 和域。应按实际门户核对，不能仅
按地点猜测。

## 安全边界

- 默认网关使用 HTTPS；不要把 SRun 参数加密当作 TLS 的替代品。
- `credentials.dpapi`、临时凭据、日志和 Python 缓存已加入 `.gitignore`。
- DPAPI `user` 范围绑定当前 Windows 用户和电脑，不适用于其他用户或另一台电脑。
- 日志不记录账号、密码、MAC 地址或完整认证响应。
- 2026-08-04 已验证：门户离线时运行 `once` 返回 `login_ok`，随后 `status`
  确认在线。该结果只验证本机单次恢复，不代表 `monitor`、开机任务或重启恢复已验证。
- `test-recovery` 只提供有界、人工确认的测试，不等同于无人值守验证。

详细说明见 [`SECURITY.md`](SECURITY.md)。

## 测试

```powershell
py -3 -m py_compile .\uestc_autologin.py
py -3 -m unittest discover -s tests -v
```

执行记录见 [`labbook.md`](labbook.md)。第三方来源见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 来源与许可

本项目保留与上游相同的 `AutoLoginUESTC` 名称，并通过 GitHub Fork 关系标明来源。
认证算法来自上游及其引用项目，其余 Windows 本地运行代码为本 Fork 的增强内容。
项目按 [`LICENSE`](LICENSE) 中的 MIT License 发布。
