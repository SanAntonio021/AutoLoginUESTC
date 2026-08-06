from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import autologinuestc_gui as gui  # noqa: E402
from uestc_autologin import PortalError  # noqa: E402


@unittest.skipUnless(os.name == "nt", "Windows Tk test")
class GuiTests(unittest.TestCase):
    def make_app(self, data_root: Path, elevated: bool):
        root = tk.Tk()
        root.withdraw()
        patches = (
            patch.object(gui, "default_data_root", return_value=data_root),
            patch.object(gui, "bundled_config_path", return_value=PROJECT_ROOT / "config.json"),
            patch.object(gui, "is_administrator", return_value=elevated),
            patch.object(gui, "task_status", return_value={"exists": False}),
            patch.object(gui.AutoLoginApp, "refresh_overview", autospec=True),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        app = gui.AutoLoginApp(root)
        self.addCleanup(lambda: root.destroy() if root.winfo_exists() else None)
        return root, app

    def test_unprivileged_window_disables_password_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=False)
            self.assertEqual(str(app.password_entry.cget("state")), "disabled")
            self.assertEqual(app.primary_button.cget("text"), "以管理员身份打开")

    def test_primary_action_has_visible_fixed_color(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=True)
            self.assertEqual(app.primary_button.cget("background"), gui.COLORS["green"])
            self.assertEqual(app.primary_button.cget("foreground"), "#FFFFFF")
            self.assertEqual(app.primary_button.cget("text"), "保存并启用自动登录")

    def test_supported_suffix_is_hidden_from_account_field(self):
        account, domain = gui.account_for_display(
            "202300000000@dx-uestc", "@dx-uestc"
        )
        self.assertEqual(account, "202300000000")
        self.assertEqual(domain, "@dx-uestc")

    def test_unrecognized_full_account_remains_visible_and_unchanged(self):
        account, domain = gui.account_for_display("student@cmcc", "@dx-uestc")
        self.assertEqual(account, "student@cmcc")
        self.assertEqual(domain, "@dx-uestc")

    def test_account_field_has_no_separate_suffix_control(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=True)
            app.account_var.set("202300000000")
            app.domain_var.set("@dx-uestc")
            self.assertFalse(hasattr(app, "domain_combo"))
            self.assertEqual(app._full_username(), "202300000000@dx-uestc")

    def test_completed_setup_hides_empty_password_form(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=True)
            app.credentials_configured = True
            app.task_known = True
            app.task_valid = True
            app.editing = False
            app._render_overview()
            self.assertEqual(app.form_frame.winfo_manager(), "")
            self.assertEqual(app.manage_frame.winfo_manager(), "grid")
            self.assertEqual(app.summary_title.get(), "自动登录已启用")

    def test_invalid_task_status_cannot_be_reported_as_success(self):
        with self.assertRaises(gui.StartupError):
            gui.AutoLoginApp._require_valid_task(
                {"exists": True, "valid": False, "issues": ["invalid_delay"]}
            )

    def test_async_error_callback_keeps_exception_message(self):
        with tempfile.TemporaryDirectory() as directory:
            root, app = self.make_app(Path(directory), elevated=True)

            def fail():
                raise PortalError("portal unavailable")

            with patch.object(gui.messagebox, "showerror") as showerror:
                app._background(fail, lambda _result: None)
                deadline = time.monotonic() + 3
                while app.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                root.update()
            self.assertFalse(app.busy)
            self.assertEqual(app.banner_value.get(), "portal unavailable")
            showerror.assert_called_once()


if __name__ == "__main__":
    unittest.main()
