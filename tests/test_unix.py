"""Offline tests. No test should contact the campus portal."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch, call

import autologinuestc_mac as mac
import autologinuestc_unix as unix

OFFLINE = {"error": "not_online_error", "client_ip": "192.0.2.9"}
ONLINE = {"error": "ok"}
DUMMY = ("demo", "test-value")


class MonitorTests(unittest.TestCase):
    def test_read_only_status(self):
        client = Mock()
        client.status.return_value = OFFLINE
        self.assertEqual(unix.status_text(client), "需要登录")
        client.login.assert_not_called()

    def test_ambiguous_online_and_network_errors_never_load(self):
        client, load = Mock(), Mock()
        client.status.side_effect = [ONLINE, {}, unix.PortalError("test-value")]
        self.assertEqual(unix.check(client, load), "在线")
        self.assertEqual(unix.check(client, load), "无法确认认证状态")
        self.assertRaises(unix.PortalError, unix.check, client, load)
        load.assert_not_called()
        client.login.assert_not_called()

    def test_confirm_login(self):
        client = Mock()
        client.status.side_effect = [OFFLINE, ONLINE, OFFLINE, OFFLINE]
        client.login.return_value = {"ok": True}
        self.assertEqual(unix.check(client, lambda: DUMMY), "在线")
        client.login.assert_called_once_with(*DUMMY, client_ip="192.0.2.9")
        self.assertEqual(unix.check(client, lambda: DUMMY), "登录后尚未确认在线")

    def test_rejection_stops_and_redacts(self):
        client = Mock()
        client.status.return_value = OFFLINE
        client.login.return_value = {"ok": False, "error": DUMMY[1]}
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(unix.monitor(client, lambda: DUMMY, self.fail), 2)
        self.assertNotIn(DUMMY[1], output.getvalue())
        self.assertEqual(client.login.call_count, 1)

    def test_backoff_cap_and_recovery(self):
        client = Mock()
        client.status.side_effect = [TimeoutError()] * 7 + [ONLINE, {}, OFFLINE]
        load = Mock(side_effect=unix.CredentialError("test-value"))
        wait = Mock()
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(unix.monitor(client, load, wait), 2)
        self.assertEqual(wait.call_args_list, [call(d) for d in (15, 30, 60, 120, 240, 300, 300, 10, 15)])
        load.assert_called_once()
        self.assertNotIn("test-value", output.getvalue())

    def test_cli_status_no_login(self):
        with patch.object(sys, "platform", "linux"), patch.object(unix, "SrunClient") as factory:
            factory.return_value.status.return_value = ONLINE
            with redirect_stdout(StringIO()):
                self.assertEqual(unix.main(["status"]), 0)
            factory.return_value.login.assert_not_called()


class InstallTests(unittest.TestCase):
    def test_account_validation(self):
        for user, first, second in [(" ", "x", "x"), ("u", "", ""), ("u", "x", "z")]:
            self.assertRaises(unix.CredentialError, unix.encode_account, user, first, second)
        for raw in [b"", b"{}", b'["x", null]', b'["",""]']:
            self.assertRaises(unix.CredentialError, unix.decode_account, raw)

    def test_linux_runtime(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": folder}), \
                patch.object(sys, "platform", "linux"):
            path = Path(folder) / "campus"
            self.assertRaises(unix.CredentialError, unix.read_account)
            unix.atomic_write(path, unix.encode_account(*DUMMY, DUMMY[1]))
            self.assertEqual(unix.read_account(), DUMMY)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_linux_setup_uses_stdin_and_only_saves_ciphertext(self):
        with patch.object(os, "geteuid", return_value=0, create=True), \
                patch.object(sys.stdin, "isatty", return_value=True), \
                patch.object(Path, "is_dir", return_value=True), patch.object(Path, "exists", return_value=True), \
                patch.object(unix, "getpass", side_effect=[*DUMMY, DUMMY[1]]), \
                patch.object(Path, "mkdir"), patch.object(unix, "atomic_write") as write, \
                patch.object(unix.subprocess, "run") as run, redirect_stdout(StringIO()):
            run.return_value.stdout = b"sealed"
            unix.linux_install()
            first = run.call_args_list[0]
            self.assertNotIn(DUMMY[1], str(first.args))
            self.assertEqual(unix.decode_account(first.kwargs["input"]), DUMMY)
            self.assertIn(call(unix.CREDENTIAL, b"sealed"), write.call_args_list)
            self.assertNotIn(DUMMY[1], str(write.call_args_list))
            run.assert_called_with(["/usr/bin/systemctl", "restart", unix.UNIT], check=True)

    def test_unit_matches_installer(self):
        unit = (unix.ROOT / unix.UNIT).read_text(encoding="utf-8")
        self.assertIn(f"LoadCredentialEncrypted={unix.CONFIG.credential_file}:{unix.CREDENTIAL.as_posix()}", unit)
        self.assertIn(f"{unix.LINUX_HOME.as_posix()}/autologinuestc_unix.py monitor", unit)
        self.assertIn("DynamicUser=yes", unit)
        self.assertIn("RestartPreventExitStatus=2", unit)

    def test_mac_status_distinguishes_loaded_from_running(self):
        with patch.object(os, "getuid", return_value=501, create=True), \
                patch.object(mac.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b"\tstate = not running\n"
            self.assertIn("未运行", mac.agent_status())
            run.return_value.stdout = b"\tstate = running\n"
            self.assertIn("正在运行", mac.agent_status())
            run.return_value.returncode = 1
            self.assertIn("未加载", mac.agent_status())

    def test_mac_install_and_remove(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(mac, "PLIST", Path(directory) / "agent.plist"), \
                patch.object(mac, "RUNTIME", Path(directory) / "Library With Spaces"), \
                patch.object(os, "getuid", return_value=501, create=True), \
                patch.object(mac, "keychain") as keychain, patch.object(mac, "launch") as launch:
            secret = unix.encode_account(*DUMMY, DUMMY[1])
            mac.configure(secret)
            keychain.assert_called_once_with("write", secret)
            raw = mac.PLIST.read_bytes()
            self.assertNotIn(DUMMY[1].encode(), raw)
            agent = plistlib.loads(raw)
            self.assertTrue(agent["RunAtLoad"])
            self.assertTrue(Path(agent["ProgramArguments"][-2]).is_file())
            launch.assert_called_with("bootstrap", "gui/501", str(mac.PLIST))
            mac.configure(None)
            self.assertFalse(mac.PLIST.exists())
            keychain.assert_called_with("delete")
            launch.assert_called_with("bootout", "gui/501/" + mac.LABEL)

    def test_keychain_failure_preserves_running_agent(self):
        with patch.object(os, "getuid", return_value=501, create=True), \
                patch.object(mac, "keychain", side_effect=unix.CredentialError()), \
                patch.object(mac, "launch") as launch, patch.object(mac, "atomic_write"):
            self.assertRaises(unix.CredentialError, mac.configure, b"demo")
            launch.assert_not_called()
