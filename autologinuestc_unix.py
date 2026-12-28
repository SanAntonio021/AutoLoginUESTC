"""Single-route campus login for Linux and macOS. Uses the Windows client's SRun core."""
from __future__ import annotations

import argparse
from getpass import getpass
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import warnings

# Isolated Python (-I) omits the script directory. Only add our installed code.
ROOT = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from uestc_autologin import (
    APP_VERSION, AppConfig, CredentialError, PortalError, SrunClient,
    status_client_ip, status_is_online,
)

CONFIG = AppConfig(
    gateway="https://aaa.uestc.edu.cn", ac_id="1", domain="@dx-uestc",
    request_timeout_seconds=6, check_interval_seconds=10,
    retry_initial_seconds=15, retry_max_seconds=300, credential_file="campus",
)
UNIT = "autologinuestc.service"
LINUX_HOME = Path("/usr/local/lib/autologinuestc")
CREDENTIAL = Path("/etc/autologinuestc/campus.cred")
NETWORK_ERRORS = (PortalError, OSError, http.client.HTTPException, ValueError)


def encode_account(user: str, password: str, confirm: str) -> bytes:
    user = user.strip()
    if not user or any(c.isspace() for c in user) or not password or password != confirm:
        raise CredentialError("请检查账号和两次密码。")
    return json.dumps([user, password], ensure_ascii=False).encode("utf-8")


def decode_account(raw: bytes) -> tuple[str, str]:
    try:
        pair = json.loads(raw)
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(v, str) and v for v in pair):
            return pair[0], pair[1]
    except (UnicodeError, ValueError):
        pass
    raise CredentialError("账号记录不可用，请重新设置。")


def read_account() -> tuple[str, str]:
    try:
        if sys.platform == "darwin":
            from autologinuestc_mac import keychain
            raw = keychain("read")
        else:
            directory = os.environ.get("CREDENTIALS_DIRECTORY")
            if not directory:
                raise CredentialError("请通过 systemd 运行。")
            raw = (Path(directory) / CONFIG.credential_file).read_bytes()
        return decode_account(raw)
    except OSError as exc:
        raise CredentialError("无法读取本机账号。") from exc


def check(client, load=None) -> str:
    """No credential access for status, ambiguous responses or transport failures."""
    status = client.status()
    if status_is_online(status):
        return "在线"
    if status.get("error") != "not_online_error":
        return "无法确认认证状态"
    if load is None:
        return "需要登录"
    result = client.login(*load(), client_ip=status_client_ip(status))
    if not result["ok"]:
        return "认证被拒绝"
    return "在线" if status_is_online(client.status()) else "登录后尚未确认在线"


def status_text(client) -> str:
    try:
        return check(client)
    except NETWORK_ERRORS:
        return "暂时无法连接校园网认证服务器"


def monitor(client, load=read_account, sleep=time.sleep) -> int:
    delay = CONFIG.retry_initial_seconds
    previous = None
    while True:
        try:
            state = check(client, load)
        except CredentialError:
            print("无法读取账号，请重新设置。", flush=True)
            return 2
        except NETWORK_ERRORS:
            state = "认证服务暂时不可用"
        if previous != state:
            print(state, flush=True)
            previous = state
        if state == "认证被拒绝":
            print("自动登录已暂停，请核对账号、密码和设备数限制后重新启用。", flush=True)
            return 2
        if state == "在线":
            delay = CONFIG.retry_initial_seconds
            sleep(CONFIG.check_interval_seconds)
        else:
            sleep(delay)
            delay = min(delay * 2, CONFIG.retry_max_seconds)


def atomic_write(path: Path, content: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            temp.chmod(mode)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def linux_install() -> None:
    if os.geteuid() != 0 or not sys.stdin.isatty():
        raise CredentialError("请在交互终端中用 sudo 运行 install。")
    if not Path("/run/systemd/system").is_dir() or not Path("/usr/bin/systemd-creds").exists():
        raise CredentialError("需要运行 systemd 250 或更高版本，且已安装 systemd-creds。")
    with warnings.catch_warnings():
        warnings.simplefilter("error", category=UserWarning)
        account = encode_account(getpass("校园网账号（输入隐藏）："), getpass("密码："), getpass("确认密码："))
    encrypted = subprocess.run(
        ["/usr/bin/systemd-creds", "encrypt", "--with-key=host",
         "--name=" + CONFIG.credential_file, "-", "-"],
        input=account, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
    ).stdout
    if not encrypted:
        raise CredentialError("加密失败，未保存。")
    LINUX_HOME.mkdir(parents=True, mode=0o755, exist_ok=True)
    for name in ("uestc_autologin.py", "autologinuestc_unix.py"):
        atomic_write(LINUX_HOME / name, (ROOT / name).read_bytes(), 0o644)
    atomic_write(CREDENTIAL, encrypted)
    atomic_write(Path("/etc/systemd/system") / UNIT, (ROOT / UNIT).read_bytes(), 0o644)
    for args in (["daemon-reload"], ["enable", UNIT], ["restart", UNIT]):
        subprocess.run(["/usr/bin/systemctl", *args], check=True)
    print("已启动并设置开机运行。查看后台状态请用 systemctl status " + UNIT)


def main(argv=None) -> int:
    mac = sys.platform == "darwin"
    if not mac and sys.platform != "linux":
        print("Windows 请使用原安装包或 uestc_autologin.py。")
        return 2
    parser = argparse.ArgumentParser(description="成电校园网自动登录（默认线路）")
    parser.add_argument("--version", action="version", version=APP_VERSION)
    parser.add_argument("command", nargs="?", default="gui" if mac else "status",
                        choices=["status", "monitor", "gui" if mac else "install"])
    args = parser.parse_args(argv)
    if args.command == "gui":
        from autologinuestc_mac import gui
        return gui()
    if args.command == "install":
        try:
            linux_install()
        except CredentialError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        except (EOFError, UserWarning, KeyboardInterrupt, OSError, subprocess.CalledProcessError):
            print("安装未完成，请检查终端、系统版本、权限与 systemd 状态。", file=sys.stderr)
            return 2
        return 0
    client = SrunClient(CONFIG)
    if args.command == "status":
        state = status_text(client)
        print(state)
        return 0 if state == "在线" else 1
    return monitor(client)


if __name__ == "__main__":
    raise SystemExit(main())
