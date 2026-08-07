from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import autologinuestc_cli as cli  # noqa: E402
import uestc_autologin as app  # noqa: E402


def config() -> app.AppConfig:
    return app.AppConfig(
        gateway="https://aaa.uestc.edu.cn",
        ac_id="1",
        domain="@dx-uestc",
        request_timeout_seconds=6,
        check_interval_seconds=30,
        retry_initial_seconds=15,
        retry_max_seconds=300,
        credential_file="credentials.dpapi",
    )


class FakeDiscoveryClient:
    def __init__(self, _config):
        pass

    def discover(self):
        return app.PortalDiscovery(
            gateway="https://aaa.uestc.edu.cn",
            auth_gateway="https://aaa.uestc.edu.cn",
            ac_id="1",
            domains=("@dx-uestc", "@dx"),
            online=True,
            username="202300000000@dx-uestc",
            client_ip="218.194.1.2",
        )


class CliTests(unittest.TestCase):
    def test_parser_contains_new_and_legacy_commands(self):
        parser = cli.build_parser(Path("config.json"))
        help_text = parser.format_help()
        for command in (
            "discover",
            "status",
            "doctor",
            "setup",
            "once",
            "monitor",
            "test-recovery",
            "credentials",
            "startup",
            "acceptance-report",
        ):
            self.assertIn(command, help_text)

    def test_discover_cli_json_is_sanitized(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            config().save(path)
            stdout = StringIO()
            with patch.object(cli, "SrunClient", FakeDiscoveryClient):
                with redirect_stdout(stdout):
                    result = cli.main(["--config", str(path), "discover"])
            self.assertEqual(result, 0)
            payload = json.loads(stdout.getvalue())
            serialized = json.dumps(payload)
            self.assertEqual(payload["account"], "20********00@dx-uestc")
            self.assertNotIn("202300000000@dx-uestc", serialized)
            self.assertNotIn("218.194.1.2", serialized)

    def test_startup_status_outputs_json_without_mutation(self):
        stdout = StringIO()
        with (
            patch.object(cli, "task_status", return_value={"exists": False}),
            patch.object(
                cli,
                "acl_status",
                return_value={"exists": False, "valid": False},
            ),
        ):
            with redirect_stdout(stdout):
                result = cli.main(
                    [
                        "--config",
                        r"C:\ProgramData\AutoLoginUESTC\config.json",
                        "startup",
                        "status",
                    ]
                )
        self.assertEqual(result, 3)
        payload = json.loads(stdout.getvalue())
        self.assertFalse(payload["exists"])
        self.assertEqual(payload["side_effects"], "none; read-only")

    def test_compatibility_entrypoint_reports_current_version(self):
        completed = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "uestc_autologin.py"), "--version"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout.strip(), app.APP_VERSION)

    def test_packaged_cli_refuses_password_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            config().save(path)
            stderr = StringIO()
            with patch.object(cli.sys, "frozen", True, create=True):
                with redirect_stderr(stderr):
                    result = cli.main(["--config", str(path), "setup"])
            self.assertEqual(result, 2)
            self.assertIn("elevated GUI", stderr.getvalue())

    def test_build_script_uses_the_active_setup_python(self):
        script = (PROJECT_ROOT / "build" / "build_windows.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("Get-Command -Name 'python.exe'", script)
        self.assertIn("Select-Object -First 1", script)
        self.assertNotIn("& py -3", script)

    def test_ci_prepares_inno_setup_in_portable_mode(self):
        workflow = (PROJECT_ROOT / ".github" / "workflows" / "windows.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("'/PORTABLE=1'", workflow)
        self.assertIn("'/NOICONS'", workflow)
        self.assertIn("'/TASKS='", workflow)
        self.assertIn("Start-Process -FilePath $installer", workflow)
        self.assertIn("-Wait -PassThru", workflow)
        self.assertIn("$process.ExitCode", workflow)
        self.assertNotIn("& $installer @arguments", workflow)
        self.assertIn("Test-Path -LiteralPath $isccPath -PathType Leaf", workflow)

    def test_draft_release_sets_explicit_repository_context(self):
        workflow = (PROJECT_ROOT / ".github" / "workflows" / "windows.yml").read_text(
            encoding="utf-8"
        )
        release_job = workflow.split("  draft-release:", maxsplit=1)[1]
        self.assertIn("GH_REPO: ${{ github.repository }}", release_job)

    def test_installer_build_checks_the_compiler_engine_banner(self):
        script = (PROJECT_ROOT / "build" / "build_installer.ps1").read_text(
            encoding="utf-8"
        )
        self.assertNotIn(".VersionInfo.ProductVersion", script)
        self.assertIn("Compiler engine version: Inno Setup 6\\.7\\.3", script)
        self.assertIn("$compilerExitCode = $LASTEXITCODE", script)

    def test_installer_enforces_fixed_program_files_directory(self):
        installer = (PROJECT_ROOT / "installer" / "AutoLoginUESTC.iss").read_text(
            encoding="utf-8"
        )
        smoke_test = (PROJECT_ROOT / "build" / "verify_installer.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("DisableDirPage=yes", installer)
        self.assertIn("UsePreviousAppDir=no", installer)
        self.assertIn("function FixedInstallDir(): String;", installer)
        self.assertIn("if not UsesFixedInstallDir() then", installer)
        self.assertIn("不要使用 /DIR 更改安装目录", installer)
        self.assertIn("Join-Path $env:ProgramFiles 'AutoLoginUESTC'", smoke_test)
        self.assertIn("-ExpectFailure", smoke_test)

    def test_release_version_and_assets_are_consistent(self):
        workflow = (PROJECT_ROOT / ".github" / "workflows" / "windows.yml").read_text(
            encoding="utf-8"
        )
        build_windows = (PROJECT_ROOT / "build" / "build_windows.ps1").read_text(
            encoding="utf-8"
        )
        build_installer = (
            PROJECT_ROOT / "build" / "build_installer.ps1"
        ).read_text(encoding="utf-8")
        installer = (PROJECT_ROOT / "installer" / "AutoLoginUESTC.iss").read_text(
            encoding="utf-8"
        )
        self.assertEqual(app.APP_VERSION, "0.4.1")
        self.assertIn('#define MyAppVersion "0.4.1"', installer)
        self.assertIn("AutoLoginUESTC-v0.4.1-windows-x64-setup.exe", workflow)
        self.assertIn("AutoLoginUESTC-v0.4.1-windows-x64-setup.exe", build_installer)
        self.assertNotIn("windows-x64.zip", workflow)
        self.assertNotIn("windows-x64.zip", build_installer)
        self.assertNotIn("Compress-Archive", build_windows)

    def test_installer_smoke_test_bounds_native_process_waits(self):
        script = (PROJECT_ROOT / "build" / "verify_installer.ps1").read_text(
            encoding="utf-8"
        )
        workflow = (PROJECT_ROOT / ".github" / "workflows" / "windows.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("WaitForExit($TimeoutSeconds * 1000)", script)
        self.assertIn("$process.Kill()", script)
        self.assertNotIn("-Wait -PassThru", script)
        self.assertIn("Join-Path $env:ProgramFiles 'AutoLoginUESTC'", script)
        self.assertIn("CustomDirectoryRejected = 'passed'", script)
        self.assertIn("timeout-minutes: 8", workflow)

    def test_silent_uninstall_cannot_block_on_a_cleanup_dialog(self):
        installer = (PROJECT_ROOT / "installer" / "AutoLoginUESTC.iss").read_text(
            encoding="utf-8"
        )
        smoke_test = (PROJECT_ROOT / "build" / "verify_installer.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("if UninstallSilent then", installer)
        self.assertIn("failed during silent uninstall", installer)
        self.assertIn("$cleanupOutput = @(& $cli", smoke_test)
        self.assertIn("$cleanupExitCode = $LASTEXITCODE", smoke_test)
        self.assertIn("left the machine data directory", smoke_test)
        self.assertIn("Get-ChildItem -LiteralPath $install -Force", smoke_test)
        self.assertIn("left entries in fixed install directory", smoke_test)
        self.assertIn("[DateTime]::UtcNow.AddSeconds(10)", smoke_test)
        self.assertIn("Start-Sleep -Milliseconds 250", smoke_test)


if __name__ == "__main__":
    unittest.main()
