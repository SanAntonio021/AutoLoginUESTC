from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import autologinuestc_startup as startup  # noqa: E402
import uestc_autologin as app  # noqa: E402


class QuietLogger:
    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


class OfflineClient:
    def __init__(self):
        self.config = app.AppConfig(
            gateway="https://aaa.uestc.edu.cn",
            ac_id="1",
            domain="@dx-uestc",
            request_timeout_seconds=6,
            check_interval_seconds=30,
            retry_initial_seconds=15,
            retry_max_seconds=300,
            credential_file="credentials.dpapi",
        )

    def status(self):
        return {"error": "not_online_error", "client_ip": "218.194.1.2"}

    def login(self, username: str, password: str, client_ip: str = ""):
        return {
            "ok": False,
            "error": "auth_error",
            "client_ip": "218.194.1.2",
        }


class FakeStore:
    def load(self):
        return "student@dx-uestc", "Dummy#123"


class StateTests(unittest.TestCase):
    def test_state_is_atomic_and_strictly_allowlisted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            store = startup.StateStore(path)
            clean = store.write(
                {
                    "online": True,
                    "last_started_at": "student@dx-uestc",
                    "last_checked_at": "218.194.1.2",
                    "last_action": "bad-action student@dx-uestc",
                    "last_error": "218.194.1.2 Dummy#123",
                    "username": "student@dx-uestc",
                    "password": "Dummy#123",
                    "client_ip": "218.194.1.2",
                    "response": {"challenge": "secret"},
                }
            )
            self.assertEqual(tuple(clean), startup.STATE_KEYS)
            self.assertEqual(clean["last_action"], "cycle_failed")
            self.assertEqual(clean["last_error"], "unexpected_error")
            self.assertEqual(clean["last_started_at"], "")
            self.assertEqual(clean["last_checked_at"], "")
            serialized = path.read_text(encoding="utf-8")
            for secret in (
                "student@dx-uestc",
                "Dummy#123",
                "218.194.1.2",
                "challenge",
            ):
                self.assertNotIn(secret, serialized)
            self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_monitor_backoff_and_state_callback_do_not_expose_ip(self):
        sleeps: list[float] = []
        states: list[dict[str, object]] = []
        result = app.run_monitor(
            OfflineClient(),
            FakeStore(),
            QuietLogger(),
            state_callback=lambda **value: states.append(value),
            sleep_fn=sleeps.append,
            max_cycles=3,
        )
        self.assertEqual(result, 0)
        self.assertEqual(sleeps, [15, 30])
        self.assertEqual(states[0]["last_action"], "monitor_started")
        serialized = json.dumps(states)
        self.assertNotIn("218.194.1.2", serialized)
        self.assertNotIn("student@dx-uestc", serialized)

    def test_non_system_self_test_fails_without_reading_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(startup, "is_system_account", return_value=False):
                code, result = startup.run_self_test_worker(
                    root / "missing-config.json",
                    root / "state.json",
                    require_system=True,
                )
            self.assertEqual(code, 2)
            self.assertEqual(result["error_code"], "not_system")
            self.assertFalse(result["credential_decrypt"])
            state = json.loads((root / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(tuple(state), startup.STATE_KEYS)


@unittest.skipUnless(os.name == "nt", "Windows mutex test")
class MutexTests(unittest.TestCase):
    def test_global_mutex_rejects_second_process_instance(self):
        name = f"Global\\AutoLoginUESTC-Test-{secrets.token_hex(8)}"
        first = startup.GlobalMutex(name)
        second = startup.GlobalMutex(name)
        self.assertTrue(first.acquire())
        try:
            self.assertFalse(second.acquire())
        finally:
            first.release()
        self.assertTrue(second.acquire())
        second.release()


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.executable = Path(r"C:\Program Files\AutoLoginUESTC\AutoLoginUESTC-CLI.exe")
        self.config = Path(r"C:\ProgramData\AutoLoginUESTC\config.json")

    def valid_status(self):
        return {
            "exists": True,
            "state": "Ready",
            "action_count": 1,
            "trigger_count": 1,
            "user_id": "SYSTEM",
            "logon_type": "ServiceAccount",
            "run_level": "Highest",
            "execute": str(self.executable),
            "arguments": f'--config "{self.config}" monitor --system',
            "trigger_type": "MSFT_TaskBootTrigger",
            "delay": "PT30S",
            "multiple_instances": "IgnoreNew",
            "execution_time_limit": "PT0S",
            "restart_count": 3,
            "restart_interval": "PT1M",
            "start_when_available": True,
            "network_required": False,
            "allow_battery": True,
            "keep_on_battery": True,
            "last_result": 0,
        }

    def test_task_script_encodes_required_settings_without_network_gate(self):
        script = startup.build_task_install_script(self.executable, self.config)
        required = (
            "-AtStartup",
            "PT30S",
            "ServiceAccount",
            "-RunLevel Highest",
            "-MultipleInstances IgnoreNew",
            "[TimeSpan]::Zero",
            "-RestartCount 3",
            "-RestartInterval (New-TimeSpan -Minutes 1)",
            "-StartWhenAvailable",
            "-AllowStartIfOnBatteries",
            "-DontStopIfGoingOnBatteries",
            'monitor --system',
        )
        for value in required:
            self.assertIn(value, script)
        self.assertNotIn("NetworkId", script)
        self.assertNotIn("S4U", script)
        remove_script = startup.build_task_remove_script()
        self.assertIn("DeleteFolder('AutoLoginUESTC'", remove_script)
        self.assertIn("try {\n    $scheduler = New-Object", remove_script)
        self.assertIn("Get-ScheduledTask -ErrorAction Stop | Where-Object", remove_script)
        self.assertNotIn("Get-ScheduledTask -TaskPath", remove_script)
        self.assertTrue(remove_script.endswith("exit 0"))

    def test_task_status_validation_accepts_only_exact_contract(self):
        result = startup.validate_task_status(
            self.valid_status(), self.executable, self.config
        )
        self.assertTrue(result["valid"])
        invalid = self.valid_status()
        invalid["user_id"] = "current-user"
        invalid["execution_time_limit"] = "PT72H"
        invalid["action_count"] = 2
        invalid["network_required"] = True
        result = startup.validate_task_status(invalid, self.executable, self.config)
        self.assertFalse(result["valid"])
        self.assertIn("invalid_user_id", result["issues"])
        self.assertIn("invalid_execution_time_limit", result["issues"])
        self.assertIn("invalid_action_count", result["issues"])
        self.assertIn("invalid_network_required", result["issues"])

    def test_public_task_status_never_returns_an_invalid_account_principal(self):
        unsafe = self.valid_status()
        unsafe["user_id"] = "student@dx-uestc"
        unsafe["state"] = "student@dx-uestc"
        public = startup.public_task_status(unsafe, self.executable, self.config)
        self.assertEqual(public["principal"], "invalid")
        self.assertEqual(public["state"], "Unknown")
        self.assertNotIn("student@dx-uestc", json.dumps(public))

    def test_task_script_quotes_apostrophes(self):
        script = startup.build_task_install_script(
            Path(r"C:\Program Files\AutoLoginUESTC\O'Brien.exe"), self.config
        )
        self.assertIn("O''Brien.exe", script)

    def test_acl_check_requires_protection_and_only_two_trusted_sids(self):
        script = startup.build_acl_status_script(
            Path(r"C:\ProgramData\AutoLoginUESTC")
        )
        self.assertIn("AreAccessRulesProtected", script)
        self.assertIn(startup.SYSTEM_SID, script)
        self.assertIn(startup.ADMINISTRATORS_SID, script)
        self.assertIn("unexpectedAllow", script)


class AcceptanceReportTests(unittest.TestCase):
    def test_report_zip_contains_only_safe_structured_data_and_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            install_root = root / "installed"
            output = root / "output"
            data_root = root / "data"
            install_root.mkdir()
            data_root.mkdir()
            (install_root / "AutoLoginUESTC-CLI.exe").write_bytes(b"standalone")
            config_path = data_root / "config.json"
            config_path.write_text("{}", encoding="utf-8")
            startup.StateStore(data_root / "state.json").write(
                {
                    "online": True,
                    "last_action": "online",
                    "last_error": "",
                    "account": "student@dx-uestc",
                    "client_ip": "218.194.1.2",
                }
            )
            with patch.object(startup, "task_status", return_value={"exists": False}):
                archive = startup.create_acceptance_report(
                    output,
                    config_path,
                    executable=install_root / "AutoLoginUESTC-CLI.exe",
                    install_root=install_root,
                )
            with zipfile.ZipFile(archive) as bundle:
                self.assertEqual(
                    sorted(bundle.namelist()), ["SHA256SUMS.txt", "report.json"]
                )
                report_bytes = bundle.read("report.json")
                report = json.loads(report_bytes)
                sums = bundle.read("SHA256SUMS.txt").decode("utf-8")
            serialized = report_bytes.decode("utf-8")
            for secret in ("student@dx-uestc", "Dummy#123", "218.194.1.2"):
                self.assertNotIn(secret, serialized)
                self.assertNotIn(secret, sums)
            self.assertEqual(report["privacy"]["contains_account"], False)
            self.assertEqual(report["privacy"]["contains_password"], False)
            self.assertEqual(report["privacy"]["contains_client_ip"], False)
            self.assertFalse(report["configuration"]["valid"])
            self.assertIn("AutoLoginUESTC-CLI.exe", sums)


@unittest.skipUnless(os.name == "nt", "Windows Known Folder test")
class ProtectedPathTests(unittest.TestCase):
    def test_known_folders_ignore_spoofed_environment_variables(self):
        with patch.dict(
            os.environ,
            {"ProgramFiles": r"C:\Users\Public\Fake", "ProgramData": r"C:\Temp\Fake"},
        ):
            self.assertNotIn("Fake", str(startup.default_install_root()))
            self.assertNotIn("Fake", str(startup.default_data_root()))
            self.assertNotIn("Fake", str(startup._powershell_path()))


if __name__ == "__main__":
    unittest.main()
