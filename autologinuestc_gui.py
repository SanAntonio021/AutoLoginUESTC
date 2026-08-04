#!/usr/bin/env python3
"""Chinese Windows setup wizard for AutoLoginUESTC."""

from __future__ import annotations

import ctypes
from dataclasses import replace
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from autologinuestc_startup import (
    StateStore,
    StartupError,
    bundled_config_path,
    create_acceptance_report,
    default_data_root,
    installed_cli_path,
    install_monitor_task,
    is_administrator,
    protect_data_directory,
    public_task_status,
    run_system_self_test,
    task_status,
)
from uestc_autologin import (
    APP_VERSION,
    SUPPORTED_DOMAINS,
    AppConfig,
    AppError,
    CredentialError,
    CredentialStore,
    PortalDiscovery,
    SrunClient,
)


COLORS = {
    "canvas": "#F6F7F8",
    "surface": "#FFFFFF",
    "graphite": "#202428",
    "muted": "#667078",
    "divider": "#D8DDE1",
    "green": "#18794E",
    "green_soft": "#EAF5EF",
    "amber": "#A85D00",
    "amber_soft": "#FFF4E5",
    "focus": "#176B87",
}


class AutoLoginApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("AutoLoginUESTC")
        self.root.geometry("780x680")
        self.root.minsize(720, 620)
        self.root.configure(background=COLORS["canvas"])
        self.root.protocol("WM_DELETE_WINDOW", self._close)

        self.data_root = default_data_root()
        self.config_path = self.data_root / "config.json"
        self.base_config = self._load_initial_config()
        self.client = SrunClient(self.base_config)
        self.discovery: PortalDiscovery | None = None
        self.elevated = is_administrator()
        self.busy = False
        self.step = 0
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()

        self.account_var = tk.StringVar()
        self.domain_var = tk.StringVar(value=self.base_config.domain)
        self.password_var = tk.StringVar()
        self.confirm_var = tk.StringVar()
        self.portal_value = tk.StringVar(value="未检测")
        self.credential_value = tk.StringVar(value="未配置")
        self.startup_value = tk.StringVar(value="未安装")
        self.verify_value = tk.StringVar(value="未运行")
        self.banner_value = tk.StringVar()

        self._configure_style()
        self._build_ui()
        self._refresh_access_state()
        self.root.after(50, self._drain_ui_queue)
        self.root.after(150, self.refresh_task_status)

    def _load_initial_config(self) -> AppConfig:
        if self.config_path.exists():
            return AppConfig.load(self.config_path)
        return AppConfig.load(bundled_config_path())

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("App.TFrame", background=COLORS["canvas"])
        style.configure("Surface.TFrame", background=COLORS["surface"])
        style.configure(
            "Title.TLabel",
            background=COLORS["canvas"],
            foreground=COLORS["graphite"],
            font=("Segoe UI Variable Display", 21, "bold"),
        )
        style.configure(
            "Version.TLabel",
            background=COLORS["canvas"],
            foreground=COLORS["muted"],
            font=("Cascadia Mono", 9),
        )
        style.configure(
            "Step.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["graphite"],
            font=("Segoe UI Variable Text", 12, "bold"),
        )
        style.configure(
            "Body.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
            font=("Segoe UI Variable Text", 10),
        )
        style.configure(
            "Value.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["graphite"],
            font=("Segoe UI Variable Text", 10),
        )
        style.configure("TButton", font=("Segoe UI Variable Text", 10), padding=(12, 6))
        style.configure("Accent.TButton", font=("Segoe UI Variable Text", 10, "bold"))
        style.map(
            "Accent.TButton",
            foreground=[("disabled", "#8A9197"), ("!disabled", "#FFFFFF")],
            background=[("!disabled", COLORS["green"])],
        )
        style.configure("TEntry", padding=5)
        style.configure("TCombobox", padding=4)

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, style="App.TFrame", padding=(28, 22, 28, 20))
        outer.pack(fill="both", expand=True)

        heading = ttk.Frame(outer, style="App.TFrame")
        heading.pack(fill="x", pady=(0, 15))
        ttk.Label(heading, text="AutoLoginUESTC", style="Title.TLabel").pack(side="left")
        ttk.Label(
            heading, text=f"v{APP_VERSION}  Windows 11 x64", style="Version.TLabel"
        ).pack(side="right", pady=(10, 0))

        self.banner = tk.Label(
            outer,
            textvariable=self.banner_value,
            anchor="w",
            padx=12,
            pady=8,
            font=("Segoe UI Variable Text", 10),
            borderwidth=0,
        )
        self.banner.pack(fill="x", pady=(0, 14))

        body = ttk.Frame(outer, style="Surface.TFrame", padding=(0, 0, 18, 0))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        self.rail = tk.Canvas(
            body,
            width=68,
            background=COLORS["surface"],
            highlightthickness=0,
        )
        self.rail.grid(row=0, column=0, sticky="ns")

        content = ttk.Frame(body, style="Surface.TFrame")
        content.grid(row=0, column=1, sticky="nsew")
        content.columnconfigure(0, weight=1)

        self._portal_section(content, 0)
        ttk.Separator(content).grid(row=1, column=0, sticky="ew")
        self._credential_section(content, 2)
        ttk.Separator(content).grid(row=3, column=0, sticky="ew")
        self._startup_section(content, 4)
        ttk.Separator(content).grid(row=5, column=0, sticky="ew")
        self._verification_section(content, 6)

        self.root.bind("<Configure>", lambda _event: self._draw_rail())
        self.root.after_idle(self._draw_rail)

    def _section(self, parent: ttk.Frame, row: int, title: str) -> ttk.Frame:
        section = ttk.Frame(parent, style="Surface.TFrame", padding=(0, 15, 0, 15))
        section.grid(row=row, column=0, sticky="ew")
        section.columnconfigure(0, weight=1)
        ttk.Label(section, text=title, style="Step.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )
        return section

    def _portal_section(self, parent: ttk.Frame, row: int) -> None:
        section = self._section(parent, row, "门户检测")
        ttk.Label(section, textvariable=self.portal_value, style="Value.TLabel").grid(
            row=1, column=0, sticky="w"
        )
        self.discover_button = ttk.Button(
            section, text="检测门户", command=self.discover_portal
        )
        self.discover_button.grid(row=1, column=1, sticky="e", padx=(12, 0))

    def _credential_section(self, parent: ttk.Frame, row: int) -> None:
        section = self._section(parent, row, "认证凭据")
        form = ttk.Frame(section, style="Surface.TFrame")
        form.grid(row=1, column=0, columnspan=2, sticky="ew")
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text="账号", style="Body.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=3
        )
        self.account_entry = ttk.Entry(form, textvariable=self.account_var, width=32)
        self.account_entry.grid(row=0, column=1, sticky="ew", pady=3)
        self.domain_combo = ttk.Combobox(
            form,
            textvariable=self.domain_var,
            values=SUPPORTED_DOMAINS,
            state="readonly",
            width=14,
        )
        self.domain_combo.grid(row=0, column=2, sticky="e", padx=(8, 0), pady=3)
        ttk.Label(form, text="密码", style="Body.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=3
        )
        self.password_entry = ttk.Entry(
            form, textvariable=self.password_var, show="●", width=32
        )
        self.password_entry.grid(row=1, column=1, sticky="ew", pady=3)
        ttk.Label(form, text="确认", style="Body.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=3
        )
        self.confirm_entry = ttk.Entry(
            form, textvariable=self.confirm_var, show="●", width=32
        )
        self.confirm_entry.grid(row=2, column=1, sticky="ew", pady=3)
        ttk.Label(form, textvariable=self.credential_value, style="Body.TLabel").grid(
            row=2, column=2, sticky="e", padx=(8, 0), pady=3
        )
        self.save_button = ttk.Button(
            section, text="保存凭据", command=self.save_credentials
        )
        self.save_button.grid(row=2, column=1, sticky="e", pady=(8, 0))

    def _startup_section(self, parent: ttk.Frame, row: int) -> None:
        section = self._section(parent, row, "开机认证")
        ttk.Label(section, textvariable=self.startup_value, style="Value.TLabel").grid(
            row=1, column=0, sticky="w"
        )
        self.enable_button = tk.Button(
            section,
            text="启用开机认证",
            command=self.enable_startup,
            background=COLORS["green"],
            foreground="#FFFFFF",
            activebackground="#12633F",
            activeforeground="#FFFFFF",
            disabledforeground="#8A9197",
            font=("Segoe UI Variable Text", 10, "bold"),
            relief="flat",
            borderwidth=0,
            padx=14,
            pady=7,
            cursor="hand2",
        )
        self.enable_button.grid(row=1, column=1, sticky="e", padx=(12, 0))

    def _verification_section(self, parent: ttk.Frame, row: int) -> None:
        section = self._section(parent, row, "验证与报告")
        ttk.Label(section, textvariable=self.verify_value, style="Value.TLabel").grid(
            row=1, column=0, sticky="w"
        )
        actions = ttk.Frame(section, style="Surface.TFrame")
        actions.grid(row=1, column=1, sticky="e", padx=(12, 0))
        self.test_button = ttk.Button(
            actions, text="运行 SYSTEM 自检", command=self.run_self_test
        )
        self.test_button.pack(side="left")
        self.report_button = ttk.Button(
            actions, text="导出验收报告", command=self.export_report
        )
        self.report_button.pack(side="left", padx=(8, 0))

    def _draw_rail(self) -> None:
        if not self.rail.winfo_exists():
            return
        height = max(self.rail.winfo_height(), 480)
        positions = [55, height * 0.34, height * 0.61, height - 55]
        self.rail.delete("all")
        self.rail.create_line(
            34,
            positions[0],
            34,
            positions[-1],
            fill=COLORS["divider"],
            width=2,
        )
        for index, y_pos in enumerate(positions, start=1):
            done = index <= self.step
            fill = COLORS["green"] if done else COLORS["surface"]
            outline = COLORS["green"] if done else COLORS["divider"]
            text = "✓" if done else str(index)
            text_color = "#FFFFFF" if done else COLORS["muted"]
            self.rail.create_oval(
                23, y_pos - 11, 45, y_pos + 11, fill=fill, outline=outline, width=2
            )
            self.rail.create_text(
                34,
                y_pos,
                text=text,
                fill=text_color,
                font=("Segoe UI Variable Text", 9, "bold"),
            )

    def _set_step(self, step: int) -> None:
        self.step = max(self.step, min(step, 4))
        self._draw_rail()

    def _set_banner(self, text: str, kind: str) -> None:
        if kind == "ok":
            self.banner.configure(
                background=COLORS["green_soft"], foreground=COLORS["green"]
            )
        elif kind == "warn":
            self.banner.configure(
                background=COLORS["amber_soft"], foreground=COLORS["amber"]
            )
        else:
            self.banner.configure(
                background="#EEF2F4", foreground=COLORS["graphite"]
            )
        self.banner_value.set(text)

    def _refresh_access_state(self) -> None:
        if self.elevated:
            self._set_banner("管理员权限已就绪", "ok")
        else:
            self._set_banner("需要管理员权限才能保存凭据并启用开机认证", "warn")
        credential_state = CredentialStore(
            self.config_path.parent / self.base_config.credential_file
        ).inspect()
        if credential_state == {"configured": True, "scope": "machine"}:
            self.credential_value.set("机器凭据已保存")
            self._set_step(2)
        editable = "normal" if self.elevated else "disabled"
        readonly = "readonly" if self.elevated else "disabled"
        for widget in (self.account_entry, self.password_entry, self.confirm_entry):
            widget.configure(state=editable)
        self.domain_combo.configure(state=readonly)
        for widget in (self.save_button, self.enable_button, self.test_button):
            widget.configure(state=editable)
        if not self.elevated:
            self.enable_button.configure(text="以管理员身份重新打开", command=self.relaunch_elevated)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.discover_button.configure(state=state)
        self.report_button.configure(state=state)
        if self.elevated:
            for widget in (self.save_button, self.enable_button, self.test_button):
                widget.configure(state=state)
            entry_state = "disabled" if busy else "normal"
            for widget in (self.account_entry, self.password_entry, self.confirm_entry):
                widget.configure(state=entry_state)
            self.domain_combo.configure(state="disabled" if busy else "readonly")
        self.root.configure(cursor="wait" if busy else "")

    def _background(
        self, function: Callable[[], Any], success: Callable[[Any], None]
    ) -> None:
        if self.busy:
            return
        self._set_busy(True)

        def worker() -> None:
            try:
                result = function()
            except Exception as exc:
                self._ui_queue.put(("error", exc))
            else:
                self._ui_queue.put(("success", (success, result)))

        threading.Thread(target=worker, daemon=True).start()

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                kind, payload = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "error":
                self._background_error(payload)
            else:
                callback, result = payload
                self._background_success(callback, result)
        if self.root.winfo_exists():
            self.root.after(50, self._drain_ui_queue)

    def _background_success(self, success: Callable[[Any], None], result: Any) -> None:
        self._set_busy(False)
        success(result)

    def _background_error(self, exception: Exception) -> None:
        self._set_busy(False)
        text = str(exception) if isinstance(exception, AppError) else "操作未完成"
        self._set_banner(text, "warn")
        messagebox.showerror("AutoLoginUESTC", text, parent=self.root)

    def discover_portal(self) -> None:
        self._set_banner("正在检测门户", "info")

        def success(discovery: PortalDiscovery) -> None:
            self.discovery = discovery
            self.domain_combo.configure(values=discovery.domains)
            if discovery.username:
                self.account_var.set(discovery.username)
                self.domain_var.set(
                    "@" + discovery.username.partition("@")[2]
                    if "@" in discovery.username
                    else self.base_config.domain
                )
            elif discovery.domains:
                self.domain_var.set(discovery.domains[0])
            status = "在线" if discovery.online else "未认证"
            self.portal_value.set(
                f"{discovery.auth_gateway}  ·  ac_id={discovery.ac_id}  ·  {status}"
            )
            self._set_step(1)
            self._set_banner("门户检测完成", "ok")

        self._background(self.client.discover, success)

    def _full_username(self) -> str:
        username = self.account_var.get().strip()
        if not username:
            raise CredentialError("请输入账号")
        if "@" not in username:
            domain = self.domain_var.get().strip()
            if domain not in SUPPORTED_DOMAINS:
                raise CredentialError("请选择账号域或输入完整账号")
            username += domain
        return username

    def _effective_config(self) -> AppConfig:
        domain = self.domain_var.get().strip() or self.base_config.domain
        if self.discovery:
            return replace(
                self.base_config,
                gateway=self.discovery.auth_gateway,
                ac_id=self.discovery.ac_id,
                domain=domain,
            )
        return replace(self.base_config, domain=domain)

    def save_credentials(self) -> None:
        if not self.elevated:
            self.relaunch_elevated()
            return
        try:
            username = self._full_username()
            password = self.password_var.get()
            if not password:
                raise CredentialError("请输入密码")
            if password != self.confirm_var.get():
                raise CredentialError("两次输入的密码不一致")
            config = self._effective_config()
        except CredentialError as exc:
            self._background_error(exc)
            return

        def save() -> None:
            protect_data_directory(self.data_root)
            config.save(self.config_path)
            CredentialStore(self.data_root / config.credential_file).save(
                username, password, "machine"
            )
            protect_data_directory(self.data_root)

        def success(_result: Any) -> None:
            self.password_var.set("")
            self.confirm_var.set("")
            self.base_config = config
            self.client = SrunClient(config)
            self.credential_value.set("机器凭据已保存")
            self._set_step(2)
            self._set_banner("凭据已加密保存", "ok")

        self._set_banner("正在保存凭据", "info")
        self._background(save, success)

    def enable_startup(self) -> None:
        if not self.elevated:
            self.relaunch_elevated()
            return

        def enable() -> dict[str, Any]:
            store = CredentialStore(self.data_root / self.base_config.credential_file)
            if store.inspect() != {"configured": True, "scope": "machine"}:
                raise CredentialError("请先保存机器凭据")
            code, self_test = run_system_self_test(installed_cli_path(), self.config_path)
            if code != 0:
                raise StartupError(
                    f"SYSTEM 自检未通过：{self_test.get('error_code', 'unexpected_error')}"
                )
            return install_monitor_task(installed_cli_path(), self.config_path)

        def success(_result: dict[str, Any]) -> None:
            self.startup_value.set("SYSTEM 开机任务已启用")
            self.verify_value.set("SYSTEM 自检通过")
            self._set_step(4)
            self._set_banner("开机认证已启用", "ok")

        self._set_banner("正在执行 SYSTEM 自检并创建开机任务", "info")
        self._background(enable, success)

    def run_self_test(self) -> None:
        if not self.elevated:
            self.relaunch_elevated()
            return

        def success(result: tuple[int, dict[str, Any]]) -> None:
            code, payload = result
            if code == 0:
                self.verify_value.set("SYSTEM 自检通过")
                self._set_step(4)
                self._set_banner("SYSTEM 自检通过", "ok")
            else:
                error_code = str(payload.get("error_code") or "unexpected_error")
                self.verify_value.set(f"自检失败：{error_code}")
                self._set_banner(f"SYSTEM 自检失败：{error_code}", "warn")

        self._set_banner("正在运行 SYSTEM 自检", "info")
        self._background(
            lambda: run_system_self_test(installed_cli_path(), self.config_path), success
        )

    def refresh_task_status(self) -> None:
        def success(raw: dict[str, Any]) -> None:
            status = public_task_status(raw, installed_cli_path(), self.config_path)
            if status["valid"]:
                self.startup_value.set(f"任务已启用 · {status.get('state') or '就绪'}")
                self._set_step(3)
            elif status["exists"]:
                self.startup_value.set("任务配置需要修复")
            else:
                self.startup_value.set("未安装")

        self._background(task_status, success)

    def export_report(self) -> None:
        directory = filedialog.askdirectory(parent=self.root, title="选择验收报告保存位置")
        if not directory:
            return

        def success(path: Path) -> None:
            self._set_banner(f"验收报告已导出：{path.name}", "ok")

        self._background(
            lambda: create_acceptance_report(Path(directory), self.config_path), success
        )

    def relaunch_elevated(self) -> None:
        if getattr(sys, "frozen", False):
            executable = sys.executable
            parameters = ""
        else:
            executable = sys.executable
            parameters = f'"{Path(__file__).resolve()}"'
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", executable, parameters, str(Path(executable).parent), 1
        )
        if result <= 32:
            self._set_banner("未获得管理员权限", "warn")
            return
        self.root.destroy()

    def _close(self) -> None:
        if self.busy:
            messagebox.showwarning("AutoLoginUESTC", "当前操作完成后再关闭窗口", parent=self.root)
            return
        self.password_var.set("")
        self.confirm_var.set("")
        self.root.destroy()


def main() -> int:
    if sys.platform != "win32":
        print("AutoLoginUESTC GUI supports Windows 11 x64 only.", file=sys.stderr)
        return 2
    root = tk.Tk()
    try:
        AutoLoginApp(root)
    except AppError as exc:
        root.withdraw()
        messagebox.showerror("AutoLoginUESTC", str(exc), parent=root)
        root.destroy()
        return 2
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
