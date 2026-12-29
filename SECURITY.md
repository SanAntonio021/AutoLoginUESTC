# Security

## Linux 和 macOS 源码版

Linux 安装时通过终端隐藏输入，用管道交给 systemd-creds 以本机密钥加密。磁盘保存的是 `/etc/autologinuestc/campus.cred`，仅 root 可读。系统服务使用动态用户，运行时从 systemd 的凭据目录读取。拥有 root 权限或同时拿到本机密钥和密文的人可以解密。

Mac 通过 Security.framework 将账号和密码保存在当前用户登录钥匙串。后台由登录用户的 Python 解释器运行。使用可信的 Python 和源码，钥匙串授权可能适用于同一解释器运行的其他脚本。账号不会写入 LaunchAgent 配置。

两者固定使用学校 HTTPS 入口。只有明确报告未登录时才读取账号。日志只写状态，不写认证响应。请勿将账号、密码、完整日志或认证截图发到公开 Issues。

## Windows credential boundary

安装版只在已提权的 Tkinter 向导中接收密码。密码不会作为命令行参数、环境变量、临时
文件或进程间消息传递。项目不读取浏览器密码数据库、Cookie、LocalStorage 或保存的
表单数据。

账号和密码使用 Windows 机器级 DPAPI 加密，保存为：

```text
C:\ProgramData\AutoLoginUESTC\credentials.dpapi
```

机器级 DPAPI 允许同一电脑上的主体调用解密，因此 ACL 是强制安全边界。整个私有目录
关闭继承，只允许 SID `S-1-5-18`（SYSTEM）和 `S-1-5-32-544`
（Administrators）完全访问。任务不会从 Git 仓库、下载目录或其他用户可写目录运行。
v0.8.0 的安装器固定使用 `C:\Program Files\AutoLoginUESTC`，隐藏目录选择页、不复用旧
自定义目录，并拒绝 `/DIR` 覆盖，避免运行时路径校验与安装结果不一致。

源码兼容 CLI 的 `user` 范围绑定当前 Windows 用户和电脑，不用于 SYSTEM 开机任务。

## Network boundary

默认入口为 `https://aaa.uestc.edu.cn`。自动发现只接受与入口完全同源的 scheme、host
和有效端口。urllib 在发送下一跳请求前拒绝跨域重定向；`CONFIG.AuthIP`、meta refresh
和最终响应地址也执行相同检查。SRun 参数混淆和哈希不能替代 TLS，证书验证不得关闭。

`discover`、`status`、`doctor` 和 `startup self-test` 不发送登录或注销请求。
`self-test` 只读取状态，并用保存账号调用 challenge。`once` 和 `monitor` 仅在门户明确
报告离线后读取凭据并登录。项目没有下线接口。启用自动切换后，程序可请求 Windows 连接列表中已保存的 Wi-Fi。程序不更改 Windows 默认路由、DNS 或系统代理。

## Startup task

正式任务为 `\AutoLoginUESTC\Monitor`：SYSTEM、ServiceAccount、最高权限、开机延迟
30 秒、无限执行、`IgnoreNew`、允许电池、`StartWhenAvailable`、失败后每 60 秒重启，
最多 3 次。任务不使用 S4U，也不设置“必须已有互联网”。全局命名互斥量阻止重复监控。

`startup self-test` 在需要时创建随机命名的短期 SYSTEM 任务；结果只含布尔值和脱敏
错误码，读取后删除任务和临时结果文件。

## 双账号隔离

Wi-Fi 账号、密码和绑定的 Windows 网络名称由机器级 DPAPI 一同加密，保存到与有线凭据同一受保护目录下的 `wifi.dpapi`。只允许管理员和 SYSTEM 访问该目录。网络名称用于选择配置，门户身份仍由固定的 HTTPS 域名和 TLS 证书校验确认。双网卡监控为每条线路建立独立客户端，不将无线账号交给默认路由或浏览器。

## 手动 Wi-Fi 登录窗口

手动入口在用户会话中运行，拒绝以 SYSTEM 身份打开浏览器。联网探测不跟随 HTTP 重定向，只从符合学校地址及路径格式的跳转中提取数字控制器编号。程序使用固定的学校 HTTPS 主机验证登录表单，不向页面传递原始重定向参数。

独立 Edge 窗口使用专用用户目录和 InPrivate 模式。仅该进程使用独立的联网设置。运行期间，本机回环端口将加密连接转往已验证的门户地址的 443 端口，出口绑定原无线接口。程序不解密 TLS，也不读取用户浏览器的 Cookie 或表单内容。窗口进程退出后停止监听。

## State, logs, and reports

`state.json` 使用固定字段白名单和原子替换，只保存：schema/app 版本、开始/检查时间、
在线布尔值、最后动作、错误码和 `system|user` 身份。未知动作和错误会折叠为固定值。

监控日志不记录账号、密码、客户端 IP、MAC、challenge、token 或完整门户响应。验收 ZIP
只包含结构化 `report.json` 与 `SHA256SUMS.txt`；应用文件只记录相对文件名和 SHA-256。

## Unsigned release

`v0.8.0` 不进行代码签名。Windows SmartScreen 可能显示“未知发布者”。必须从本
Fork 的 Draft/正式 Release 下载，并按 [`SMARTSCREEN.md`](SMARTSCREEN.md) 核对
SHA-256；不要关闭 SmartScreen，也不要使用来源不明的重打包安装器。

## Vulnerability reports

优先使用仓库 Security 页面私下报告。若不可用，只提交最小脱敏描述。禁止上传
`credentials.dpapi`、`wifi.dpapi`、加密备份、账号、密码、客户端 IP、浏览器资料或完整门户响应。
