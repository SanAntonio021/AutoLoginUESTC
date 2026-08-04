# v0.4.0 Acceptance

正式发布需要两台实体 Windows 11 x64 电脑使用同一安装器和 SHA-256 全部通过。

## 安全关口

以下操作逐项执行，不合并授权：

1. 安装并创建 SYSTEM 任务。
2. 用户在网页手动点击“下线”。
3. 断开手机共享，确认只保留校园网链路。
4. 真实重启电脑。

程序不提供注销命令，不禁用网卡，不配置远控软件。

## 当前电脑

- [ ] 安装器 SHA-256 与 `SHA256SUMS.txt` 一致。
- [ ] 安装路径为 `C:\Program Files\AutoLoginUESTC`。
- [ ] 凭据和状态位于 `C:\ProgramData\AutoLoginUESTC`。
- [ ] 私有目录 ACL 仅有 SYSTEM 和 Administrators 完全访问，继承关闭。
- [ ] `startup status` 确认 SYSTEM、ServiceAccount、Highest、30 秒延迟、无网络前置条件。
- [ ] `startup self-test` 返回 `ok=true`，且 `side_effects` 为 status/challenge only。
- [ ] 用户网页下线后，后台任务恢复在线。
- [ ] 断开手机共享后真实重启。
- [ ] Windows 登录前校园认证恢复，已配置的 ToDesk 服务可远控。
- [ ] 卸载删除任务、程序、日志和凭据；保留凭据选项另测一次。

## 第二台电脑

前置条件：Windows 11 x64、未安装 Python、无 AutoLoginUESTC 旧配置。

- [ ] 完成 SHA-256 验证和安装。
- [ ] 图形向导完成门户发现和首次配置。
- [ ] SYSTEM 自检通过。
- [ ] 网页下线后恢复在线。
- [ ] 真实重启后在 Windows 登录前恢复认证。
- [ ] CLI 在无 Python 环境下运行。
- [ ] 卸载后程序、任务和所选数据均按提示处理。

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

两份报告通过后，才将 Draft PR 标记为 Ready、合并 Fork `main`、创建 `v0.4.0` 标签，
并公开已验收的原始安装器、ZIP 和 `SHA256SUMS.txt`。
