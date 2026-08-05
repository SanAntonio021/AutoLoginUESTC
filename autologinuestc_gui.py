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
    "canvas": "#F3F5F6",
    "surface": "#FFFFFF",
    "graphite": "#1D2529",
    "muted": "#5E6B72",
    "divider": "#D9E0E3",
    "green": "#16784B",
    "green_dark": "#105F3B",
    "green_soft": "#EAF5EF",
    "amber": "#9A5A08",
    "amber_soft": "#FFF4E3",
    "neutral_soft": "#EDF2F4",
    "focus": "#176B87",
}


def account_for_display(username: str, fallback_domain: str) -> tuple[str, str]:
    """Hide a supported portal suffix while retaining it for authentication."""
    value = username.strip()
    local_part, separator, suffix = value.partition("@")
    if separator and local_part:
        domain = "@" + suffix
        if domain in SUPPORTED_DOMAINS:
            return local_part, domain
    return value, fallback_domain


class AutoLoginApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("AutoLoginUESTC")
        self.root.geometry("760x650")
        self.root.minsize(680, 560)
        self.root.configure(background=COLORS["canvas"])
        self.root.protocol("WM_DELETE_WINDOW", self._close)

        self.data_root = default_data_root()
        self.config_path = self.data_root / "config.json"
        self.base_config = self._load_initial_config()
        self.client = SrunClient(self.base_config)
        self.discovery: PortalDiscovery | None = None
        self.elevated = is_administrator()
        self.busy = False
        self.credentials_configured = False
        self.task_known = False
        self.task_valid = False
        self.editing = True
        self.advanced_visible = False
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()

        self.account_var = tk.StringVar()
        self.domain_var = tk.StringVar(value=self.base_config.domain)
        self.password_var = tk.StringVar()
        self.confirm_var = tk.StringVar()
        self.summary_title = tk.StringVar(value="正在读取本机设置")
        self.summary_detail = tk.StringVar(value="")
        self.portal_value = tk.StringVar(value="正在检测")
        self.portal_detail = tk.StringVar(value="")
        self.startup_value = tk.StringVar(value="正在检查")
        self.verify_value = tk.StringVar(value="尚未检查")
        self.saved_value = tk.StringVar(value="登录信息已加密保存在本机")
        self.banner_value = tk.StringVar()

        self._configure_style()
        self._build_ui()
        self._refresh_access_state()
        self.root.after(50, self._drain_ui_queue)
        self.root.after(150, self.refresh_overview)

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
            font=("Segoe UI Variable Display", 20, "bold"),
        )
        style.configure(
            "Subtitle.TLabel",
            background=COLORS["canvas"],
            foreground=COLORS["muted"],
            font=("Segoe UI Variable Text", 10),
        )
        style.configure(
            "Version.TLabel",
            background=COLORS["canvas"],
            foreground=COLORS["muted"],
            font=("Cascadia Mono", 9),
        )
        style.configure(
            "Section.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["graphite"],
            font=("Segoe UI Variable Text", 13, "bold"),
        )
        style.configure(
            "Field.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["graphite"],
            font=("Segoe UI Variable Text", 10),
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
        style.configure("TButton", font=("Segoe UI Variable Text", 10), padding=(12, 7))
        style.configure("TEntry", padding=7)

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, style="App.TFrame", padding=(30, 24, 30, 24))
        outer.pack(fill="both", expand=True)

        heading = ttk.Frame(outer, style="App.TFrame")
        heading.pack(fill="x", pady=(0, 16))
        heading.columnconfigure(0, weight=1)
        ttk.Label(heading, text="AutoLoginUESTC", style="Title.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            heading, text="电子科技大学校园网自动登录", style="Subtitle.TLabel"
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))
        ttk.Label(
            heading, text=f"v{APP_VERSION}  Windows 11 x64", style="Version.TLabel"
        ).grid(row=0, column=1, rowspan=2, sticky="e")

        self.summary_panel = tk.Frame(outer, background=COLORS["neutral_soft"])
        self.summary_panel.pack(fill="x", pady=(0, 14))
        self.summary_bar = tk.Frame(
            self.summary_panel, width=5, background=COLORS["focus"]
        )
        self.summary_bar.pack(side="left", fill="y")
        summary_text = tk.Frame(self.summary_panel, background=COLORS["neutral_soft"])
        summary_text.pack(side="left", fill="x", expand=True, padx=16, pady=12)
        self.summary_title_label = tk.Label(
            summary_text,
            textvariable=self.summary_title,
            anchor="w",
            background=COLORS["neutral_soft"],
            foreground=COLORS["graphite"],
            font=("Segoe UI Variable Text", 12, "bold"),
        )
        self.summary_title_label.pack(fill="x")
        self.summary_detail_label = tk.Label(
            summary_text,
            textvariable=self.summary_detail,
            anchor="w",
            background=COLORS["neutral_soft"],
            foreground=COLORS["muted"],
            font=("Segoe UI Variable Text", 10),
        )
        self.summary_detail_label.pack(fill="x", pady=(3, 0))

        self.banner = tk.Label(
            outer,
            textvariable=self.banner_value,
            anchor="w",
            padx=12,
            pady=8,
            font=("Segoe UI Variable Text", 10),
            borderwidth=0,
        )

        self.surface = ttk.Frame(
            outer, style="Surface.TFrame", padding=(24, 20, 24, 18)
        )
        self.surface.pack(fill="both", expand=True)
        self.surface.columnconfigure(0, weight=1)

        setup = ttk.Frame(self.surface, style="Surface.TFrame")
        setup.grid(row=0, column=0, sticky="ew")
        setup.columnconfigure(0, weight=1)
        self.setup_title = ttk.Label(setup, text="首次设置", style="Section.TLabel")
        self.setup_title.grid(row=0, column=0, sticky="w")

        self.form_frame = ttk.Frame(setup, style="Surface.TFrame")
        self.form_frame.grid(row=1, column=0, sticky="ew", pady=(14, 2))
        self.form_frame.columnconfigure(0, weight=1)
        self.form_frame.columnconfigure(1, weight=1)

        ttk.Label(
            self.form_frame, text="学号或完整上网账号", style="Field.TLabel"
        ).grid(row=0, column=0, columnspan=2, sticky="w")
        self.account_entry = ttk.Entry(
            self.form_frame, textvariable=self.account_var, width=42
        )
        self.account_entry.grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(5, 13)
        )

        ttk.Label(self.form_frame, text="密码", style="Field.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 7)
        )
        ttk.Label(self.form_frame, text="确认密码", style="Field.TLabel").grid(
            row=2, column=1, sticky="w", padx=(7, 0)
        )
        self.password_entry = ttk.Entry(
            self.form_frame, textvariable=self.password_var, show="●", width=24
        )
        self.password_entry.grid(row=3, column=0, sticky="ew", padx=(0, 7), pady=(5, 0))
        self.confirm_entry = ttk.Entry(
            self.form_frame, textvariable=self.confirm_var, show="●", width=24
        )
        self.confirm_entry.grid(row=3, column=1, sticky="ew", padx=(7, 0), pady=(5, 0))

        actions = ttk.Frame(self.form_frame, style="Surface.TFrame")
        actions.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(16, 0))
        actions.columnconfigure(0, weight=1)
        self.cancel_button = ttk.Button(
            actions, text="取消", command=self._cancel_edit
        )
        self.cancel_button.grid(row=0, column=1, padx=(0, 8))
        self.primary_button = tk.Button(
            actions,
            text="保存并启用自动登录",
            command=self.save_and_enable,
            background=COLORS["green"],
            foreground="#FFFFFF",
            activebackground=COLORS["green_dark"],
            activeforeground="#FFFFFF",
            disabledforeground="#8A9197",
            font=("Segoe UI Variable Text", 10, "bold"),
            relief="flat",
            borderwidth=0,
            padx=18,
            pady=9,
            cursor="hand2",
        )
        self.primary_button.grid(row=0, column=2)

        self.manage_frame = ttk.Frame(setup, style="Surface.TFrame")
        self.manage_frame.grid(row=1, column=0, sticky="ew", pady=(14, 4))
        self.manage_frame.columnconfigure(0, weight=1)
        ttk.Label(
            self.manage_frame, textvariable=self.saved_value, style="Body.TLabel"
        ).grid(row=0, column=0, sticky="w")
        self.edit_button = ttk.Button(
            self.manage_frame, text="更改账号或密码", command=self._show_edit_form
        )
        self.edit_button.grid(row=0, column=1, padx=(10, 0))
        self.enable_saved_button = tk.Button(
            self.manage_frame,
            text="启用自动登录",
            command=self.enable_startup,
            background=COLORS["green"],
            foreground="#FFFFFF",
            activebackground=COLORS["green_dark"],
            activeforeground="#FFFFFF",
            disabledforeground="#8A9197",
            font=("Segoe UI Variable Text", 10, "bold"),
            relief="flat",
            borderwidth=0,
            padx=16,
            pady=8,
            cursor="hand2",
        )
        self.enable_saved_button.grid(row=0, column=2, padx=(8, 0))

        ttk.Separator(self.surface).grid(row=1, column=0, sticky="ew", pady=(20, 12))
        self.advanced_button = ttk.Button(
            self.surface, text="高级工具 ▸", command=self._toggle_advanced
        )
        self.advanced_button.grid(row=2, column=0, sticky="w")

        self.advanced_frame = ttk.Frame(self.surface, style="Surface.TFrame")
        self.advanced_frame.grid(row=3, column=0, sticky="ew", pady=(13, 0))
        self.advanced_frame.columnconfigure(1, weight=1)

        ttk.Label(self.advanced_frame, text="校园网状态", style="Body.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 16), pady=3
        )
        ttk.Label(
            self.advanced_frame, textvariable=self.portal_value, style="Value.TLabel"
        ).grid(row=0, column=1, sticky="w", pady=3)
        ttk.Label(
            self.advanced_frame, textvariable=self.portal_detail, style="Body.TLabel"
        ).grid(row=1, column=1, sticky="w", pady=(0, 5))
        ttk.Label(
            self.advanced_frame, text="开机自动登录", style="Body.TLabel"
        ).grid(row=2, column=0, sticky="w", padx=(0, 16), pady=3)
        ttk.Label(
            self.advanced_frame, textvariable=self.startup_value, style="Value.TLabel"
        ).grid(row=2, column=1, sticky="w", pady=3)
        ttk.Label(self.advanced_frame, text="后台检查", style="Body.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 16), pady=3
        )
        ttk.Label(
            self.advanced_frame, textvariable=self.verify_value, style="Value.TLabel"
        ).grid(row=3, column=1, sticky="w", pady=3)

        advanced_actions = ttk.Frame(self.advanced_frame, style="Surface.TFrame")
        advanced_actions.grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.discover_button = ttk.Button(
            advanced_actions, text="重新检测网络", command=self.discover_portal
        )
        self.discover_button.pack(side="left")
        self.test_button = ttk.Button(
            advanced_actions, text="检查后台运行", command=self.run_self_test
        )
        self.test_button.pack(side="left", padx=(8, 0))
        self.report_button = ttk.Button(
            advanced_actions, text="导出诊断报告", command=self.export_report
        )
        self.report_button.pack(side="left", padx=(8, 0))
        self.advanced_frame.grid_remove()

    def _set_summary(self, title: str, detail: str, kind: str) -> None:
        if kind == "ok":
            background, accent = COLORS["green_soft"], COLORS["green"]
        elif kind == "warn":
            background, accent = COLORS["amber_soft"], COLORS["amber"]
        else:
            background, accent = COLORS["neutral_soft"], COLORS["focus"]
        self.summary_title.set(title)
        self.summary_detail.set(detail)
        self.summary_panel.configure(background=background)
        self.summary_bar.configure(background=accent)
        text_frame = self.summary_title_label.master
        text_frame.configure(background=background)
        self.summary_title_label.configure(background=background)
        self.summary_detail_label.configure(background=background)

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
                background=COLORS["neutral_soft"], foreground=COLORS["graphite"]
            )
        self.banner_value.set(text)
        if not self.banner.winfo_manager():
            self.banner.pack(fill="x", pady=(0, 12), before=self.surface)

    def _show_form(self, visible: bool) -> None:
        if visible:
            self.manage_frame.grid_remove()
            self.form_frame.grid()
        else:
            self.form_frame.grid_remove()
            self.manage_frame.grid()

    def _render_overview(self) -> None:
        if not self.elevated:
            self._set_summary(
                "需要管理员权限",
                "重新打开后才能保存登录信息并启用自动登录",
                "warn",
            )
            self.setup_title.configure(text="首次设置")
            self._show_form(True)
            self.cancel_button.grid_remove()
            self.primary_button.configure(
                text="以管理员身份打开", command=self.relaunch_elevated
            )
            return

        self.primary_button.configure(command=self.save_and_enable)
        if not self.credentials_configured:
            self._set_summary(
                "完成首次设置",
                "保存登录信息后，本机会自动启用开机登录",
                "info",
            )
            self.setup_title.configure(text="登录信息")
            self._show_form(True)
            self.cancel_button.grid_remove()
            self.primary_button.configure(text="保存并启用自动登录")
            return

        if self.editing:
            self._set_summary(
                "更改登录信息",
                "保存后会重新检查并保持开机自动登录",
                "info",
            )
            self.setup_title.configure(text="登录信息")
            self._show_form(True)
            self.cancel_button.grid()
            self.primary_button.configure(text="保存更改并保持自动登录")
            return

        self._show_form(False)
        self.setup_title.configure(text="当前设置")
        if not self.task_known:
            self._set_summary("正在检查自动登录设置", "请稍候", "info")
            self.enable_saved_button.grid_remove()
            return
        if self.task_valid:
            self._set_summary(
                "自动登录已启用",
                "可以关闭此窗口；开机后将在后台自动连接校园网",
                "ok",
            )
            self.enable_saved_button.grid_remove()
            return
        self._set_summary(
            "登录信息已保存",
            "启用开机自动登录即可完成设置",
            "warn",
        )
        self.enable_saved_button.grid()

    def _refresh_access_state(self) -> None:
        try:
            credential_state = CredentialStore(
                self.config_path.parent / self.base_config.credential_file
            ).inspect()
        except AppError:
            credential_state = {"configured": False, "scope": ""}
        self.credentials_configured = credential_state == {
            "configured": True,
            "scope": "machine",
        }
        self.editing = not self.credentials_configured
        self._set_busy(False)
        self._render_overview()

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        common_state = "disabled" if busy else "normal"
        for widget in (
            self.primary_button,
            self.enable_saved_button,
            self.edit_button,
            self.cancel_button,
            self.discover_button,
            self.report_button,
            self.advanced_button,
        ):
            widget.configure(state=common_state)
        self.test_button.configure(
            state="disabled" if busy or not self.elevated else "normal"
        )
        entry_state = "normal" if self.elevated and not busy else "disabled"
        for widget in (self.account_entry, self.password_entry, self.confirm_entry):
            widget.configure(state=entry_state)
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

    def _toggle_advanced(self) -> None:
        self.advanced_visible = not self.advanced_visible
        if self.advanced_visible:
            self.advanced_frame.grid()
            self.advanced_button.configure(text="高级工具 ▾")
        else:
            self.advanced_frame.grid_remove()
            self.advanced_button.configure(text="高级工具 ▸")

    def _show_edit_form(self) -> None:
        self.editing = True
        try:
            username, _password = CredentialStore(
                self.config_path.parent / self.base_config.credential_file
            ).load()
        except AppError:
            username = ""
        if username:
            account, domain = account_for_display(username, self.base_config.domain)
            self.account_var.set(account)
            self.domain_var.set(domain)
        self.password_var.set("")
        self.confirm_var.set("")
        self._render_overview()
        self.account_entry.focus_set()

    def _cancel_edit(self) -> None:
        self.password_var.set("")
        self.confirm_var.set("")
        self.editing = False
        self._render_overview()

    def _apply_discovery(self, discovery: PortalDiscovery) -> None:
        self.discovery = discovery
        if discovery.username and not self.account_var.get().strip():
            account, domain = account_for_display(
                discovery.username, self.base_config.domain
            )
            self.account_var.set(account)
            self.domain_var.set(domain)
        elif discovery.domains and self.domain_var.get() not in discovery.domains:
            self.domain_var.set(discovery.domains[0])
        self.portal_value.set("已连接" if discovery.online else "尚未认证")
        self.portal_detail.set(
            f"{discovery.auth_gateway} · 认证入口 {discovery.ac_id}"
        )

    def _apply_task_status(self, raw: dict[str, Any]) -> None:
        status = public_task_status(raw, installed_cli_path(), self.config_path)
        self.task_known = True
        self.task_valid = bool(status["valid"])
        if self.task_valid:
            self.startup_value.set("已启用")
        elif status["exists"]:
            self.startup_value.set("需要修复")
        else:
            self.startup_value.set("未启用")

    def refresh_overview(self) -> None:
        def inspect() -> tuple[dict[str, Any] | None, PortalDiscovery | None, str, str]:
            raw: dict[str, Any] | None = None
            discovery: PortalDiscovery | None = None
            task_error = ""
            portal_error = ""
            if self.elevated:
                try:
                    raw = task_status()
                except AppError as exc:
                    task_error = str(exc)
            try:
                discovery = self.client.discover()
            except AppError as exc:
                portal_error = str(exc)
            return raw, discovery, task_error, portal_error

        def success(
            result: tuple[dict[str, Any] | None, PortalDiscovery | None, str, str]
        ) -> None:
            raw, discovery, task_error, portal_error = result
            if raw is not None:
                self._apply_task_status(raw)
            elif task_error:
                self.startup_value.set("无法读取")
            if discovery is not None:
                self._apply_discovery(discovery)
            elif portal_error:
                self.portal_value.set("检测失败")
                self.portal_detail.set("")
            self._render_overview()

        self._background(inspect, success)

    def discover_portal(self) -> None:
        self._set_banner("正在检测校园网", "info")

        def success(discovery: PortalDiscovery) -> None:
            self._apply_discovery(discovery)
            self._set_banner("校园网状态已更新", "ok")

        self._background(self.client.discover, success)

    def _full_username(self) -> str:
        username = self.account_var.get().strip()
        if not username:
            raise CredentialError("请输入学号或完整上网账号")
        if "@" in username:
            domain = "@" + username.partition("@")[2]
            if domain in SUPPORTED_DOMAINS:
                self.domain_var.set(domain)
            return username
        domain = self.domain_var.get().strip()
        if domain not in SUPPORTED_DOMAINS:
            domain = (
                self.base_config.domain
                if self.base_config.domain in SUPPORTED_DOMAINS
                else SUPPORTED_DOMAINS[0]
            )
            self.domain_var.set(domain)
        return username + domain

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

    def _validated_form(self) -> tuple[str, str, AppConfig]:
        username = self._full_username()
        password = self.password_var.get()
        if not password:
            raise CredentialError("请输入密码")
        if password != self.confirm_var.get():
            raise CredentialError("两次输入的密码不一致")
        return username, password, self._effective_config()

    @staticmethod
    def _require_valid_task(status: dict[str, Any]) -> None:
        if not status.get("valid"):
            raise StartupError("开机自动登录配置未通过检查")

    def save_and_enable(self) -> None:
        if not self.elevated:
            self.relaunch_elevated()
            return
        try:
            username, password, config = self._validated_form()
        except CredentialError as exc:
            self._background_error(exc)
            return

        def configure() -> dict[str, Any]:
            protect_data_directory(self.data_root)
            config.save(self.config_path)
            CredentialStore(self.data_root / config.credential_file).save(
                username, password, "machine"
            )
            protect_data_directory(self.data_root)
            code, self_test = run_system_self_test(installed_cli_path(), self.config_path)
            if code != 0:
                raise StartupError(
                    f"后台检查未通过：{self_test.get('error_code', 'unexpected_error')}"
                )
            status = install_monitor_task(installed_cli_path(), self.config_path)
            self._require_valid_task(status)
            return status

        def success(_status: dict[str, Any]) -> None:
            self.password_var.set("")
            self.confirm_var.set("")
            self.base_config = config
            self.client = SrunClient(config)
            self.credentials_configured = True
            self.task_known = True
            self.task_valid = True
            self.editing = False
            self.startup_value.set("已启用")
            self.verify_value.set("检查通过")
            self._render_overview()
            self._set_banner("设置完成；以后开机将自动连接校园网", "ok")

        self._set_banner("正在保存并启用自动登录", "info")
        self._background(configure, success)

    def enable_startup(self) -> None:
        if not self.elevated:
            self.relaunch_elevated()
            return

        def enable() -> dict[str, Any]:
            store = CredentialStore(self.data_root / self.base_config.credential_file)
            if store.inspect() != {"configured": True, "scope": "machine"}:
                raise CredentialError("请先保存登录信息")
            code, self_test = run_system_self_test(installed_cli_path(), self.config_path)
            if code != 0:
                raise StartupError(
                    f"后台检查未通过：{self_test.get('error_code', 'unexpected_error')}"
                )
            status = install_monitor_task(installed_cli_path(), self.config_path)
            self._require_valid_task(status)
            return status

        def success(_status: dict[str, Any]) -> None:
            self.task_known = True
            self.task_valid = True
            self.startup_value.set("已启用")
            self.verify_value.set("检查通过")
            self._render_overview()
            self._set_banner("自动登录已启用", "ok")

        self._set_banner("正在检查并启用自动登录", "info")
        self._background(enable, success)

    def run_self_test(self) -> None:
        if not self.elevated:
            self.relaunch_elevated()
            return

        def success(result: tuple[int, dict[str, Any]]) -> None:
            code, payload = result
            if code == 0:
                self.verify_value.set("检查通过")
                self._set_banner("后台运行检查通过", "ok")
            else:
                error_code = str(payload.get("error_code") or "unexpected_error")
                self.verify_value.set(f"失败：{error_code}")
                self._set_banner(f"后台运行检查失败：{error_code}", "warn")

        self._set_banner("正在检查后台运行", "info")
        self._background(
            lambda: run_system_self_test(installed_cli_path(), self.config_path), success
        )

    def refresh_task_status(self) -> None:
        def success(raw: dict[str, Any]) -> None:
            self._apply_task_status(raw)
            self._render_overview()

        self._background(task_status, success)

    def export_report(self) -> None:
        directory = filedialog.askdirectory(parent=self.root, title="选择诊断报告保存位置")
        if not directory:
            return

        def success(path: Path) -> None:
            self._set_banner(f"诊断报告已导出：{path.name}", "ok")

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
