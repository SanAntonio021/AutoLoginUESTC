# v0.4.0 验收记录

`v0.4.0` 已于 2026 年 8 月 6 日正式发布。以下记录本机实测、GitHub Actions 检查
和后续兼容性测试。

## 安全关口

以下操作逐项执行，不合并授权：

1. 安装并创建 SYSTEM 任务。
2. 用户在网页手动点击“下线”。
3. 断开手机共享，确认只保留校园网链路。
4. 真实重启电脑。

程序不提供注销命令，不禁用网卡，不配置远控软件。

## 当前电脑

- [x] 安装器 SHA-256 与 `SHA256SUMS.txt` 一致。
- [x] 安装路径为 `C:\Program Files\AutoLoginUESTC`。
- [x] 凭据和状态位于 `C:\ProgramData\AutoLoginUESTC`。
- [x] 私有目录 ACL 仅有 SYSTEM 和 Administrators 完全访问，继承关闭。
- [x] `startup status` 确认 SYSTEM、ServiceAccount、Highest、30 秒延迟、无网络前置条件。
- [x] `startup self-test` 返回 `ok=true`，且只检查 status 和 challenge。
- [x] 用户网页下线后，后台任务恢复在线。
- [x] 真实重启后，后台任务在 Windows 启动约 46 秒后运行，校园门户恢复在线。
- [ ] 在 Windows 登录前，通过外部 ToDesk 连接直接确认远程访问。
- [ ] 卸载删除任务、程序、日志和凭据；保留凭据选项另测一次。

## 后续兼容性测试

前置条件：Windows 11 x64、未安装 Python、无 AutoLoginUESTC 旧配置。

- [ ] 完成 SHA-256 验证和安装。
- [ ] 图形向导完成门户发现和首次配置。
- [ ] SYSTEM 自检通过。
- [ ] 网页下线后恢复在线。
- [ ] 真实重启后在 Windows 登录前恢复认证。
- [ ] CLI 在无 Python 环境下运行。
- [ ] 卸载后程序、任务和所选数据均按提示处理。

## GitHub Actions

- [x] 54 项单元测试全部通过。
- [x] 敏感信息扫描为零发现。
- [x] PyInstaller 和 Inno Setup 构建通过。
- [x] 静默安装、无 Python CLI 和卸载检查通过。
- [x] 公开附件与 `SHA256SUMS.txt` 的 SHA-256 一致。

## 脱敏报告

在每台电脑运行：

```powershell
& 'C:\Program Files\AutoLoginUESTC\AutoLoginUESTC-CLI.exe' `
  acceptance-report --output "$env:USERPROFILE\Desktop"
```

ZIP 只能包含 `report.json` 和 `SHA256SUMS.txt`。检查：

- [ ] 不含账号或学号。
- [ ] 不含密码或 DPAPI 密文。
- [ ] 不含客户端 IP、MAC、challenge、token。
- [ ] 不含完整门户响应。
- [ ] 文件哈希、任务设置、状态布尔值和错误码可读。

本机重启恢复和 GitHub Actions 检查通过后，PR #1 已合并，`v0.4.0` 标签、安装器、
ZIP 和 `SHA256SUMS.txt` 已公开。第二台电脑留作后续兼容性测试。
