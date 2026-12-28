#!/usr/bin/env python3
"""Shared UESTC SRun client and Windows command-line entry point.

No logout operation is implemented. The status and doctor commands never send
credentials or login requests.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass, replace
import getpass
import hashlib
import hmac
import html
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
from pathlib import Path
import platform
import re
import secrets
import socket
import sys
import time
from typing import Any
from urllib import error, parse, request


APP_VERSION = "0.8.0"
CUSTOM_BASE64_ALPHABET = (
    "LVoJPiCN2R8G90yg+hmFHuacZ1OWMnrsSTXkYpUq/3dlbfKwv6xztjI7DeBE45QA"
)
DPAPI_ENTROPY = b"AutoLoginUESTC-local-v1"
CREDENTIAL_MAGIC = b"UAL1"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
)
SUPPORTED_DOMAINS = ("@dx-uestc", "@dx")
MAX_PORTAL_RESPONSE_BYTES = 1_048_576


class AppError(RuntimeError):
    """Base error with text safe to show in logs."""


class ConfigError(AppError):
    pass


class PortalError(AppError):
    pass


class CredentialError(AppError):
    pass


@dataclass(frozen=True)
class AppConfig:
    gateway: str
    ac_id: str
    domain: str
    request_timeout_seconds: float
    check_interval_seconds: float
    retry_initial_seconds: float
    retry_max_seconds: float
    credential_file: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temp_path, path)

    @classmethod
    def load(cls, path: Path) -> "AppConfig":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ConfigError(f"Config file not found: {path}") from exc
        except OSError as exc:
            raise ConfigError("Config file could not be read") from exc
        except json.JSONDecodeError as exc:
            raise ConfigError(f"Invalid JSON in config: {exc}") from exc

        gateway = str(raw.get("gateway", "")).rstrip("/")
        parsed = parse.urlparse(gateway)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ConfigError("gateway must be an absolute HTTPS URL")
        if (
            parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ConfigError("gateway must contain only an HTTPS origin")

        config = cls(
            gateway=gateway,
            ac_id=str(raw.get("ac_id", "1")),
            domain=str(raw.get("domain", "@dx-uestc")),
            request_timeout_seconds=float(raw.get("request_timeout_seconds", 6)),
            check_interval_seconds=float(raw.get("check_interval_seconds", 10)),
            retry_initial_seconds=float(raw.get("retry_initial_seconds", 15)),
            retry_max_seconds=float(raw.get("retry_max_seconds", 300)),
            credential_file=str(raw.get("credential_file", "credentials.dpapi")),
        )
        if not config.ac_id:
            raise ConfigError("ac_id cannot be empty")
        if not re.fullmatch(r"[0-9]{1,8}", config.ac_id):
            raise ConfigError("ac_id must contain 1 to 8 digits")
        if config.domain and not re.fullmatch(r"@[A-Za-z0-9][A-Za-z0-9_-]{0,63}", config.domain):
            raise ConfigError("domain contains unsupported characters")
        numeric_values = (
            config.request_timeout_seconds,
            config.check_interval_seconds,
            config.retry_initial_seconds,
            config.retry_max_seconds,
        )
        if not all(math.isfinite(value) for value in numeric_values):
            raise ConfigError("timing values must be finite numbers")
        if not 1 <= config.request_timeout_seconds <= 30:
            raise ConfigError("request_timeout_seconds must be between 1 and 30")
        if config.check_interval_seconds < 10:
            raise ConfigError("check_interval_seconds must be at least 10")
        if config.check_interval_seconds > 3600:
            raise ConfigError("check_interval_seconds must not exceed 3600")
        if not 1 <= config.retry_initial_seconds <= config.retry_max_seconds:
            raise ConfigError("retry interval values are inconsistent")
        if config.retry_max_seconds > 3600:
            raise ConfigError("retry_max_seconds must not exceed 3600")
        if Path(config.credential_file).name != config.credential_file:
            raise ConfigError("credential_file must be a filename, not a path")
        return config


@dataclass(frozen=True)
class PortalDiscovery:
    gateway: str
    auth_gateway: str
    ac_id: str
    domains: tuple[str, ...]
    online: bool
    username: str = ""
    client_ip: str = ""

    def public_result(self) -> dict[str, Any]:
        parsed = parse.urlparse(self.auth_gateway)
        return {
            "ok": True,
            "gateway": self.gateway,
            "auth_host": parsed.hostname or "",
            "ac_id": self.ac_id,
            "domains": list(self.domains),
            "online": self.online,
            "account_detected": bool(self.username),
            "account": mask_username(self.username) if self.username else "",
            "client_ip_present": bool(self.client_ip),
        }


_PORTAL_PAGE_RE = re.compile(r"\bpage\s*:\s*['\"]([a-z0-9_-]+)['\"]", re.IGNORECASE)
_PORTAL_IP_RE = re.compile(r"\bip\s*:\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)
_PORTAL_REFRESH_RE = re.compile(
    r"<meta\b[^>]*http-equiv\s*=\s*['\"]?refresh['\"]?[^>]*"
    r"content\s*=\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)
_PORTAL_DOMAIN_RE = re.compile(
    r"(?:value\s*=\s*['\"]|['\"])(@[a-z0-9][a-z0-9_-]{0,63})(?:['\"])",
    re.IGNORECASE,
)


def _url_origin(value: str) -> tuple[str, str, int]:
    parsed = parse.urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise PortalError("Portal address is not an absolute HTTP or HTTPS URL")
    try:
        port = parsed.port
    except ValueError as exc:
        raise PortalError("Portal address contains an invalid port") from exc
    return (
        parsed.scheme.lower(),
        parsed.hostname.rstrip(".").lower(),
        port or (443 if parsed.scheme.lower() == "https" else 80),
    )


def require_same_origin(base_url: str, candidate_url: str) -> str:
    candidate = parse.urljoin(base_url, candidate_url)
    if _url_origin(candidate) != _url_origin(base_url):
        raise PortalError("Portal attempted a cross-origin redirect or authentication address")
    return candidate


class SameOriginRedirectHandler(request.HTTPRedirectHandler):
    """Reject cross-origin redirects before urllib sends the next request."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_url = require_same_origin(req.full_url, newurl)
        return super().redirect_request(req, fp, code, msg, headers, safe_url)


def _config_value(text: str, *names: str) -> str:
    for name in names:
        pattern = re.compile(
            rf"(?:['\"]?{re.escape(name)}['\"]?)\s*:\s*(['\"])(.*?)\1",
            re.IGNORECASE | re.DOTALL,
        )
        match = pattern.search(text)
        if match:
            return html.unescape(match.group(2).strip())
    return ""


def _portal_domains(text: str) -> tuple[str, ...]:
    found: list[str] = []
    for match in _PORTAL_DOMAIN_RE.finditer(text):
        domain = match.group(1).lower()
        if domain not in found:
            found.append(domain)
    for domain in SUPPORTED_DOMAINS:
        if domain not in found:
            found.append(domain)
    return tuple(found)


def _portal_auth_gateway(base_url: str, text: str) -> str:
    auth_value = _config_value(text, "AuthIP", "auth_ip")
    base = parse.urlparse(base_url)
    if not auth_value:
        candidate = f"{base.scheme}://{base.netloc}"
    elif auth_value.startswith(("http://", "https://", "//")):
        candidate = parse.urljoin(base_url, auth_value)
    else:
        candidate = f"{base.scheme}://{auth_value.strip('/')}"
    safe_url = require_same_origin(base_url, candidate)
    parsed = parse.urlparse(safe_url)
    return f"{parsed.scheme}://{parsed.netloc}"


def _valid_ip(value: Any) -> str:
    candidate = str(value or "").strip()
    if not candidate:
        return ""
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return ""
    return candidate


def _portal_refresh_url(text: str, base_url: str) -> str:
    if not base_url:
        return ""
    match = _PORTAL_REFRESH_RE.search(text)
    if not match:
        return ""
    content = html.unescape(match.group(1))
    target = ""
    for part in content.split(";", 1)[1:]:
        if part.strip().lower().startswith("url="):
            target = part.split("=", 1)[1].strip().strip("'\"")
            break
    if not target:
        return ""
    return require_same_origin(base_url, target)


def _portal_page_result(
    text: str, error_name: str, page: str, base_url: str = ""
) -> dict[str, Any]:
    result: dict[str, Any] = {"error": error_name, "portal_page": page}
    ip_match = _PORTAL_IP_RE.search(text)
    if ip_match:
        client_ip = _valid_ip(ip_match.group(1))
        if client_ip:
            result["client_ip"] = client_ip
    portal_url = _portal_refresh_url(text, base_url)
    if portal_url:
        result["portal_url"] = portal_url
    return result


def parse_portal_html(text: str, base_url: str = "") -> dict[str, Any] | None:
    """Classify the known UESTC portal pages returned after redirects."""
    lowered = text.lower()
    if "<html" not in lowered and "<!doctype" not in lowered:
        return None
    if "srun_portal_pc" in lowered:
        return _portal_page_result(text, "not_online_error", "login", base_url)

    page_match = _PORTAL_PAGE_RE.search(text)
    if page_match:
        page = page_match.group(1).lower()
        if page == "success":
            return _portal_page_result(text, "ok", page, base_url)
        if page in {"account", "login"}:
            return _portal_page_result(text, "not_online_error", page, base_url)

    if 'id="username"' in lowered and 'id="password"' in lowered:
        return _portal_page_result(text, "not_online_error", "login", base_url)
    return None


def detect_local_ip(gateway: str) -> str:
    """Resolve the local address selected for the configured gateway route."""
    parsed = parse.urlparse(gateway)
    if not parsed.hostname:
        return ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((parsed.hostname, port))
            return _valid_ip(sock.getsockname()[0])
    except (OSError, ValueError):
        return ""


def parse_jsonp(text: str, base_url: str = "") -> dict[str, Any]:
    value = text.strip()
    if not value:
        raise PortalError("Portal returned an empty response")
    if value.startswith("<"):
        portal_page = parse_portal_html(value, base_url)
        if portal_page is not None:
            return portal_page
        raise PortalError("Portal returned malformed JSONP")
    if value.startswith("{"):
        payload = value
    else:
        left = value.find("(")
        right = value.rfind(")")
        if left < 1 or right <= left:
            portal_page = parse_portal_html(value, base_url)
            if portal_page is not None:
                return portal_page
            raise PortalError("Portal returned malformed JSONP")
        payload = value[left + 1 : right]
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise PortalError("Portal returned invalid JSON") from exc
    if not isinstance(decoded, dict):
        raise PortalError("Portal response is not an object")
    return decoded


def custom_base64(value: str) -> str:
    if not value:
        return ""
    output: list[str] = []
    end = len(value) - len(value) % 3
    for index in range(0, end, 3):
        packed = (
            (ord(value[index]) << 16)
            | (ord(value[index + 1]) << 8)
            | ord(value[index + 2])
        )
        output.extend(
            (
                CUSTOM_BASE64_ALPHABET[packed >> 18],
                CUSTOM_BASE64_ALPHABET[(packed >> 12) & 63],
                CUSTOM_BASE64_ALPHABET[(packed >> 6) & 63],
                CUSTOM_BASE64_ALPHABET[packed & 63],
            )
        )
    remaining = len(value) - end
    if remaining == 1:
        packed = ord(value[end]) << 16
        output.append(CUSTOM_BASE64_ALPHABET[packed >> 18])
        output.append(CUSTOM_BASE64_ALPHABET[(packed >> 12) & 63])
        output.extend(("=", "="))
    elif remaining == 2:
        packed = (ord(value[end]) << 16) | (ord(value[end + 1]) << 8)
        output.append(CUSTOM_BASE64_ALPHABET[packed >> 18])
        output.append(CUSTOM_BASE64_ALPHABET[(packed >> 12) & 63])
        output.append(CUSTOM_BASE64_ALPHABET[(packed >> 6) & 63])
        output.append("=")
    return "".join(output)


def _sencode(message: str, include_length: bool) -> list[int]:
    values: list[int] = []
    for index in range(0, len(message), 4):
        chunk = 0
        for offset in range(4):
            if index + offset < len(message):
                chunk |= ord(message[index + offset]) << (offset * 8)
        values.append(chunk)
    if include_length:
        values.append(len(message))
    return values


def _lencode(values: list[int]) -> str:
    output: list[str] = []
    for value in values:
        output.extend(
            (
                chr(value & 0xFF),
                chr((value >> 8) & 0xFF),
                chr((value >> 16) & 0xFF),
                chr((value >> 24) & 0xFF),
            )
        )
    return "".join(output)


def xencode(message: str, key: str) -> str:
    if not message:
        return ""
    values = _sencode(message, True)
    key_values = _sencode(key, False)
    key_values.extend([0] * (4 - len(key_values)))
    last_index = len(values) - 1
    z_value = values[last_index]
    rounds = 6 + 52 // (last_index + 1)
    delta = 0x9E3779B9
    total = 0
    while rounds > 0:
        total = (total + delta) & 0xFFFFFFFF
        selector = (total >> 2) & 3
        for index in range(last_index):
            y_value = values[index + 1]
            mixed = ((z_value >> 5) ^ (y_value << 2))
            mixed += ((y_value >> 3) ^ (z_value << 4)) ^ (total ^ y_value)
            mixed += key_values[(index & 3) ^ selector] ^ z_value
            values[index] = (values[index] + mixed) & 0xFFFFFFFF
            z_value = values[index]
        y_value = values[0]
        mixed = ((z_value >> 5) ^ (y_value << 2))
        mixed += ((y_value >> 3) ^ (z_value << 4)) ^ (total ^ y_value)
        mixed += key_values[(last_index & 3) ^ selector] ^ z_value
        values[last_index] = (values[last_index] + mixed) & 0xFFFFFFFF
        z_value = values[last_index]
        rounds -= 1
    return _lencode(values)


def hmac_md5(password: str, token: str) -> str:
    return hmac.new(token.encode(), password.encode(), hashlib.md5).hexdigest()


def sha1_hex(value: str) -> str:
    return hashlib.sha1(value.encode()).hexdigest()


def build_login_parameters(
    username: str,
    password: str,
    client_ip: str,
    token: str,
    ac_id: str,
    callback: str,
) -> dict[str, str]:
    info = json.dumps(
        {
            "username": username,
            "password": password,
            "ip": client_ip,
            "acid": ac_id,
            "enc_ver": "srun_bx1",
        },
        ensure_ascii=True,
        separators=(",", ":"),
    )
    encrypted_info = "{SRBX1}" + custom_base64(xencode(info, token))
    digest = hmac_md5(password, token)
    checksum_source = "".join(
        (
            token,
            username,
            token,
            digest,
            token,
            ac_id,
            token,
            client_ip,
            token,
            "200",
            token,
            "1",
            token,
            encrypted_info,
        )
    )
    return {
        "callback": callback,
        "action": "login",
        "username": username,
        "password": "{MD5}" + digest,
        "ac_id": ac_id,
        "ip": client_ip,
        "chksum": sha1_hex(checksum_source),
        "info": encrypted_info,
        "n": "200",
        "type": "1",
        "os": "Windows 11",
        "name": "Windows",
        "double_stack": "0",
    }


class SrunClient:
    def __init__(self, config: AppConfig, opener: Any | None = None):
        self.config = config
        self.opener = opener or request.build_opener(
            request.ProxyHandler({}), SameOriginRedirectHandler()
        )

    @staticmethod
    def _callback() -> str:
        return f"local_{int(time.time() * 1000)}_{secrets.randbelow(1_000_000):06d}"

    def _request_text(self, url: str) -> tuple[str, str]:
        url = require_same_origin(self.config.gateway, url)
        req = request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with self.opener.open(req, timeout=self.config.request_timeout_seconds) as response:
                raw = response.read(MAX_PORTAL_RESPONSE_BYTES + 1)
                response_url = str(getattr(response, "geturl", lambda: url)() or url)
        except error.HTTPError as exc:
            raise PortalError(f"Portal HTTP error: {exc.code}") from exc
        except (error.URLError, TimeoutError, OSError) as exc:
            raise PortalError(f"Portal request failed: {type(exc).__name__}") from exc
        if len(raw) > MAX_PORTAL_RESPONSE_BYTES:
            raise PortalError("Portal response exceeded size limit")
        response_url = require_same_origin(url, response_url)
        return raw.decode("utf-8", errors="replace"), response_url

    def _request_json(
        self,
        endpoint: str,
        params: dict[str, str],
        follow_portal_page: bool = False,
    ) -> dict[str, Any]:
        url = f"{self.config.gateway}{endpoint}?{parse.urlencode(params)}"
        text, response_url = self._request_text(url)
        payload = parse_jsonp(text, response_url)
        portal_url = str(payload.get("portal_url", ""))
        if follow_portal_page and portal_url:
            text, follow_url = self._request_text(portal_url)
            payload = parse_jsonp(text, follow_url)
        return payload

    def discover(self) -> PortalDiscovery:
        """Read portal metadata without sending credentials or login requests."""
        root_url = self.config.gateway.rstrip("/") + "/"
        text, response_url = self._request_text(root_url)
        refresh_url = _portal_refresh_url(text, response_url)
        if refresh_url:
            text, response_url = self._request_text(refresh_url)

        auth_gateway = _portal_auth_gateway(response_url, text)
        ac_id = _config_value(text, "acid", "ac_id") or self.config.ac_id
        if not re.fullmatch(r"[0-9]{1,8}", ac_id):
            raise PortalError("Portal returned an invalid ac_id")

        status: dict[str, Any]
        try:
            status = self.status()
        except PortalError:
            status = parse_portal_html(text, response_url) or {
                "error": "not_online_error"
            }
        client_ip = status_client_ip(status) or _valid_ip(
            _config_value(text, "ip", "client_ip")
        )
        username = derive_username_from_status(status, self.config.domain)
        discovery = PortalDiscovery(
            gateway=f"{parse.urlparse(response_url).scheme}://{parse.urlparse(response_url).netloc}",
            auth_gateway=auth_gateway,
            ac_id=ac_id,
            domains=_portal_domains(text),
            online=status_is_online(status),
            username=username,
            client_ip=client_ip,
        )
        self.config = replace(
            self.config,
            gateway=discovery.auth_gateway,
            ac_id=discovery.ac_id,
            domain=(discovery.username.partition("@")[2] and "@" + discovery.username.partition("@")[2])
            or self.config.domain,
        )
        return discovery

    def normalize_username(self, username: str) -> str:
        value = username.strip()
        if not value:
            raise CredentialError("Username cannot be empty")
        if self.config.domain and "@" not in value:
            value += self.config.domain
        return value

    def status(self) -> dict[str, Any]:
        return self._request_json(
            "/cgi-bin/rad_user_info", {"callback": self._callback()}, True
        )

    def challenge(self, username: str, client_ip: str = "") -> dict[str, Any]:
        payload = self._request_json(
            "/cgi-bin/get_challenge",
            {
                "callback": self._callback(),
                "username": self.normalize_username(username),
                "ip": client_ip,
            },
        )
        if payload.get("error") not in (None, "ok") or not payload.get("challenge"):
            raise PortalError("Challenge endpoint rejected the request")
        if not (payload.get("client_ip") or payload.get("online_ip")):
            raise PortalError("Challenge response did not include client IP")
        return payload

    def login(
        self, username: str, password: str, client_ip: str = ""
    ) -> dict[str, Any]:
        full_username = self.normalize_username(username)
        challenge_ip = _valid_ip(client_ip) or detect_local_ip(self.config.gateway)
        challenge = self.challenge(full_username, challenge_ip)
        client_ip = str(challenge.get("client_ip") or challenge.get("online_ip"))
        token = str(challenge["challenge"])
        params = build_login_parameters(
            full_username,
            password,
            client_ip,
            token,
            self.config.ac_id,
            self._callback(),
        )
        response = self._request_json("/cgi-bin/srun_portal", params)
        error_name = str(response.get("error", "unknown"))
        result_name = str(response.get("res", ""))
        message = str(response.get("error_msg") or response.get("suc_msg") or "")
        for secret_value in (password, full_username, username):
            if secret_value:
                message = message.replace(secret_value, "<redacted>")
        return {
            "ok": error_name == "ok" or result_name == "ok",
            "error": error_name,
            "message": message[:240],
            "client_ip": client_ip,
        }


def status_is_online(payload: dict[str, Any]) -> bool:
    return payload.get("error") == "ok"


def status_client_ip(payload: dict[str, Any]) -> str:
    return _valid_ip(payload.get("online_ip") or payload.get("client_ip"))


def derive_username_from_status(
    payload: dict[str, Any], fallback_domain: str = ""
) -> str:
    """Return the current online username without exposing the full status."""
    if not status_is_online(payload):
        return ""
    username = str(payload.get("user_name") or "").strip()
    if not username:
        return ""
    if "@" in username:
        return username
    domain = str(payload.get("domain") or fallback_domain or "").strip()
    if domain and not domain.startswith("@"):
        domain = "@" + domain
    return username + domain


def mask_username(username: str) -> str:
    """Mask the account name while retaining enough detail for confirmation."""
    local_part, separator, domain = username.strip().partition("@")
    if len(local_part) <= 2:
        masked = "*" * max(1, len(local_part))
    elif len(local_part) <= 4:
        masked = local_part[0] + "*" * (len(local_part) - 2) + local_part[-1]
    else:
        masked = local_part[:2] + "*" * (len(local_part) - 4) + local_part[-2:]
    return masked + (separator + domain if separator else "")


def sanitize_status(payload: dict[str, Any], gateway: str) -> dict[str, Any]:
    online = status_is_online(payload)
    return {
        "online": online,
        "gateway": gateway,
        "portal_error": str(payload.get("error", "unknown")),
        "client_ip": status_client_ip(payload),
        "product": str(payload.get("products_name") or ""),
        "billing": str(payload.get("billing_name") or ""),
        "online_devices": str(payload.get("online_device_total") or ""),
    }


class _DataBlob(ctypes.Structure):
    _fields_ = (("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte)))


def _make_blob(data: bytes) -> tuple[_DataBlob, Any]:
    buffer = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(
        len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))
    )
    return blob, buffer


def _dpapi(data: bytes, protect: bool, local_machine: bool = False) -> bytes:
    if os.name != "nt":
        raise CredentialError("DPAPI is available only on Windows")
    crypt32 = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
    kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
    crypt32.CryptProtectData.argtypes = (
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    )
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = (
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    )
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = (ctypes.c_void_p,)
    kernel32.LocalFree.restype = ctypes.c_void_p

    input_blob, input_buffer = _make_blob(data)
    entropy_blob, entropy_buffer = _make_blob(DPAPI_ENTROPY)
    output_blob = _DataBlob()
    flags = 0x1 | (0x4 if protect and local_machine else 0)
    if protect:
        success = crypt32.CryptProtectData(
            ctypes.byref(input_blob),
            "AutoLoginUESTC-local",
            ctypes.byref(entropy_blob),
            None,
            None,
            flags,
            ctypes.byref(output_blob),
        )
    else:
        success = crypt32.CryptUnprotectData(
            ctypes.byref(input_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            flags,
            ctypes.byref(output_blob),
        )
    if not success:
        code = ctypes.get_last_error()
        raise CredentialError(f"Windows DPAPI operation failed: {code}")
    try:
        # Keep ctypes buffers referenced until the native call has completed.
        _ = input_buffer, entropy_buffer
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))


class CredentialStore:
    def __init__(self, path: Path):
        self.path = path

    def save(self, username: str, password: str, scope: str, *,
             network: str = "", additional_networks: tuple[str, ...] = ()) -> None:
        if scope not in {"user", "machine"}:
            raise CredentialError("Credential scope must be user or machine")
        if not username.strip() or not password:
            raise CredentialError("Username and password cannot be empty")
        if len(username) > 512 or len(password) > 4096:
            raise CredentialError("Credential fields exceed the supported size")
        record = {"version": 1, "username": username.strip(), "password": password}
        if network:
            record["network"] = network
        if additional_networks:
            if not network or any(not isinstance(n, str) or not n.strip() for n in additional_networks):
                raise CredentialError("Invalid Wi-Fi network list")
            record["additional_networks"] = list(dict.fromkeys(n for n in additional_networks if n != network))
        self.write_record(record, scope)

    def write_record(self, record: dict[str, Any], scope: str) -> None:
        if scope not in {"user", "machine"}:
            raise CredentialError("Credential scope must be user or machine")
        plaintext = json.dumps(
            record,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        protected = _dpapi(plaintext, protect=True, local_machine=scope == "machine")
        content = CREDENTIAL_MAGIC + (b"M" if scope == "machine" else b"U") + protected
        temp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp_path.write_bytes(content)
            os.replace(temp_path, self.path)
        except OSError as exc:
            raise CredentialError("Credential file could not be written") from exc
        finally:
            if temp_path.exists():
                temp_path.unlink()

    def _read_content(self) -> bytes:
        try:
            if not self.path.exists():
                return b""
            if self.path.stat().st_size > 1_048_576:
                raise CredentialError("Credential file exceeds the size limit")
            return self.path.read_bytes()
        except OSError as exc:
            raise CredentialError("Credential file could not be read") from exc

    def inspect(self) -> dict[str, Any]:
        content = self._read_content()
        if not content:
            return {"configured": False, "scope": ""}
        if len(content) < 6 or not content.startswith(CREDENTIAL_MAGIC):
            raise CredentialError("Credential file format is invalid")
        scope = {b"U": "user", b"M": "machine"}.get(content[4:5])
        if not scope:
            raise CredentialError("Credential scope marker is invalid")
        return {"configured": True, "scope": scope}

    def load(self) -> tuple[str, str]:
        username, password, networks = self.load_profile()
        if networks:
            raise CredentialError("Network-specific credentials require a bound client")
        return username, password

    def read_record(self) -> dict[str, Any]:
        content = self._read_content()
        if not content:
            raise CredentialError("Credentials are not configured")
        if len(content) < 6 or not content.startswith(CREDENTIAL_MAGIC):
            raise CredentialError("Credential file format is invalid")
        if content[4:5] not in {b"U", b"M"}:
            raise CredentialError("Credential scope marker is invalid")
        plaintext = _dpapi(content[5:], protect=False)
        try:
            payload = json.loads(plaintext.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CredentialError("Decrypted credential data is invalid") from exc
        if not isinstance(payload, dict):
            raise CredentialError("Invalid credential record")
        return payload

    def load_profile(self) -> tuple[str, str, tuple[str, ...]]:
        return self.parse_profile(self.read_record())

    @staticmethod
    def parse_profile(payload: dict[str, Any]) -> tuple[str, str, tuple[str, ...]]:
        if not isinstance(payload.get("network", ""), str):
            raise CredentialError("Credential profile is invalid")
        username = payload.get("username")
        password = payload.get("password")
        if payload.get("version") != 1:
            raise CredentialError("Credential version is unsupported")
        if not isinstance(username, str) or not isinstance(password, str):
            raise CredentialError("Credential fields are invalid")
        first = payload.get("network", "")
        others = payload.get("additional_networks", [])
        if (not isinstance(others, list) or (others and not first)
                or any(not isinstance(n, str) or not n.strip() for n in others)):
            raise CredentialError("Invalid Wi-Fi network list")
        return username, password, tuple(dict.fromkeys([first, *others])) if first else ()

    def delete(self) -> None:
        try:
            if self.path.exists():
                self.path.unlink()
        except OSError as exc:
            raise CredentialError("Credential file could not be deleted") from exc


def configure_logging(root: Path, verbose: bool) -> logging.Logger:
    log_dir = root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("uestc_autologin")
    logger.handlers.clear()
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = RotatingFileHandler(
        log_dir / "autologin.log",
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


def print_json(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _confirm_detected_username(prompt: str, input_fn: Any) -> bool:
    while True:
        answer = input_fn(prompt).strip().lower()
        if answer in {"", "y", "yes"}:
            return True
        if answer in {"n", "no"}:
            return False
        print("Please enter y or n.")


def run_setup(
    client: SrunClient,
    store: CredentialStore,
    scope: str,
    input_fn: Any = input,
    password_fn: Any = getpass.getpass,
) -> int:
    """Configure DPAPI credentials without sending login or logout requests."""
    detected_username = ""
    try:
        detected_username = derive_username_from_status(
            client.status(), client.config.domain
        )
    except PortalError as exc:
        print(f"Account detection unavailable: {exc}", file=sys.stderr)

    if detected_username:
        print(f"Detected current online account: {mask_username(detected_username)}")
        use_detected = _confirm_detected_username(
            "Use this account? [Y/n]: ", input_fn
        )
    else:
        print("No current online account was detected.")
        use_detected = False

    if use_detected:
        username = detected_username
    else:
        username = client.normalize_username(
            input_fn("UESTC username (operator suffix optional): ")
        )

    password = password_fn("UESTC password: ")
    confirmation = password_fn("Confirm password: ")
    if password != confirmation:
        raise CredentialError("Password confirmation does not match")

    store.save(username, password, scope)
    print_json(
        {
            "configured": True,
            "scope": scope,
            "account": mask_username(username),
            "action": "credentials stored; no login or logout request sent",
        }
    )
    return 0


def run_doctor(client: SrunClient, store: CredentialStore) -> int:
    checks: dict[str, Any] = {
        "platform": {
            "ok": os.name == "nt",
            "system": platform.system(),
            "python": platform.python_version(),
        },
        "credentials": store.inspect(),
    }
    try:
        status = client.status()
        checks["status_api"] = {
            "ok": True,
            "online": status_is_online(status),
            "portal_error": str(status.get("error", "unknown")),
        }
    except PortalError as exc:
        checks["status_api"] = {"ok": False, "error": str(exc)}
    try:
        challenge = client.challenge("probe")
        checks["challenge_api"] = {
            "ok": True,
            "client_ip_present": bool(
                challenge.get("client_ip") or challenge.get("online_ip")
            ),
            "server_version": str(challenge.get("srun_ver") or ""),
        }
    except PortalError as exc:
        checks["challenge_api"] = {"ok": False, "error": str(exc)}
    core_ok = all(
        bool(checks[name].get("ok"))
        for name in ("platform", "status_api", "challenge_api")
    )
    print_json(
        {
            "ok": core_ok,
            "version": APP_VERSION,
            "side_effects": "none; no login or logout request sent",
            "checks": checks,
        }
    )
    return 0 if core_ok else 2


def run_once(client: SrunClient, store: CredentialStore) -> int:
    status = client.status()
    if status_is_online(status):
        result = sanitize_status(status, client.config.gateway)
        result["action"] = "none; already online"
        print_json(result)
        return 0
    username, password = store.load()
    result = client.login(username, password, client_ip=status_client_ip(status))
    print_json(result)
    return 0 if result["ok"] else 3


def run_monitor(
    client: SrunClient,
    store: CredentialStore,
    logger: logging.Logger,
    state_callback: Any | None = None,
    sleep_fn: Any = time.sleep,
    max_cycles: int | None = None,
    should_stop: Any | None = None,
) -> int:
    retry = client.config.retry_initial_seconds
    last_client_ip = ""
    cycle_count = 0
    logger.info("Monitor started")
    if state_callback:
        state_callback(online=False, last_action="monitor_started", last_error="")
    while True:
        if should_stop and should_stop():
            return 0
        cycle_count += 1
        try:
            status = client.status()
            if status_is_online(status):
                last_client_ip = status_client_ip(status) or last_client_ip
                retry = client.config.retry_initial_seconds
                if state_callback:
                    state_callback(online=True, last_action="online", last_error="")
                if max_cycles is not None and cycle_count >= max_cycles:
                    return 0
                sleep_fn(client.config.check_interval_seconds)
                continue
            if should_stop and should_stop():
                return 0
            username, password = store.load()
            logger.warning("Portal reports offline; attempting login")
            if state_callback:
                state_callback(
                    online=False, last_action="login_attempt", last_error=""
                )
            result = client.login(
                username,
                password,
                client_ip=status_client_ip(status) or last_client_ip,
            )
            if result["ok"]:
                logger.info("Login accepted")
                if state_callback:
                    state_callback(
                        online=True, last_action="login_accepted", last_error=""
                    )
                retry = client.config.retry_initial_seconds
                if max_cycles is not None and cycle_count >= max_cycles:
                    return 0
                sleep_fn(5)
                continue
            logger.error("Login rejected; error=%s", result["error"])
            if state_callback:
                state_callback(
                    online=False,
                    last_action="login_rejected",
                    last_error="login_rejected",
                )
        except (PortalError, CredentialError) as exc:
            logger.error("Monitor cycle failed: %s", exc)
            if state_callback:
                error_code = (
                    "credentials_unavailable"
                    if isinstance(exc, CredentialError)
                    else "portal_unavailable"
                )
                state_callback(
                    online=False,
                    last_action="cycle_failed",
                    last_error=error_code,
                )
        if max_cycles is not None and cycle_count >= max_cycles:
            return 0
        logger.info("Retrying in %.0f seconds", retry)
        sleep_fn(retry)
        retry = min(retry * 2, client.config.retry_max_seconds)


def run_recovery_test(
    client: SrunClient,
    store: CredentialStore,
    logger: logging.Logger,
    timeout_seconds: int = 180,
    poll_seconds: int = 10,
    input_fn: Any = input,
    sleep_fn: Any = time.sleep,
    monotonic_fn: Any = time.monotonic,
) -> int:
    """Run a bounded, user-confirmed re-login test without logging out."""
    if not 30 <= timeout_seconds <= 900:
        raise ConfigError("test timeout must be between 30 and 900 seconds")
    if not 5 <= poll_seconds <= 60:
        raise ConfigError("test poll interval must be between 5 and 60 seconds")
    if poll_seconds >= timeout_seconds:
        raise ConfigError("test poll interval must be shorter than timeout")

    metadata = store.inspect()
    if not metadata["configured"]:
        raise CredentialError("Configure credentials before running the recovery test")

    baseline = client.status()
    if not status_is_online(baseline):
        raise PortalError("Start the recovery test while the portal reports online")

    # Decrypt before the user disconnects the portal session, so a bad DPAPI
    # file is caught while manual browser recovery is still available.
    username, password = store.load()
    print(
        "Recovery test ready. Do not unplug the cable. The Windows network "
        "connection may be temporarily disconnected, but it must recover "
        "before the timeout."
    )
    print(
        "Use another window to disconnect the UESTC authentication session "
        "after the timed window starts."
    )
    answer = input_fn(
        "Arm the test and allow at most one login request after offline is observed? "
        "[y/N]: "
    ).strip().lower()
    if answer not in {"y", "yes"}:
        print_json(
            {
                "ok": False,
                "mode": "test-recovery",
                "phase": "cancelled",
                "login_attempted": False,
                "action": "cancelled; no login request sent",
            }
        )
        return 4

    start = monotonic_fn()
    deadline = start + timeout_seconds
    offline_seen = False
    login_attempted = False

    logger.info(
        "Recovery test started; timeout=%ss poll=%ss", timeout_seconds, poll_seconds
    )
    while monotonic_fn() < deadline:
        try:
            status = client.status()
        except PortalError as exc:
            logger.warning("Status unavailable during recovery test: %s", exc)
            sleep_fn(poll_seconds)
            continue

        if not offline_seen:
            if status_is_online(status):
                sleep_fn(poll_seconds)
                continue

            offline_seen = True
            logger.warning("Portal reports offline; attempting the armed login")
            print("Portal reports offline. Sending the one armed login request.")
            login_attempted = True
            try:
                result = client.login(
                    username,
                    password,
                    client_ip=status_client_ip(status) or status_client_ip(baseline),
                )
            except (PortalError, CredentialError) as exc:
                logger.error("Recovery login failed: %s", exc)
                print_json(
                    {
                        "ok": False,
                        "mode": "test-recovery",
                        "phase": "login_error",
                        "login_attempted": True,
                        "error": str(exc),
                        "action": "one login request attempted; no logout or adapter change",
                    }
                )
                return 3
            if not result["ok"]:
                logger.error("Recovery login rejected; error=%s", result["error"])
                print_json(
                    {
                        "ok": False,
                        "mode": "test-recovery",
                        "phase": "login_rejected",
                        "login_attempted": True,
                        "error": result["error"],
                        "action": "one login request attempted; no logout or adapter change",
                    }
                )
                return 3
            logger.info("Recovery login accepted; waiting for online confirmation")
        elif status_is_online(status):
            elapsed = round(max(0.0, monotonic_fn() - start), 1)
            logger.info("Recovery test confirmed online after %.1f seconds", elapsed)
            print_json(
                {
                    "ok": True,
                    "mode": "test-recovery",
                    "phase": "online_confirmed",
                    "login_attempted": True,
                    "elapsed_seconds": elapsed,
                    "action": "one login request sent; no logout or adapter change",
                }
            )
            return 0
        sleep_fn(poll_seconds)

    phase = "waiting_for_offline" if not offline_seen else "online_confirmation_timeout"
    action = (
        "no login request sent"
        if not login_attempted
        else "one login request attempted; no logout or adapter change"
    )
    print_json(
        {
            "ok": False,
            "mode": "test-recovery",
            "phase": phase,
            "login_attempted": login_attempted,
            "timeout_seconds": timeout_seconds,
            "action": f"timed out; {action}",
        }
    )
    return 4


def main(argv: list[str] | None = None) -> int:
    """Compatibility entrypoint retained for existing scripts and users."""
    from autologinuestc_cli import main as cli_main

    return cli_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
