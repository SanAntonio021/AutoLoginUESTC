#!/usr/bin/env python3
"""Chinese Windows setup wizard for AutoLoginUESTC."""

from __future__ import annotations

import ctypes
import json
import os
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from autologinuestc_events import QUIET_SECONDS
from autologinuestc_dual import (
    WIFI_FILE, WIFI_STATE, ensure_distinct, profile_name, single_link,
)

from autologinuestc_policy import NetworkPlan
from autologinuestc_wlan import saved_profiles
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
    run_powershell,
    task_status,
    validate_protected_paths,
    validate_task_status,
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


FONT = ("Microsoft YaHei UI", 10)
ADD = object()
NEW_ACCOUNT = "填写或更改账号"

COLORS = {
    "canvas": "#F3F5F6",
    "surface": "#FFFFFF",
    "graphite": "#1D2529",
    "muted": "#5E6B72",
    "divider": "#D9E0E3",
    "green": "#16784B",
    "green_dark": "#105F3B",
    "amber": "#9A5A08",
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
        self.opened = None
        self.rows = {}
        self.banner_timer = None
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()

        self.account_var = tk.StringVar()
        self.domain_var = tk.StringVar(value=self.base_config.domain)
        self.password_var = tk.StringVar()
        self.confirm_var = tk.StringVar()
        self.summary_title = tk.StringVar(value="正在读取本机设置")
        self.portal_value = tk.StringVar(value="默认线路未检测")
        self.portal_detail = tk.StringVar(value="")
        self.startup_value = tk.StringVar(value="正在检查")
        self.wifi_account = tk.StringVar()
        self.wifi_password = tk.StringVar()
        self.wifi_confirm = tk.StringVar()
        self.wifi_network = ""
        self.wifi_saved = ()
        self.profile_choices = ()
        self.plan_order = ("",)
        self.groups = {}
        self.automatic = tk.BooleanVar()
        self.drag_item = self.drag_target = None
        self.drag_y = 0
        self.refresh_count = 0
        self.task_revision = 0
        self.refreshing_wifi = False
        self.banner_value = tk.StringVar()

        self._build_ui()
        self._refresh_access_state()
        self.root.update_idletasks()
        self.root.minsize(max(530, self.root.winfo_reqwidth()), 180)
        self.root.after(50, self._drain_ui_queue)
        self.root.after(100, self.refresh_overview)
        self.root.after(2000, self._poll_status)

    def _load_initial_config(self) -> AppConfig:
        if self.config_path.exists():
            return AppConfig.load(self.config_path)
        return AppConfig.load(bundled_config_path())

    def _build_ui(self):
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("TEntry", padding=6)
        self.outer = tk.Frame(self.root, bg=COLORS["canvas"], padx=18, pady=14)
        self.outer.pack(fill="both", expand=True)
        header = tk.Frame(self.outer, bg=COLORS["canvas"])
        header.pack(fill="x", pady=(0, 12))
        self._label(header, "网络优先级", 15, bold=True).pack(side="left")
        self.settings_button = tk.Menubutton(
            header, text="设置 ▾", relief="flat", bg=COLORS["canvas"], cursor="hand2",
            fg=COLORS["muted"], font=FONT, padx=10, pady=6, takefocus=True)
        self.settings_button.pack(side="right")
        self.menu = tk.Menu(self.settings_button, tearoff=False, font=FONT,
                            postcommand=self._menu_state)
        self.settings_button.configure(menu=self.menu)
        self.menu.add_checkbutton(label="自动切换并恢复", variable=self.automatic,
                                  command=self._toggle_policy)
        self.menu.add_command(label="刷新网络", command=self.refresh_overview)
        self.menu.add_separator()
        self.menu.add_command(label="重新检测校园网", command=self.discover_portal)
        self.menu.add_command(label="检查后台运行", command=self.run_self_test)
        self.menu.add_command(label="导出诊断报告…", command=self.export_report)
        self.menu.add_separator()
        self.menu.add_command(label=f"AutoLoginUESTC  v{APP_VERSION}", state="disabled")
        self.add_button = self._button(header, "＋", self._open_add, primary=True)
        self.add_button.configure(font=(FONT[0], 14, "bold"), padx=9, pady=1)
        self.add_button.pack(side="right", padx=(8, 2))

        self.list_frame = tk.Frame(self.outer, bg=COLORS["divider"], padx=1, pady=1)
        self.list_frame.pack(fill="both", expand=True)
        self.viewport = tk.Canvas(self.list_frame, width=496, height=160, highlightthickness=0,
                                  bg=COLORS["surface"], borderwidth=0)
        self.scroll = ttk.Scrollbar(self.list_frame, command=self.viewport.yview)
        self.viewport.configure(yscrollcommand=self.scroll.set)
        self.viewport.pack(side="left", expand=True, fill="both")
        self.surface = tk.Frame(self.viewport, bg=COLORS["divider"])
        self.surface.columnconfigure(0, weight=1)
        self.content = self.viewport.create_window(0, 0, anchor="nw", window=self.surface)
        self.viewport.bind("<Configure>", self._resize_list)
        self.surface.bind("<Configure>", self._fit_list)
        self.root.bind("<MouseWheel>", self._wheel)
        self.root.bind("<Escape>", lambda e: self._collapse())
        self._build_editor(False)
        self._build_editor(True)
        self.footer = tk.Frame(self.outer, bg=COLORS["canvas"])
        self.footer.pack(fill="x", pady=(10, 0))
        self.summary = self._label(self.footer, "", 9, "muted")
        self.summary.configure(textvariable=self.summary_title)
        self.summary.pack(side="left")
        self.hint = self._label(self.footer, "拖动排序 · 点击展开", 9, "muted")
        self.hint.pack(side="right")
        self.enable_saved_button = self._button(self.footer, "启用自动登录", self.enable_startup, True)
        self.progress = ttk.Progressbar(self.outer, mode="indeterminate")
        self.banner = self._label(self.outer, "", 10, "muted")
        self.banner.configure(textvariable=self.banner_value, wraplength=460, justify="left", anchor="w")
        self._draw_order()

    @staticmethod
    def _label(parent, text, size=10, color="graphite", bold=False):
        return tk.Label(parent, text=text, bg=parent.cget("background"), fg=COLORS[color],
                        font=(FONT[0], size, "bold" if bold else "normal"), borderwidth=0)

    @staticmethod
    def _button(parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, relief="flat", borderwidth=0,
                         bg=COLORS["green"] if primary else parent.cget("background"),
                         fg="#FFFFFF" if primary else COLORS["muted"],
                         activebackground=COLORS["green_dark" if primary else "neutral_soft"],
                         activeforeground="#FFFFFF" if primary else COLORS["graphite"],
                         font=FONT, cursor="hand2", padx=12, pady=5)

    def _menu_state(self):
        self.menu.entryconfigure(0, state="normal" if self.wifi_saved and self.elevated else "disabled")
        self.menu.entryconfigure(4, state="normal" if self.elevated else "disabled")

    def _build_editor(self, wifi):
        box = tk.Frame(self.surface, bg=COLORS["canvas"], padx=18, pady=12)
        box.columnconfigure(0, weight=1)
        if wifi:
            self.wifi_form = box
            self.edit_title = self._label(box, "", 10, bold=True)
            self.edit_title.grid(row=0, column=0, sticky="w", pady=(0, 6))
            self.network_choice = ttk.Combobox(box, state="readonly", font=FONT)
            self.network_choice.grid(row=1, column=0, sticky="ew", pady=(0, 8))
            self.network_choice.bind("<<ComboboxSelected>>", lambda e: self._update_controls())
            self.group_choice = ttk.Combobox(box, state="readonly", font=FONT)
            self.group_choice.grid(row=2, column=0, sticky="ew", pady=(0, 8))
            self.group_choice.bind("<<ComboboxSelected>>", lambda e: self._account_mode())
            self.wifi_note = self._label(box, "", 9, "muted")
            self.wifi_note.configure(wraplength=440, justify="left")
            self.wifi_note.grid(row=3, column=0, sticky="w")
        else:
            self.form_frame = box
        fields = tk.Frame(box, bg=COLORS["canvas"])
        fields.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        fields.columnconfigure((0, 1), weight=1, uniform="half")
        values = ((self.wifi_account, self.wifi_password, self.wifi_confirm) if wifi else
                  (self.account_var, self.password_var, self.confirm_var))
        entries = []
        for i, title in enumerate(("学号或完整账号", "密码", "确认密码")):
            col, row, span = (0, 0, 2) if i == 0 else (i-1, 2, 1)
            pad = (0, 0) if not i else ((0, 6) if i == 1 else (6, 0))
            self._label(fields, title, 9, "muted").grid(row=row, column=col, columnspan=span,
                                                      padx=pad, sticky="w")
            entry = ttk.Entry(fields, textvariable=values[i], show="●" if i else "", width=10)
            entry.grid(row=row+1, column=col, columnspan=span, sticky="ew", padx=pad, pady=(3, 8))
            entries.append(entry)
        actions = tk.Frame(box, bg=COLORS["canvas"])
        actions.grid(row=5, column=0, sticky="ew", pady=(6, 0))
        if wifi:
            self.wifi_fields = fields
            self.wifi_entries = entries
            self.wifi_button = self._button(actions, "保存", self._save_editor, True)
            self.wifi_button.pack(side="right")
            self.wifi_cancel = self._button(actions, "取消", self._collapse)
            self.wifi_cancel.pack(side="right", padx=4)
            self.wifi_remove = self._button(actions, "移除网络", self._remove_wifi)
            self.wifi_remove.configure(fg="#AB4739", padx=0)
        else:
            self.account_entry, self.password_entry, self.confirm_entry = entries
            self.primary_button = self._button(actions, "保存并启用有线", self.save_and_enable, True)
            self.primary_button.pack(side="right")
            self.cancel_button = self._button(actions, "取消", self._collapse)

    def _resize_list(self, event):
        self.viewport.itemconfigure(self.content, width=event.width)
        self._fit_list()

    def _fit_list(self, event=None):
        height = self.surface.winfo_reqheight()
        limit = min(560, max(285, self.root.winfo_screenheight()-230))
        self.viewport.configure(height=min(height, limit), scrollregion=self.viewport.bbox("all"))
        if height > limit or height > self.viewport.winfo_height()+2:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right", fill="y")
        else:
            self.scroll.pack_forget()

    def _wheel(self, event):
        if self.scroll.winfo_manager() and not isinstance(event.widget, ttk.Combobox):
            self.viewport.yview_scroll(-int(event.delta/120), "units")

    def _reveal(self, widget):
        self.root.update_idletasks()
        height = max(1, self.surface.winfo_reqheight())
        top = widget.winfo_y()
        bottom = top + widget.winfo_height()
        view = self.viewport.winfo_height()
        if bottom > self.viewport.canvasy(0)+view:
            self.viewport.yview_moveto((bottom-view)/height)
        elif top < self.viewport.canvasy(0):
            self.viewport.yview_moveto(max(0, top-50)/height)

    def _apply_plan(self, plan):
        self.plan_order, self.wifi_saved = tuple(plan.order), plan.names
        self.groups = plan.labels()
        self.automatic.set(plan.automatic)
        self._draw_order()
        self._update_status()

    def _draw_order(self):
        for frame, *_ in self.rows.values():
            frame.destroy()
        self.rows.clear()
        for index, name in enumerate(self.plan_order):
            row = tk.Frame(self.surface, bg=COLORS["surface"], cursor="hand2", takefocus=True,
                           padx=10, pady=10, highlightthickness=1,
                           highlightbackground=COLORS["surface"], highlightcolor=COLORS["focus"])
            row.grid(row=2*index, column=0, sticky="ew", pady=(1 if index else 0, 0))
            row.columnconfigure(2, weight=1)
            grip = self._label(row, "≡", 15, "muted")
            grip.configure(cursor="fleur")
            grip.grid(row=0, column=0, padx=(4, 10))
            self._label(row, str(index+1), 10, "muted").grid(row=0, column=1, padx=(0, 12))
            label = self._label(row, name or "有线以太网", 11, bold=True)
            label.configure(width=1, anchor="w")
            label.grid(row=0, column=2, sticky="ew")
            status = self._label(row, "", 10)
            status.grid(row=0, column=3, padx=(6, 12))
            arrow = self._label(row, "›", 14, "muted")
            arrow.grid(row=0, column=4, padx=(0, 5))
            self.rows[name] = (row, status, arrow)
            for item in (row, *row.winfo_children()):
                item.bind("<ButtonPress-1>", lambda e, n=name: self._start_drag(n, e))
                item.bind("<B1-Motion>", self._drag)
                item.bind("<ButtonRelease-1>", self._drop)
            for key in ("<Return>", "<space>"):
                row.bind(key, lambda e, n=name: self._open_row(n))
            row.bind("<Alt-Up>", lambda e, n=name: self._move(n, -1))
            row.bind("<Alt-Down>", lambda e, n=name: self._move(n, 1))
            row.bind("<FocusIn>", lambda e, r=row: self._reveal(r))

    def _start_drag(self, name, event):
        if self.busy or not self.elevated:
            return
        self.rows[name][0].focus_set()
        self.drag_item = name
        self.drag_y = event.y_root
        self.drag_target = None

    def _drag(self, event):
        if self.drag_item is None or self.busy:
            return
        if self.drag_target is None and abs(event.y_root-self.drag_y) < 6:
            return
        y = event.y_root
        if self.scroll.winfo_manager():
            relative = y-self.viewport.winfo_rooty()
            if relative < 14 or relative > self.viewport.winfo_height()-14:
                self.viewport.yview_scroll(-1 if relative < 14 else 1, "units")
        self.drag_target = min(self.rows, key=lambda n: abs(
            self.rows[n][0].winfo_rooty()+self.rows[n][0].winfo_height()/2-y))
        for n, (frame, _, _) in self.rows.items():
            frame.configure(highlightbackground=COLORS["green" if n == self.drag_target else "surface"])

    def _drop(self, event):
        name, target = self.drag_item, self.drag_target
        self.drag_item = self.drag_target = None
        if name is None or self.busy:
            return
        if target is None:
            if abs(event.y_root-self.drag_y) < 6:
                self._open_row(name)
            return
        for frame, _, _ in self.rows.values():
            frame.configure(highlightbackground=COLORS["surface"])
        self._move(name, self.plan_order.index(target)-self.plan_order.index(name))

    def _move(self, name, offset):
        if self.busy or not self.elevated or not offset:
            return
        order = list(self.plan_order)
        index = order.index(name)
        order.insert(max(0, index+offset), order.pop(index))
        if tuple(order) != self.plan_order:
            self._change_plan(lambda plan: plan.reorder(order), "优先级已保存", focus=name)
        return "break"

    def _collapse(self):
        if self.busy or not self.credentials_configured:
            return
        self.opened = None
        self.password_var.set("")
        self.confirm_var.set("")
        self._clear_wifi()
        self._render_overview()

    def _open_row(self, name):
        if self.busy or not self.elevated:
            return
        if self.opened == name:
            self._collapse()
            return
        if not self.credentials_configured:
            return
        self._collapse()
        self.opened = name
        if name == "":
            self._show_edit_form()
            self._reveal(self.form_frame)
        else:
            self._prepare_wifi()

    def _open_add(self):
        if self.busy or not self.credentials_configured or not self.elevated:
            return
        if self.opened is ADD:
            self._collapse()
            return
        self._collapse()
        self.opened = ADD
        self._prepare_wifi()
        self.refresh_wifi()

    def _prepare_wifi(self):
        adding = self.opened is ADD
        if adding:
            self.edit_title.configure(text="添加 Wi-Fi")
            self.network_choice.grid()
            self.wifi_remove.pack_forget()
            self.network_choice.set("")
            self._choices()
        else:
            self.edit_title.configure(text="校园网账号")
            self.network_choice.grid_remove()
            self.wifi_remove.pack(side="left")
        groups = tuple(dict.fromkeys(self.groups.values()))
        self.group_choice.configure(values=(*groups, NEW_ACCOUNT))
        self.group_choice.set((groups[0] if groups else NEW_ACCOUNT) if adding else self.groups[self.opened])
        self._account_mode()
        self._render_overview()
        self._reveal(self.wifi_form)

    def _choices(self):
        options = tuple(n for n in self.profile_choices if n not in self.groups)
        if not self.wifi_saved:
            options = (self.wifi_network,) if self.wifi_network else ()
        self.network_choice.configure(values=options)
        selected = self.network_choice.get()
        if selected and selected not in options:
            self.network_choice.set("")
        elif not selected and self.wifi_network in options:
            self.network_choice.set(self.wifi_network)
        if not options:
            self.edit_title.configure(text="请先连接新的 Wi-Fi，再到设置中刷新网络")
        else:
            self.edit_title.configure(text="添加 Wi-Fi")

    def _account_mode(self):
        current = self.group_choice.get()
        if current == NEW_ACCOUNT:
            self.wifi_fields.grid()
            note = "使用同一账号时，密码会同步更新。"
        else:
            self.wifi_fields.grid_remove()
            names = [name for name, group in self.groups.items() if group == current]
            note = "共用此账号的网络　" + "、".join(names)
        if self.opened is ADD and not self.wifi_saved:
            note = "先连接要添加的 Wi-Fi，再填写另一个校园网账号。"
        self.wifi_note.configure(text=note)
        self.wifi_button.configure(text="添加" if self.opened is ADD else "保存")
        self._update_controls()
        if self.wifi_form.winfo_manager():
            self._reveal(self.wifi_form)

    def _save_editor(self):
        name = self._wifi_target()
        if not name:
            self._set_banner("请先选择 Windows 已保存的网络。", "warn")
            return
        if self.group_choice.get() == NEW_ACCOUNT:
            self.save_wifi()
            return
        source = next((n for n, group in self.groups.items() if group == self.group_choice.get()), None)
        if not source:
            return
        if self.groups.get(name) == self.groups[source]:
            self._collapse()
            return

        def assign(plan):
            if name not in plan.names and name not in saved_profiles():
                raise StartupError("Windows 未保存该网络，请先连接并刷新。")
            plan.share(name, source)
        self._change_plan(assign, "已保存账号分配", close=True)

    def _wifi_target(self):
        if self.opened is ADD:
            return self.network_choice.get()
        return self.opened or ""

    def _toggle_policy(self):
        enabled = self.automatic.get()
        self.automatic.set(not enabled)
        self._change_plan(lambda plan: setattr(plan, "automatic", enabled),
                          "已启用自动切换" if enabled else "已暂停自动切换，仍会自动登录")

    def _change_plan(self, edit, message, *, focus=None, close=False):
        if self.busy or not self.elevated:
            return
        order = self.plan_order

        def apply():
            validate_protected_paths(installed_cli_path(), self.config_path)
            store = CredentialStore(self.data_root / WIFI_FILE)
            plan = NetworkPlan.read(store)
            if tuple(plan.order) != order:
                raise StartupError("网络列表已变化，请重新打开设置")
            edit(plan)
            if plan.names:
                plan.save(store)
            else:
                (self.data_root / (WIFI_FILE + ".bak")).unlink(missing_ok=True)
                store.delete()
                (self.data_root / WIFI_STATE).unlink(missing_ok=True)
            return plan

        def success(plan):
            self._apply_plan(plan)
            if close:
                self._collapse()
            else:
                self._render_overview()
            if focus in self.rows:
                self.rows[focus][0].focus_set()
            self._set_banner(message, "ok")

        self._set_banner("正在保存网络设置…", "info")
        self._background(apply, success)

    def _set_banner(self, text: str, kind: str) -> None:
        if self.banner_timer:
            self.root.after_cancel(self.banner_timer)
            self.banner_timer = None
        color = {"ok": "green", "warn": "amber"}.get(kind, "graphite")
        self.banner.configure(fg=COLORS[color])
        self.banner_value.set(text)
        self.banner.pack(fill="x", pady=(8, 0))
        if kind == "ok":
            self.banner_timer = self.root.after(4500, self.banner.pack_forget)

    def _link_status(self, filename: str) -> str:
        state = StateStore(self.data_root / filename).read()
        try:
            checked = datetime.fromisoformat(state["last_checked_at"].replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - checked).total_seconds()
        except (TypeError, ValueError):
            return "等待后台检查"
        if not 0 <= age <= max(QUIET_SECONDS, self.base_config.check_interval_seconds) + 30:
            return "上次检查已过期"
        return {
            "online": "已在线", "login_attempt": "正在登录…",
            "login_accepted": "已提交，等待确认",
            "login_rejected": "登录被拒绝，请核对账号和密码",
            "other_network": "当前 Wi-Fi 未加入列表",
            "switching": "正在切换 Wi-Fi…", "no_internet": "校园网在线，外网暂不可用",
            "internet_only": "外网可用，未确认校园网状态",
            "cycle_failed": "检查失败，等待重试", "waiting_for_link": "等待网络连接",
        }.get(state["last_action"], "等待后台检查")

    @staticmethod
    def _outlet():
        local = os.environ.get("LOCALAPPDATA")
        if not local:
            return {}
        try:
            path = Path(local) / "ClashNetworkFailover" / "state.json"
            state = json.loads(path.read_text(encoding="utf-8-sig"))
            checked = datetime.fromisoformat(state["time"])
            age = (datetime.now(timezone.utc) - checked).total_seconds()
            if not 0 <= age <= 15 or state.get("phase") != "online":
                return {}
            selected, health = state["selected"], state["health"]
            if not isinstance(health, dict) or health.get(selected) is not True:
                return {}
            return {wifi: ("使用中" if selected == state[key] else "已就绪")
                    for wifi, key in ((False, "primary"), (True, "secondary"))
                    if health.get(state[key]) is True}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def _update_status(self) -> None:
        outlet = self._outlet() if self.task_valid else {}
        for name, (_, status, _) in self.rows.items():
            if not self.credentials_configured:
                text = "待设置" if self.elevated else "需要管理员权限"
            elif name and name != self.wifi_network:
                text = "备用"
            elif not self.task_valid:
                text = "等待后台检查"
            else:
                text = self._link_status(WIFI_STATE if name else "state.json")
                if text == "已在线" and self.wifi_saved:
                    text = outlet.get(bool(name), text)
            color = {"使用中": "green", "已就绪": "focus", "已在线": "green"}.get(text, "muted")
            status.configure(text="●  " + text, fg=COLORS[color])

    def _poll_status(self) -> None:
        self._update_status()
        self.refresh_count += 1
        if self.refresh_count % 4 == 0 and not self.busy and self.opened is not ADD:
            self.refresh_wifi()
        self.root.after(2000, self._poll_status)

    def _render_overview(self) -> None:
        self.form_frame.grid_remove()
        self.wifi_form.grid_remove()
        for name, (_, _, arrow) in self.rows.items():
            arrow.configure(text="⌄" if self.opened == name else "›")
        if self.opened == "":
            self.form_frame.grid(row=2*self.plan_order.index("")+1, column=0, sticky="ew")
            if self.credentials_configured and self.elevated:
                self.cancel_button.pack(side="right", padx=4)
            else:
                self.cancel_button.pack_forget()
        elif self.opened is not None:
            index = len(self.plan_order)-1 if self.opened is ADD else self.plan_order.index(self.opened)
            self.wifi_form.grid(row=2*index+1, column=0, sticky="ew")
        self.enable_saved_button.pack_forget()
        self.hint.pack_forget()
        if not self.elevated:
            title = "需要管理员权限"
            self.primary_button.configure(text="以管理员身份打开", command=self.relaunch_elevated)
        elif not self.credentials_configured:
            title = "请先设置有线主账号"
        elif not self.task_known:
            title = "正在检查后台任务"
        elif not self.task_valid:
            title = self.startup_value.get()
            self.enable_saved_button.pack(side="right")
        else:
            title = ("自动切换已开启" if self.automatic.get() else "自动切换已暂停") if self.wifi_saved else "自动登录已启用"
            self.hint.configure(text="拖动排序 · 点击展开" if self.wifi_saved else "点 ＋ 添加 Wi-Fi")
            self.hint.pack(side="right")
        self.summary_title.set(title)
        if self.elevated:
            self.primary_button.configure(text="保存" if self.credentials_configured else "保存并启用有线")
        self._update_status()
        self._update_controls()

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
        self.opened = None if self.credentials_configured and self.elevated else ""
        wifi = CredentialStore(self.data_root / WIFI_FILE)
        if self.elevated and wifi.path.exists():
            try:
                self._apply_plan(NetworkPlan.read(wifi))
            except AppError:
                self._set_banner("无法读取 Wi-Fi 设置，请重新填写。", "warn")
        self._render_overview()

    def _update_controls(self) -> None:
        for widget in (self.settings_button, self.primary_button, self.enable_saved_button,
                       self.cancel_button, self.wifi_cancel):
            widget.configure(state="disabled" if self.busy else "normal")
        editable = self.elevated and not self.busy
        for widget in (self.account_entry, self.password_entry, self.confirm_entry):
            widget.configure(state="normal" if editable else "disabled")
        ready = editable and self.credentials_configured and self.task_valid
        for widget in (*self.wifi_entries, self.add_button, self.wifi_remove):
            widget.configure(state="normal" if ready else "disabled")
        for widget in (self.network_choice, self.group_choice):
            widget.configure(state="readonly" if ready else "disabled")
        self.wifi_button.configure(state="normal" if ready and self._wifi_target() else "disabled")

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._update_controls()
        if busy:
            self.progress.pack(fill="x", pady=(8, 0))
            self.progress.start(16)
        else:
            self.progress.stop()
            self.progress.pack_forget()

    def _progress(self, message: str) -> None:
        self._ui_queue.put(("progress", message))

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
            if kind == "progress":
                self._set_banner(payload, "info")
            elif kind == "read":
                callback, result = payload
                callback(result)
            elif kind == "error":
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

    def _show_edit_form(self) -> None:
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

    def _apply_discovery(self, discovery: PortalDiscovery) -> None:
        self.discovery = discovery
        if not self.credentials_configured and not self.account_var.get().strip():
            if discovery.username:
                account, domain = account_for_display(discovery.username, self.base_config.domain)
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
        self.task_valid = bool(status["valid"] and status["state"] == "Running")
        if self.task_valid:
            self.startup_value.set("后台任务运行中")
        elif status["valid"] and status["state"] == "Ready":
            self.startup_value.set("后台任务未启动")
        elif status["exists"]:
            self.startup_value.set("后台任务需要修复")
        else:
            self.startup_value.set("后台任务未启用")

    def refresh_overview(self) -> None:
        self.refresh_wifi()
        if not self.elevated:
            self.startup_value.set("需要管理员权限")
            return
        revision = self.task_revision

        def apply(raw):
            if revision != self.task_revision:
                return
            if raw is None:
                self.task_known = True
                self.task_valid = False
                self.startup_value.set("无法读取后台任务")
            else:
                self._apply_task_status(raw)
            self._render_overview()

        def inspect():
            try:
                raw = task_status()
            except AppError:
                raw = None
            self._ui_queue.put(("read", (apply, raw)))
            if not self.credentials_configured:
                try:
                    result = self.client.discover()
                except AppError:
                    return
                self._ui_queue.put(("read", (self._apply_discovery, result)))

        threading.Thread(target=inspect, daemon=True).start()

    def refresh_wifi(self) -> None:
        if self.refreshing_wifi:
            return
        self.refreshing_wifi = True

        def apply(info):
            self.refreshing_wifi = False
            self.wifi_network, self.profile_choices = info
            if self.opened is ADD:
                self._choices()
            self._update_status()
            self._update_controls()

        def inspect():
            try:
                current = profile_name(single_link(True))
            except (AppError, OSError, ValueError):
                current = ""
            try:
                profiles = saved_profiles() if self.elevated else ()
            except (AppError, OSError):
                profiles = ()
            self._ui_queue.put(("read", (apply, (current, profiles))))

        threading.Thread(target=inspect, daemon=True).start()

    def discover_portal(self) -> None:
        self._set_banner("正在检测校园网", "info")

        def success(discovery: PortalDiscovery) -> None:
            self._apply_discovery(discovery)
            self._set_banner(f"{self.portal_value.get()} · {self.portal_detail.get()}", "ok")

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
        wifi_store = CredentialStore(self.data_root / WIFI_FILE)
        if wifi_store.path.exists():
            for wireless, _ in NetworkPlan.read(wifi_store).accounts.values():
                ensure_distinct(username, wireless)
        return username, password, self._effective_config()

    def _clear_wifi(self) -> None:
        for field in (self.wifi_account, self.wifi_password, self.wifi_confirm):
            field.set("")

    def _remove_wifi(self) -> None:
        name = self.opened
        if name not in self.wifi_saved:
            return
        detail = "Windows 仍会保留此网络。" if len(self.wifi_saved) > 1 else "这是最后一个 Wi-Fi，移除后恢复单账号模式。"
        if messagebox.askyesno("移除网络", f"从自动登录列表移除 {name}？{detail}", parent=self.root):
            self._change_plan(lambda plan: plan.remove(name), "已从自动登录列表移除所选网络", close=True)

    def save_wifi(self) -> None:
        network = self._wifi_target()
        if not (self.elevated and self.credentials_configured and self.task_valid and network):
            self._set_banner("请先启用主账号并选择 Wi-Fi。", "warn")
            return
        username, password = self.wifi_account.get().strip(), self.wifi_password.get()
        if not username or not password or password != self.wifi_confirm.get():
            self._set_banner("请填写 Wi-Fi 账号，并确认两次密码一致。", "warn")
            return
        if "@" not in username:
            username += self.base_config.domain

        def success(plan):
            self._apply_plan(plan)
            self._collapse()
            self._set_banner("已保存无线账号。切换到该网络后将自动检查登录。", "ok")

        self._set_banner("正在检查后台任务…", "info")
        self._background(lambda: self._save_wifi(network, username, password), success)

    def _save_wifi(self, network: str, username: str, password: str) -> NetworkPlan:
        cli = installed_cli_path()
        validate_protected_paths(cli, self.config_path)
        task = validate_task_status(task_status(), cli, self.config_path)
        self._start_if_needed(task)
        self._progress("正在检查账号与 Wi-Fi 网络…")
        protect_data_directory(self.data_root)
        wired = CredentialStore(self.data_root / self.base_config.credential_file)
        if wired.path.name.casefold() == WIFI_FILE:
            raise CredentialError("有线和无线账号不能使用同一文件")
        ensure_distinct(wired.load()[0], username)
        store = CredentialStore(self.data_root / WIFI_FILE)
        if store.path.exists():
            plan = NetworkPlan.read(store)
            if network not in plan.accounts and network not in saved_profiles():
                raise StartupError("网络未保存在 Windows 中，请刷新。")
        else:
            if not network or profile_name(single_link(True)) != network:
                raise StartupError("Wi-Fi 已变化，请刷新网络后再保存。")
            plan = NetworkPlan(automatic=True)
        self._progress("正在加密保存 Wi-Fi 账号…")
        plan.assign(network, username, password)
        plan.save(store)
        (self.data_root / WIFI_STATE).unlink(missing_ok=True)
        return plan

    def _start_if_needed(self, task: dict[str, Any]) -> None:
        self._require_valid_task(task)
        if task.get("state") == "Running":
            return
        if task.get("state") != "Ready":
            raise StartupError("后台任务不可用，请重新启用自动登录。")
        self._progress("正在启动后台任务…")
        try:
            run_powershell(
                r"""$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -TaskName Monitor
Start-ScheduledTask -InputObject $task
for ($i=0; $i -lt 20; $i++) {
  Start-Sleep -Milliseconds 250
  if ((Get-ScheduledTask -TaskPath '\AutoLoginUESTC\' -TaskName Monitor).State -eq 'Running') { exit 0 }
}
exit 1"""
            )
        except StartupError as exc:
            raise StartupError("后台任务未能启动，请在设置中检查后台运行。") from exc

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

        def success(_rebuilt: bool) -> None:
            self.password_var.set("")
            self.confirm_var.set("")
            self.base_config = config
            self.client = SrunClient(config)
            self.credentials_configured = True
            self.opened = None
            self._show_enabled()
            self._set_banner("有线账号已保存，后台任务运行中。", "ok")

        self._set_banner("正在检查后台任务…", "info")
        self._background(lambda: self._save_wired(config, username, password), success)

    def _save_wired(self, config: AppConfig, username: str, password: str) -> bool:
        cli = installed_cli_path()
        validate_protected_paths(cli, self.config_path)
        task = validate_task_status(task_status(), cli, self.config_path)
        self._progress("正在加密保存有线账号…")
        protect_data_directory(self.data_root)
        if config.credential_file.casefold() == WIFI_FILE:
            raise CredentialError("有线和无线账号不能使用同一文件")
        reuse = (self.credentials_configured and task["valid"]
                 and task.get("state") in ("Running", "Ready"))
        config.save(self.config_path)
        CredentialStore(self.data_root / config.credential_file).save(username, password, "machine")
        if reuse:
            self._start_if_needed(task)
            return False
        return self._install_startup(cli)

    def _install_startup(self, cli: Path) -> bool:
        self._progress("正在检查 Windows 后台运行权限…")
        code, self_test = run_system_self_test(cli, self.config_path)
        if code != 0:
            raise StartupError(f"后台检查未通过：{self_test.get('error_code', 'unexpected_error')}")
        self._progress("正在设置开机自动登录…")
        self._start_if_needed(install_monitor_task(cli, self.config_path))
        return True

    def _show_enabled(self) -> None:
        self.task_revision += 1
        self.task_known = self.task_valid = True
        self.startup_value.set("后台任务运行中")
        self._render_overview()

    def enable_startup(self) -> None:
        if not self.elevated:
            self.relaunch_elevated()
            return

        def enable() -> bool:
            cli = installed_cli_path()
            validate_protected_paths(cli, self.config_path)
            store = CredentialStore(self.data_root / self.base_config.credential_file)
            if store.inspect() != {"configured": True, "scope": "machine"}:
                raise CredentialError("请先保存登录信息")
            task = validate_task_status(task_status(), cli, self.config_path)
            if task["valid"] and task.get("state") in ("Running", "Ready"):
                self._start_if_needed(task)
                return False
            return self._install_startup(cli)

        def success(_rebuilt: bool) -> None:
            self._show_enabled()
            self._set_banner("自动登录已启用", "ok")

        self._set_banner("正在检查后台任务…", "info")
        self._background(enable, success)

    def run_self_test(self) -> None:
        if not self.elevated:
            self.relaunch_elevated()
            return

        def success(result: tuple[int, dict[str, Any]]) -> None:
            code, payload = result
            if code == 0:
                self._set_banner("后台运行检查通过", "ok")
            else:
                error_code = str(payload.get("error_code") or "unexpected_error")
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
        self._clear_wifi()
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
