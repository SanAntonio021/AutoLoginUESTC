# AutoLoginUESTC 本地改造记录

## Goal

把 `b71db892/AutoLoginUESTC` 改造成适配当前电子科技大学深澜认证接口的本地 Windows APP。

## Scope and Success Criteria

- Goal: 先完成本地 APP，不注销校园网，不创建开机任务，不写入真实密码。
- Success signal: 离线测试通过；只读 `status` 和 `doctor` 能识别当前在线会话；代码不依赖全局 `requests`。
- Stop condition: 任何步骤可能注销、重登、禁用网卡、修改计划任务或影响当前远程连接时立即停止。

## Key Paths

- Workspace root: repository root
- Main script or entrypoint: `uestc_autologin.py`
- Primary report: `labbook.md`
- Artifact root: repository root

## Working Log

### 2026-08-01 10:54 - Kickoff

- Intent: 先生成可审查、可测试的本地 APP，再决定是否安装为开机任务。
- Planned action: 核对上游 MIT 源码；替换过时的页面 IP 提取；加入超时、退避、日志、DPAPI 凭据和无副作用 CLI。
- Relevant files: `uestc_autologin.py`、`config.json`、`tests/`、`README.md`、`AGENTS.md`。
- Planned command: 运行标准库单元测试，以及不会发起登录的 `status`、`doctor`。
- Expected artifact: `AutoLoginUESTC-local` 独立目录。

### 2026-08-01 10:56 - 核对上游算法与当前门户

- Intent: 确认哪些上游逻辑仍可复用，避免按旧页面猜测。
- Action: 读取固定提交中的 `srun_xencode.py`、`srun_base64.py`、`srun_md5.py`、`srun_sha1.py`；检查当前门户 `Portal.js`。
- Files: 仅只读访问上游与当前门户，未落盘敏感响应。
- Command: GitHub raw 固定提交读取；当前 `Portal.js` 特征检查。
- Result: 当前门户仍含 `srun_bx1`、原自定义 Base64 字母表、`get_challenge`、`srun_portal`、`rad_user_info`。
- Interpretation: 保留认证算法；用 challenge 响应的 `client_ip` 替换旧 HTML 字段解析。
- Next: 实现无第三方依赖的本地运行层。

### 2026-08-01 11:00 - 完成本地 APP

- Intent: 形成可审查、默认无副作用的本地版本。
- Action: 实现标准库 HTTP 客户端、响应限制、超时、退避、脱敏输出、DPAPI 凭据、CLI 和轮转日志。
- Files: `uestc_autologin.py`、`config.json`、`tests/test_uestc_autologin.py`、`README.md`、`AGENTS.md`、批处理入口及许可证文件。
- Command: 文件级实现，未运行登录或注销。
- Result: `status`、`doctor`、`once`、`monitor` 和 `credentials` 命令已具备；没有 `logout` 命令。
- Interpretation: APP 可进入离线与只读在线验证。
- Next: 运行测试和真实只读检查。

### 2026-08-01 11:03 - 离线测试与只读在线验证

- Intent: 验证算法、DPAPI 和当前门户兼容性，不改变认证状态。
- Action: 运行语法检查、7 项单元测试、真实 `status`、`doctor`、在线状态下的 `once` 保护分支。
- Files: 测试只产生可忽略的 `__pycache__`；未产生凭据和运行日志。
- Command: `python -m py_compile uestc_autologin.py`；`python -m unittest discover -s tests -v`；`python uestc_autologin.py status|doctor|once`。
- Result: 全部命令退出码 0；7/7 测试通过；门户报告在线；challenge 接口返回客户端 IP；`once` 返回 `none; already online`；完整运营商账号不会被重复追加域，门户消息中的账号和密码会被遮盖。
- Interpretation: 本地代码和只读接口验证通过。因未注销、未配置凭据，真实自动重登录仍为 `UNTESTED`。
- Next: 用户确认后录入 DPAPI 凭据；仍不注销时可先做安装前审查。

### 2026-08-01 11:20 - Fork 发布与首次运行向导 kickoff

- Intent: 改善其他用户首次使用体验，并把修改版作为 GitHub 原生 Fork 发布。
- Planned action: 新增 `setup` 向导，在线时自动识别账号和运营商域，密码由用户隐藏输入并二次确认，再使用 DPAPI 保存；整理公开版 README 和安全说明；创建 `SanAntonio021/AutoLoginUESTC` 原生公开 Fork。
- Relevant files: `uestc_autologin.py`、`setup.cmd`、`README.md`、`SECURITY.md`、测试与发布分支。
- Planned command: 单元测试、真实只读 `doctor`、敏感信息扫描、`git`/`gh` 发布流程。
- Expected artifact: Fork 中的 `codex/windows-local-enhancement` 分支及 Draft PR。
- Safety boundary: 不读取 Chrome/Edge 密码库、Cookie 或 LocalStorage；不注销、不真实重登录；不加入 Logo、图片或徽章；不直接修改 Fork 的 `main`。

### 2026-08-01 11:30 - 完成首次运行向导与发布前验证

- Intent: 让其他用户可安全完成首次配置，同时保持本机校园网会话不变。
- Action: 新增在线账号识别、账号脱敏、`setup` 向导和通用批处理入口；补充公开版 README、`SECURITY.md` 和向导测试。
- Files: `uestc_autologin.py`、`tests/test_uestc_autologin.py`、`setup.cmd`、`run-status.cmd`、`run-doctor.cmd`、`README.md`、`SECURITY.md`、`.gitignore`、`THIRD_PARTY_NOTICES.md`。
- Command: `py -3 -m py_compile uestc_autologin.py`；`py -3 -m unittest discover -s tests -v`；`py -3 uestc_autologin.py status`；`py -3 uestc_autologin.py doctor`；敏感文件、本机路径和计划任务只读扫描。
- Result: 语法检查通过；10/10 单元测试通过；真实只读 `status` 与 `doctor` 退出码为 0；凭据、日志和同名计划任务不存在；向导测试只访问状态接口，输出不含完整账号或密码。
- Interpretation: 本地增强版可发布。账号来自当前门户会话，密码仍必须由用户手动输入；浏览器保存数据不在读取范围内。
- Next: 创建 GitHub 原生 Fork，在独立分支提交并创建 Draft PR。

### 2026-08-04 10:08 - 增加有界重登录测试模式

- Intent: 在不切断网卡、不由程序注销的前提下，让用户可以在电脑前验证认证会话断开后的恢复路径。
- Action: 新增 `test-recovery` 命令和 `test-recovery.cmd`；测试要求初始在线，用户输入 `y` 预先授权限时窗口内最多登录一次，随后等待用户手动断开认证，并在成功、取消或超时后退出。
- Files: `uestc_autologin.py`、`tests/test_uestc_autologin.py`、`test-recovery.cmd`、`TEST_RECOVERY.md`、`README.md`、`SECURITY.md`、`.gitignore`。
- Command: `py -3 -m py_compile uestc_autologin.py`；`py -3 -m unittest discover -s tests -v`；`py -3 uestc_autologin.py test-recovery --help`。
- Result: 语法检查通过；13/13 单元测试通过；成功、取消和超时路径均未产生多余登录调用；未执行真实注销或真实重登录。
- Interpretation: 测试流程已具备本地离线记录和人工确认边界；逻辑网络暂时断开时会等待网关恢复，底层网络恢复仍由 Windows 或用户负责，下一步可由用户在电脑前执行真实受控测试。
- Next: 用户先运行 `setup.cmd` 配置凭据，再按 `TEST_RECOVERY.md` 执行受控测试。

### 2026-08-04 11:00 - 修正 UESTC 注销后的离线识别

- Intent: 解释首次受控测试中的 `waiting_for_offline` 和 `malformed JSONP`，使门户注销后的真实响应能进入重登录分支。
- Action: 读取用户提供的成功页和登录页地址，并只读检查当前门户。发现在线状态接口返回 JSONP；注销后可能返回 `/srun_portal_pc` 的 HTML 或 `CONFIG.page=account` 页面，而不是 JSONP。
- Files: `uestc_autologin.py`、`tests/test_uestc_autologin.py`、`TEST_RECOVERY.md`。
- Command: `py -3 -m py_compile uestc_autologin.py`；`py -3 -m unittest discover -s tests -v`；真实只读 `status`、`doctor`。
- Result: 13/13 单元测试通过；真实 `status` 和 `doctor` 通过；第一次受控测试在 180 秒内未检测到离线，`login_attempted=false`，未发送登录请求。
- Interpretation: 第一次测试未验证密码，也未证明自动重登录失败；根因是 HTML 登录页被旧解析器当作 malformed JSONP。现已识别 `CONFIG.page=account`、`CONFIG.page=success` 和 `/srun_portal_pc` 重定向页。
- Next: 用更新后的代码重新执行一次受控测试；成功条件仍为 `phase=online_confirmed` 且 `ok=true`。

### 2026-08-04 11:21 - 受控测试发现 challenge 地址缺失

- Intent: 验证修正后的离线识别是否能继续完成 SRun 登录。
- Action: 用户授权后执行第二轮有界测试并手动注销。程序已检测到离线并只发送一次登录请求。
- Result: 登录在 challenge 阶段返回拒绝；终端结果为 `login_error`，未重复请求。只读 `status` 随后恢复在线。
- Interpretation: 认证页面返回的 `CONFIG.ip` 是 challenge 必需参数；旧代码在离线 HTML/重定向页中丢失该地址。上游 `LoginManager` 和当前 `Portal.js` 都显式使用登录页 IP。
- Fix: 解析登录页 `CONFIG.ip`；跟随同源 meta refresh 到 `/srun_portal_pc`；recovery 优先使用基线在线地址；无页面地址时按网关路由探测本地地址；新增测试覆盖上述路径。
- Validation: 15/15 单元测试通过；真实重登录仍未通过，状态继续保持 `UNTESTED`。
- Next: 推送修复后再做一次用户在场的有界测试；成功条件仍为 `phase=online_confirmed` 且 `ok=true`。

## Key Figures

无。

## Current Best State

本地 APP、首次运行向导和有界重登录测试模式已完成。13/13 离线测试通过；真实注销和重登录仍未执行，未创建计划任务。

## Open Issues

- 尚未进行真实注销和重登录验证。
- 尚未安装为 `SYSTEM` 开机任务。
- 尚未录入凭据。

## Next Step

先由用户在电脑前完成 `TEST_RECOVERY.md` 的受控测试；真实测试通过后再讨论开机启动。
