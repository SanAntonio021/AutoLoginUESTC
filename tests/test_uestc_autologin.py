from __future__ import annotations

import json
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib import parse


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import uestc_autologin as app  # noqa: E402


class FakeResponse:
    def __init__(self, payload: bytes, url: str = ""):
        self.payload = payload
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, limit: int) -> bytes:
        return self.payload[:limit]

    def geturl(self) -> str:
        return self.url


class FakeOpener:
    def __init__(self):
        self.requests: list[str] = []

    def open(self, req, timeout: float):
        self.requests.append(req.full_url)
        parsed = parse.urlparse(req.full_url)
        query = parse.parse_qs(parsed.query)
        callback = query["callback"][0]
        if parsed.path.endswith("/rad_user_info"):
            payload = {
                "error": "ok",
                "online_ip": "218.194.1.2",
                "user_name": "must-not-be-printed",
                "user_mac": "00:00:00:00:00:00",
            }
        elif parsed.path.endswith("/get_challenge"):
            payload = {
                "error": "ok",
                "challenge": "0123456789abcdef" * 4,
                "client_ip": "218.194.1.2",
            }
        elif parsed.path.endswith("/srun_portal"):
            payload = {
                "error": "ok",
                "res": "ok",
                "suc_msg": "login_ok 202300000000@dx-uestc Dummy#123",
            }
        else:
            raise AssertionError(f"Unexpected endpoint: {parsed.path}")
        return FakeResponse(f"{callback}({json.dumps(payload)})".encode())


class PortalRedirectOpener:
    def __init__(self):
        self.requests: list[str] = []

    def open(self, req, timeout: float):
        self.requests.append(req.full_url)
        parsed = parse.urlparse(req.full_url)
        if parsed.path.endswith("/rad_user_info"):
            return FakeResponse(
                b'<html><meta http-equiv="refresh" content="0;url=/srun_portal_pc?ac_id=1&theme=pro"></html>',
                "https://aaa.uestc.edu.cn/",
            )
        if parsed.path.endswith("/srun_portal_pc"):
            return FakeResponse(
                b'<html><script>var CONFIG = { page : \'account\', ip: \'218.194.1.2\' };</script></html>',
                req.full_url,
            )
        raise AssertionError(f"Unexpected endpoint: {parsed.path}")


class FakeCredentialStore:
    def __init__(self, configured: bool = False):
        self.saved: tuple[str, str, str] | None = None
        self.configured = configured

    def save(self, username: str, password: str, scope: str) -> None:
        self.saved = (username, password, scope)

    def inspect(self) -> dict[str, str | bool]:
        return {"configured": self.configured or self.saved is not None, "scope": "user"}

    def load(self) -> tuple[str, str]:
        return ("student@dx-uestc", "Dummy#123")


class RecoveryFakeClient:
    def __init__(self, statuses: list[dict[str, str]], login_ok: bool = True):
        self.statuses = iter(statuses)
        self.login_ok = login_ok
        self.login_calls = 0
        self.login_ips: list[str] = []
        self.config = test_config()

    def status(self) -> dict[str, str]:
        try:
            return next(self.statuses)
        except StopIteration:
            return {"error": "not_online_error"}

    def login(
        self, username: str, password: str, client_ip: str = ""
    ) -> dict[str, str | bool]:
        self.login_calls += 1
        self.login_ips.append(client_ip)
        return {"ok": self.login_ok, "error": "ok" if self.login_ok else "auth_error"}


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def monotonic(self) -> float:
        self.value += 1.0
        return self.value

    def sleep(self, seconds: int) -> None:
        self.value += seconds


class QuietLogger:
    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


def run_recovery_silently(*args, **kwargs):
    with redirect_stdout(StringIO()):
        return app.run_recovery_test(*args, **kwargs)


def test_config() -> app.AppConfig:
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


class AlgorithmTests(unittest.TestCase):
    def test_custom_base64_known_value(self):
        self.assertEqual(app.custom_base64("abc"), "ZaRk")
        self.assertEqual(app.custom_base64(""), "")

    def test_xencode_matches_upstream_reference_vector(self):
        message = (
            '{"username":"202300000000@dx-uestc","password":"Dummy#123",'
            '"ip":"218.194.1.2","acid":"3","enc_ver":"srun_bx1"}'
        )
        token = "0123456789abcdef" * 4
        expected = (
            "t8ABZaEtUmAhX5I6p7X/GwKHXaDc6qJMhBXhheT9OzuyZctxw3MfZpVWbKW3"
            "OoAJlC4cE2DiDsM71auNoZcibUXVUnzm0cwCwH3eEz37In8y7gN7TlIBZ79Q"
            "GEjgu4BiLoIsJFljMm+iOWnk+28V8wfBEUM="
        )
        self.assertEqual(app.custom_base64(app.xencode(message, token)), expected)

    def test_jsonp_parser(self):
        self.assertEqual(app.parse_jsonp('cb({"error":"ok"});')["error"], "ok")
        self.assertEqual(app.parse_jsonp('{"error":"ok"}')["error"], "ok")
        self.assertEqual(
            app.parse_jsonp(
                '<html><script>var CONFIG = { page : \'account\', ip: \'218.194.1.2\' };</script></html>'
            )["error"],
            "not_online_error",
        )
        self.assertEqual(
            app.parse_jsonp(
                '<html><script>var CONFIG = { page : \'account\', ip: \'218.194.1.2\' };</script></html>'
            )["client_ip"],
            "218.194.1.2",
        )
        self.assertEqual(
            app.parse_jsonp(
                '<html><script>if (true) { var CONFIG = { page : \'success\' }; }</script></html>'
            )["error"],
            "ok",
        )
        self.assertEqual(
            app.parse_jsonp(
                '<html><meta http-equiv="refresh" content="0;url=/srun_portal_pc"></html>'
            )["error"],
            "not_online_error",
        )
        with self.assertRaises(app.PortalError):
            app.parse_jsonp("not-jsonp")


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.opener = FakeOpener()
        self.client = app.SrunClient(test_config(), opener=self.opener)

    def test_status_can_be_sanitized(self):
        raw = self.client.status()
        sanitized = app.sanitize_status(raw, self.client.config.gateway)
        self.assertTrue(sanitized["online"])
        self.assertNotIn("user_name", sanitized)
        self.assertNotIn("user_mac", sanitized)

    def test_status_follows_portal_login_redirect_for_client_ip(self):
        opener = PortalRedirectOpener()
        client = app.SrunClient(test_config(), opener=opener)
        status = client.status()
        self.assertEqual(status["error"], "not_online_error")
        self.assertEqual(status["client_ip"], "218.194.1.2")
        self.assertEqual(len(opener.requests), 2)

    def test_login_uses_challenge_ip_and_hides_plain_password(self):
        result = self.client.login("202300000000", "Dummy#123")
        self.assertTrue(result["ok"])
        self.assertNotIn("202300000000", result["message"])
        self.assertNotIn("Dummy#123", result["message"])
        login_url = self.opener.requests[-1]
        query = parse.parse_qs(parse.urlparse(login_url).query)
        self.assertEqual(query["username"], ["202300000000@dx-uestc"])
        self.assertEqual(query["ip"], ["218.194.1.2"])
        self.assertTrue(query["password"][0].startswith("{MD5}"))
        self.assertTrue(query["info"][0].startswith("{SRBX1}"))
        self.assertNotIn("Dummy#123", login_url)

    def test_login_falls_back_to_gateway_route_ip(self):
        with patch.object(app, "detect_local_ip", return_value="218.194.1.9"):
            result = self.client.login("202300000000", "Dummy#123")
        self.assertTrue(result["ok"])
        challenge_url = self.opener.requests[0]
        query = parse.parse_qs(parse.urlparse(challenge_url).query)
        self.assertEqual(query["ip"], ["218.194.1.9"])

    def test_fully_qualified_username_is_not_rewritten(self):
        self.assertEqual(self.client.normalize_username("student@cmcc"), "student@cmcc")

    def test_status_username_uses_reported_or_fallback_domain(self):
        self.assertEqual(
            app.derive_username_from_status(
                {"error": "ok", "user_name": "student", "domain": "cmcc"},
                "@dx-uestc",
            ),
            "student@cmcc",
        )
        self.assertEqual(
            app.derive_username_from_status(
                {"error": "ok", "user_name": "student"}, "@dx-uestc"
            ),
            "student@dx-uestc",
        )
        self.assertEqual(
            app.derive_username_from_status(
                {"error": "not_online_error", "user_name": "student"},
                "@dx-uestc",
            ),
            "",
        )

    def test_mask_username_never_returns_full_account(self):
        account = "202300000000@dx-uestc"
        masked = app.mask_username(account)
        self.assertEqual(masked, "20********00@dx-uestc")
        self.assertNotEqual(masked, account)

    def test_setup_detects_account_and_never_calls_login(self):
        store = FakeCredentialStore()
        answers = iter([""])
        passwords = iter(["Dummy#123", "Dummy#123"])
        stdout = StringIO()
        with redirect_stdout(stdout):
            result = app.run_setup(
                self.client,
                store,
                "user",
                input_fn=lambda prompt: next(answers),
                password_fn=lambda prompt: next(passwords),
            )
        self.assertEqual(result, 0)
        self.assertEqual(
            store.saved, ("must-not-be-printed@dx-uestc", "Dummy#123", "user")
        )
        self.assertEqual(len(self.opener.requests), 1)
        self.assertTrue(self.opener.requests[0].split("?", 1)[0].endswith("/rad_user_info"))
        self.assertNotIn("must-not-be-printed@dx-uestc", stdout.getvalue())
        self.assertNotIn("Dummy#123", stdout.getvalue())

    def test_recovery_test_waits_for_offline_then_confirms_online(self):
        client = RecoveryFakeClient(
            [
                {"error": "ok", "online_ip": "218.194.1.2"},
                {"error": "ok"},
                {"error": "not_online_error"},
                {"error": "ok"},
            ]
        )
        clock = FakeClock()
        store = FakeCredentialStore(configured=True)
        answers = iter(["y"])
        result = run_recovery_silently(
            client,
            store,
            QuietLogger(),
            timeout_seconds=30,
            poll_seconds=5,
            input_fn=lambda prompt: next(answers),
            sleep_fn=clock.sleep,
            monotonic_fn=clock.monotonic,
        )
        self.assertEqual(result, 0)
        self.assertEqual(client.login_calls, 1)
        self.assertEqual(client.login_ips, ["218.194.1.2"])

    def test_recovery_test_cancel_never_sends_login(self):
        client = RecoveryFakeClient([{"error": "ok"}])
        clock = FakeClock()
        answers = iter(["n"])
        result = run_recovery_silently(
            client,
            FakeCredentialStore(configured=True),
            QuietLogger(),
            timeout_seconds=30,
            poll_seconds=5,
            input_fn=lambda prompt: next(answers),
            sleep_fn=clock.sleep,
            monotonic_fn=clock.monotonic,
        )
        self.assertEqual(result, 4)
        self.assertEqual(client.login_calls, 0)

    def test_recovery_test_timeout_before_offline_never_sends_login(self):
        client = RecoveryFakeClient([{"error": "ok"}] * 10)
        clock = FakeClock()
        answers = iter(["y"])
        result = run_recovery_silently(
            client,
            FakeCredentialStore(configured=True),
            QuietLogger(),
            timeout_seconds=30,
            poll_seconds=5,
            input_fn=lambda prompt: next(answers),
            sleep_fn=clock.sleep,
            monotonic_fn=clock.monotonic,
        )
        self.assertEqual(result, 4)
        self.assertEqual(client.login_calls, 0)


@unittest.skipUnless(os.name == "nt", "Windows DPAPI test")
class CredentialTests(unittest.TestCase):
    def test_user_scope_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            store = app.CredentialStore(Path(directory) / "credentials.dpapi")
            store.save("student", "Dummy#123", "user")
            self.assertEqual(store.inspect(), {"configured": True, "scope": "user"})
            self.assertEqual(store.load(), ("student", "Dummy#123"))
            store.delete()
            self.assertFalse(store.path.exists())

    def test_machine_scope_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            store = app.CredentialStore(Path(directory) / "credentials.dpapi")
            store.save("student", "Dummy#123", "machine")
            self.assertEqual(store.inspect(), {"configured": True, "scope": "machine"})
            self.assertEqual(store.load(), ("student", "Dummy#123"))


if __name__ == "__main__":
    unittest.main()
