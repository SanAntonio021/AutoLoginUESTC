"""Regression tests for independent account selection. No live portal or Windows tasks."""

from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import autologinuestc_dual as dual
import autologinuestc_policy as policy
import autologinuestc_gui as gui
import uestc_autologin as core

CONFIG = core.AppConfig.load(Path(__file__).resolve().parents[1] / "config.json")
ETH = dual.Link(12, "192.0.2.10")
WIFI = dual.Link(17, "192.0.2.11")
OFFLINE = {"error": "not_online_error", "client_ip": "192.0.2.35"}
ONLINE = {"error": "ok"}


class DualTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.wired = core.CredentialStore(self.root / CONFIG.credential_file)
        self.radio = core.CredentialStore(self.root / dual.WIFI_FILE)
        # Simulate the OS protection boundary with opaque in-memory test handles.
        vault = {}
        def dpapi(data, protect, local_machine=False):
            if protect:
                key = bytes([len(vault) + 1])
                vault[key] = data
                return key
            return vault[data]
        self.mock(core, "_dpapi", side_effect=dpapi)
        self.wired.save("wired@example", "first", "machine")
        self.radio.save("radio@example", "second", "machine", network="campus")
        self.eth, self.wifi = Mock(), Mock()
        self.eth.status.return_value = ONLINE
        self.wifi.status.side_effect = [OFFLINE, ONLINE]
        for client in (self.eth, self.wifi):
            client.discover.return_value = Mock(online=False, client_ip="192.0.2.35")
            client.login.return_value = {"ok": True}
        self.links = self.mock(dual, "single_link", side_effect=lambda wifi: WIFI if wifi else ETH)
        self.client = self.mock(dual, "bound_client", side_effect=lambda cfg, link: self.wifi if link == WIFI else self.eth)
        self.profile = self.mock(dual, "profile_name", return_value="campus")
        self.mock(dual.StateStore, "update")
        self.visible = self.mock(policy, "available_profiles", return_value=None)
        self.monitor = dual.LinkMonitor(CONFIG, self.root, True)

    def mock(self, obj, name, **kwargs):
        item = patch.object(obj, name, **kwargs)
        self.addCleanup(item.stop)
        return item.start()

    def simulate_wait(self, delay, events=(), **kwargs):
        clock = [0.]
        pending = list(events)

        def wait(seconds):
            if pending and pending[0][0] <= clock[0] + seconds:
                clock[0], reason = pending.pop(0)
                return reason
            clock[0] += seconds
            return "timer"

        changes = Mock()
        changes.wait.side_effect = wait
        with patch.object(dual.time, "monotonic", side_effect=lambda: clock[0]):
            dual.wait_for_check(changes, delay, **kwargs)
        return clock[0]

    def test_quiet_minute_renews_wifi_hint_without_network_check(self):
        renew = Mock()
        self.assertEqual(self.simulate_wait(60, renew=renew), 60)
        self.assertEqual(renew.call_count, 2)
        renew.assert_called_with(True)
        self.assertEqual(self.simulate_wait(60), 60)
        self.assertEqual(self.simulate_wait(5), 5)

    def test_events_coalesce_and_do_not_extend_deadline(self):
        events = [(2, "network"), (2.1, "network"), (2.4, "network")]
        self.assertEqual(self.simulate_wait(60, events), 2.5)
        self.assertEqual(self.simulate_wait(60, [(59.9, "network")]), 60)
        self.assertEqual(self.simulate_wait(60, [(1, "settings")]), 1)
        self.assertEqual(self.simulate_wait(60, [(1, "network"), (1.1, "stop")]), 1.1)

    def test_rejection_backoff_survives_spurious_network_events(self):
        events = [(1, "network"), (3, "network")]
        self.assertEqual(self.simulate_wait(15, events, backoff=True), 15)
        events.append((4, "settings"))
        self.assertEqual(self.simulate_wait(15, events, backoff=True), 4)

    def test_healthy_wifi_does_not_keep_short_polling_interval(self):
        self.monitor.config = dual.replace(CONFIG, check_interval_seconds=dual.QUIET_SECONDS)
        plan = policy.NetworkPlan.read(self.radio)
        plan.automatic = True
        plan.save(self.radio)
        self.mock(policy, "signal_preference")
        self.mock(dual, "internet_ok", side_effect=[True, False])
        self.wifi.status.side_effect = [ONLINE, ONLINE]
        runner = dual.WirelessWorker(self.monitor)
        self.assertEqual(runner.cycle(), 60)
        self.assertEqual(runner.cycle(), 5)

    @unittest.skipUnless(sys.platform == "win32", "native Windows notifications")
    def test_windows_settings_event_ignores_status_and_wakes_on_account_change(self):
        import _winapi as win
        stop = win.CreateEventW(0, True, False, None)
        self.addCleanup(win.CloseHandle, stop)
        watcher = dual.WindowsChanges(None, (self.radio.path, self.wired.path), stop, Mock())
        with patch.object(watcher, "_drain", wraps=watcher._drain) as drain, watcher as changes:
            streams = set(changes.sources) - {"settings", "IPv4"}
            self.assertEqual(len({call.args[0] for call in drain.call_args_list}), len(streams))
            self.assertIn("settings", changes.sources)
            self.assertIn("IPv4", changes.sources)
            self.assertIn("System", changes.sources)
            # Isolate file notifications from actual network activity during the test.
            changes.handlers = {h: fn for h, fn in changes.handlers.items()
                                if h == stop or fn.__name__ == "settings"}
            (self.root / "state.json").write_bytes(b"{}")
            self.assertEqual(changes.wait(.15), "timer")
            self.radio.delete()
            self.assertEqual(changes.wait(2), "settings")
            self.radio.save("radio@example", "second", "machine", network="campus")
            self.assertEqual(changes.wait(2), "settings")
            win.SetEvent(stop)
            self.assertEqual(changes.wait(1), "stop")

    @unittest.skipUnless(sys.platform == "win32", "Windows SYSTEM task")
    def test_system_monitor_applies_quiet_interval_to_default_and_dual_mode(self):
        self.mock(dual, "NetworkSignal")
        self.mock(policy, "signal_preference")
        self.wifi.status.side_effect = [ONLINE]
        delays = []
        def finish(changes, delay, **kwargs):
            delays.append(delay)
            raise InterruptedError
        self.mock(dual, "wait_for_check", side_effect=finish)
        def wait_until_both(*args, **kwargs):
            from concurrent.futures import wait
            return wait(args[0], timeout=3)
        self.mock(dual, "wait", side_effect=wait_until_both)
        with self.assertRaises(InterruptedError):
            dual.run_system_monitor(CONFIG, self.wired, Mock())
        self.assertEqual(delays, [60, 60])
        self.radio.delete()
        self.mock(dual, "SrunClient", return_value=self.eth)
        self.eth.config = dual.replace(CONFIG, check_interval_seconds=60)
        with self.assertRaises(InterruptedError):
            dual.run_system_monitor(CONFIG, self.wired, Mock())
        dual.SrunClient.assert_called_once_with(self.eth.config)
        self.assertEqual(delays, [60, 60, 60])

    def test_network_signal_only_publishes_changes_without_account_data(self):
        registry = Mock()
        registry.CreateKey.return_value = nullcontext("key")
        with patch.dict("sys.modules", {"winreg": registry}), patch.object(dual.time, "time_ns", return_value=123):
            signal = dual.NetworkSignal()
            for available in (True, True, False, False, True):
                signal.update(available)
            self.assertEqual(registry.SetValueEx.call_count, 3)
            registry.SetValueEx.assert_called_with("key", "NetworkChange", 0, registry.REG_QWORD, 123)

    def test_signal_write_failure_does_not_block_monitor(self):
        registry = Mock()
        registry.CreateKey.side_effect = PermissionError()
        with patch.dict("sys.modules", {"winreg": registry}):
            signal = dual.NetworkSignal()
            signal.update(False)
            signal.update(False)
            self.assertEqual(registry.CreateKey.call_count, 2)

    def test_offline_signal_precedes_login(self):
        self.monitor.signal = Mock()
        def login(*args):
            self.monitor.signal.update.assert_called_once_with(False)
            return {"ok": True}
        self.wifi.login.side_effect = login
        self.monitor.cycle()
        self.assertEqual(self.monitor.last_action, "online")

    def test_wired_online_does_not_mask_wireless_offline(self):
        dual.LinkMonitor(CONFIG, self.root, False).cycle()
        self.monitor.cycle()
        self.eth.login.assert_not_called()
        self.wifi.login.assert_called_once_with("radio@example", "second", "192.0.2.35")
        self.assertEqual(self.wifi.status.call_count, 2)
        self.assertTrue(self.monitor.state.update.call_args.kwargs["online"])
        self.assertNotEqual(self.monitor.state.path.name, "state.json")

    def test_wired_uses_only_original_account(self):
        self.eth.status.side_effect = [OFFLINE, ONLINE]
        dual.LinkMonitor(CONFIG, self.root, False).cycle()
        self.eth.login.assert_called_once_with("wired@example", "first", "192.0.2.35")
        self.wifi.login.assert_not_called()

    def test_no_cross_use_of_wifi_credentials(self):
        with self.assertRaises(core.CredentialError):
            self.radio.load()
        self.assertEqual(self.wired.load(), ("wired@example", "first"))
        self.assertNotIn(b"campus", self.radio.path.read_bytes())
        self.assertNotIn(b"radio", self.radio.path.read_bytes())

    def test_reject_same_account_with_different_suffix(self):
        with self.assertRaises(core.CredentialError):
            dual.ensure_distinct("Student@dx-uestc", "student@dx")

    def test_other_profile_and_changed_interface_never_log_in(self):
        self.profile.return_value = "unrelated"
        self.monitor.cycle()
        self.assertEqual(self.monitor.state.update.call_args.kwargs["last_action"], "other_network")
        self.profile.return_value = "campus"
        self.wifi.status.side_effect = [OFFLINE]
        self.links.side_effect = [WIFI, ETH]
        self.monitor.cycle()
        self.wifi.login.assert_not_called()

    def test_no_link_does_not_block_or_extend_backoff(self):
        self.links.side_effect = dual.PortalError("not connected")
        for _ in range(3):
            self.assertEqual(self.monitor.cycle(), CONFIG.check_interval_seconds)
        self.client.assert_not_called()

    def test_add_current_network_keeps_original_and_restricts_login(self):
        self.mock(dual, "validate_protected_paths")
        self.mock(dual, "protect_data_directory")
        self.mock(dual, "installed_cli_path", return_value=self.root / "test.exe")
        self.profile.return_value = "campus_5G"
        config = self.root / "config.json"
        original = self.wired.path.read_bytes()
        self.assertEqual(self.radio.load_profile()[2], ("campus",))
        names = dual.add_current_wifi(config, "campus_5G", "campus")
        self.assertEqual(names, ("campus", "campus_5G"))
        self.assertNotIn(b"campus", self.radio.path.read_bytes())
        before = self.radio.path.read_bytes()
        self.assertEqual(dual.add_current_wifi(config, "campus_5G", "campus"), names)
        self.assertEqual(before, self.radio.path.read_bytes())
        self.assertEqual(original, self.wired.path.read_bytes())
        with self.assertRaises(core.CredentialError):
            self.radio.load()
        for name in names:
            self.profile.return_value = name
            self.wifi.status.side_effect = [OFFLINE, ONLINE]
            self.wifi.login.reset_mock()
            self.monitor.cycle()
            self.wifi.login.assert_called_once_with("radio@example", "second", "192.0.2.35")
        for name in ("camp", "campus_5G_extra", "other"):
            self.profile.return_value = name
            self.wifi.status.side_effect = [OFFLINE]
            self.wifi.login.reset_mock()
            self.monitor.cycle()
            self.wifi.login.assert_not_called()

    def test_add_wifi_rejects_unexpected_profile_or_missing_account(self):
        self.mock(dual, "validate_protected_paths")
        self.mock(dual, "protect_data_directory")
        self.mock(dual, "installed_cli_path", return_value=self.root / "test.exe")
        config = self.root / "config.json"
        before = self.radio.path.read_bytes()
        with self.assertRaises(dual.StartupError):
            dual.add_current_wifi(config, "other", "campus")
        with self.assertRaises(core.CredentialError):
            dual.add_current_wifi(config, "campus", "wrong")
        self.assertEqual(before, self.radio.path.read_bytes())
        self.radio.delete()
        with self.assertRaises(core.CredentialError):
            dual.add_current_wifi(config, "campus", "wrong")

    def test_ambiguous_and_online_states_do_not_load_secrets(self):
        self.wifi.status.side_effect = [ONLINE, {"error": "busy"}, core.PortalError("offline?")]
        with patch.object(self.monitor.store, "load_profile") as load:
            for _ in range(3):
                self.monitor.cycle()
            load.assert_not_called()
        self.wifi.login.assert_not_called()

    def test_explicit_rejection_waits_for_saved_account_change(self):
        self.wifi.login.return_value = {"ok": False}
        self.wifi.status.side_effect = [OFFLINE, OFFLINE, OFFLINE, ONLINE]
        self.monitor.cycle()
        self.monitor.cycle()
        self.assertEqual(self.wifi.login.call_count, 1)
        self.assertEqual(self.monitor.state.update.call_args.kwargs["last_action"], "login_rejected")
        self.radio.save("updated@example", "different", "machine", network="campus")
        self.wifi.login.return_value = {"ok": True}
        self.monitor.cycle()
        self.wifi.login.assert_called_with("updated@example", "different", "192.0.2.35")

    def test_acceptance_without_online_status_is_not_success(self):
        self.wifi.status.side_effect = [OFFLINE, OFFLINE]
        self.monitor.cycle()
        self.assertFalse(self.monitor.state.update.call_args.kwargs["online"])

    def test_migrate_legacy_priorities_and_share(self):
        self.mock(dual, "validate_protected_paths")
        self.mock(dual, "protect_data_directory")
        self.mock(dual, "installed_cli_path", return_value=self.root / "test.exe")
        self.mock(dual, "saved_profiles", return_value=("campus_5G", "campus"))
        self.radio.save("radio@example", "second", "machine", network="campus", additional_networks=("campus_5G",))
        self.profile.return_value = "campus_5G"
        dual.enable_backups(self.root / "config.json", "campus_5G", "campus")
        plan = policy.NetworkPlan.read(self.radio)
        self.assertTrue(plan.automatic)
        self.assertEqual(plan.order, ["", "campus_5G", "campus"])
        self.assertEqual(plan.accounts["campus"], plan.accounts["campus_5G"])
        self.assertNotIn("radio@example", repr(plan))
        with self.assertRaises(core.CredentialError):
            self.radio.load()

    def test_each_network_uses_own_account_and_rejection_is_scoped(self):
        plan = policy.NetworkPlan.read(self.radio)
        plan.assign("other", "alt@example", "alt")
        plan.share("third", "campus")
        plan.save(self.radio)
        self.wifi.status.side_effect = [OFFLINE, OFFLINE, ONLINE, OFFLINE]
        self.wifi.login.return_value = {"ok": False}
        self.monitor.cycle()
        self.profile.return_value = "other"
        self.wifi.login.return_value = {"ok": True}
        self.monitor.cycle()
        self.wifi.login.assert_called_with("alt@example", "alt", "192.0.2.35")
        self.profile.return_value = "third"
        self.monitor.cycle()
        self.assertEqual(self.wifi.login.call_count, 2)
        self.assertEqual(self.monitor.last_action, "login_rejected")

    def test_match_again_immediately_before_login(self):
        self.profile.side_effect = ["campus", "other"]
        self.monitor.cycle()
        self.wifi.login.assert_not_called()

    def test_healthy_portal_without_internet_switches_and_recovers(self):
        plan = policy.NetworkPlan.read(self.radio)
        plan.share("backup", "campus")
        plan.automatic = True
        plan.save(self.radio)
        self.mock(policy, "signal_preference")
        self.mock(policy, "saved_profiles", return_value=plan.names)
        connect = self.mock(policy, "connect_profile")
        self.mock(dual, "internet_ok", side_effect=[False, False, True, True])
        self.wifi.status.side_effect = [ONLINE]*4
        runner = dual.WirelessWorker(self.monitor)
        with patch.object(dual.time, "monotonic", side_effect=[10, 20, 28, 210]):
            runner.cycle()
            connect.assert_not_called()
            runner.cycle()
            connect.assert_called_once_with("backup")
            self.profile.return_value = "backup"
            runner.cycle()
            self.assertEqual(connect.call_count, 1)
            runner.cycle()
            connect.assert_called_with("campus")
        self.wifi.login.assert_not_called()

    def test_unknown_network_and_disabled_policy_do_not_switch(self):
        connect = self.mock(policy, "connect_profile")
        self.mock(policy, "signal_preference")
        self.profile.return_value = "unmanaged"
        self.wifi.status.side_effect = [ONLINE]*2
        runner = dual.WirelessWorker(self.monitor)
        runner.cycle()
        plan = policy.NetworkPlan.read(self.radio)
        plan.automatic = True
        plan.save(self.radio)
        runner.cycle()
        self.assertEqual(self.monitor.last_action, "other_network")
        connect.assert_not_called()

    def test_priority_failback_rolls_back_on_unavailable_preferred_network(self):
        self.mock(policy, "saved_profiles", return_value=("backup", "preferred"))
        setter = self.mock(policy, "signal_preference")
        connect = self.mock(policy, "connect_profile")
        selector = policy.WifiSelector()
        order = ("preferred", "", "backup")
        selector.tick(order, "backup", True, 20)
        connect.assert_called_once_with("preferred")
        selector.tick(order, None, False, 24)
        self.assertEqual(connect.call_count, 1)
        selector.tick(order, None, False, 36)
        connect.assert_called_with("backup")
        selector.tick(order, "backup", True, 40)
        self.assertEqual(connect.call_count, 2)
        selector.tick(order, "preferred", True, 230)
        setter.assert_called_with(True)

    def test_missing_preferred_profile_does_not_interrupt_working_backup(self):
        self.mock(policy, "signal_preference")
        self.mock(policy, "saved_profiles", return_value=("main", "backup"))
        connect = self.mock(policy, "connect_profile")
        selector = policy.WifiSelector()
        self.visible.return_value = {"backup"}
        self.assertFalse(selector.tick(("", "main", "backup"), "backup", True, 30))
        connect.assert_not_called()
        self.visible.return_value.add("main")
        self.assertTrue(selector.tick(("", "main", "backup"), "backup", True, 65))
        connect.assert_called_once_with("main")

    def test_switch_to_dual_mode_before_legacy_login(self):
        self.eth.status.return_value = OFFLINE
        should_stop = Mock(side_effect=[False, True])
        core.run_monitor(self.eth, self.wired, Mock(), max_cycles=1, should_stop=should_stop)
        self.eth.login.assert_not_called()

    def test_saving_wifi_does_not_register_task_or_modify_wired_credentials(self):
        app = gui.AutoLoginApp.__new__(gui.AutoLoginApp)
        app._progress = Mock()
        app.data_root, app.config_path, app.base_config = self.root, self.root / "config.json", CONFIG
        self.mock(gui, "installed_cli_path", return_value=self.root / "test.exe")
        self.mock(gui, "validate_protected_paths")
        self.mock(gui, "task_status", return_value={})
        self.mock(gui, "validate_task_status", return_value={"valid": True, "state": "Running"})
        self.mock(gui, "protect_data_directory")
        self.mock(gui, "single_link", return_value=WIFI)
        self.mock(gui, "profile_name", return_value="campus")
        start = self.mock(gui, "run_powershell")
        old = self.wired.path.read_bytes()
        self.radio.save("radio@example", "old", "machine", network="campus", additional_networks=("extra",))
        self.mock(gui, "saved_profiles", return_value=("campus", "extra"))
        self.assertEqual(app._save_wifi("campus", "radio@example", "changed").names, ("campus", "extra"))
        self.assertEqual(policy.NetworkPlan.read(self.radio).accounts["extra"], ("radio@example", "changed"))
        app._save_wifi("campus", "new@example", "new")
        self.assertEqual(self.wired.path.read_bytes(), old)
        plan = policy.NetworkPlan.read(self.radio)
        self.assertEqual(plan.accounts["campus"], ("new@example", "new"))
        self.assertEqual(plan.accounts["extra"], ("radio@example", "changed"))
        start.assert_not_called()
        with self.assertRaises(core.CredentialError):
            app._save_wifi("campus", "wired@example", "anything")
        with self.assertRaises(gui.StartupError):
            app._save_wifi("wrong network", "new@example", "new")
        plan = policy.NetworkPlan.read(self.radio)
        self.assertEqual(plan.accounts["campus"], ("new@example", "new"))
        self.assertEqual(plan.accounts["extra"], ("radio@example", "changed"))


    def test_wired_save_reuses_valid_task_and_starts_ready_task(self):
        app = gui.AutoLoginApp.__new__(gui.AutoLoginApp)
        app.data_root, app.config_path, app.base_config = self.root, self.root / "config.json", CONFIG
        app._progress = Mock()
        app.credentials_configured = True
        self.mock(gui, "installed_cli_path", return_value=self.root / "test.exe")
        self.mock(gui, "validate_protected_paths")
        self.mock(gui, "task_status", return_value={})
        status = self.mock(gui, "validate_task_status", return_value={"valid": True, "state": "Running"})
        protect = self.mock(gui, "protect_data_directory")
        install = self.mock(gui, "install_monitor_task")
        check = self.mock(gui, "run_system_self_test")
        start = self.mock(gui, "run_powershell")
        before = self.radio.path.read_bytes()
        self.assertFalse(app._save_wired(CONFIG, "updated@example", "changed"))
        protect.assert_called_once_with(self.root)
        start.assert_not_called()
        status.return_value = {"valid": True, "state": "Ready"}
        self.assertFalse(app._save_wired(CONFIG, "updated@example", "again"))
        start.assert_called_once()
        self.assertIn("Start-ScheduledTask", start.call_args.args[0])
        self.assertEqual(self.radio.path.read_bytes(), before)
        install.assert_not_called()
        check.assert_not_called()
        status.return_value = {"valid": False}
        check.return_value = (0, {})
        install.return_value = {"valid": True, "state": "Ready"}
        self.assertTrue(app._save_wired(CONFIG, "updated@example", "again"))
        check.assert_called_once()
        install.assert_called_once()
        self.assertEqual(start.call_count, 2)
