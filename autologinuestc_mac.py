"""macOS per-user LaunchAgent and login Keychain integration."""
from __future__ import annotations

import ctypes as ct
import os
from pathlib import Path
import plistlib
from queue import Empty, Queue
import subprocess
import sys
import threading

from autologinuestc_unix import (
    CONFIG, ROOT, CredentialError, SrunClient, atomic_write, encode_account, status_text,
)

LABEL = "com.github.SanAntonio021.AutoLoginUESTC"
HOME = Path.home() / "Library"
RUNTIME = HOME / "Application Support" / "AutoLoginUESTC"
PLIST = HOME / "LaunchAgents" / (LABEL + ".plist")


def keychain(action: str, value: bytes = b"", service: bytes = LABEL.encode()) -> bytes:
    """Use Security.framework directly. Never put passwords on the command line."""
    security = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    core = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    pointer = ct.c_void_p
    integer = ct.c_uint32
    core.CFRelease.argtypes = [pointer]
    core.CFRelease.restype = None
    fields = [pointer, integer, ct.c_char_p, integer, ct.c_char_p]
    find = security.SecKeychainFindGenericPassword
    find.argtypes = fields + [ct.POINTER(integer), ct.POINTER(pointer), ct.POINTER(pointer)]
    add = security.SecKeychainAddGenericPassword
    add.argtypes = fields + [integer, ct.c_char_p, ct.POINTER(pointer)]
    modify = security.SecKeychainItemModifyAttributesAndData
    modify.argtypes = [pointer, pointer, integer, ct.c_char_p]
    delete = security.SecKeychainItemDelete
    delete.argtypes = [pointer]
    release = security.SecKeychainItemFreeContent
    release.argtypes = [pointer, pointer]
    label = b"campus"
    args = (None, len(service), service, len(label), label)
    item, content, size = pointer(), pointer(), integer()
    try:
        reading = action == "read"
        code = find(*args, ct.byref(size) if reading else None,
                    ct.byref(content) if reading else None, ct.byref(item))
        if code == -25300:  # errSecItemNotFound
            if action == "delete":
                return b""
            if action == "write":
                code = add(*args, len(value), value, None)
        elif code == 0:
            if reading:
                return ct.string_at(content, size.value)
            if action == "write":
                code = modify(item, None, len(value), value)
            elif action == "delete":
                code = delete(item)
        if code:
            raise CredentialError("钥匙串访问失败，请解锁登录钥匙串并允许访问。")
        return b""
    finally:
        if content:
            release(None, content)
        if item:
            core.CFRelease(item)


def agent_data() -> bytes:
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-I", "-B", str(RUNTIME / "autologinuestc_unix.py"), "monitor"],
        "RunAtLoad": True,
        "ProcessType": "Background",
    })


def launch(*args: str, check: bool = True) -> bool:
    return subprocess.run(
        ["/bin/launchctl", *args], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, check=check, timeout=20,
    ).returncode == 0


def agent_status() -> str:
    # A loaded job can have exited after an authentication rejection.
    result = subprocess.run(
        ["/bin/launchctl", "print", f"gui/{os.getuid()}/{LABEL}"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
    )
    if result.returncode:
        return "登录项未加载，请重新启用。"
    if b"state = running" in (line.strip() for line in result.stdout.splitlines()):
        return "后台正在运行。"
    return "后台未运行，请核对账号、钥匙串权限或设备数限制后重新启用。"


def configure(account: bytes | None) -> str:
    domain = f"gui/{os.getuid()}"
    target = f"{domain}/{LABEL}"
    if account is not None:
        for name in ("uestc_autologin.py", "autologinuestc_unix.py", "autologinuestc_mac.py"):
            atomic_write(RUNTIME / name, (ROOT / name).read_bytes())
        keychain("write", account)
    if launch("print", target, check=False):
        launch("bootout", target)
    if account is None:
        PLIST.unlink(missing_ok=True)
        keychain("delete")
        return "已停用并删除钥匙串中的账号。"
    atomic_write(PLIST, agent_data())
    launch("enable", target)
    launch("bootstrap", domain, str(PLIST))
    return "已启用，登录 Mac 后自动运行。请检查校园网状态。"


def gui() -> int:
    try:
        import tkinter as tk
        from tkinter import messagebox, ttk
    except ImportError:
        print("请安装 python.org 提供的含 Tk 的 Python 3.10 或更新版本。")
        return 2
    root = tk.Tk()
    root.title("AutoLoginUESTC")
    panel = ttk.Frame(root, padding=24)
    panel.grid()
    ttk.Label(panel, text="成电校园网自动登录", font=("Helvetica", 20, "bold")).grid(
        row=0, columnspan=2, sticky="w")
    ttk.Label(panel, text="使用默认网络，账号和密码保存在这台 Mac 的登录钥匙串。").grid(
        row=1, columnspan=2, pady=(6, 16), sticky="w")
    entries = []
    for row, name in enumerate(("校园网账号", "密码", "确认密码"), 2):
        ttk.Label(panel, text=name).grid(row=row, column=0, sticky="w", pady=5)
        entry = ttk.Entry(panel, width=28, show="" if row == 2 else "•")
        entry.grid(row=row, column=1, sticky="ew", pady=5)
        entries.append(entry)
    note = tk.StringVar(value="已设置登录后启动，可重新填写以更新账号。" if PLIST.exists()
                        else "第一次使用请填写账号和密码。")
    ttk.Label(panel, textvariable=note, wraplength=390).grid(
        row=5, columnspan=2, sticky="w", pady=12)
    messages = Queue()
    buttons = []

    def poll():
        try:
            message = messages.get_nowait()
        except Empty:
            root.after(100, poll)
            return
        note.set(message)
        for control in entries + buttons:
            control.configure(state="normal")
        root.protocol("WM_DELETE_WINDOW", root.destroy)

    def start(action):
        account = None
        if action == "save":
            try:
                account = encode_account(*(entry.get() for entry in entries))
            except CredentialError as exc:
                note.set(str(exc))
                return
            for entry in entries[1:]:
                entry.delete(0, "end")
        if action == "remove" and not messagebox.askyesno("停用自动登录", "停止后台运行并删除保存的账号？"):
            return
        for control in entries + buttons:
            control.configure(state="disabled")
        note.set("正在处理，请留意系统的钥匙串提示…")
        root.protocol("WM_DELETE_WINDOW", lambda: note.set("操作进行中，完成后即可关闭。"))

        def work():
            try:
                if action == "status":
                    text = status_text(SrunClient(CONFIG))
                    if PLIST.exists():
                        text += "。" + agent_status()
                else:
                    text = configure(account)
            except CredentialError as exc:
                text = str(exc)
            except Exception:
                text = "操作未完成，请检查权限和系统的登录项设置后重试。"
            messages.put(text)

        threading.Thread(target=work, daemon=True).start()
        poll()

    for i, (name, action) in enumerate((("保存并启用自动登录", "save"), ("检查状态", "status"),
                                       ("停用并删除账号", "remove"))):
        button = ttk.Button(panel, text=name, command=lambda a=action: start(a))
        buttons.append(button)
        button.grid(row=6 if i == 0 else 7, column=max(i - 1, 0),
                    columnspan=2 if i == 0 else 1, sticky="ew", pady=3)
    entries[0].focus_set()
    root.mainloop()
    return 0
