"""Offline tests. No real login, browser launch, adapter or task changes."""

import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

import autologinuestc_wifi as wifi


LINK = wifi.Link(7, "192.0.2.10")
PORTAL = wifi.Portal("192.0.2.20", "1")
REDIRECT = (302, "http://192.0.2.20/dx_1.html?wlanuserip=192.0.2.35&extra=discard", b"")
LOGIN = (200, "", b'<html><input type="password"></html>')
ONLINE = (200, "", b"Microsoft Connect Test")


class WifiTests(unittest.TestCase):
    def test_wireless_socket_is_pinned_before_connect(self):
        with patch.object(socket, "socket") as factory:
            LINK.connect(PORTAL.ip, 443)
            self.assertEqual(factory.return_value.method_calls, [
                call.settimeout(wifi.TIMEOUT),
                call.setsockopt(socket.IPPROTO_IP, wifi.IP_UNICAST_IF, struct.pack("!I", 7)),
                call.bind((LINK.source, 0)),
                call.connect((PORTAL.ip, 443)),
            ])

    def test_binding_failure_never_falls_back_to_default_route(self):
        with patch.object(socket, "socket") as factory:
            sock = factory.return_value
            sock.bind.side_effect = OSError()
            with self.assertRaises(OSError):
                LINK.connect(PORTAL.ip, 443)
            sock.connect.assert_not_called()
            sock.close.assert_called_once()

    @patch.object(wifi, "ipv4", side_effect=["192.0.2.3", PORTAL.ip])
    @patch.object(wifi, "request", side_effect=[REDIRECT, LOGIN])
    def test_redirect_verifies_form_over_wifi_without_forwarding_query(self, request, resolve):
        self.assertEqual(wifi.detect(LINK), PORTAL)
        self.assertEqual(request.call_args_list, [
            call(LINK, wifi.PROBE, "192.0.2.3", "/connecttest.txt", False),
            call(LINK, wifi.PORTAL, PORTAL.ip, "/srun_portal_pc?ac_id=1", True),
        ])
        self.assertEqual(PORTAL.url, "https://aaa.uestc.edu.cn/srun_portal_pc?ac_id=1")

    @patch.object(wifi, "ipv4", return_value=PORTAL.ip)
    def test_online_or_unrelated_hotspot_never_opens_a_login_page(self, resolve):
        for response in (
            ONLINE,
            (302, "http://hotel.example/dx_1.html", b""),
            (302, "https://aaa.uestc.edu.cn.example/index_1.html", b""),
            (302, "http://aaa.uestc.edu.cn:8080/dx_1.html", b""),
            (302, "http://user@aaa.uestc.edu.cn/dx_1.html", b""),
            (302, "http://aaa.uestc.edu.cn/not-campus", b""),
        ):
            with self.subTest(response=response), patch.object(wifi, "request", return_value=response) as get:
                self.assertIsNone(wifi.detect(LINK))
                get.assert_called_once()

    @patch.object(wifi, "ipv4", return_value=PORTAL.ip)
    def test_missing_form_is_not_a_success(self, resolve):
        with patch.object(wifi, "request", side_effect=[REDIRECT, (200, "", b"error")]):
            with self.assertRaises(OSError):
                wifi.detect(LINK)

    def test_fake_ip_is_not_a_physical_endpoint(self):
        with patch.object(socket, "gethostbyname", return_value="198.18.0.2"):
            with self.assertRaises(OSError):
                wifi.ipv4(wifi.PROBE)

    def test_isolated_browser_keeps_campus_https_and_maps_only_that_site(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            wifi.os.environ, {"ProgramFiles(x86)": directory}
        ):
            root = Path(directory)
            edge = root / "Microsoft/Edge/Application/msedge.exe"
            edge.parent.mkdir(parents=True)
            edge.touch()
            with wifi.PortalWindow(LINK, PORTAL) as server:
                cmd = server.browser_command(root / "isolated")
                host, port = server.server_address
                self.assertEqual(host, "127.0.0.1")
                self.assertIn(f"--host-resolver-rules=MAP {wifi.PORTAL}:443 127.0.0.1:{port}", cmd)
                self.assertIn("--app=" + PORTAL.url, cmd)
                self.assertIn("--inprivate", cmd)
                self.assertFalse(any("ignore-certificate" in arg for arg in cmd))

    @patch.object(wifi, "is_system_account", return_value=False)
    @patch.object(wifi, "wireless_links", return_value={LINK})
    @patch.object(wifi, "open_page")
    def test_check_only_never_launches_browser(self, launch, links, system):
        with patch.object(sys, "platform", "win32"), patch.object(sys, "argv", ["wifi", "--check"]):
            for result, expected in [(PORTAL, 0), (None, 1)]:
                with patch.object(wifi, "detect", return_value=result):
                    self.assertEqual(wifi.main(), expected)
            launch.assert_not_called()

    def test_no_ui_in_system_session(self):
        with patch.object(sys, "platform", "win32"), patch.object(wifi, "is_system_account", return_value=True):
            self.assertEqual(wifi.main(), 2)
