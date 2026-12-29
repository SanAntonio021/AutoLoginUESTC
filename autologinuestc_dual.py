"""Two independent, interface-bound campus monitors for the existing SYSTEM task."""

from __future__ import annotations

from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
import http.client
import json
import logging
from pathlib import Path
import ssl
from dataclasses import replace
import time
from urllib import request

from autologinuestc_startup import (
    StateStore, StartupError, installed_cli_path, protect_data_directory,
    run_powershell, validate_protected_paths,
)
from autologinuestc_wifi import (
    IF_TYPE_ETHERNET, PORTAL, Link, active_links, ipv4, wireless_links,
)
from uestc_autologin import (
    AppConfig, AppError, CredentialError, CredentialStore, PortalError,
    SameOriginRedirectHandler, SrunClient, run_monitor, status_client_ip, status_is_online,
)

from autologinuestc_events import HINT_REFRESH, QUIET_SECONDS, WindowsChanges
from autologinuestc_policy import WIFI_FILE, NetworkPlan, WifiSelector, internet_ok
from autologinuestc_wlan import association, saved_profiles

WIFI_STATE = "wifi-state.json"


def profile_name(link: Link) -> str:
    """Look up the Windows network profile just before saving or authenticating."""
    index = int(link.index)
    raw = run_powershell(
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n"
        f"$p = @(Get-NetConnectionProfile -InterfaceIndex {index} -ErrorAction Stop)\n"
        "if ($p.Count -ne 1) {exit 1}\n"
        "ConvertTo-Json -InputObject $p[0].Name -Compress",
        timeout_seconds=10,
    )
    name = json.loads(raw)
    if not isinstance(name, str) or not name.strip() or "\ufffd" in name:
        raise StartupError("无法识别当前 Wi-Fi 网络")
    return name


def single_link(wifi: bool) -> Link:
    links = wireless_links() if wifi else active_links(IF_TYPE_ETHERNET)
    if len(links) != 1:
        raise PortalError("请确保已连接一张可用的无线网卡" if wifi else "无法确定有线出口")
    return next(iter(links))


def add_current_wifi(config_path: Path, expected: str, existing: str) -> tuple[str, ...]:
    """Extend only an existing wireless account, without changing its login details."""
    validate_protected_paths(installed_cli_path(), config_path)
    protect_data_directory(config_path.parent)
    store = CredentialStore(config_path.parent / WIFI_FILE)
    if store.inspect() != {"configured": True, "scope": "machine"}:
        raise CredentialError("请先保存 Wi-Fi 账号")
    plan = NetworkPlan.read(store)
    if existing not in plan.names:
        raise CredentialError("已保存的 Wi-Fi 设置已变化，请重新确认")
    if not expected.strip() or profile_name(single_link(True)) != expected:
        raise StartupError("Wi-Fi 已变化，请刷新后再添加")
    if expected not in plan.names:
        plan.share(expected, existing)
        plan.save(store)
        if NetworkPlan.read(store) != plan:
            raise CredentialError("Wi-Fi 设置验证失败")
    return plan.names


def enable_backups(config_path: Path, first: str, fallback: str) -> None:
    validate_protected_paths(installed_cli_path(), config_path)
    protect_data_directory(config_path.parent)
    store = CredentialStore(config_path.parent / WIFI_FILE)
    plan = NetworkPlan.read(store)
    if (first == fallback or set(plan.names) != {first, fallback}
            or not set(plan.names).issubset(saved_profiles())
            or profile_name(single_link(True)) != first):
        raise StartupError("请核对已允许的网络、Windows 配置和当前连接")
    plan.reorder(["", first, fallback])
    plan.automatic = True
    plan.save(store)
    if NetworkPlan.read(store) != plan:
        raise StartupError("网络顺序核验失败")


def ensure_distinct(first: str, second: str) -> None:
    if first.strip().casefold().split("@")[0] == second.strip().casefold().split("@")[0]:
        raise CredentialError("请为 Wi-Fi 和有线网络使用两个不同的账号")


class _BoundHTTPS(request.HTTPSHandler):
    """Bind every HTTPS request, including same-origin redirects, before TLS."""

    def __init__(self, link: Link, ip: str):
        super().__init__()
        self.link, self.ip = link, ip
        self.context = ssl.create_default_context()

    def https_open(self, req):
        link, ip, context = self.link, self.ip, self.context

        class Connection(http.client.HTTPSConnection):
            def connect(self):
                if self.host != PORTAL or self.port != 443 or self._tunnel_host:
                    raise PortalError("Unexpected campus destination")
                raw = link.connect(ip, 443)
                try:
                    raw.settimeout(self.timeout)
                    self.sock = context.wrap_socket(raw, server_hostname=PORTAL)
                except Exception:
                    raw.close()
                    raise

        return self.do_open(Connection, req)


def bound_client(config: AppConfig, link: Link) -> SrunClient:
    if config.gateway.rstrip("/").casefold() != f"https://{PORTAL}":
        raise PortalError("双网卡模式仅支持成电 HTTPS 认证门户")
    opener = request.build_opener(
        request.ProxyHandler({}), SameOriginRedirectHandler(), _BoundHTTPS(link, ipv4(PORTAL))
    )
    return SrunClient(config, opener)


class NetworkSignal:
    """Wake a local network selector only on state changes. No user or network identifiers."""

    def __init__(self):
        self.available = None

    def update(self, available: bool) -> None:
        if available == self.available:
            return
        try:
            import winreg
            with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\AutoLoginUESTC") as key:
                winreg.SetValueEx(key, "NetworkChange", 0, winreg.REG_QWORD, time.time_ns())
        except (ImportError, OSError):
            # A missing optional notification must never block campus authentication.
            return
        self.available = available


class LinkMonitor:
    def __init__(self, config: AppConfig, root: Path, wifi: bool):
        self.config = config
        self.wifi = wifi
        self.wifi_path = root / WIFI_FILE
        self.store = CredentialStore(self.wifi_path if wifi else root / config.credential_file)
        self.state = StateStore(root / (WIFI_STATE if wifi else "state.json"))
        self.retry = config.retry_initial_seconds
        self.blocked = set()
        self.last_action = ""
        self.active = None
        self.revision = None
        self.signal = None

    def report(self, action: str, error: str = "") -> float:
        self.last_action = action
        self.state.update(online=action == "online", last_action=action, last_error=error)
        if error == "portal_unavailable":
            delay = self.retry
            self.retry = min(2 * self.retry, self.config.retry_max_seconds)
            return delay
        self.retry = self.config.retry_initial_seconds
        return self.config.check_interval_seconds

    def cycle(self) -> float:
        self.active = None
        try:
            try:
                link = single_link(self.wifi)
            except PortalError:
                # A disconnected adapter is normal. Don't back off for several
                # minutes before noticing its next connection.
                return self.report("waiting_for_link")
            self.active = link
            client = bound_client(self.config, link)
            status = client.status()
            if status_is_online(status):
                return self.report("online")
            if status.get("error") != "not_online_error":
                raise PortalError("No confirmed offline state")
            if self.signal is not None:
                self.signal.update(False)
            if not self.wifi_path.exists():
                return self.config.check_interval_seconds
            revision = self.store.path.stat().st_mtime_ns
            if self.revision != revision:
                self.blocked.clear()
                self.revision = revision
            if self.store.inspect() != {"configured": True, "scope": "machine"}:
                raise CredentialError("Machine credentials required")
            discovery = client.discover()
            if discovery.online:
                return self.report("online")
            if self.wifi:
                name = profile_name(link)
                plan = NetworkPlan.read(self.store)
                if name not in plan.accounts:
                    return self.report("other_network")
                username, password = plan.accounts[name]
            else:
                username, password = self.store.load()
            if username in self.blocked:
                return self.report("login_rejected", "login_rejected")
            if self.wifi and profile_name(link) != name:
                raise PortalError("Wi-Fi changed")
            if (not self.wifi_path.exists() or single_link(self.wifi) != link
                    or self.store.path.stat().st_mtime_ns != revision):
                raise PortalError("Network or account changed")
            self.state.update(online=False, last_action="login_attempt", last_error="")
            result = client.login(
                username, password, discovery.client_ip or status_client_ip(status) or link.source
            )
            if not result["ok"]:
                self.blocked.add(username)
                return self.report("login_rejected", "login_rejected")
            if not status_is_online(client.status()):
                raise PortalError("Authentication not yet confirmed")
            return self.report("online")
        except CredentialError:
            return self.report("cycle_failed", "credentials_unavailable")
        except (AppError, OSError, ValueError, http.client.HTTPException):
            return self.report("cycle_failed", "portal_unavailable")


class WirelessWorker:
    """Serialize authentication and switching so a login never races our own switch."""

    def __init__(self, monitor: LinkMonitor):
        self.monitor = monitor
        self.version = None
        self.selector = WifiSelector()
        self.order = ()
        self.context = ssl.create_default_context()

    def cycle(self) -> float:
        m = self.monitor
        try:
            version = m.store.path.stat().st_mtime_ns
            if self.version != version:
                plan = NetworkPlan.read(m.store)
                self.order = tuple(plan.order) if plan.automatic else ()
                del plan
                self.selector = WifiSelector()
                self.version = version
            delay = m.cycle()
            if not self.order:
                self.selector.preference(False)
                return delay
            current = None
            ok = False
            if m.active:
                current = profile_name(m.active)
                if current not in self.order:
                    self.selector.choose(self.order, current, False, time.monotonic())
                    self.selector.preference(False)
                    return m.report("other_network")
                ok = internet_ok(m.active, self.context)
                if ok and m.last_action == "cycle_failed":
                    m.report("internet_only")
                if not ok and m.last_action == "online":
                    m.report("no_internet")
            elif association() != 4:
                self.selector.preference(False)
                return 5
            if m.store.path.stat().st_mtime_ns != version:
                return 1
            if m.active and single_link(True) != m.active:
                return 2
            if self.selector.tick(self.order, current, ok, time.monotonic()):
                m.report("switching")
                return 4
            if self.selector.pending:
                return 4
            return 5 if not ok else m.config.check_interval_seconds
        except (AppError, OSError, ValueError):
            m.report("cycle_failed", "configuration_error")
            return 10


def wait_for_check(changes, delay, *, renew=None, backoff=False):
    """Coalesce bursts, never turn a preference renewal into a portal check."""
    deadline = time.monotonic() + delay
    refresh = time.monotonic() + HINT_REFRESH
    while True:
        now = time.monotonic()
        if now >= deadline:
            return
        if renew and now >= refresh:
            renew(True)
            refresh = now + HINT_REFRESH
        reason = changes.wait((min(deadline, refresh) if renew else deadline) - now)
        if reason in ("stop", "settings"):
            return
        if reason == "network" and not backoff:
            end = min(deadline, time.monotonic() + 0.5)
            while time.monotonic() < end:
                if changes.wait(end - time.monotonic()) != "network":
                    break
            return


def run_system_monitor(config: AppConfig, store: CredentialStore, logger: logging.Logger):
    """Use the existing SYSTEM task. Each link can wake independently."""
    import _winapi as win
    root = store.path.parent
    wifi_path = root / WIFI_FILE
    enabled = wifi_path.exists
    if store.path.name.casefold() == WIFI_FILE:
        raise CredentialError("Invalid primary credential path")
    config = replace(config, check_interval_seconds=max(QUIET_SECONDS, config.check_interval_seconds))

    def worker(wifi):
        monitor = LinkMonitor(config, root, wifi)
        monitor.signal = NetworkSignal()
        runner = WirelessWorker(monitor) if wifi else monitor
        paths = (wifi_path,) if wifi else (wifi_path, store.path)
        try:
            with WindowsChanges(wifi, paths, stop, logger) as changes:
                while enabled() and win.WaitForSingleObject(stop, 0) == win.WAIT_TIMEOUT:
                    delay = runner.cycle()
                    # The Wi-Fi policy can override the portal status after its Internet check.
                    monitor.signal.update(monitor.last_action in ("online", "internet_only"))
                    if not enabled():
                        break
                    renew = runner.selector.preference if wifi and runner.selector.hint else None
                    wait_for_check(changes, delay, renew=renew,
                                   backoff=monitor.last_action == "login_rejected")
        finally:
            if wifi:
                runner.selector.preference(False)

    def single():
        state = StateStore(root / "state.json")
        signal = NetworkSignal()
        rejected = False

        def report(**status):
            nonlocal rejected
            rejected = status["last_action"] == "login_rejected"
            state.update(**status)
            if status["last_action"] != "monitor_started":
                signal.update(status["online"])

        with WindowsChanges(None, (wifi_path, store.path), stop, logger) as changes:
            client = SrunClient(config)
            try:
                client.discover()
            except PortalError:
                logger.warning("Portal discovery unavailable; using protected config")
            run_monitor(client, store, logger, report,
                        sleep_fn=lambda delay: wait_for_check(changes, delay, backoff=rejected),
                        should_stop=enabled)

    while True:
        stop = win.CreateEventW(0, True, False, None)
        try:
            if not enabled():
                single()
            else:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    jobs = [pool.submit(worker, wifi) for wifi in (False, True)]
                    try:
                        done, _ = wait(jobs, return_when=FIRST_EXCEPTION)
                        for job in done:
                            job.result()
                    finally:
                        win.SetEvent(stop)
        finally:
            win.CloseHandle(stop)
