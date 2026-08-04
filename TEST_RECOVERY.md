# 受控重登录测试

这个测试验证“校园网认证会话断开后，客户端能否重新登录”。它不会主动调用
注销接口，不会禁用 Wi-Fi 或 Ethernet，也不会创建计划任务。

## 测试前

1. 必须人在电脑前操作，不能从唯一的远程控制会话启动。
2. 保持底层 Wi-Fi/Ethernet 处于 Connected。用你平时让校园网认证失效的方法断开
   认证会话，例如门户页面的注销操作；不要在 Windows 中禁用或断开网卡。若适配器
   本身变成 Disconnected，客户端无法访问认证网关，也就无法提交登录请求。
3. 先完成 `setup.cmd`，再确认：

   ```powershell
   py -3 .\uestc_autologin.py credentials check
   py -3 .\uestc_autologin.py status
   ```

   开始测试时必须已经在线，且凭据状态为 `configured=true`。

## 执行

双击 `test-recovery.cmd`，或运行：

```powershell
py -3 .\uestc_autologin.py test-recovery --timeout 180 --poll-seconds 10
```

程序先验证当前在线并解密凭据，然后询问是否授权本次测试最多发送一次登录请求。
输入 `y` 后才开始 180 秒计时；计时开始后，在另一个窗口手动断开校园网认证。程序
检测到门户报告离线后自动发送已授权的一次登录请求，不会重复登录。

聊天连接暂时中断不影响测试。测试过程和结果写入 `logs/autologin.log`，终端最后输出
JSON 结果。成功条件是 `phase=online_confirmed` 且 `ok=true`。

## 失败处理

- `waiting_for_offline`：测试窗口内没有检测到认证断开，没有发送登录请求。
- `cancelled`：你没有在计时开始前授权登录，没有发送登录请求。
- `login_rejected` 或 `login_error`：已发送一次登录请求但未成功。使用浏览器手动登录，
  不要重启电脑。
- `online_confirmation_timeout`：登录请求已发送，但在时限内没有确认在线。先用浏览器
  手动登录，再保留日志供后续分析。

测试命令只运行一个有限窗口，成功、失败或超时都会退出；它不是无人值守守护进程。
