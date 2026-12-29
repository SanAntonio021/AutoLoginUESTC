"""Wait for Windows network, resume and local account changes without sending traffic."""

from __future__ import annotations

from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import socket
import time

from autologinuestc_wifi import IF_TYPE_ETHERNET, active_links, wireless_links

QUIET_SECONDS = 60
HINT_REFRESH = 20


def _revision(path):
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


class WindowsChanges:
    """Each monitor owns its subscriptions. Events arriving during a check stay queued."""

    def __init__(self, wifi, paths, stop, logger):
        self.wifi, self.paths, self.stop, self.logger = wifi, paths, stop, logger
        self.cleanup = ExitStack()
        self.handlers = {stop: lambda: "stop"}
        self.sources = []

    def __enter__(self):
        import _winapi as win
        self.win = win
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.evt = ctypes.WinDLL("wevtapi", use_last_error=True)
        try:
            for name, setup in (("profile", self._logs), ("ip", self._ip), ("settings", self._settings)):
                try:
                    setup()
                except OSError as exc:
                    self.logger.warning("Windows notification unavailable: %s (%s)", name, exc.winerror)
            self.logger.info("Windows notifications: %s", ", ".join(self.sources) or "timer only")
            return self
        except BaseException:
            self.cleanup.close()
            raise

    def __exit__(self, *args):
        self.cleanup.close()

    def _event(self):
        handle = self.win.CreateEventW(0, False, False, None)
        self.cleanup.callback(self.win.CloseHandle, handle)
        return handle

    def _logs(self):
        api = self.evt
        ptr = wintypes.HANDLE
        api.EvtSubscribe.argtypes = (ptr, ptr, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                    ptr, ptr, ptr, wintypes.DWORD)
        api.EvtSubscribe.restype = ptr
        api.EvtNext.argtypes = (ptr, wintypes.DWORD, ctypes.POINTER(ptr), wintypes.DWORD,
                                wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
        api.EvtClose.argtypes = (ptr,)
        queries = {
            "NetworkProfile": "EventID=4004 or EventID=10000 or EventID=10001",
            "NCSI": "EventID=4038 or EventID=4042",
            "System": "(Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1) or "
                      "(Provider[@Name='Microsoft-Windows-Kernel-Power'] and (EventID=107 or EventID=507))",
        }
        if self.wifi is not False:
            queries["WLAN-AutoConfig"] = "EventID=8001 or EventID=8003"
        for name, query in queries.items():
            channel = name if name == "System" else f"Microsoft-Windows-{name}/Operational"
            handle = self._event()
            sub = api.EvtSubscribe(None, handle, channel, f"*[System[{query}]]", None, None, None, 1)
            if not sub:
                self.logger.warning("Windows notification unavailable: %s (%d)", name, ctypes.get_last_error())
                continue
            self.cleanup.callback(api.EvtClose, sub)
            # A pull subscription starts signalling only after EvtNext reports
            # no more items. Arm each channel separately before the startup check.
            try:
                self._drain(sub)
            except OSError as exc:
                self.logger.warning("Cannot arm %s (%s)", name, exc.winerror)
                continue
            self.handlers[handle] = lambda sub=sub: self._drain(sub)
            self.sources.append(name)

    def _drain(self, sub):
        # Pull only handles, never render event contents or identifiers.
        batch = (wintypes.HANDLE * 32)()
        count = wintypes.DWORD()
        changed = False
        while self.evt.EvtNext(sub, len(batch), batch, 0, 0, ctypes.byref(count)):
            for i in range(count.value):
                self.evt.EvtClose(batch[i])
            changed = True
        error = ctypes.get_last_error()
        if error not in (259, 1460):  # No more items / zero-timeout wait.
            raise ctypes.WinError(error)
        return "network" if changed else None

    def _links(self):
        return (active_links(IF_TYPE_ETHERNET) if self.wifi is not True else None,
                wireless_links() if self.wifi is not False else None)

    def _ip(self):
        event = self._event()
        api = ctypes.WinDLL("iphlpapi")
        callback = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int)
        self.notify = callback(lambda *_: self.win.SetEvent(event))
        cancel = api.CancelMibChangeNotify2
        cancel.argtypes = (wintypes.HANDLE,)
        for name in ("NotifyIpInterfaceChange", "NotifyUnicastIpAddressChange"):
            register = getattr(api, name)
            register.argtypes = (ctypes.c_ushort, callback, ctypes.c_void_p, ctypes.c_ubyte,
                                 ctypes.POINTER(wintypes.HANDLE))
            token = wintypes.HANDLE()
            code = register(socket.AF_INET, self.notify, None, False, ctypes.byref(token))
            if code:
                raise ctypes.WinError(code)
            self.cleanup.callback(cancel, token)
        self.links = self._links()
        self.handlers[event] = self._ip_change
        self.sources.append("IPv4")

    def _ip_change(self):
        links = self._links()
        if self.links != links:
            self.links = links
            return "network"

    def _settings(self):
        kernel = self.kernel
        find = kernel.FindFirstChangeNotificationW
        find.argtypes = (wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD)
        find.restype = wintypes.HANDLE
        kernel.FindNextChangeNotification.argtypes = (wintypes.HANDLE,)
        kernel.FindCloseChangeNotification.argtypes = (wintypes.HANDLE,)
        handle = find(str(self.paths[0].parent), False, 1 | 16)  # Name or last write.
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.cleanup.callback(kernel.FindCloseChangeNotification, handle)
        self.revisions = tuple(map(_revision, self.paths))

        def settings():
            if not kernel.FindNextChangeNotification(handle):
                raise ctypes.WinError(ctypes.get_last_error())
            revisions = tuple(map(_revision, self.paths))
            if revisions != self.revisions:
                self.revisions = revisions
                return "settings"

        self.handlers[handle] = settings
        self.sources.append("settings")

    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            handles = list(self.handlers)
            code = self.win.WaitForMultipleObjects(handles, False, int(left * 1000) + 1)
            if code == self.win.WAIT_TIMEOUT:
                break
            handle = handles[code - self.win.WAIT_OBJECT_0]
            try:
                reason = self.handlers[handle]()
            except OSError as exc:
                del self.handlers[handle]
                self.logger.warning("Windows notification stopped (%s)", exc.winerror)
                continue
            if reason:
                return reason
        return "timer"
