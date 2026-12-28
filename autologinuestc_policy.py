"""Encrypted network assignments and the single-radio backup policy."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import ssl
import time

from autologinuestc_wifi import Link
from autologinuestc_wlan import available_profiles, connect_profile, saved_profiles
from uestc_autologin import AppError, CredentialError, CredentialStore

# A Windows WLAN profile cannot have the empty name.
WIRED = ""
WIFI_FILE = "wifi.dpapi"
ENDPOINTS = (("223.5.5.5", "dns.alidns.com"), ("1.12.12.12", "doh.pub"))


@dataclass
class NetworkPlan:
    order: list[str] = field(default_factory=lambda: [WIRED])
    accounts: dict[str, tuple[str, str]] = field(default_factory=dict, repr=False)
    automatic: bool = False

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(n for n in self.order if n)

    def labels(self) -> dict[str, str]:
        groups = {}
        for name in self.accounts:
            user = self.accounts[name][0]
            groups.setdefault(user, len(groups) + 1)
        return {n: f"无线账号 {groups[self.accounts[n][0]]}" for n in self.names}

    def assign(self, name: str, username: str, password: str) -> None:
        if not isinstance(name, str) or not name.strip() or "\0" in name or len(name) > 256:
            raise CredentialError("无效的 Wi-Fi 名称")
        if not username.strip() or len(username) > 512 or not password or len(password) > 4096:
            raise CredentialError("请检查无线账号和密码")
        if name not in self.accounts:
            self.order.append(name)
        # One password per account, including when a shared password changes.
        for other, account in self.accounts.items():
            if account[0] == username:
                self.accounts[other] = (username, password)
        self.accounts[name] = (username, password)

    def share(self, name: str, source: str) -> None:
        if source not in self.accounts:
            raise CredentialError("请选择已有的无线账号")
        self.assign(name, *self.accounts[source])

    def remove(self, name: str) -> None:
        if not name or name not in self.accounts:
            raise CredentialError("只能移除列表中的 Wi-Fi")
        self.order.remove(name)
        del self.accounts[name]

    def reorder(self, names) -> None:
        if len(names) != len(self.order) or set(names) != set(self.order):
            raise CredentialError("网络列表已变化，请刷新后重试")
        self.order[:] = names

    @classmethod
    def read(cls, store: CredentialStore) -> "NetworkPlan":
        if store.inspect() != {"configured": True, "scope": "machine"}:
            raise CredentialError("请先保存 Wi-Fi 账号")
        record = store.read_record()
        if record.get("version") == 1:
            user, password, names = store.parse_profile(record)
            if not names:
                raise CredentialError("无线账号缺少网络名称")
            return cls([WIRED, *names], dict.fromkeys(names, (user, password)))
        try:
            if record.get("version") != 2 or not isinstance(record["automatic"], bool):
                raise ValueError
            plan = cls(automatic=record["automatic"])
            accounts = record["accounts"]
            if not isinstance(accounts, list) or not isinstance(record["assignments"], dict):
                raise ValueError
            for name, index in record["assignments"].items():
                if type(index) is not int or index < 0:
                    raise ValueError
                pair = accounts[index]
                if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(x, str) for x in pair):
                    raise ValueError
                plan.assign(name, *pair)
            if not plan.accounts or not isinstance(record["order"], list):
                raise ValueError
            plan.reorder(record["order"])
            return plan
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise CredentialError("无线网络设置无效") from exc

    def save(self, store: CredentialStore) -> None:
        if not self.names or set(self.names) != set(self.accounts) or self.order.count(WIRED) != 1:
            raise CredentialError("无线网络列表无效")
        groups = {}
        assignments = {}
        for n in self.accounts:
            assignments[n] = groups.setdefault(self.accounts[n], len(groups))
        store.write_record({"version": 2, "automatic": self.automatic, "order": self.order,
                            "accounts": list(groups), "assignments": assignments}, "machine")


def internet_ok(link: Link, context: ssl.SSLContext) -> bool:
    for ip, hostname in ENDPOINTS:
        try:
            with link.connect(ip, 443) as raw:
                raw.settimeout(2)
                with context.wrap_socket(raw, server_hostname=hostname) as tls:
                    if tls.version():
                        return True
        except OSError:
            continue
    return False


def signal_preference(prefer_wifi: bool) -> None:
    """Short-lived, non-sensitive hint to the user's existing Clash selector."""
    if os.name != "nt":
        return
    import winreg
    try:
        path = r"SOFTWARE\AutoLoginUESTC"
        if prefer_wifi:
            with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                winreg.SetValueEx(key, "PreferWifiUntil", 0, winreg.REG_QWORD, int(time.time()) + 45)
        else:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, "PreferWifiUntil")
    except FileNotFoundError:
        pass


class WifiSelector:
    """Require repeated failures. Never switch away from an unmanaged network."""
    def __init__(self):
        self.failed = 0
        self.current = None
        self.pending = None
        self.previous = None
        self.deadline = 0
        self.retry_after = {}
        self.preferred_after = 0
        self.hint = None

    def preference(self, prefer: bool) -> None:
        if prefer or self.hint is not False:
            signal_preference(prefer)
        self.hint = prefer

    def choose(self, names, current, healthy, now):
        if current and current not in names:
            self.pending = self.previous = None
            self.failed = 0
            self.current = current
            return None
        if self.pending:
            if current == self.pending:
                self.pending = None
                self.failed = 0
                self.current = current
            elif now < self.deadline:
                return None
            else:
                self.retry_after[self.pending] = now + 180
                self.pending = None
                if self.previous and not current and now >= self.retry_after.get(self.previous, 0):
                    return self.previous
        if current != self.current:
            self.current, self.failed = current, 0
        if healthy and current:
            self.failed = 0
            self.previous = current
            self.retry_after.pop(current, None)
            if now < self.preferred_after:
                return None
            candidates = names[:names.index(current)]
        else:
            self.failed += 1
            if current and self.failed < 2:
                return None
            if current:
                self.retry_after[current] = now + 180
            candidates = names
        return next((n for n in candidates if n != current and now >= self.retry_after.get(n, 0)), None)

    def tick(self, order, current, healthy, now):
        names = tuple(n for n in order if n)
        self.preference(bool(current and healthy and current in names
                             and order.index(current) < order.index(WIRED)))
        target = self.choose(names, current, healthy, now)
        if not target:
            return False
        saved = saved_profiles()
        visible = available_profiles()
        for name in names:
            if name not in saved or (visible is not None and name not in visible and name != self.previous):
                self.retry_after[name] = max(now + 30, self.retry_after.get(name, 0))
        if target not in names or now < self.retry_after.get(target, 0):
            return False
        self.preferred_after = now + 60
        try:
            connect_profile(target)
        except (AppError, OSError):
            self.retry_after[target] = now + 180
            return False
        self.pending, self.deadline = target, now + 15
        return True
