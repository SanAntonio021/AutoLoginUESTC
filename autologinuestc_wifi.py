"""Windows link selection and manual Wi-Fi portal window. No login requests."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import http.client
import ipaddress
import os
from pathlib import Path
import re
import select
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
from urllib.parse import urlsplit

from autologinuestc_startup import GlobalMutex, is_system_account

PORTAL = "aaa.uestc.edu.cn"
PROBE = "www.msftconnecttest.com"
TIMEOUT = 4
IP_UNICAST_IF = 31
IF_TYPE_IEEE80211 = 71
IF_TYPE_ETHERNET = 6


class _Address(ctypes.Structure):
    pass


# Prefix of IP_ADAPTER_ADDRESSES_LH, through FirstGatewayAddress.
_Address._fields_ = [
    ("length", wintypes.ULONG), ("index", wintypes.ULONG),
    ("next", ctypes.POINTER(_Address)), ("name", ctypes.c_char_p),
    ("unicast", ctypes.c_void_p), ("anycast", ctypes.c_void_p),
    ("multicast", ctypes.c_void_p), ("dns", ctypes.c_void_p),
    ("suffix", ctypes.c_wchar_p), ("description", ctypes.c_wchar_p),
    ("friendly", ctypes.c_wchar_p), ("mac", ctypes.c_ubyte * 8),
    ("mac_len", wintypes.ULONG), ("flags", wintypes.ULONG),
    ("mtu", wintypes.ULONG), ("kind", wintypes.ULONG), ("status", wintypes.ULONG),
    ("zones", wintypes.ULONG * 16), ("prefix", ctypes.c_void_p),
    ("tx", ctypes.c_uint64), ("rx", ctypes.c_uint64),
    ("wins", ctypes.c_void_p), ("gateway", ctypes.c_void_p),
]


@dataclass(frozen=True)
class Link:
    index: int
    source: str

    def connect(self, ip: str, port: int) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(TIMEOUT)
            sock.setsockopt(socket.IPPROTO_IP, IP_UNICAST_IF, struct.pack("!I", self.index))
            sock.bind((self.source, 0))
            sock.connect((ip, port))
            return sock
        except OSError:
            sock.close()
            raise


def active_links(kind: int) -> set[Link]:
    """Use interface type, never the localized adapter name or the SSID."""
    api = ctypes.WinDLL("iphlpapi").GetAdaptersAddresses
    api.argtypes = (wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p,
                    ctypes.POINTER(_Address), ctypes.POINTER(wintypes.ULONG))
    api.restype = wintypes.ULONG
    size = wintypes.ULONG(16384)
    for _ in range(3):
        buf = ctypes.create_string_buffer(size.value)
        current = ctypes.cast(buf, ctypes.POINTER(_Address))
        # GAA_FLAG_INCLUDE_GATEWAYS filters out host-only virtual Ethernet.
        rc = api(socket.AF_INET, 2 | 4 | 8 | 128, None, current, ctypes.byref(size))
        if rc == 232:  # ERROR_NO_DATA
            return set()
        if rc != 111:  # ERROR_BUFFER_OVERFLOW during a network change
            break
    if rc:
        raise OSError(rc, "Unable to enumerate network interfaces")
    links = set()
    while current:
        item = current.contents
        current = item.next
        if item.kind != kind or item.status != 1 or not item.gateway:
            continue
        # UDP connect only asks Windows which source address it would use.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.setsockopt(socket.IPPROTO_IP, IP_UNICAST_IF, struct.pack("!I", item.index))
                probe.connect(("192.0.2.1", 80))
                source = ipaddress.IPv4Address(probe.getsockname()[0])
            except OSError:
                continue  # Association may precede DHCP.
            if not source.is_link_local and not source.is_unspecified:
                links.add(Link(item.index, str(source)))
    return links


def wireless_links() -> set[Link]:
    return active_links(IF_TYPE_IEEE80211)


def ipv4(host: str) -> str:
    ip = ipaddress.IPv4Address(socket.gethostbyname(host))
    if (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified
            or ip in ipaddress.ip_network("198.18.0.0/15")):
        raise OSError("No usable physical destination")
    return str(ip)


def request(link: Link, host: str, ip: str, path: str, secure: bool) -> tuple[int, str, bytes]:
    """One GET on the selected link. Never follow a network-supplied redirect."""
    port = 443 if secure else 80
    with link.connect(ip, port) as raw:
        conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
        try:
            conn.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host) if secure else raw
            conn.request("GET", path, headers={"Connection": "close"})
            with conn.getresponse() as response:
                return response.status, response.getheader("Location", ""), response.read(32768)
        finally:
            conn.close()


@dataclass(frozen=True)
class Portal:
    ip: str
    ac_id: str

    @property
    def path(self) -> str:
        return f"/srun_portal_pc?ac_id={self.ac_id}"

    @property
    def url(self) -> str:
        return f"https://{PORTAL}{self.path}"


def detect(link: Link) -> Portal | None:
    status, location, body = request(link, PROBE, ipv4(PROBE), "/connecttest.txt", False)
    if status == 200 and body.strip() == b"Microsoft Connect Test":
        return None
    if status not in (301, 302, 303, 307, 308):
        raise OSError("Inconclusive connectivity check")
    target = urlsplit(location)
    if (target.scheme not in ("http", "https") or target.username is not None
            or target.port not in (None, 80 if target.scheme == "http" else 443)):
        return None
    # Only carry a decimal access-controller number into a fixed HTTPS URL.
    # The portal learns the wireless client from the actual network path.
    ip = ipv4(PORTAL)
    if target.hostname not in (PORTAL, ip):
        return None
    match = re.fullmatch(r"/(?:dx|index|yd|lt)_(\d{1,6})\.html", target.path, re.ASCII)
    if not match:
        return None
    portal = Portal(ip, match[1])
    status, _, page = request(link, PORTAL, ip, portal.path, True)
    if status != 200 or not re.search(rb'<input\b[^>]*\btype\s*=\s*["\x27]?password\b', page, re.I):
        raise OSError("No verified portal form")
    return portal


class _PortalStream(socketserver.BaseRequestHandler):
    """Forward encrypted bytes only. No TLS termination, request parsing or logging."""

    def handle(self):
        try:
            with self.server.link.connect(self.server.portal.ip, 443) as upstream:
                self.request.settimeout(10)
                upstream.settimeout(10)
                streams = (self.request, upstream)
                while True:
                    ready, _, _ = select.select(streams, [], [], 90)
                    if not ready:
                        return
                    for source in ready:
                        block = source.recv(65536)
                        if not block:
                            return
                        (upstream if source is self.request else self.request).sendall(block)
        except OSError:
            return  # Closing the page cancels its outstanding connections.


class PortalWindow(socketserver.ThreadingTCPServer):
    """One browser window, one loopback port, one fixed campus HTTPS destination."""

    def __init__(self, link: Link, portal: Portal):
        self.link, self.portal = link, portal
        super().__init__(("127.0.0.1", 0), _PortalStream)
        self.timeout = 1

    def browser_command(self, profile: Path) -> list[str]:
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            root = os.environ.get(env)
            if root:
                edge = Path(root) / "Microsoft/Edge/Application/msedge.exe"
                if edge.is_file():
                    break
        else:
            raise FileNotFoundError("Microsoft Edge is required")
        return [
            str(edge), f"--user-data-dir={profile}", "--inprivate", "--no-first-run",
            "--disable-background-mode", "--disable-quic", "--no-proxy-server",
            f"--host-resolver-rules=MAP {PORTAL}:443 127.0.0.1:{self.server_address[1]}",
            f"--app={self.portal.url}",
        ]

    def show(self):
        profile = Path(os.environ["LOCALAPPDATA"]) / "AutoLoginUESTC" / f"WiFi-{self.link.index}"
        process = subprocess.Popen(self.browser_command(profile))
        while process.poll() is None:
            self.handle_request()


def open_page(link: Link, portal: Portal):
    mutex = GlobalMutex(f"Local\\AutoLoginUESTC-WiFi-{link.index}")
    if not mutex.acquire():
        return
    try:
        with PortalWindow(link, portal) as server:
            server.show()
    finally:
        mutex.release()


def main() -> int:
    if sys.platform != "win32" or is_system_account():
        return 2
    if sys.argv[1:] not in ([], ["--check"]):
        return 2
    check_only = bool(sys.argv[1:])
    try:
        links = wireless_links()
        failed = False
        for link in links:
            try:
                portal = detect(link)
            except (OSError, ValueError, http.client.HTTPException):
                failed = True
                continue
            if portal:
                if not check_only:
                    open_page(link, portal)
                return 0
        if not links:
            message = "请先连接 Wi-Fi，再打开校园网登录页。"
        elif failed:
            message = "暂时无法确认校园网登录页，请检查 Wi-Fi 连接后重试。"
        else:
            message = "当前 Wi-Fi 未检测到需要登录的成电校园网。"
    except OSError:
        message = "无法打开校园网登录页，请检查 Wi-Fi 和 Microsoft Edge。"
    if not check_only:
        ctypes.windll.user32.MessageBoxW(None, message, "AutoLoginUESTC", 0x40)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
