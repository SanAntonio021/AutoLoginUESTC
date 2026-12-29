# AutoLoginUESTC 开发与验证记录

## 当前验证结果

[Windows v0.8.0](https://github.com/SanAntonio021/AutoLoginUESTC/releases/tag/v0.8.0) 已发布，对应提交 `e1a2f24`。[GitHub 构建](https://github.com/SanAntonio021/AutoLoginUESTC/actions/runs/52440467828)通过测试、打包、安装和卸载检查。正式安装包 SHA-256 为 `8668c18e600669ac47f0c41e0971af607929cf64e20daa12c2b425f9947d3af5`。下文两份同版本安装包来自本地构建，校验值仅适用于各自的文件。

[发布提交的跨平台检查](https://github.com/SanAntonio021/AutoLoginUESTC/actions/runs/52440467772)中，两种 Linux 和 Intel Mac 通过。Apple 芯片 Mac 三次均未分到机器，没有执行测试。[前一提交的 Apple 芯片 Mac 测试](https://github.com/SanAntonio021/AutoLoginUESTC/actions/runs/52322419689/job/161836169667)通过，当时的 Mac 代码与发布版相同。按平台选择测试和单独补测指定标签的方法见[测试与构建](docs/technical-details.md#测试与构建)。

清水河畔的[原帖](https://bbs.uestc.edu.cn/forum.php?mod=viewthread&tid=2478059)和[假期帖](https://bbs.uestc.edu.cn/forum.php?mod=viewthread&tid=2513079)、River Side 的[原帖](https://river-side.cc/t/topic/22914)和[假期帖](https://river-side.cc/t/topic/38524)均已更新至 v0.8.0。River Side 是校友社区，查看需登录。

## 待验证

- Windows v0.8.0 在真实断网、唤醒和重启后的恢复，以及登录桌面前从外部设备连接 ToDesk。
- Linux 和 macOS 在校园网内的实际登录与恢复，含无桌面板卡重启和 Mac 登录桌面后启动。
- 宿舍宽带和其他教学区的联网兼容性，以及在第二台未安装 Python 的 Windows 11 x64 电脑上安装、卸载的结果。Windows 安装包尚未签名。

## 初始目标与范围（2026-08-01）

- Goal: 先完成本地 APP，不注销校园网，不创建开机任务，不写入真实密码。
- Success signal: 离线测试通过；只读 `status` 和 `doctor` 能识别当前在线会话；代码不依赖全局 `requests`。
- Stop condition: 任何步骤可能注销、重登、禁用网卡、修改计划任务或影响当前远程连接时立即停止。

## 历史记录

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

### 2026-08-04 16:19 - 校正当前认证主机与 ac_id

- Intent: 在手机共享承担公网通信时，只读核对网页登录流程，定位 challenge 被拒绝的原因。
- Action: 确认 `aaa.uestc.edu.cn` 解析到校园认证地址；读取登录页 `CONFIG` 和 `Portal.js`，未提交凭据。网页登录使用当前页面主机调用 challenge，页面给出 `ac_id=1`；旧配置仍为另一认证地址和 `ac_id=3`。
- Files: `config.json`、`uestc_autologin.py`、`README.md`。
- Command: `py -3 -m py_compile uestc_autologin.py`；`py -3 -m unittest discover -s tests -v`；`py -3 uestc_autologin.py status`；`py -3 uestc_autologin.py doctor`。
- Result: 15/15 单元测试通过；新网关下 `status` 正确报告离线并识别客户端 IP；`doctor` 全部通过，challenge 返回客户端 IP 和服务器版本；未发送登录或注销请求。
- Interpretation: 旧认证主机是此前 challenge 被拒绝的主要原因。真实重登录仍未达到 `online_confirmed`，继续保持 `UNTESTED`。
- Next: 用户当次授权后，再运行一次有界真实登录测试。

### 2026-08-04 16:24 - 真实离线后单次重登录通过

- Intent: 验证校园认证已离线时，本地客户端能否使用已保存的 DPAPI 凭据恢复在线。
- Preconditions: 手机共享承担公网通信；校园认证地址仍经校园以太网访问；`status` 明确报告 `online=false`。
- Command: `py -3 uestc_autologin.py once`；随后独立运行 `py -3 uestc_autologin.py status`。
- Result: `once` 返回 `ok=true`、`error=ok`、`message=login_ok`；随后 `status` 返回 `online=true`、`portal_error=ok`。本轮没有注销调用，也没有自动重试。
- Interpretation: 本机“校园认证离线后单次恢复”验证通过。该结果不证明 `monitor`、Windows 开机任务或电脑重启后的无人值守恢复已经通过。
- Next: 单独设计并授权验证持续监控与开机启动。

### 2026-08-04 17:00 - v0.4.0 无人值守版 kickoff

- Intent: 把已验证的单次恢复扩展为可公开安装、可在 Windows 登录前运行的 Windows 11 x64 程序。
- Current judgment: 认证核心已经通过真实离线恢复；缺口集中在门户自动发现、受保护安装、机器级凭据 ACL、`SYSTEM` 任务、图形向导、独立构建和跨电脑验收。
- Planned files: 认证核心包、CLI/GUI 入口、启动任务脚本、构建与安装配置、测试、README/SECURITY 和 GitHub Actions。
- Planned commands: 单元测试、敏感信息扫描、PyInstaller 6.21.0 `onedir` 构建、Inno Setup 6.7.3 安装器构建及无 Python 冒烟测试。
- Expected artifacts: 无 Logo 中文向导、`AutoLoginUESTC.exe`、`AutoLoginUESTC-CLI.exe`、Windows x64 安装器、SHA-256 清单和脱敏验收报告。
- Safety boundary: 实现阶段不创建计划任务、不调用下线接口、不重启；这些操作仍在独立授权关口执行。
- Next: 固化当前认证地址修复基线，再开始模块化实现。

### 2026-08-04 18:10 - v0.4.0 核心、启动层和 GUI 首轮实现

- Intent: 在不修改本机计划任务、不注销、不重启的边界内完成无人值守版代码骨架和安全合同。
- Action: 版本升至 `0.4.0`；新增严格同源跳转与认证地址校验、门户发现、运营商域解析、监控状态回调；拆分 CLI；新增 `ProgramData` 状态、ACL、全局互斥量、SYSTEM 任务定义、自检和脱敏验收 ZIP；新增无 Logo 中文 Tkinter 向导。
- Files: `uestc_autologin.py`、`autologinuestc_cli.py`、`autologinuestc_startup.py`、`autologinuestc_gui.py`、`tests/`。
- Command: `py -3 -m py_compile ...`；`py -3 -m unittest discover -s tests -v`。
- Result: 34/34 单元测试通过；原 15 项回归全部通过。新测试覆盖跨域拒绝、在线账号脱敏发现、离线域选择、机器 DPAPI、状态字段白名单、15/30 秒退避、互斥量、任务主体与设置、CLI JSON 和验收报告隐私字段。
- Interpretation: 无特权实现层已形成；尚未构建安装器，也未创建或运行任何 AutoLoginUESTC 计划任务。GUI 仍需打包后截图检查。
- Next: 补齐 PyInstaller、Inno Setup、CI、安全扫描、文档和无 Python 构建冒烟测试。

### 2026-08-04 18:16 - 最终构建与发布复核 kickoff

- Intent: 从现有未提交实现继续，生成与当前源码一致的 Windows x64 候选产物，并在提交前复核安全、隐私和发布范围。
- Current judgment: 42 项测试和安全扫描此前已通过，但现有 ZIP 早于最后两处 GUI 与安全修正，必须重新干净构建；本机没有 Inno Setup，安装器交由固定版本的 GitHub Actions 构建和冒烟测试。
- Planned action: 运行 `build/build_windows.ps1 -Clean`；检查 PE 清单、图标资源、CLI JSON 和 ZIP SHA-256；复跑测试与安全扫描；更新清单；同步脱敏源码交付副本；审查后提交和推送。
- Safety boundary: 不读取或复制 `credentials.dpapi` 与日志；不创建计划任务；不调用登录或下线接口；不修改网卡、路由或代理；不重启。
- Expected artifacts: 最新 `AutoLoginUESTC-v0.4.0-windows-x64.zip`、`SHA256SUMS.txt`、完整源码提交和通过 CI 生成的安装器候选。
- Next: 运行本地干净 PyInstaller 构建。

### 2026-08-04 18:25 - 本地最终候选构建通过

- Intent: 验证最终源码可生成无 Logo、无需系统 Python 的 Windows 11 x64 `onedir` 候选包。
- Action: 收紧计划任务状态校验，拒绝额外动作、额外触发器和网络前置条件；使 Draft Release 更新时指向最新 CI 提交；随后执行两次干净构建，第二次覆盖全部最终修正。
- Files: `autologinuestc_startup.py`、`tests/test_startup.py`、`.github/workflows/windows.yml`、`labbook.md`。
- Command: `py -3 -m py_compile ...`；`py -3 -m unittest discover -s tests -v`；`py -3 tools\security_scan.py`；`build\build_windows.ps1 -Clean`；PE 资源和 ZIP 结构检查；打包版 `discover`。
- Result: 42/42 测试通过，安全扫描 0 项发现；GUI/CLI 均为 x64，分别使用 `requireAdministrator`/`asInvoker`，仅含版本和 manifest 资源，无图标资源；包内 0 个 `.py`、无凭据和日志；打包版只读发现确认 `aaa.uestc.edu.cn`、`ac_id=1`、`@dx-uestc/@dx`。规范第三方许可文本并修复解释器选择后再次干净构建，最新本地 ZIP SHA-256 为 `0b672f60a02857ed16eae55746176048bda51d63493fefa8b6f72e37a6bf4915`；正式候选以 CI 生成的 `SHA256SUMS.txt` 为准。
- Limitation: 当前进程未提权，GUI 启动冒烟被本地脚本标记为 `skipped_non_elevated`；本机没有 Inno Setup，安装器编译、静默安装和卸载冒烟交给 GitHub Actions。未创建计划任务，未下线，未登录，未重启。
- Interpretation: 本地源码和 ZIP 已达到提交条件；安装器是否可编译仍以 CI 为准，实体机无人值守恢复仍保持未验收。
- Next: 更新源码 `MANIFEST.sha256`，同步脱敏交付副本，审查并提交推送。

### 2026-08-04 18:39 - 修复首次 GitHub Actions 配置失败

- Intent: 定位分支推送和 Draft PR 两次相同的 Actions 失败。
- Action: 使用 PR 检查日志核对失败步骤；为 `actions/setup-python` 的 pip 缓存显式指定 `requirements-build.txt`。
- Files: `.github/workflows/windows.yml`、`labbook.md`。
- Result: 两次运行均在 `Set up Python 3.13.1 x64` 结束时报告 `No file ... matched to [**/requirements.txt or **/pyproject.toml]`，后续测试和构建均未开始；根因是缓存键未指向项目的自定义依赖文件，不是代码、测试或 Inno Setup 失败。
- Interpretation: 修复范围只涉及 CI 缓存输入；本地构建候选无需变化。下一次运行才会首次验证云端 PyInstaller 和 Inno Setup 链路。
- Next: 更新源码清单和交付副本，提交修复并监控新运行。

### 2026-08-04 18:43 - 修复 CI Python 启动器漂移

- Intent: 定位缓存修复后首次进入 PyInstaller 步骤的失败。
- Action: 将构建脚本从 `py -3` 改为解析 PATH 中由 `actions/setup-python` 激活的 `python.exe`，并为解释器架构和 PyInstaller 版本检查增加明确退出码判断；新增回归测试。
- Files: `build/build_windows.ps1`、`tests/test_cli.py`、`labbook.md`。
- Result: 云端依赖安装、安全扫描和 42/42 测试通过；构建日志显示 `py -3` 错选 Runner 预装的 Python 3.14.6，而依赖安装在 Python 3.13.1。失败发生在 PyInstaller 启动前，Inno Setup 仍未运行。
- Interpretation: Runner 同时安装多个 Python 时，`py -3` 不保证使用 `setup-python` 选定版本；PATH 中的 `python.exe` 才与前序 pip 安装环境一致。
- Next: 本地用修正后的脚本干净构建，更新清单后提交并再次监控 CI。

### 2026-08-04 18:56 - 改用 Inno Setup 官方便携提取模式

- Intent: 定位解释器修复后的下一处云端失败，并继续验证安装器链路。
- Action: 检查 Push run `30902310439` 和 PR run `30902313246`；对照 Inno Setup 6.7.3 官方 `setup.iss`、`isportable.iss` 与官方 Windows Actions，将编译器准备步骤改为 `/PORTABLE=1 /NOICONS /TASKS=`，并增加退出码和 `ISCC.exe` 存在性检查。
- Files: `.github/workflows/windows.yml`、`tests/test_cli.py`、`labbook.md`。
- Result: 两条云端运行均已通过 Python 3.13.1、扫描、43/43 测试和 PyInstaller onedir 构建，随后在准备 Inno Setup 步骤中由 `$LASTEXITCODE -ne 0` 保护条件中止；当时尚未取得可靠的子进程退出码。便携模式修复后本地 44/44 测试通过，安全扫描 0 项发现。
- Interpretation: Python 解释器问题已关闭；当前剩余风险收敛到 CI 的 Inno Setup 便携提取、安装器编译及静默安装/卸载冒烟。
- Next: 更新清单、提交推送，再监控两条 CI；全部通过后才触发不可见 Draft Release。

### 2026-08-04 19:01 - 等待 Inno Setup GUI 子系统进程

- Intent: 解释便携参数加入后准备步骤为何仍被判定失败。
- Action: 检查 PR run `30902859200` 的精确错误，确认异常中的退出码为空；将 PowerShell 的调用从 `&` 改为 `Start-Process -Wait -PassThru`，通过进程对象读取真实 `ExitCode`，并扩展回归断言。
- Files: `.github/workflows/windows.yml`、`tests/test_cli.py`、`labbook.md`。
- Result: Inno Setup 安装包属于 GUI 子系统程序；Windows PowerShell 直接调用后未可靠设置 `$LASTEXITCODE`，空值与 `0` 比较导致保护条件误判。官方便携参数和官方 SHA-256 保持不变。
- Interpretation: 前两轮记录只能证明 PowerShell 调用方式错误，不能证明 Inno Setup 安装包本身执行失败。
- Next: 本地复核并再次推送；CI 必须实际找到 `ISCC.exe` 后才能进入安装器编译。

### 2026-08-04 19:08 - 改用编译器引擎横幅校验 Inno Setup 版本

- Intent: 定位 Inno Setup 便携提取通过后的安装器编译失败。
- Action: 检查 Push run `30903220480`；对照官方 `ISCC.dpr`，删除 `ISCC.exe` 文件资源的 `ProductVersion` 检查，改为捕获实际编译输出中的 `Compiler engine version: Inno Setup 6.7.3`，并保留真实退出码检查。
- Files: `build/build_installer.ps1`、`tests/test_cli.py`、`labbook.md`。
- Result: 云端已确认便携提取和 `ISCC.exe` 存在性检查通过；失败值来自 `ISCC.exe` 文件资源固定报告的 `0.0.0.0`，尚未进入 `.iss` 编译。CI 下载 URL 与官方 SHA-256 未变。
- Interpretation: 发布包哈希锁定分发身份，编译器引擎横幅锁定实际加载的 `ISCmplr.dll` 版本；两者共同替代不可靠的 PE `ProductVersion`。
- Next: 本地测试和清单校验后推送，验证安装器真正编译及静默安装/卸载冒烟。

### 2026-08-04 19:19 - 限定安装器冒烟的子进程等待

- Intent: 处理安装器编译成功后静默安装/卸载冒烟长期无输出的问题。
- Action: 检查 Push run `30903691671` 和 PR run `30903696044` 的步骤状态；将安装器与卸载器从 `Start-Process -Wait` 改为进程对象 `WaitForExit(120000)`，超时只终止本脚本启动的进程；增加安装、无 Python CLI、卸载三阶段输出，并给 Actions 步骤设置 8 分钟上限。
- Files: `build/verify_installer.ps1`、`.github/workflows/windows.yml`、`tests/test_cli.py`、`labbook.md`。
- Result: 两条云端运行均已通过 Inno Setup 便携提取和安装器编译，确定挂起范围仅在冒烟步骤；当前运行尚未提供阶段日志，已准备带边界的诊断修复。
- Interpretation: Windows PowerShell 的 `Start-Process -Wait` 会等待相关子进程树；冒烟只需等待直接启动的安装器或卸载器主进程，并必须有确定超时。
- Next: 取消两条已挂起运行，完成本地测试和清单校验后推送。

### 2026-08-04 19:29 - 消除静默卸载的错误对话框等待

- Intent: 根据有界冒烟日志定位实际挂起阶段并修复无人值守卸载。
- Action: 检查 Push run `30904548535`；静默模式下清理失败改为仅写 Inno 日志，不显示 `MsgBox`；冒烟在启动卸载器前直接运行已安装 CLI 的 `startup uninstall --yes`，验证机器数据目录删除，并继续检查卸载器返回、程序文件和计划任务。
- Files: `installer/AutoLoginUESTC.iss`、`build/verify_installer.ps1`、`tests/test_cli.py`、`labbook.md`。
- Result: 云端静默安装约 2 秒通过、无 Python CLI 约 0.2 秒通过，静默卸载精确在 120 秒超时；挂起边界已收敛到卸载器错误处理或其内部清理调用。
- Interpretation: 无人值守卸载不能在任何错误路径弹出等待人工确认的对话框；清理命令和卸载器应分开验收，才能区分数据清理与文件卸载。
- Next: 本地静态测试和清单校验后推送，观察新增 `installed CLI cleanup` 阶段。

### 2026-08-04 19:36 - 保留安装后清理 CLI 的脱敏错误输出

- Intent: 解释安装后直接清理为什么返回退出码 2。
- Action: 检查 Push run `30905214835`；将清理 CLI 从无输出的 `Start-Process` helper 改为控制台直接调用，捕获并打印 stdout/stderr 和退出码，保留 CLI 内部 60 秒任务操作超时及 Actions 8 分钟上限。
- Files: `build/verify_installer.ps1`、`tests/test_cli.py`、`labbook.md`。
- Result: 安装、无 Python CLI 及安装器构建仍通过；新增 `installed CLI cleanup` 阶段约 1.9 秒返回退出码 2，说明不是挂起，具体 `AppError` 文本此前被 helper 丢弃。
- Interpretation: 下一轮错误文本将区分管理员身份、计划任务操作和受保护目录校验，之后才能做最小修复。
- Next: 本地复核、更新清单并推送诊断修复。

### 2026-08-04 19:43 - 将空任务文件夹删除改为尽力执行

- Intent: 修复安装后清理 CLI 报告的 `Windows PowerShell task operation was rejected`。
- Action: 结合 Push run `30905612578` 和冒烟脚本前置检查，确认任务查询成功且 `Monitor` 不存在；将任务移除脚本中的 Task Scheduler COM 创建、连接、根目录获取和空文件夹删除整体放入 `try/catch`，保留任务停止与注销的严格失败行为。
- Files: `autologinuestc_startup.py`、`tests/test_startup.py`、`labbook.md`。
- Result: 故障发生在无任务的新安装环境；空任务文件夹属于非功能性清理，COM 不可用不应让卸载失败。实际任务若存在，`Unregister-ScheduledTask` 仍使用严格错误处理。
- Interpretation: 卸载成功标准是 `Monitor` 任务、程序和机器数据不存在；Task Scheduler 中不存在或无法访问的空文件夹不是残留任务。
- Next: 本地测试、更新清单并推送，重新验证直接清理和静默卸载。

### 2026-08-04 19:52 - 明确任务不存在时的 PowerShell 成功退出

- Intent: 处理 COM 清理已捕获后清理 CLI 仍返回相同泛化错误。
- Action: 将任务移除脚本从指定不存在 `TaskPath` 的查询改为 `Get-ScheduledTask -ErrorAction Stop` 后按路径和名称过滤；任务对象存在时通过管道停止并严格注销；成功路径末尾显式 `exit 0`。
- Files: `autologinuestc_startup.py`、`tests/test_startup.py`、`labbook.md`。
- Result: Push run `30906274159` 仍在无任务环境约 1.8 秒返回 PowerShell 非零；此前冒烟脚本相同的任务查询未抛异常，说明问题是子 PowerShell 对“已静默处理的不存在路径”仍保留失败退出状态。
- Interpretation: 幂等卸载必须把“任务不存在”定义为成功，同时不能掩盖任务存在时的注销失败；全局严格查询、对象过滤和显式成功退出满足两者。
- Next: 本地复核生成脚本和单元测试，更新清单后推送。

### 2026-08-04 20:08 - 为 Draft Release 固定仓库上下文

- Intent: 修复首个手动 Draft Release run 在发布候选已构建后无法创建 Release 的问题。
- Action: 检查 run `30907083739`、job `91985248004` 的失败日志；为发布步骤设置 `GH_REPO=${{ github.repository }}`，并增加回归断言。
- Files: `.github/workflows/windows.yml`、`tests/test_cli.py`、`labbook.md`。
- Result: 失败 run 的 `test-and-build` 已通过 47/47 测试、PyInstaller、Inno Setup、静默安装/卸载和 artifact 上传；发布步骤唯一错误为 `failed to run git: fatal: not a git repository`。修复后本地 48/48 单元测试通过，安全扫描 0 项发现。
- Interpretation: `draft-release` job 不执行 checkout，`gh release` 无法从工作目录推断仓库；显式 `GH_REPO` 提供稳定上下文，无需下载源码或扩大权限。
- Next: 本地复核、更新清单并推送；两条 CI 通过后重新手动生成不可见 Draft Release，并核对同一 run 的 SHA-256。

### 2026-08-04 21:15 - 缩短在线轮询间隔 kickoff

- Intent: 将持续 Monitor 的离线发现上限从约 30 秒缩短到约 10 秒。
- Evidence: 真实测试于 21:12:12 捕获离线，21:12:41 恢复在线，Session 0 Monitor 全程运行；29 秒耗时与当前 30 秒在线轮询间隔一致。
- Planned action: 将发行配置和缺省 `check_interval_seconds` 改为 10；补回归测试和 README 说明；不改开机延迟与失败退避。
- Relevant files: `config.json`、`uestc_autologin.py`、`tests/test_v040_core.py`、`README.md`。
- Planned command: `python -m unittest discover -s tests -v`；`python tools/security_scan.py`；只读 `status`。
- Safety boundary: 本轮源码改动不读取凭据或日志，不调用登录或注销，不修改计划任务。已安装配置和 Monitor 重启另行处理。
- Expected result: 在线时每 10 秒检查一次，通常约 5 秒、最慢约 10 秒发现离线。

### 2026-08-04 21:18 - 10 秒轮询源码验证通过

- Action: 将发行配置和缺省 `check_interval_seconds` 从 30 改为 10；README 明确在线检查与失败退避的区别；新增发行配置回归测试，并修复 `startup status` 测试对真实受保护 ACL 的环境依赖。
- Files: `config.json`、`uestc_autologin.py`、`README.md`、`tests/test_v040_core.py`、`tests/test_cli.py`。
- Command: `python -m py_compile uestc_autologin.py autologinuestc_cli.py autologinuestc_startup.py autologinuestc_gui.py`；`python -m unittest discover -s tests -v`；`python tools/security_scan.py`。
- Result: 语法检查通过；49/49 单元测试通过；安全扫描 0 项发现。新增测试确认缺省配置和发行配置均为 10 秒。
- Interpretation: 源码和下一份构建产物将以 10 秒轮询；本机已安装到 `ProgramData` 的受保护配置及当前 Session 0 Monitor 尚未更新，不能据此宣称本机已达到 10 秒恢复。
- Next: 取得管理员操作授权后更新本机受保护配置并重启现有 Monitor，再做一次真实下线恢复测试。

### 2026-08-04 21:19 - 本机安装切换为 10 秒轮询

- Action: 用户同意后，通过一次 UAC 提权校验现有任务合同，停止 Monitor，将受保护 `ProgramData` 配置的 `check_interval_seconds` 改为 10，读回校验后重新启动原任务；失败路径保留原始配置并恢复任务。
- Result: 提权步骤退出码 0；新的 Session 0 Monitor 于 21:19:32 启动，当前只有一个实例。
- Safety: 未修改任务定义，未读取凭据或日志，未调用登录或注销，未重启电脑。
- Interpretation: 本机 Monitor 已加载 10 秒配置；恢复时间仍须通过一次新的真实网页下线测试确认。
- Next: 用户当次同意并手动下线后，捕获离线与自动恢复时间；成功标准为 10 秒轮询下首次检测后恢复在线。

### 2026-08-04 21:21 - 10 秒轮询候选包构建通过

- Action: 更新源码 SHA-256 清单，运行 `build/build_windows.ps1 -Clean`，并直接读取 ZIP 目录与包内配置。
- Result: PyInstaller 6.21.0、Python 3.13.1、Windows 11 x64 干净构建退出码 0；GUI/CLI 构建校验通过；ZIP 含 1004 个条目、0 个 `.py` 源文件，包内 `config.json` 的 `check_interval_seconds=10`。首轮 ZIP SHA-256 为 `aba72637501520f582dcbfba26bbcf333a5e6de28ee4adafd16073059ea9293e`。
- Interpretation: 10 秒参数已进入打包链路。因本条记录改变 `labbook.md`，需再次刷新 `MANIFEST.sha256` 并做最终干净构建，最终 ZIP 哈希以后一轮为准。
- Next: 刷新清单并完成最终构建；随后等待用户授权真实下线复测。

### 2026-08-05 14:46 - 10 秒轮询真实恢复通过

- Intent: 确认本机受保护配置与 Session 0 Monitor 已实际使用 10 秒在线轮询。
- Method: 观察器以 1 秒间隔运行只读源码 `status`；用户在网页手动点击一次“下线”；观察器不发送登录或注销请求。
- Result: 14:45:52.459 捕获 `online=false`，14:45:54.254 恢复 `online=true`，观测恢复耗时 1.8 秒；Session 0 Monitor 全程运行。
- Interpretation: 10 秒配置下真实自动恢复通过。本轮恰好接近 Monitor 的下一次检查，因此 1.8 秒是单次观测值，不代表固定恢复时间；设计上离线发现仍为最长约 10 秒，另加登录请求耗时。
- Acceptance: `ACCEPTANCE.md` 中“用户网页下线后，后台任务恢复在线”标记为通过。该结果不证明电脑重启恢复。
- Next: 刷新 SHA-256 清单并重建候选 ZIP；真实重启仍须用户另行授权。

### 2026-08-05 19:50 - 简化首次设置 GUI

- Intent: 解决原界面把门户、凭据、计划任务和诊断控件平铺在同一页，以及账号输入框与 `@dx-uestc` 下拉框重复表达的问题。
- Action: 将主界面重构为“当前状态 + 登录信息 + 单一主按钮”；合并保存凭据、SYSTEM 自检和开机任务启用流程；已完成状态自动收起空密码框；把门户详情、自检和报告移入折叠的“高级工具”。支持域在界面隐藏，学号保存时后台补全；未知完整账号保持原样。任务安装后必须通过完整合同校验，否则 GUI 不再报告成功。
- Files: `autologinuestc_gui.py`、`tests/test_gui.py`、`README.md`、`labbook.md`、`MANIFEST.sha256`。
- Verification: `python -m unittest discover -s tests -v` 为 54/54 通过；`python tools/security_scan.py` 为 0 项发现；首次设置和已启用两种虚拟状态均完成 776 x 689 窗口截图检查，无文字重叠或后缀下拉框。
- Build: PyInstaller 6.21.0 / Python 3.13.1 x64 干净构建通过，独立 ZIP 含 1003 个文件、0 个 `.py`，SHA-256 为 `291c8c3aef5af7c14b5216420af906e9d9aca96efcb7283343781046ccce361a`。
- Limitation: 本机没有 Inno Setup 6.7.3；下载后执行官方便携编译器被当前安全策略拦截，因此本轮没有生成新版安装器，也没有覆盖当前 `Program Files` 安装、凭据或计划任务。
- Next: 取得发布或本机安装授权后，由 GitHub Actions 生成并验证安装器，或在允许执行固定 SHA-256 便携编译器的环境中完成本地构建。

### 2026-08-05 23:21 - 真实重启恢复通过

- Intent: 验证无需打开图形界面时，开机任务能否自动启动并恢复校园网认证。
- Preconditions: 重新创建 `\AutoLoginUESTC\Monitor`，完成任务合同校验；`SYSTEM` 自检通过，机器凭据可解密，status 和 challenge 检查正常；ToDesk 服务为自动启动。
- Result: Windows 于 23:10:00 启动，`AutoLoginUESTC-CLI.exe` 后台进程于 23:10:46 启动；校园门户返回 `online=true`、`portal_error=ok`；ToDesk 服务正在运行。后台进程占用约 16-21 MB 内存。
- Interpretation: 用户确认这台电脑此前每次重启都会失去校园网认证。本次没有打开 GUI，开机任务自动运行后门户恢复在线，因此真实重启恢复通过。
- Limitation: 本轮确认了后台任务和 ToDesk 服务随系统启动，尚未从外部设备直接验证 Windows 登录前的 ToDesk 远程连接。

### 2026-08-06 10:01 - v0.4.0 正式发布

- Action: 将 PR #1 标记为 Ready 并合并；以合并后的 `main` 创建 `v0.4.0` 标签，替换旧 Draft 附件并公开 Release。
- Verification: `main` 与 `v0.4.0` 均指向提交 `29002a0`；54/54 单元测试通过；敏感信息扫描为零发现；GitHub Actions 完成 PyInstaller、Inno Setup、静默安装、无 Python CLI 和卸载检查。
- Artifacts: 安装器、ZIP 和 `SHA256SUMS.txt` 的 GitHub 端 SHA-256 与本机验收产物一致，发布页和安装器下载返回 HTTP 200。
- Result: [AutoLoginUESTC v0.4.0](https://github.com/SanAntonio021/AutoLoginUESTC/releases/tag/v0.4.0) 已公开。第二台电脑没有复现重启后认证失效，后续只承担安装和卸载兼容性检查。

### 2026-08-06 - 清水河畔发布

- Action: 完成面向普通用户的帖子排版，使用实际 AutoLoginUESTC 设置界面截图，说明使用方法、实测结果和下载地址。
- Result: 用户在“作品发布”分类自行发布《AutoLoginUESTC：给实验室电脑用的校园网自动登录工具》。

### 2026-08-07 - v0.4.1 固定安装目录并正式发布

- Intent: 修复安装器允许自选目录，但 SYSTEM 开机任务只接受 `C:\Program Files\AutoLoginUESTC` 的路径合同不一致问题。
- Action: 安装器固定使用 `C:\Program Files\AutoLoginUESTC`，隐藏目录选择页，不复用旧自定义目录，并拒绝 `/DIR` 覆盖；`v0.4.1` 手动附件只保留安装器和 `SHA256SUMS.txt`，原 `v0.4.0` Release 保持不变。
- Verification: 56/56 单元测试通过；安全扫描为零发现；`MANIFEST.sha256` 的 40 项一致；PR CI run `31149254383` 和 Release run `31149428194` 通过。CI 实测拒绝自定义目录、固定目录安装、独立 CLI、安装后清理和静默卸载均通过。
- Artifacts: `AutoLoginUESTC-v0.4.1-windows-x64-setup.exe` 的 SHA-256 为 `3524a46fc0b61f4136759cbde59fde79c3efb66ddc68959a765014d2839b0390`。GitHub 自动生成的源码 ZIP/TAR 继续保留，项目仍按 MIT License 开源。
- Result: PR #2 已合并，合并提交为 `710286f`；[AutoLoginUESTC v0.4.1](https://github.com/SanAntonio021/AutoLoginUESTC/releases/tag/v0.4.1) 已公开。

### 2026-08-07 - River Side 发布

- Action: 按清水河畔帖子的主要内容，在 River Side 的“科技学术 > 程序员之家”发布《AutoLoginUESTC：给实验室电脑用的校园网自动登录工具》。
- Result: [River Side 话题 22914](https://river-side.cc/t/topic/22914) 已发布，登录态下可见、未隐藏、未删除，同名搜索只命中这一条。
- Visibility: 未登录访问返回 404，因此对外只表述为“站内登录成员可见”，不表述为匿名公开可见。

### 2026-12-28 - 双网卡 Wi-Fi 登录提醒

在有线、无线、系统代理和 TUN 同时开启时，通过有线或系统代理访问联网检测页得到正常响应，绑定无线网卡访问得到认证重定向。仅复制无线跳转参数并通过有线请求页面时，页面识别的客户端与无线请求不同。

本地 v0.5.0 构建通过 67 项单元测试。打包后的 Wi-Fi 程序在未认证的无线网络上运行 `--check` 返回 0。使用相同的域名映射和无线转发代码，在无界面的独立 Edge 中加载了学校 HTTPS 表单，观测到的 6 条门户连接均使用无线源地址。未向学校提交登录请求，未更改原有任务。实际交互窗口、安装升级、重启自启、其他校区和登录后的网络恢复仍待验证。

### 2026-12-28 - 有线和 Wi-Fi 双账号自动登录

v0.6.0 复用原有 SYSTEM 任务。设置独立无线账号后，两条线路分别绑定网卡，按各自门户状态决定是否登录。无线账号与当前 Windows 网络名称一并加密。未配置无线账号时保留原有单账号行为。

本地 77 项测试通过。使用临时随机数据验证了两份机器级 DPAPI 记录可独立保存和读取。通过真实网卡执行只读状态检查，有线返回已在线、无线返回未认证，无线门户识别成功。自动登录的成功、失败和账号隔离场景通过模拟客户端验证。未使用真实账号登录，未修改已安装程序或开机任务。安装升级、重启、双账号同时在线及实际掉线恢复仍待验证。

### 2026-12-28 - 同窗管理有线与 Wi-Fi

v0.6.0 升级安装后，保存主账号时会重复设置目录权限、执行 SYSTEM 自检并重建已有任务。实机保存后任务处于就绪状态，手动启动后确认后台运行、有线在线。无线账号尚未填写。

v0.6.1 把两组账号和状态放入同一窗口，保存时按阶段提示，复用有效任务。80 项单元测试和安全扫描通过，使用模拟数据检查了同窗布局、状态过期、输入保留、任务复用与就绪任务启动。未执行断网或重启测试。

本机已从 v0.6.0 升级至 v0.6.1。三个安装程序文件与构建产物逐一核对 SHA-256 一致，开机任务配置校验通过并恢复运行，主窗口正常打开。

### 2026-12-28 - 同一无线账号允许多个网络

本机由 v0.6.1 升级至 v0.6.2。安装文件与构建产物的 SHA-256 一致。程序在本机验证原网络和当前网络，写入加密记录并确认账号密码不变、允许列表含两个网络。开机任务已恢复运行，两条线路都由新版本后台确认在线。独立绑定有线、无线接口复查校园网状态，两条线路均在线，外网 TLS 探测各通过 2/2。TUN 继续走以太网。

Windows 已将 5 GHz 配置排在首位，原配置排第二，两者均自动连接，第二项允许切回优先级更高的网络。83 项测试和安全扫描通过。模拟测试覆盖两个允许名称、相似名称拒绝、网络发生变化和原账号保留。没有主动下线或重启，未实测 5 GHz 信号消失、恢复时 Windows 的自动切换和后续校园网重新认证。

### 2026-12-28 - 多网络优先级和无线账号分配

v0.7.0 在主窗口加入拖动排序、添加和移除 Wi-Fi、独立或共享无线账号、按实际联网状态切换和恢复。Windows 保存的网络配置仍由系统管理。配套 ClashNetworkFailover 根据短期偏好与实际连通性确定出口。

本机由 v0.6.2 升级，受保护目录内保留升级前加密备份。按有线、5 GHz、原无线网络的顺序启用自动切换并验证加密记录，原两个 Wi-Fi 共用的账号保持不变。三份可执行文件与本地构建产物一致。设置窗口已启动，SYSTEM 任务按新版本更新两条线路的在线状态。TUN 继续走有线，有线和 5 GHz 各自确认校园网在线、外网 TLS 检查均通过 2/2。

应用 90 项、Clash 脚本 10 项测试通过。模拟测试覆盖独立与共享账号、拖动排序、拒绝重试隔离、外网故障触发切换、不可用时回退和恢复首选。没有强制断网、退出认证或重启，未实测本版多 Wi-Fi 自动切换、重新登录或将 Wi-Fi 拖到有线之前后的实际出口变化。当前用户会话读取附近网络列表受限，无法确认可见性时切换可能短暂中断无线连接。

### 2026-12-28 - 简化网络列表

v0.7.1 本地安装完成。主窗口显示网络顺序，点击行展开账号设置，拖动后自动保存。刷新、切换开关、自检和诊断统一放入“设置”。沿用 v0.7.0 的登录与切换逻辑。

91 项单元测试通过，含模拟添加、共用、移除、排序、状态过期和保存校验。用模拟数据检查 3 行和 17 行的窗口布局及滚动。安装后三个程序与本地构建一致，窗口有响应，两个加密文件和配置文件的大小与修改时间未变化。后台任务运行中，复查两条线路均由 v0.7.1 SYSTEM 任务确认在线。未主动断网、注销、重启，也未用真实账号重排或重新保存。

随后核实，当前使用的 Wi-Fi 能上网时，程序仍按列表顺序尝试恢复排在前面的另一条 Wi-Fi。该网络不可用，一次切换约 19 秒后才回到原网络。将常用的 5 GHz 网络移到另一条 Wi-Fi 之前，并保留有线第一和自动切换。保存后观察 228 秒，Windows 未记录无线断开或尝试连接低优先级网络，44 次状态采样均显示两条线路可用，Clash 仍走有线。此结果仅覆盖本机这段观察时间。

### 2026-12-28 - v0.7.1 公开发布

[GitHub Release](https://github.com/SanAntonio021/AutoLoginUESTC/releases/tag/v0.7.1) 对应提交 `b2f958a`。[Windows 构建记录](https://github.com/SanAntonio021/AutoLoginUESTC/actions/runs/52309854900) 包含安全扫描、单元测试、打包、安装和卸载验证。发布的安装包和校验文件均取自该次构建，GitHub 附件摘要与下载的构建产物一致，两个下载入口均返回 HTTP 200。安装包 SHA-256 为 `7c7ffbe86e69022fddc2ec359c54b5f8a177b6668644ff596c809d2acec7fd94`。本机升级测试使用相同版本的本地构建，安装包与 GitHub 产物并非同一文件。

[清水河畔原帖](https://bbs.uestc.edu.cn/forum.php?mod=viewthread&tid=2478059) 和 [River Side 原帖](https://river-side.cc/t/topic/22914) 均已更新标题和首帖，保留原有讨论。登录后从两个旧链接重新打开，均可看到 v0.7.1 正文和新版下载链接。清水河畔保留了标明版本的旧图。River Side 是校友社区，查看帖子需要登录。

### v0.8.0 源码试用（2026-12-28）

- Windows 本机 104 项单元测试通过。新增 13 项覆盖模拟认证、退避、拒绝后暂停、系统服务配置、凭据读写与登录项状态。
- Linux x86-64、ARM64 的 [GitHub Actions 首轮检查](https://github.com/SanAntonio021/AutoLoginUESTC/actions/runs/52320702810) 已通过 systemd 服务文件验证与模拟凭据加解密。
- 未用真实校园网账号运行 Linux 和 macOS 版，未进行板卡断电重启、Mac 登录桌面或双网卡切换实测。当时 Windows 稳定版仍为 v0.7.1。

### v0.8.0 Windows 本机事件通知（2026-12-28）

本机升级后，安装器重新注册了开机任务。确认任务配置有效后手动启动，SYSTEM 监控进程运行，两个状态文件均显示 v0.8.0、校园网在线。三个已安装程序与构建产物逐一校验一致。本地安装包 SHA-256 为 `ec53459fde3fb33eed7ba1a7fa4e3ca1457079403f33a22deb784035a606a40c`，仅供本机验证。

应用 107 项单元测试、静态安全扫描和切换脚本 15 项自测通过。TUN 开启、有线和无线同时在线时，脚本收到校园网状态通知并在本机时间 19:04:14 完成检查，下一轮于 19:05:15 由定时器触发，期间刷新本地状态未额外探测外网。未主动退出认证、断网或重启。新版断线接管、恢复切回只做了模拟验证。

### v0.8.0 Windows 事件触发检查（2026-12-28）

本地安装包 `AutoLoginUESTC-v0.8.0-windows-x64-events-setup.exe` 的 SHA-256 为 `3d9bd599cbc6626a96b3804b82baa84112821caa01b5ca12eef0dbe45a690284`，与上一份同版本安装包分开保存。三个已安装程序与构建产物一致。开机任务已恢复运行，有线和 Wi-Fi 均记录了 IPv4、网络配置、联网状态、系统唤醒和账号配置订阅，无线还订阅了 WLAN 连接事件。两条线路首次和第二次确认在线的间隔分别为 61 秒和 65 秒。这是本机一次稳定联网观测。

113 项应用测试、静态安全扫描和 15 项配套脚本测试通过。在本地用 PowerShell 启动事件代替网络变化，两个程序均连续两次收到通知。另用临时测试目录验证账号文件变更能唤醒检查，状态写入不会触发检查。断线恢复、登录和优先级变化做了模拟测试，未实际重启、唤醒、切换网卡或退出校园网。Linux 和 macOS 的监控方式未改动。
