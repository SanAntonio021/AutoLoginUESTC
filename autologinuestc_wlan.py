"""Saved Windows WLAN profiles, without requesting passwords or scan permissions."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from autologinuestc_startup import StartupError


class Interface(c.Structure):
    _fields_ = [("guid", c.c_ubyte * 16), ("description", c.c_wchar * 256), ("state", w.DWORD)]


class Profile(c.Structure):
    _fields_ = [("name", c.c_wchar * 256), ("flags", w.DWORD)]


class Parameters(c.Structure):
    _fields_ = [("mode", w.DWORD), ("profile", w.LPCWSTR), ("ssid", c.c_void_p),
                ("bssid", c.c_void_p), ("bss", w.DWORD), ("flags", w.DWORD)]


@contextmanager
def _wlan():
    api = c.WinDLL("wlanapi")
    handle = w.HANDLE()
    version = w.DWORD()
    if api.WlanOpenHandle(2, None, c.byref(version), c.byref(handle)):
        raise StartupError("Windows 无线服务不可用")
    address = c.c_void_p()
    try:
        if api.WlanEnumInterfaces(handle, None, c.byref(address)) or not address.value:
            raise StartupError("无法读取无线网卡")
        if w.DWORD.from_address(address.value).value != 1:
            raise StartupError("自动切换需要一张可用的无线网卡")
        yield api, handle, Interface.from_address(address.value + 8)
    finally:
        if address.value:
            api.WlanFreeMemory(address)
        api.WlanCloseHandle(handle, None)


def _profiles(api, handle, interface) -> tuple[str, ...]:
    ptr = c.c_void_p()
    if api.WlanGetProfileList(handle, interface.guid, None, c.byref(ptr)) or not ptr.value:
        raise StartupError("无法读取 Windows 保存的 Wi-Fi")
    try:
        count = w.DWORD.from_address(ptr.value).value
        entries = (Profile * count).from_address(ptr.value + 8)
        # Per-user profiles are unavailable to the boot-time SYSTEM monitor.
        return tuple(item.name for item in entries if not item.flags & 2)
    finally:
        api.WlanFreeMemory(ptr)


def saved_profiles() -> tuple[str, ...]:
    with _wlan() as args:
        return _profiles(*args)


def association() -> int:
    with _wlan() as (_, _, interface):
        return interface.state


def connect_profile(name: str) -> None:
    with _wlan() as (api, handle, interface):
        if name not in _profiles(api, handle, interface):
            raise StartupError("Windows 中没有可用的无线配置")
        params = Parameters(0, name, None, None, 1, 0)
        if api.WlanConnect(handle, interface.guid, c.byref(params), None):
            raise StartupError("Windows 未能连接指定的 Wi-Fi")


class Available(c.Structure):
    _fields_ = [("profile", c.c_wchar * 256), ("ssid_size", w.DWORD), ("ssid", c.c_ubyte * 32),
                ("bss", w.DWORD), ("count", w.DWORD), ("connectable", w.BOOL),
                ("reason", w.DWORD), ("phy_count", w.DWORD), ("phys", w.DWORD * 8),
                ("more", w.BOOL), ("quality", w.DWORD), ("security", w.BOOL),
                ("auth", w.DWORD), ("cipher", w.DWORD), ("flags", w.DWORD), ("reserved", w.DWORD)]


def available_profiles() -> set[str] | None:
    """Use Windows' cached visibility when allowed. Never request a new scan."""
    with _wlan() as (api, handle, interface):
        ptr = c.c_void_p()
        if api.WlanGetAvailableNetworkList(handle, interface.guid, 0, None, c.byref(ptr)) or not ptr.value:
            return None
        try:
            count = w.DWORD.from_address(ptr.value).value
            entries = (Available * count).from_address(ptr.value + 8)
            return {item.profile for item in entries if item.connectable and item.profile}
        finally:
            api.WlanFreeMemory(ptr)
