from __future__ import annotations

import json
import os
from types import SimpleNamespace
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
            patch.dict(os.environ, {"LOCALAPPDATA": str(data_root)}),
            patch.object(gui.AutoLoginApp, "refresh_wifi", autospec=True),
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
        def destroy():
            for timer in root.tk.call("after", "info"):
                root.after_cancel(timer)
            root.destroy()
        self.addCleanup(destroy)
        return root, app

    def test_unprivileged_window_disables_password_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=False)
            self.assertEqual(str(app.password_entry.cget("state")), "disabled")
            self.assertEqual(app.primary_button.cget("text"), "以管理员身份打开")
            self.assertEqual(str(app.wifi_button.cget("state")), "disabled")

    def test_two_accounts_share_the_window_and_keep_edits_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root, app = self.make_app(Path(directory), elevated=True)
            app.credentials_configured = app.task_known = app.task_valid = True
            app.wifi_network = "campus"
            app._collapse()
            self.assertFalse(app.form_frame.winfo_manager())
            self.assertFalse(app.wifi_form.winfo_manager())
            with patch.object(gui.CredentialStore, "load", return_value=("example", "")):
                app._open_row("")
            self.assertEqual(app.form_frame.winfo_manager(), "grid")
            app.password_var.set("wired draft")
            app.add_button.invoke()
            self.assertFalse(app.form_frame.winfo_manager())
            self.assertFalse(app.password_var.get())
            self.assertFalse(any(isinstance(w, tk.Toplevel) for w in root.winfo_children()))
            self.assertEqual(app.wifi_form.winfo_manager(), "grid")
            self.assertTrue(all(w.cget("show") for w in app.wifi_entries[1:]))
            app.wifi_account.set("radio@example")
            app.wifi_password.set("radio draft")
            app.wifi_confirm.set("radio draft")
            with patch.object(app, "_save_wifi", return_value=gui.NetworkPlan(["", "campus"], {"campus": ("test", "draft")})) as save:
                app.save_wifi()
                deadline = time.monotonic() + 3
                while app.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.01)
                save.assert_called_once_with("campus", "radio@example", "radio draft")
            self.assertEqual(app.wifi_password.get(), "")
            self.assertFalse(app.wifi_form.winfo_manager())
            self.assertEqual(tuple(app.rows), ("", "campus"))

    def test_saved_network_share_drag_and_remove(self):
        with tempfile.TemporaryDirectory() as directory:
            root, app = self.make_app(Path(directory), elevated=True)
            app.credentials_configured = app.task_known = app.task_valid = True
            app.opened = None
            plan = gui.NetworkPlan(automatic=True)
            plan.assign("campus", "test", "draft")
            app.profile_choices = ("extra", "campus")
            app._apply_plan(plan)
            app._render_overview()
            def change(edit, message, *, focus=None, close=False):
                edit(plan)
                app._apply_plan(plan)
                if close:
                    app._collapse()
                app._render_overview()
            with patch.object(app, "_change_plan", side_effect=change), patch.object(
                    gui, "saved_profiles", return_value=app.profile_choices):
                app.add_button.invoke()
                app.network_choice.current(0)
                app.network_choice.event_generate("<<ComboboxSelected>>")
                self.assertEqual(app.network_choice.get(), "extra")
                self.assertEqual(str(app.wifi_button.cget("state")), "normal")
                app.wifi_button.invoke()
                root.update_idletasks()
                self.assertEqual(plan.accounts["campus"], plan.accounts["extra"])
                self.assertEqual(app.plan_order, ("", "campus", "extra"))
                # A withdrawn window has no reliable screen coordinates.
                with patch.object(app.rows[""][0], "winfo_rooty", return_value=100), \
                     patch.object(app.rows["campus"][0], "winfo_rooty", return_value=160), \
                     patch.object(app.rows["extra"][0], "winfo_rooty", return_value=220):
                    app._start_drag("extra", SimpleNamespace(y_root=240))
                    event = SimpleNamespace(y_root=120)
                    app._drag(event)
                    self.assertEqual(app.drag_target, "")
                app._drop(event)
                self.assertEqual(app.plan_order, ("extra", "", "campus"))
                app.menu.invoke(0)
                self.assertFalse(plan.automatic)
                app._open_row("campus")
                self.assertEqual(app.wifi_form.grid_info()["row"], 5)
                self.assertFalse(app.wifi_fields.winfo_manager())
                app.group_choice.set(gui.NEW_ACCOUNT)
                app._account_mode()
                self.assertTrue(app.wifi_fields.winfo_manager())
                with patch.object(gui.messagebox, "askyesno", return_value=True):
                    app.wifi_remove.invoke()
                self.assertEqual(plan.names, ("extra",))
                self.assertEqual(app.plan_order, ("extra", ""))
                self.assertIsNone(app.opened)
                self.assertEqual(tuple(app.rows), app.plan_order)

    def test_outlet_requires_recent_confirmed_status(self):
        with tempfile.TemporaryDirectory() as directory:
            _, app = self.make_app(Path(directory), elevated=True)
            app.credentials_configured = app.task_known = app.task_valid = True
            app.wifi_network = "campus"
            plan = gui.NetworkPlan(automatic=True)
            plan.assign("campus", "test", "draft")
            plan.share("other", "campus")
            path = Path(directory) / "ClashNetworkFailover" / "state.json"
            path.parent.mkdir()
            data = dict(time=gui.datetime.now(gui.timezone.utc).isoformat(), phase="online",
                        primary="wired", secondary="wifi", selected="wired",
                        health={"wired": True, "wifi": True})
            path.write_text(json.dumps(data))
            with patch.object(app, "_link_status", return_value="已在线"):
                app._apply_plan(plan)
                self.assertIn("使用中", app.rows[""][1].cget("text"))
                self.assertIn("已就绪", app.rows["campus"][1].cget("text"))
                self.assertIn("备用", app.rows["other"][1].cget("text"))
                data["time"] = "2000-01-01T00:00:00Z"
                path.write_text(json.dumps(data))
                app._update_status()
                self.assertIn("已在线", app.rows[""][1].cget("text"))
                self.assertNotIn("已就绪", app.rows["campus"][1].cget("text"))

    def test_stale_or_unconfirmed_status_never_shows_online(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=True)
            state = gui.StateStore(Path(directory) / gui.WIFI_STATE)
            state.write({"last_checked_at": "2000-01-01T00:00:00Z", "last_action": "online"})
            self.assertNotIn("已在线", app._link_status(gui.WIFI_STATE))
            for age, expected in ((55, "已在线"), (95, "上次检查已过期")):
                checked = gui.datetime.fromtimestamp(time.time()-age, gui.timezone.utc)
                state.write({"last_checked_at": checked.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             "last_action": "online", "online": True})
                self.assertEqual(app._link_status(gui.WIFI_STATE), expected)
            state.update(online=True, last_action="login_accepted", last_error="")
            self.assertIn("等待确认", app._link_status(gui.WIFI_STATE))
            state.update(online=True, last_action="online", last_error="")
            self.assertEqual(app._link_status(gui.WIFI_STATE), "已在线")

    def test_progress_and_failed_validation_keep_input(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=True)
            app.credentials_configured = app.task_known = app.task_valid = True
            app.wifi_network = "campus"
            app._open_add()
            app._set_busy(True)
            self.assertEqual(str(app.settings_button.cget("state")), "disabled")
            self.assertEqual(str(app.add_button.cget("state")), "disabled")
            app._set_busy(False)
            app._progress("正在检查")
            app._drain_ui_queue()
            self.assertEqual(app.banner_value.get(), "正在检查")
            app.wifi_account.set("radio@example")
            app.wifi_password.set("draft")
            with patch.object(app, "_save_wifi", return_value=gui.NetworkPlan(["", "campus"], {"campus": ("test", "draft")})) as save:
                app.save_wifi()
                save.assert_not_called()
            self.assertEqual(app.wifi_password.get(), "draft")
            self.assertIn("两次密码", app.banner_value.get())

    def test_primary_action_has_visible_fixed_color(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, app = self.make_app(Path(directory), elevated=True)
            self.assertEqual(app.primary_button.cget("background"), gui.COLORS["green"])
            self.assertEqual(app.primary_button.cget("foreground"), "#FFFFFF")
            self.assertEqual(app.primary_button.cget("text"), "保存并启用有线")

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
            app.opened = None
            app._render_overview()
            self.assertEqual(app.form_frame.winfo_manager(), "")
            self.assertEqual(tuple(app.rows), ("",))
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
            showerror.assert_not_called()


if __name__ == "__main__":
    unittest.main()
