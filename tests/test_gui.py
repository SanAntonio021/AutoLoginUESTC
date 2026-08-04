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
            self.assertEqual(app.enable_button.cget("text"), "以管理员身份重新打开")

    def test_primary_action_has_visible_fixed_color(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=True)
            self.assertEqual(app.enable_button.cget("background"), gui.COLORS["green"])
            self.assertEqual(app.enable_button.cget("foreground"), "#FFFFFF")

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
