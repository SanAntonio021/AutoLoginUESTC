from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest
from urllib import parse


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import uestc_autologin as app  # noqa: E402


class FakeResponse:
    def __init__(self, payload: str, url: str):
        self.payload = payload.encode("utf-8")
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, limit: int) -> bytes:
        return self.payload[:limit]

    def geturl(self) -> str:
        return self.url


class DiscoveryOpener:
    def __init__(self, *, online: bool = True, auth_ip: str = ""):
        self.online = online
        self.auth_ip = auth_ip
        self.requests: list[str] = []

    def open(self, req, timeout: float):
        self.requests.append(req.full_url)
        parsed = parse.urlparse(req.full_url)
        if parsed.path == "/":
            return FakeResponse(
                """
                <html><script>
                var CONFIG = { page: 'account', acid: '1',
                  ip: '218.194.1.2', AuthIP: '%s' };
                </script>
                <select><option value="@dx-uestc">dx</option>
                <option value="@dx">dx2</option></select></html>
                """
                % self.auth_ip,
                "https://aaa.uestc.edu.cn/srun_portal_pc?ac_id=1",
            )
        if parsed.path.endswith("/rad_user_info"):
            callback = parse.parse_qs(parsed.query)["callback"][0]
            payload = (
                {
                    "error": "ok",
                    "user_name": "202300000000",
                    "domain": "dx-uestc",
                    "online_ip": "218.194.1.2",
                }
                if self.online
                else {"error": "not_online_error", "client_ip": "218.194.1.2"}
            )
            return FakeResponse(
                f"{callback}({json.dumps(payload)})", "https://aaa.uestc.edu.cn/cgi-bin/rad_user_info"
            )
        raise AssertionError(parsed.path)


class FinalUrlOpener:
    def __init__(self, final_url: str, body: str = "<html></html>"):
        self.final_url = final_url
        self.body = body
        self.requests: list[str] = []

    def open(self, req, timeout: float):
        self.requests.append(req.full_url)
        return FakeResponse(self.body, self.final_url)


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


class DiscoveryTests(unittest.TestCase):
    def test_discovery_parses_current_portal_without_public_ip_or_account(self):
        opener = DiscoveryOpener(online=True)
        discovery = app.SrunClient(config(), opener=opener).discover()
        self.assertEqual(discovery.auth_gateway, "https://aaa.uestc.edu.cn")
        self.assertEqual(discovery.ac_id, "1")
        self.assertEqual(discovery.domains, ("@dx-uestc", "@dx"))
        self.assertEqual(discovery.username, "202300000000@dx-uestc")
        public = discovery.public_result()
        serialized = json.dumps(public)
        self.assertTrue(public["client_ip_present"])
        self.assertEqual(public["account"], "20********00@dx-uestc")
        self.assertNotIn("client_ip", public)
        self.assertNotIn("218.194.1.2", serialized)
        self.assertNotIn("202300000000@dx-uestc", serialized)
        self.assertEqual(len(opener.requests), 2)

    def test_discovery_offline_keeps_supported_domain_choices(self):
        discovery = app.SrunClient(
            config(), opener=DiscoveryOpener(online=False)
        ).discover()
        self.assertFalse(discovery.online)
        self.assertEqual(discovery.username, "")
        self.assertEqual(discovery.domains, ("@dx-uestc", "@dx"))

    def test_cross_origin_final_redirect_is_rejected(self):
        opener = FinalUrlOpener("https://evil.example/login")
        with self.assertRaisesRegex(app.PortalError, "cross-origin"):
            app.SrunClient(config(), opener=opener).discover()
        self.assertEqual(len(opener.requests), 1)

    def test_cross_origin_meta_refresh_is_rejected_before_follow(self):
        opener = FinalUrlOpener(
            "https://aaa.uestc.edu.cn/",
            '<html><meta http-equiv="refresh" content="0;url=https://evil.example/login"></html>',
        )
        with self.assertRaisesRegex(app.PortalError, "cross-origin"):
            app.SrunClient(config(), opener=opener).discover()
        self.assertEqual(len(opener.requests), 1)

    def test_cross_origin_auth_ip_is_rejected(self):
        opener = DiscoveryOpener(auth_ip="evil.example")
        with self.assertRaisesRegex(app.PortalError, "cross-origin"):
            app.SrunClient(config(), opener=opener).discover()
        self.assertEqual(len(opener.requests), 1)

    def test_same_origin_compares_scheme_host_and_effective_port(self):
        self.assertEqual(
            app.require_same_origin(
                "https://aaa.uestc.edu.cn", "/srun_portal_pc"
            ),
            "https://aaa.uestc.edu.cn/srun_portal_pc",
        )
        with self.assertRaises(app.PortalError):
            app.require_same_origin(
                "https://aaa.uestc.edu.cn", "http://aaa.uestc.edu.cn/"
            )

    def test_config_rejects_http_paths_and_embedded_identity(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            base = config().to_dict()
            for gateway in (
                "http://aaa.uestc.edu.cn",
                "https://aaa.uestc.edu.cn/path",
                "https://student@example.com",
            ):
                base["gateway"] = gateway
                path.write_text(json.dumps(base), encoding="utf-8")
                with self.assertRaises(app.ConfigError):
                    app.AppConfig.load(path)

            base = config().to_dict()
            base["retry_max_seconds"] = float("nan")
            path.write_text(json.dumps(base), encoding="utf-8")
            with self.assertRaises(app.ConfigError):
                app.AppConfig.load(path)

    def test_default_and_release_monitor_interval_are_ten_seconds(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps({"gateway": "https://aaa.uestc.edu.cn"}),
                encoding="utf-8",
            )
            self.assertEqual(app.AppConfig.load(path).check_interval_seconds, 10)

        release_config = app.AppConfig.load(PROJECT_ROOT / "config.json")
        self.assertEqual(release_config.check_interval_seconds, 10)


if __name__ == "__main__":
    unittest.main()
