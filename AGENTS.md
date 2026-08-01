# 本地维护规则

1. 禁止把学号、密码、`credentials.dpapi` 或完整认证响应写入 Git、日志和对话。
2. 未经用户当次明确许可，禁止调用登录接口、注销接口、禁用网卡或制造断网。
3. 未经用户确认，禁止创建、修改或删除 Windows 计划任务和系统服务。
4. `status` 与 `doctor` 必须保持无登录、无注销副作用。
5. 优先使用 Python 标准库；新增依赖前说明必要性并固定版本。
6. 修改认证算法后，先运行 `python -m unittest discover -s tests -v`。
7. 当前真实重登录状态为 `UNTESTED`，不得写成已验证或 `PASS`。
