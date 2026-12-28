"""Protected Windows startup support for AutoLoginUESTC.

This module contains no logout, adapter, routing, remote-control, or Windows
sign-in operations. Mutating task and ACL functions require explicit callers.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time
from typing import Any
import zipfile

from uestc_autologin import (
    APP_VERSION,
    AppConfig,
    AppError,
    ConfigError,
    CredentialError,
    CredentialStore,
    PortalError,
    SrunClient,
    status_client_ip,
    status_is_online,
)


APP_NAME = "AutoLoginUESTC"
TASK_PATH = "\\AutoLoginUESTC\\"
TASK_NAME = "Monitor"
TASK_FULL_NAME = f"{TASK_PATH}{TASK_NAME}"
MUTEX_NAME = "Global\\AutoLoginUESTC-Monitor"
STATE_SCHEMA_VERSION = 1
SYSTEM_SID = "S-1-5-18"
ADMINISTRATORS_SID = "S-1-5-32-544"

STATE_KEYS = (
    "schema_version",
    "app_version",
    "last_started_at",
    "last_checked_at",
    "online",
    "last_action",
    "last_error",
    "context",
)
ALLOWED_ACTIONS = {
    "",
    "other_network",
    "switching",
    "no_internet",
    "internet_only",
    "waiting_for_link",
    "monitor_started",
    "online",
    "login_attempt",
    "login_accepted",
    "login_rejected",
    "cycle_failed",
    "self_test_ok",
    "self_test_failed",
}
ALLOWED_ERROR_CODES = {
    "",
    "configuration_error",
    "credentials_unavailable",
    "login_rejected",
    "not_system",
    "portal_unavailable",
    "task_invalid",
    "unexpected_error",
}
TIMESTAMP_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
)


class StartupError(AppError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def _known_folder(csidl: int, fallback: str) -> Path:
    if os.name != "nt":
        return Path(fallback)
    buffer = ctypes.create_unicode_buffer(32768)
    shell32 = ctypes.WinDLL("Shell32.dll", use_last_error=True)
    shell32.SHGetFolderPathW.argtypes = (
        wintypes.HWND,
        ctypes.c_int,
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
    )
    shell32.SHGetFolderPathW.restype = ctypes.c_long
    if shell32.SHGetFolderPathW(None, csidl, None, 0, buffer) != 0:
        raise StartupError("Windows protected folder lookup failed")
    return Path(buffer.value)


def default_data_root() -> Path:
    return _known_folder(0x0023, r"C:\ProgramData") / APP_NAME


def default_install_root() -> Path:
    return _known_folder(0x0026, r"C:\Program Files") / APP_NAME


def bundled_root() -> Path:
    frozen_root = getattr(sys, "_MEIPASS", "")
    return Path(frozen_root) if frozen_root else Path(__file__).resolve().parent


def bundled_config_path() -> Path:
    return bundled_root() / "config.json"


def installed_cli_path() -> Path:
    if getattr(sys, "frozen", False):
        return absolute_path(Path(sys.executable)).with_name("AutoLoginUESTC-CLI.exe")
    return default_install_root() / "AutoLoginUESTC-CLI.exe"


def absolute_path(path: Path) -> Path:
    """Normalize a path without following junctions or symbolic links."""
    return Path(os.path.abspath(os.fspath(path)))


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _is_reparse_point(path: Path) -> bool:
    try:
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise StartupError("Protected path metadata could not be read") from exc
    return bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _contains_reparse_point(path: Path) -> bool:
    if _is_reparse_point(path):
        return True
    if not path.exists():
        return False
    pending = [path]
    while pending:
        current = pending.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as exc:
            raise StartupError("Protected directory could not be inspected") from exc
        for entry in entries:
            try:
                attributes = getattr(
                    entry.stat(follow_symlinks=False), "st_file_attributes", 0
                )
            except OSError as exc:
                raise StartupError("Protected path metadata could not be read") from exc
            if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return True
            if entry.is_dir(follow_symlinks=False):
                pending.append(Path(entry.path))
    return False


def validate_protected_paths(
    executable: Path, config_path: Path, data_root: Path | None = None
) -> None:
    install_root = absolute_path(default_install_root())
    expected_data_root = absolute_path(data_root or default_data_root())
    executable = absolute_path(executable)
    config_path = absolute_path(config_path)
    if _is_reparse_point(install_root):
        raise StartupError("Installed task directory must not be a reparse point")
    if not _is_relative_to(executable, install_root):
        raise StartupError("Task executable must be installed under Program Files")
    if executable.name.casefold() != "autologinuestc-cli.exe":
        raise StartupError("Task executable name is invalid")
    if not executable.is_file():
        raise StartupError("Installed CLI executable was not found")
    current = executable
    while current != install_root:
        if _is_reparse_point(current):
            raise StartupError("Installed task path must not contain symbolic links")
        current = current.parent
    if os.path.normcase(str(config_path.parent)) != os.path.normcase(
        str(expected_data_root)
    ):
        raise StartupError("Task config must be stored under ProgramData")
    if _is_reparse_point(config_path) or _is_reparse_point(expected_data_root):
        raise StartupError("Protected data paths must not be symbolic links")


def is_administrator() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


class _SidAndAttributes(ctypes.Structure):
    _fields_ = (("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD))


class _TokenUser(ctypes.Structure):
    _fields_ = (("User", _SidAndAttributes),)


def current_user_sid() -> str:
    if os.name != "nt":
        return ""
    advapi32 = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
    advapi32.OpenProcessToken.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    )
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = (
        wintypes.HANDLE,
        ctypes.c_uint,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    )
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = (
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    )
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = (ctypes.c_void_p,)
    kernel32.LocalFree.restype = ctypes.c_void_p
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)
    ):
        return ""
    try:
        required = wintypes.DWORD()
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(required))
        if not required.value:
            return ""
        buffer = ctypes.create_string_buffer(required.value)
        if not advapi32.GetTokenInformation(
            token, 1, buffer, required.value, ctypes.byref(required)
        ):
            return ""
        token_user = ctypes.cast(buffer, ctypes.POINTER(_TokenUser)).contents
        sid_text = wintypes.LPWSTR()
        if not advapi32.ConvertSidToStringSidW(
            token_user.User.Sid, ctypes.byref(sid_text)
        ):
            return ""
        try:
            return sid_text.value or ""
        finally:
            kernel32.LocalFree(ctypes.cast(sid_text, ctypes.c_void_p))
    finally:
        kernel32.CloseHandle(token)


def is_system_account() -> bool:
    return current_user_sid().upper() == SYSTEM_SID


def error_code_for(exception: BaseException) -> str:
    if isinstance(exception, ConfigError):
        return "configuration_error"
    if isinstance(exception, CredentialError):
        return "credentials_unavailable"
    if isinstance(exception, PortalError):
        return "portal_unavailable"
    if isinstance(exception, StartupError):
        return "task_invalid"
    return "unexpected_error"


class StateStore:
    def __init__(self, path: Path):
        self.path = path

    @staticmethod
    def empty() -> dict[str, Any]:
        return {
            "schema_version": STATE_SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "last_started_at": "",
            "last_checked_at": "",
            "online": False,
            "last_action": "",
            "last_error": "",
            "context": "system" if is_system_account() else "user",
        }

    @staticmethod
    def sanitize(value: dict[str, Any]) -> dict[str, Any]:
        clean = StateStore.empty()
        started = str(value.get("last_started_at") or "")
        checked = str(value.get("last_checked_at") or "")
        clean["last_started_at"] = started if TIMESTAMP_RE.fullmatch(started) else ""
        clean["last_checked_at"] = checked if TIMESTAMP_RE.fullmatch(checked) else ""
        clean["online"] = bool(value.get("online", False))
        action = str(value.get("last_action") or "")
        clean["last_action"] = action if action in ALLOWED_ACTIONS else "cycle_failed"
        error_code = str(value.get("last_error") or "")
        clean["last_error"] = (
            error_code if error_code in ALLOWED_ERROR_CODES else "unexpected_error"
        )
        clean["context"] = "system" if value.get("context") == "system" else "user"
        return {key: clean[key] for key in STATE_KEYS}

    def read(self) -> dict[str, Any]:
        if not self.path.exists():
            return self.empty()
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return self.empty()
        return self.sanitize(payload if isinstance(payload, dict) else {})

    def write(self, value: dict[str, Any]) -> dict[str, Any]:
        clean = self.sanitize(value)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_name(
            f".{self.path.name}.{secrets.token_hex(6)}.tmp"
        )
        try:
            with temp_path.open("w", encoding="utf-8", newline="\n") as stream:
                json.dump(clean, stream, ensure_ascii=True, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.path)
        finally:
            if temp_path.exists():
                temp_path.unlink()
        return clean

    def update(self, *, online: bool, last_action: str, last_error: str) -> None:
        state = self.read()
        now = utc_now()
        if last_action == "monitor_started" or not state["last_started_at"]:
            state["last_started_at"] = now
        state.update(
            {
                "last_checked_at": now,
                "online": bool(online),
                "last_action": last_action,
                "last_error": last_error,
                "context": "system" if is_system_account() else "user",
            }
        )
        self.write(state)


class GlobalMutex:
    def __init__(self, name: str = MUTEX_NAME):
        self.name = name
        self.handle: int | None = None

    def acquire(self) -> bool:
        if os.name != "nt":
            raise StartupError("Global monitor mutex is available only on Windows")
        kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
        kernel32.CreateMutexW.argtypes = (
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        )
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            raise StartupError("Unable to create the global monitor mutex")
        if ctypes.get_last_error() == 183:
            kernel32.CloseHandle(handle)
            return False
        self.handle = handle
        return True

    def release(self) -> None:
        if self.handle:
            kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            kernel32.CloseHandle.restype = wintypes.BOOL
            kernel32.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self) -> "GlobalMutex":
        if not self.acquire():
            raise StartupError("Another monitor process is already running")
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.release()
        return False


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _task_folder_script() -> str:
    return """
$scheduler = New-Object -ComObject 'Schedule.Service'
$scheduler.Connect()
$rootFolder = $scheduler.GetFolder('\\')
try { $null = $scheduler.GetFolder('\\AutoLoginUESTC') }
catch { $null = $rootFolder.CreateFolder('AutoLoginUESTC') }
""".strip()


def build_task_install_script(executable: Path, config_path: Path) -> str:
    arguments = f'--config "{config_path}" monitor --system'
    return f"""
$ErrorActionPreference = 'Stop'
{_task_folder_script()}
$taskPath = {_ps_quote(TASK_PATH)}
$taskName = {_ps_quote(TASK_NAME)}
$existing = Get-ScheduledTask -TaskPath $taskPath -TaskName $taskName -ErrorAction SilentlyContinue
if ($null -ne $existing) {{
  Stop-ScheduledTask -TaskPath $taskPath -TaskName $taskName -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskPath $taskPath -TaskName $taskName -Confirm:$false
}}
$action = New-ScheduledTaskAction -Execute {_ps_quote(str(executable))} -Argument {_ps_quote(arguments)}
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = 'PT30S'
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskPath $taskPath -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Restore UESTC portal authentication after Windows starts.' -Force | Out-Null
""".strip()


def build_task_remove_script(task_name: str = TASK_NAME) -> str:
    return f"""
$ErrorActionPreference = 'Stop'
$taskPath = {_ps_quote(TASK_PATH)}
$taskName = {_ps_quote(task_name)}
$task = @(Get-ScheduledTask -ErrorAction Stop | Where-Object {{
  $_.TaskPath -eq $taskPath -and $_.TaskName -eq $taskName
}}) | Select-Object -First 1
if ($null -ne $task) {{
  $task | Stop-ScheduledTask -ErrorAction SilentlyContinue
  $task | Unregister-ScheduledTask -Confirm:$false -ErrorAction Stop
}}
$remaining = @(Get-ScheduledTask -ErrorAction Stop | Where-Object {{ $_.TaskPath -eq $taskPath }})
if ($remaining.Count -eq 0) {{
  try {{
    $scheduler = New-Object -ComObject 'Schedule.Service'
    $scheduler.Connect()
    $rootFolder = $scheduler.GetFolder('\\')
    $rootFolder.DeleteFolder('AutoLoginUESTC', 0)
  }} catch {{ }}
}}
exit 0
""".strip()


def build_task_status_script() -> str:
    return f"""
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskPath {_ps_quote(TASK_PATH)} -TaskName {_ps_quote(TASK_NAME)} -ErrorAction SilentlyContinue
if ($null -eq $task) {{
  [ordered]@{{ exists = $false }} | ConvertTo-Json -Compress
  exit 0
}}
$info = Get-ScheduledTaskInfo -TaskPath {_ps_quote(TASK_PATH)} -TaskName {_ps_quote(TASK_NAME)}
$actions = @($task.Actions)
$triggers = @($task.Triggers)
$action = $actions[0]
$trigger = $triggers[0]
[ordered]@{{
  exists = $true
  state = [string]$task.State
  action_count = [int]$actions.Count
  trigger_count = [int]$triggers.Count
  user_id = [string]$task.Principal.UserId
  logon_type = [string]$task.Principal.LogonType
  run_level = [string]$task.Principal.RunLevel
  execute = [string]$action.Execute
  arguments = [string]$action.Arguments
  trigger_type = [string]$trigger.CimClass.CimClassName
  delay = [string]$trigger.Delay
  multiple_instances = [string]$task.Settings.MultipleInstances
  execution_time_limit = [string]$task.Settings.ExecutionTimeLimit
  restart_count = [int]$task.Settings.RestartCount
  restart_interval = [string]$task.Settings.RestartInterval
  start_when_available = [bool]$task.Settings.StartWhenAvailable
  network_required = [bool]$task.Settings.RunOnlyIfNetworkAvailable
  allow_battery = -not [bool]$task.Settings.DisallowStartIfOnBatteries
  keep_on_battery = -not [bool]$task.Settings.StopIfGoingOnBatteries
  last_result = [int64]$info.LastTaskResult
}} | ConvertTo-Json -Compress
""".strip()


def _powershell_path() -> Path:
    if os.name != "nt":
        return Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    buffer = ctypes.create_unicode_buffer(32768)
    kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
    kernel32.GetWindowsDirectoryW.argtypes = (wintypes.LPWSTR, wintypes.UINT)
    kernel32.GetWindowsDirectoryW.restype = wintypes.UINT
    length = kernel32.GetWindowsDirectoryW(buffer, len(buffer))
    if not length or length >= len(buffer):
        raise StartupError("Windows directory lookup failed")
    return Path(buffer.value) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def run_powershell(script: str, timeout_seconds: int = 60) -> str:
    if os.name != "nt":
        raise StartupError("Windows PowerShell is required")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        completed = subprocess.run(
            [
                str(_powershell_path()),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded,
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StartupError("Windows PowerShell task operation failed") from exc
    if completed.returncode != 0:
        raise StartupError("Windows PowerShell task operation was rejected")
    return completed.stdout.strip()


def protect_data_directory(path: Path) -> None:
    if not is_administrator():
        raise StartupError("Administrator privileges are required")
    expected = absolute_path(default_data_root())
    path = absolute_path(path)
    if os.path.normcase(str(path)) != os.path.normcase(
        str(expected)
    ) or _contains_reparse_point(path):
        raise StartupError("Refusing to protect an unexpected data directory")
    path.mkdir(parents=True, exist_ok=True)
    script = f"""
$ErrorActionPreference = 'Stop'
$root = {_ps_quote(str(path))}
$system = New-Object System.Security.Principal.SecurityIdentifier({_ps_quote(SYSTEM_SID)})
$admins = New-Object System.Security.Principal.SecurityIdentifier({_ps_quote(ADMINISTRATORS_SID)})
function Set-PrivateAcl([string]$itemPath, [bool]$isDirectory) {{
  if ($isDirectory) {{ $acl = New-Object System.Security.AccessControl.DirectorySecurity }}
  else {{ $acl = New-Object System.Security.AccessControl.FileSecurity }}
  $acl.SetAccessRuleProtection($true, $false)
  if ($isDirectory) {{
    $inherit = [System.Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
  }} else {{ $inherit = [System.Security.AccessControl.InheritanceFlags]::None }}
  $propagation = [System.Security.AccessControl.PropagationFlags]::None
  $type = [System.Security.AccessControl.AccessControlType]::Allow
  $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($system, 'FullControl', $inherit, $propagation, $type)))
  $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($admins, 'FullControl', $inherit, $propagation, $type)))
  Set-Acl -LiteralPath $itemPath -AclObject $acl
}}
Set-PrivateAcl $root $true
Get-ChildItem -LiteralPath $root -Force -Recurse | ForEach-Object {{ Set-PrivateAcl $_.FullName $_.PSIsContainer }}
""".strip()
    run_powershell(script)


def task_status() -> dict[str, Any]:
    try:
        raw = run_powershell(build_task_status_script())
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StartupError("Scheduled task status was not valid JSON") from exc
    if not isinstance(payload, dict):
        raise StartupError("Scheduled task status was not an object")
    return payload


def validate_task_status(
    status: dict[str, Any], executable: Path, config_path: Path
) -> dict[str, Any]:
    expected_arguments = f'--config "{config_path}" monitor --system'
    issues: list[str] = []
    expected = {
        "action_count": {1},
        "trigger_count": {1},
        "user_id": {"SYSTEM", SYSTEM_SID},
        "logon_type": {"ServiceAccount"},
        "run_level": {"Highest"},
        "trigger_type": {"MSFT_TaskBootTrigger"},
        "delay": {"PT30S"},
        "multiple_instances": {"IgnoreNew"},
        "execution_time_limit": {"PT0S", "P0D"},
        "restart_count": {3},
        "restart_interval": {"PT1M"},
        "start_when_available": {True},
        "network_required": {False},
        "allow_battery": {True},
        "keep_on_battery": {True},
    }
    if not status.get("exists"):
        issues.append("task_missing")
    else:
        for field, allowed in expected.items():
            if status.get(field) not in allowed:
                issues.append(f"invalid_{field}")
        action_path = absolute_path(Path(str(status.get("execute") or "")))
        if os.path.normcase(str(action_path)) != os.path.normcase(
            str(absolute_path(executable))
        ):
            issues.append("invalid_action_path")
        if str(status.get("arguments") or "") != expected_arguments:
            issues.append("invalid_action_arguments")
    result = dict(status)
    result["valid"] = not issues
    result["issues"] = issues
    return result


def install_monitor_task(executable: Path, config_path: Path) -> dict[str, Any]:
    if not is_administrator():
        raise StartupError("Administrator privileges are required")
    validate_protected_paths(executable, config_path)
    config = AppConfig.load(config_path)
    metadata = CredentialStore(config_path.parent / config.credential_file).inspect()
    if metadata != {"configured": True, "scope": "machine"}:
        raise CredentialError("Machine-scope credentials are required")
    protect_data_directory(config_path.parent)
    run_powershell(build_task_install_script(executable, config_path))
    return validate_task_status(task_status(), executable, config_path)


def remove_monitor_task() -> None:
    if not is_administrator():
        raise StartupError("Administrator privileges are required")
    run_powershell(build_task_remove_script())


def _safe_self_test_result(
    *,
    ok: bool,
    system_identity: bool,
    credential_scope: str = "",
    credential_decrypt: bool = False,
    status_checked: bool = False,
    online: bool = False,
    challenge_checked: bool = False,
    error_code: str = "",
) -> dict[str, Any]:
    return {
        "ok": bool(ok),
        "system_identity": bool(system_identity),
        "credential_scope": credential_scope if credential_scope in {"", "machine"} else "",
        "credential_decrypt": bool(credential_decrypt),
        "status_checked": bool(status_checked),
        "online": bool(online),
        "challenge_checked": bool(challenge_checked),
        "error_code": error_code if error_code in ALLOWED_ERROR_CODES else "unexpected_error",
        "side_effects": "none; status and challenge only",
    }


def run_self_test_worker(
    config_path: Path,
    state_path: Path,
    output_path: Path | None = None,
    *,
    require_system: bool = True,
) -> tuple[int, dict[str, Any]]:
    system_identity = is_system_account()
    state_store = StateStore(state_path)
    if require_system and not system_identity:
        result = _safe_self_test_result(
            ok=False, system_identity=False, error_code="not_system"
        )
        state_store.update(
            online=False, last_action="self_test_failed", last_error="not_system"
        )
        if output_path:
            _write_safe_json(output_path, result)
        return 2, result

    credential_scope = ""
    credential_decrypt = False
    status_checked = False
    online = False
    challenge_checked = False
    try:
        config = AppConfig.load(config_path)
        store = CredentialStore(config_path.parent / config.credential_file)
        metadata = store.inspect()
        credential_scope = str(metadata.get("scope") or "")
        if metadata != {"configured": True, "scope": "machine"}:
            raise CredentialError("Machine-scope credentials are required")
        username, _password = store.load()
        credential_decrypt = True
        client = SrunClient(config)
        status = client.status()
        status_checked = True
        online = status_is_online(status)
        client.challenge(username, status_client_ip(status))
        challenge_checked = True
        result = _safe_self_test_result(
            ok=True,
            system_identity=system_identity,
            credential_scope=credential_scope,
            credential_decrypt=True,
            status_checked=True,
            online=online,
            challenge_checked=True,
        )
        state_store.update(online=online, last_action="self_test_ok", last_error="")
        code = 0
    except (ConfigError, CredentialError, PortalError, StartupError) as exc:
        error_code = error_code_for(exc)
        result = _safe_self_test_result(
            ok=False,
            system_identity=system_identity,
            credential_scope=credential_scope,
            credential_decrypt=credential_decrypt,
            status_checked=status_checked,
            online=online,
            challenge_checked=challenge_checked,
            error_code=error_code,
        )
        state_store.update(
            online=online,
            last_action="self_test_failed",
            last_error=error_code,
        )
        code = 2
    if output_path:
        _write_safe_json(output_path, result)
    return code, result


def _write_safe_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=True, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temp_path, path)


def build_self_test_task_script(
    executable: Path, config_path: Path, state_path: Path, output_path: Path, task_name: str
) -> str:
    arguments = (
        f'--config "{config_path}" startup self-test --worker '
        f'--state "{state_path}" --output "{output_path}"'
    )
    return f"""
$ErrorActionPreference = 'Stop'
{_task_folder_script()}
$action = New-ScheduledTaskAction -Execute {_ps_quote(str(executable))} -Argument {_ps_quote(arguments)}
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1)
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskPath {_ps_quote(TASK_PATH)} -TaskName {_ps_quote(task_name)} -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskPath {_ps_quote(TASK_PATH)} -TaskName {_ps_quote(task_name)}
""".strip()


def run_system_self_test(
    executable: Path, config_path: Path, timeout_seconds: int = 45
) -> tuple[int, dict[str, Any]]:
    if is_system_account():
        return run_self_test_worker(
            config_path, config_path.parent / "state.json", require_system=True
        )
    if not is_administrator():
        raise StartupError("Administrator privileges are required")
    validate_protected_paths(executable, config_path)
    protect_data_directory(config_path.parent)
    task_name = f"SelfTest-{os.getpid()}-{secrets.token_hex(3)}"
    output_path = config_path.parent / f".{task_name}.json"
    state_path = config_path.parent / "state.json"
    try:
        run_powershell(
            build_self_test_task_script(
                executable, config_path, state_path, output_path, task_name
            )
        )
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline and not output_path.exists():
            time.sleep(0.25)
        if not output_path.exists():
            raise StartupError("SYSTEM self-test did not complete before timeout")
        try:
            payload = json.loads(output_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StartupError("SYSTEM self-test result was invalid") from exc
        if not isinstance(payload, dict):
            raise StartupError("SYSTEM self-test result was invalid")
        safe = _safe_self_test_result(
            ok=bool(payload.get("ok")),
            system_identity=bool(payload.get("system_identity")),
            credential_scope=str(payload.get("credential_scope") or ""),
            credential_decrypt=bool(payload.get("credential_decrypt")),
            status_checked=bool(payload.get("status_checked")),
            online=bool(payload.get("online")),
            challenge_checked=bool(payload.get("challenge_checked")),
            error_code=str(payload.get("error_code") or ""),
        )
        return (0 if safe["ok"] else 2), safe
    finally:
        try:
            run_powershell(build_task_remove_script(task_name))
        finally:
            if output_path.exists():
                output_path.unlink()


def cleanup_data(data_root: Path, keep_credentials: bool) -> None:
    expected = absolute_path(default_data_root())
    data_root = absolute_path(data_root)
    if os.path.normcase(str(data_root)) != os.path.normcase(
        str(expected)
    ) or _is_reparse_point(data_root):
        raise StartupError("Refusing to delete an unexpected data directory")
    if not data_root.exists():
        return
    if keep_credentials:
        keep = {"config.json", "credentials.dpapi", "wifi.dpapi"}
        try:
            keep.add(AppConfig.load(data_root / "config.json").credential_file)
        except ConfigError:
            pass
        for child in data_root.iterdir():
            if child.name in keep:
                continue
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
        return
    shutil.rmtree(data_root)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _installed_hashes(install_root: Path) -> list[dict[str, str]]:
    if not install_root.exists():
        return []
    results: list[dict[str, str]] = []
    for path in sorted(
        p for p in install_root.rglob("*") if p.is_file() and not _is_reparse_point(p)
    ):
        results.append(
            {
                "file": path.relative_to(install_root).as_posix(),
                "sha256": _hash_file(path),
            }
        )
    return results


def _safe_task_report(status: dict[str, Any]) -> dict[str, Any]:
    raw_state = str(status.get("state") or "")
    raw_principal = str(status.get("user_id") or "")
    raw_logon = str(status.get("logon_type") or "")
    raw_run_level = str(status.get("run_level") or "")
    return {
        "exists": bool(status.get("exists")),
        "valid": bool(status.get("valid")),
        "state": raw_state if raw_state in {"Ready", "Running", "Disabled", "Queued"} else "Unknown",
        "action_count": int(status.get("action_count") or 0),
        "trigger_count": int(status.get("trigger_count") or 0),
        "principal": "SYSTEM" if raw_principal.upper() in {"SYSTEM", SYSTEM_SID} else "invalid",
        "logon_type": raw_logon if raw_logon == "ServiceAccount" else "invalid",
        "run_level": raw_run_level if raw_run_level == "Highest" else "invalid",
        "trigger_delay": str(status.get("delay") or ""),
        "restart_count": int(status.get("restart_count") or 0),
        "restart_interval": str(status.get("restart_interval") or ""),
        "network_required": bool(status.get("network_required")),
        "issues": [str(item) for item in status.get("issues", [])],
    }


def public_task_status(
    status: dict[str, Any], executable: Path, config_path: Path
) -> dict[str, Any]:
    return _safe_task_report(validate_task_status(status, executable, config_path))


def build_acl_status_script(path: Path) -> str:
    return f"""
$ErrorActionPreference = 'Stop'
$path = {_ps_quote(str(path))}
if (-not (Test-Path -LiteralPath $path -PathType Container)) {{
  [ordered]@{{ exists = $false; valid = $false }} | ConvertTo-Json -Compress
  exit 0
}}
$acl = Get-Acl -LiteralPath $path
$systemFull = $false
$adminsFull = $false
$unexpectedAllow = 0
foreach ($rule in $acl.Access) {{
  try {{ $sid = $rule.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value }}
  catch {{ $sid = '' }}
  if ($rule.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Allow) {{
    $full = (($rule.FileSystemRights -band [System.Security.AccessControl.FileSystemRights]::FullControl) -eq [System.Security.AccessControl.FileSystemRights]::FullControl)
    if (($sid -eq {_ps_quote(SYSTEM_SID)}) -and $full) {{ $systemFull = $true }}
    elseif (($sid -eq {_ps_quote(ADMINISTRATORS_SID)}) -and $full) {{ $adminsFull = $true }}
    else {{ $unexpectedAllow++ }}
  }}
}}
$valid = [bool]$acl.AreAccessRulesProtected -and $systemFull -and $adminsFull -and ($unexpectedAllow -eq 0)
[ordered]@{{
  exists = $true
  inheritance_disabled = [bool]$acl.AreAccessRulesProtected
  system_full = $systemFull
  administrators_full = $adminsFull
  unexpected_allow_count = $unexpectedAllow
  valid = $valid
}} | ConvertTo-Json -Compress
""".strip()


def acl_status(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(run_powershell(build_acl_status_script(path)))
    except json.JSONDecodeError as exc:
        raise StartupError("ACL status was not valid JSON") from exc
    if not isinstance(payload, dict):
        raise StartupError("ACL status was not an object")
    return {
        "exists": bool(payload.get("exists")),
        "inheritance_disabled": bool(payload.get("inheritance_disabled")),
        "system_full": bool(payload.get("system_full")),
        "administrators_full": bool(payload.get("administrators_full")),
        "unexpected_allow_count": int(payload.get("unexpected_allow_count") or 0),
        "valid": bool(payload.get("valid")),
    }


def create_acceptance_report(
    output_directory: Path,
    config_path: Path,
    executable: Path | None = None,
    install_root: Path | None = None,
) -> Path:
    output_directory.mkdir(parents=True, exist_ok=True)
    executable = executable or installed_cli_path()
    install_root = install_root or default_install_root()
    try:
        task = validate_task_status(task_status(), executable, config_path)
    except StartupError:
        task = {"exists": False, "valid": False, "issues": ["status_unavailable"]}
    try:
        config = AppConfig.load(config_path)
        configuration_valid = True
        credential_file = config.credential_file
    except ConfigError:
        configuration_valid = False
        credential_file = "credentials.dpapi"
    try:
        credentials = CredentialStore(config_path.parent / credential_file).inspect()
    except CredentialError:
        credentials = {"configured": False, "scope": "invalid"}
    try:
        acl = acl_status(config_path.parent)
    except StartupError:
        acl = {
            "exists": False,
            "inheritance_disabled": False,
            "system_full": False,
            "administrators_full": False,
            "unexpected_allow_count": 0,
            "valid": False,
        }
    report = {
        "schema_version": 1,
        "app_version": APP_VERSION,
        "generated_at": utc_now(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "architecture": platform.machine(),
        },
        "configuration": {"valid": configuration_valid},
        "credentials": {
            "configured": bool(credentials.get("configured")),
            "scope": str(credentials.get("scope") or ""),
        },
        "acl": acl,
        "state": StateStore(config_path.parent / "state.json").read(),
        "task": _safe_task_report(task),
        "files": _installed_hashes(install_root),
        "privacy": {
            "contains_account": False,
            "contains_password": False,
            "contains_client_ip": False,
            "contains_portal_response": False,
        },
    }
    report_bytes = (json.dumps(report, ensure_ascii=True, indent=2) + "\n").encode(
        "utf-8"
    )
    sums = [f"{hashlib.sha256(report_bytes).hexdigest()}  report.json"]
    sums.extend(f"{item['sha256']}  app/{item['file']}" for item in report["files"])
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive_path = output_directory / f"AutoLoginUESTC-acceptance-{stamp}.zip"
    with zipfile.ZipFile(
        archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        archive.writestr("report.json", report_bytes)
        archive.writestr("SHA256SUMS.txt", "\n".join(sums) + "\n")
    return archive_path
