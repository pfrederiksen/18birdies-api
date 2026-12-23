"""Invented protocol responses only; no live accounts or network access."""

import contextlib
import getpass
import http.client
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import warnings

from eighteenbirdies import client
from eighteenbirdies import direct as d
from eighteenbirdies.retrieval import (
    EMAIL_VERIFICATION_REASON,
    OFFICIAL_FLOW_ERROR,
    RetrievalError,
)

PASSWORD_LOGIN_ASSETS = (
    '<html><script src="/_astro/SignIn.example.js"></script></html>',
    ["https://18birdies.com/_astro/SignIn.example.js"],
    [
        'c.password=p;fetch("/usercentral/api/user/userLogin",c);'
        'fetch("/usercentral/api/user/getMyData",{});'
    ],
)
EMAIL_VERIFICATION_ASSETS = (
    '<html><script src="/_astro/DownloadAccountData.example.js"></script></html>',
    [
        "https://18birdies.com/_astro/DownloadAccountData.example.js",
        "https://18birdies.com/_astro/SignIn.example.js",
    ],
    [
        'import"./SignIn.example.js";e(y,{emailVerification:!0,btnText:"Request My Data"});'
        "/* invented@example.invalid PIN-000000 */",
        'fetch("/usercentral/api/user/sendVerificationCode",{account:"invented@example.invalid"});'
        "T?(c.verificationCode=p):c.password=p;"
        'fetch("/usercentral/api/user/userLogin",c);',
    ],
)
REPLACED_LOGIN_ASSETS = (
    '<html><script src="/_astro/SignIn.example.js"></script></html>',
    ["https://18birdies.com/_astro/SignIn.example.js"],
    [
        'fetch("/usercentral/api/user/sendVerificationCode",{account:"invented@example.invalid"});'
        "c.verificationCode=PIN-000000;"
        'fetch("/usercentral/api/user/userLogin",c);',
    ],
)

SAMPLE = Path(__file__).resolve().parents[1] / "examples/synthetic-export.json"
ACCOUNT, PASSWORD, TOKEN = "invented@example.invalid", "INVENTED-SECRET", "INVENTED-TOKEN"


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.output = Path(self.directory.name) / "new.json"
        self.guard = contextlib.ExitStack()
        self.addCleanup(self.guard.close)
        self.guard.enter_context(
            patch.dict(os.environ, {"DEBUG": "", "PWDEBUG": "", "SSLKEYLOGFILE": ""})
        )
        self.guard.enter_context(
            patch.object(d, "_read_public_assets", return_value=PASSWORD_LOGIN_ASSETS)
        )

    def test_default_cli_protocol_and_parse_same_file(self):
        with patch.object(d, "_credentials", return_value=(ACCOUNT, PASSWORD)):
            with patch.object(
                d, "_post", side_effect=[json.dumps({"token": TOKEN}).encode(), SAMPLE.read_bytes()]
            ) as post:
                output, errors = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                    self.assertEqual(client.main(["retrieve", "--output", str(self.output)]), 0)
        first, second = post.call_args_list
        self.assertEqual(
            first.args[:3], (d.LOGIN_PATH, {"account": ACCOUNT, "password": PASSWORD}, None)
        )
        self.assertEqual(set(first.args[1]), {"account", "password"})
        self.assertEqual(first.args[4], d.AUTH_MAX_BYTES)
        self.assertEqual(second.args[:3], (d.EXPORT_PATH, {}, TOKEN))
        self.assertEqual(first.args[3], second.args[3])
        self.assertEqual(second.args[4], client.MAX_BYTES)
        for secret in (ACCOUNT, PASSWORD, TOKEN):
            self.assertNotIn(secret, output.getvalue() + errors.getvalue())
        self.assertIn("full account archive", errors.getvalue())
        self.assertIn('"golf_only": false', output.getvalue())
        self.assertEqual(self.output.read_bytes(), SAMPLE.read_bytes())
        self.assertEqual(
            client.EighteenBirdiesClient.from_export(self.output).summary()["rounds"], 1
        )
        if os.name != "nt":
            self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)

    def test_secure_input_and_no_echo_fallback(self):
        with patch.object(d.sys.stdin, "isatty", return_value=True):
            with patch.object(d.sys.stderr, "isatty", return_value=True):
                with patch.object(d.getpass, "getpass", side_effect=[ACCOUNT, PASSWORD]) as prompt:
                    self.assertEqual(d._credentials(), (ACCOUNT, PASSWORD))
                    self.assertEqual(prompt.call_count, 2)

                def insecure(*args, **kwargs):
                    warnings.warn("SECRET", getpass.GetPassWarning, stacklevel=2)

                with patch.object(d.getpass, "getpass", side_effect=insecure):
                    with self.assertRaisesRegex(RetrievalError, "Secure hidden"):
                        d._credentials()
        with patch.object(d.sys.stdin, "isatty", return_value=False):
            with patch.object(d.getpass, "getpass") as prompt:
                with self.assertRaisesRegex(RetrievalError, "interactive terminal"):
                    d._credentials()
                prompt.assert_not_called()

    def test_invalid_credentials_are_not_sent(self):
        for account, password in (("+15555555555", "secret"), (ACCOUNT, ""), ("a b@c", PASSWORD)):
            with patch.object(d.sys.stdin, "isatty", return_value=True):
                with patch.object(d.sys.stderr, "isatty", return_value=True):
                    with patch.object(d.getpass, "getpass", side_effect=[account, password]):
                        with patch.object(d, "_post") as post:
                            with self.assertRaises(RetrievalError):
                                d.retrieve_direct(self.output)
                        post.assert_not_called()

    def test_unknown_or_challenge_authentication_never_requests_export(self):
        responses = [
            b"not JSON SECRET",
            b"[]",
            b"{}",
            b'{"result":"INVALID_ACCOUNT_OR_PASSWORD"}',
            b'{"result":"MFA_REQUIRED"}',
            b'{"token":"x","captchaRequired":true}',
            b'{"token":"header\\r\\ninjection"}',
            b'{"token":17}',
        ]
        for response in responses:
            with self.subTest(response=response):
                with patch.object(d, "_credentials", return_value=(ACCOUNT, PASSWORD)):
                    with patch.object(d, "_post", return_value=response) as post:
                        with self.assertRaises(RetrievalError) as caught:
                            d.retrieve_direct(self.output)
                self.assertNotIn("SECRET", str(caught.exception))
                self.assertEqual(post.call_count, 1)
                self.assertFalse(self.output.exists())

    def test_failures_redacted_no_retries_or_files(self):
        for error in (
            OSError(PASSWORD),
            TimeoutError(TOKEN),
            http.client.HTTPException(ACCOUNT),
            KeyboardInterrupt(),
        ):
            with self.subTest(error=type(error)):
                with patch.object(d, "_credentials", return_value=(ACCOUNT, PASSWORD)):
                    with patch.object(d, "_post", side_effect=error) as post:
                        output, errors = io.StringIO(), io.StringIO()
                        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                            self.assertEqual(
                                client.main(["retrieve", "--output", str(self.output)]), 2
                            )
                self.assertEqual(post.call_count, 1)
                self.assertNotIn("Traceback", errors.getvalue())
                for secret in (ACCOUNT, PASSWORD, TOKEN):
                    self.assertNotIn(secret, output.getvalue() + errors.getvalue())
                self.assertEqual(list(self.output.parent.iterdir()), [])

    def test_bad_archive_is_not_published(self):
        with patch.object(d, "_credentials", return_value=(ACCOUNT, PASSWORD)):
            with patch.object(d, "_post", side_effect=[b'{"token":"invented"}', b'{"myData":']):
                with self.assertRaisesRegex(RetrievalError, "validation"):
                    d.retrieve_direct(self.output)
        self.assertEqual(list(self.output.parent.iterdir()), [])

    def test_preflight_refuses_overwrite_before_prompt_or_network(self):
        self.output.write_bytes(b"keep")
        with patch.object(d, "_credentials") as prompt, patch.object(d, "_post") as post:
            with self.assertRaises(RetrievalError):
                d.retrieve_direct(self.output)
        prompt.assert_not_called()
        post.assert_not_called()
        self.assertEqual(self.output.read_bytes(), b"keep")

    def connection(self, *, status=200, data=b'{"token":"invented"}', headers=None):
        connection = MagicMock()
        response = connection.getresponse.return_value
        response.status = status
        headers = {"Content-Type": "application/json", **(headers or {})}
        response.getheader.side_effect = lambda key, default=None: headers.get(key, default)
        response.read1.side_effect = [data, b""]
        return connection

    def test_https_wire_contract_and_close(self):
        connection = self.connection()
        with patch.object(d.http.client, "HTTPSConnection", return_value=connection) as constructor:
            with patch.object(d.time, "monotonic", return_value=0):
                d._post(d.EXPORT_PATH, {}, TOKEN, 300, 1024)
        constructor.assert_called_once_with("18birdies.com", timeout=30.0)
        args, kwargs = connection.request.call_args
        self.assertEqual(args, ("POST", d.EXPORT_PATH))
        self.assertEqual(json.loads(kwargs["body"]), {})
        self.assertEqual(kwargs["headers"]["Token"], TOKEN)
        self.assertNotIn("Cookie", kwargs["headers"])
        connection.close.assert_called_once()
        connection.set_debuglevel.assert_called_once_with(0)
        connection.sock.settimeout.assert_called_with(30.0)

    def test_http_denial_redirect_and_response_limits(self):
        cases = [
            (401, {}, b""),
            (403, {}, b""),
            (429, {}, b""),
            (302, {}, b""),
            (500, {}, b""),
            (200, {"Content-Type": "text/html"}, b"CAPTCHA"),
            (200, {"Content-Encoding": "gzip"}, b"compressed"),
            (200, {"Content-Length": "9999"}, b"x"),
            (200, {"Content-Length": "bad"}, b"x"),
            (200, {"Content-Length": "-1"}, b"x"),
            (200, {"Content-Length": "2"}, b"x"),
            (200, {}, b""),
            (200, {}, b"x" * 101),
        ]
        for status, headers, data in cases:
            with self.subTest(status=status, headers=headers):
                connection = self.connection(status=status, headers=headers, data=data)
                with patch.object(d.http.client, "HTTPSConnection", return_value=connection):
                    with patch.object(d.time, "monotonic", return_value=0):
                        with self.assertRaises(RetrievalError):
                            d._post(d.EXPORT_PATH, {}, TOKEN, 300, 100)
                connection.close.assert_called_once()
                self.assertEqual(connection.request.call_count, 1)

    def test_network_deadline_covers_both_requests_and_reads(self):
        with patch.object(d.time, "monotonic", return_value=301):
            with patch.object(d.http.client, "HTTPSConnection") as constructor:
                with self.assertRaises(TimeoutError):
                    d._post(d.LOGIN_PATH, {}, None, 300, 100)
            constructor.assert_not_called()
        connection = self.connection()
        with patch.object(d.http.client, "HTTPSConnection", return_value=connection):
            with patch.object(d.time, "monotonic", side_effect=[0, 1, 2, 301]):
                with self.assertRaises(TimeoutError):
                    d._post(d.EXPORT_PATH, {}, TOKEN, 300, 100)
        connection.close.assert_called_once()

    def test_connection_close_response_retains_body_socket_deadline(self):
        connection = self.connection()
        transport = connection.sock
        response = connection.getresponse.return_value

        def detach():
            connection.sock = None
            return response

        connection.getresponse.side_effect = detach
        with patch.object(d.http.client, "HTTPSConnection", return_value=connection):
            with patch.object(d.time, "monotonic", return_value=0):
                d._post(d.EXPORT_PATH, {}, TOKEN, 300, 100)
        transport.settimeout.assert_called_with(30.0)
        response.close.assert_called_once()
        connection.close.assert_called_once()

    def test_final_read_cannot_succeed_after_network_deadline(self):
        connection = self.connection()
        with patch.object(d.http.client, "HTTPSConnection", return_value=connection):
            with patch.object(d.time, "monotonic", side_effect=[0, 1, 2, 3, 301]):
                with self.assertRaises(TimeoutError):
                    d._post(d.EXPORT_PATH, {}, TOKEN, 300, 100)
        connection.getresponse.return_value.close.assert_called_once()
        connection.close.assert_called_once()

    def test_email_verification_stops_before_password_post(self):
        for assets, unattended in (
            (EMAIL_VERIFICATION_ASSETS, False),
            (EMAIL_VERIFICATION_ASSETS, True),
            (REPLACED_LOGIN_ASSETS, False),
            (REPLACED_LOGIN_ASSETS, True),
        ):
            with self.subTest(unattended=unattended, assets=assets[2][0][:24]):
                with patch.object(d, "_read_public_assets", return_value=assets):
                    with patch.object(d, "_credentials") as prompt:
                        with patch.object(d, "_post") as post:
                            with self.assertRaises(RetrievalError) as caught:
                                d.retrieve_direct(self.output, _unattended=unattended)
                self.assertEqual(str(caught.exception), OFFICIAL_FLOW_ERROR)
                if unattended:
                    self.assertEqual(caught.exception.reason, EMAIL_VERIFICATION_REASON)
                else:
                    self.assertIsNone(caught.exception.reason)
                self.assertNotIn(EMAIL_VERIFICATION_REASON, str(caught.exception))
                for secret in ("invented@example.invalid", "PIN-000000", "INVENTED-SECRET"):
                    self.assertNotIn(secret, str(caught.exception))
                prompt.assert_not_called()
                post.assert_not_called()
                self.assertFalse(self.output.exists())

    def test_cli_stops_before_prompt_when_email_verification_is_required(self):
        for assets in (EMAIL_VERIFICATION_ASSETS, REPLACED_LOGIN_ASSETS):
            with self.subTest(assets=assets[1][-1]):
                output, errors = io.StringIO(), io.StringIO()
                with patch.object(d, "_read_public_assets", return_value=assets):
                    with patch.object(d, "_credentials") as prompt:
                        with patch.object(d, "_post") as post:
                            with (
                                contextlib.redirect_stdout(output),
                                contextlib.redirect_stderr(errors),
                            ):
                                code = client.main(["retrieve", "--output", str(self.output)])
                self.assertEqual(code, 2)
                self.assertEqual(output.getvalue(), "")
                self.assertEqual(
                    errors.getvalue().splitlines(),
                    [f"18Birdies retrieval error: {OFFICIAL_FLOW_ERROR}"],
                )
                for secret in ("invented@example.invalid", "PIN-000000", "sendVerificationCode"):
                    self.assertNotIn(secret, errors.getvalue())
                prompt.assert_not_called()
                post.assert_not_called()
                self.assertFalse(self.output.exists())

    def test_empty_public_assets_do_not_post_a_password(self):
        with patch.object(d, "_read_public_assets", return_value=("<html></html>", [], [])):
            with patch.object(d, "_credentials") as prompt:
                with patch.object(d, "_post") as post:
                    with self.assertRaisesRegex(
                        RetrievalError, "Official service returned an error"
                    ):
                        d.retrieve_direct(self.output)
        prompt.assert_not_called()
        post.assert_not_called()

    def test_public_asset_failure_is_redacted_and_does_not_post(self):
        with patch.object(d, "_read_public_assets", side_effect=OSError(PASSWORD)):
            with patch.object(d, "_post") as post:
                with self.assertRaisesRegex(RetrievalError, "Secure HTTP request failed") as caught:
                    d.retrieve_direct(self.output)
        self.assertNotIn(PASSWORD, str(caught.exception))
        self.assertIsNone(caught.exception.reason)
        post.assert_not_called()

    def test_response_challenge_keeps_the_official_flow_sentence_after_one_post(self):
        with patch.object(d, "_credentials", return_value=(ACCOUNT, PASSWORD)):
            with patch.object(d, "_post", return_value=b'{"result":"MFA_REQUIRED"}') as post:
                with self.assertRaises(RetrievalError) as caught:
                    d.retrieve_direct(self.output)
        self.assertEqual(str(caught.exception), OFFICIAL_FLOW_ERROR)
        self.assertIsNone(caught.exception.reason)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.args[0], d.LOGIN_PATH)

    def test_cli_ignores_a_reason_that_is_not_the_stable_token(self):
        leaked = RetrievalError(OFFICIAL_FLOW_ERROR, reason="invented@example.invalid PIN-000000")
        self.assertEqual(
            client._cli_error(leaked),
            f"18Birdies retrieval error: {OFFICIAL_FLOW_ERROR}",
        )
        self.assertNotIn("example.invalid", client._cli_error(leaked))
        self.assertNotIn("PIN-000000", client._cli_error(leaked))
        official = RetrievalError(OFFICIAL_FLOW_ERROR, reason=EMAIL_VERIFICATION_REASON)
        self.assertEqual(
            client._cli_error(official).splitlines(),
            [
                f"18Birdies retrieval error: {OFFICIAL_FLOW_ERROR}",
                EMAIL_VERIFICATION_REASON,
            ],
        )


class PublicAssetGateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.output = Path(self.directory.name) / "new.json"
        self.guard = contextlib.ExitStack()
        self.addCleanup(self.guard.close)
        self.guard.enter_context(
            patch.dict(os.environ, {"DEBUG": "", "PWDEBUG": "", "SSLKEYLOGFILE": ""})
        )

    def connection(self, spec):
        connection = MagicMock()

        def request(method, path, body=None, headers=None):
            connection.sent = (method, path, body, dict(headers or {}))

        connection.request.side_effect = request

        def getresponse():
            response = MagicMock()
            response.status = spec["status"]
            headers = spec.get("headers", {})
            response.getheader.side_effect = lambda key, default=None: headers.get(key, default)
            response.read1.side_effect = [spec.get("data", b""), b""]
            return response

        connection.getresponse.side_effect = getresponse
        return connection

    def test_public_get_never_requests_login_export_or_send_code(self):
        factory = MagicMock()
        deadline = d.time.monotonic() + 30
        for path in (
            d.LOGIN_PATH,
            d.EXPORT_PATH,
            "/usercentral/api/user/sendVerificationCode",
            "https://evil.example/steal.js",
            "https://user:secret@18birdies.com/file.js",
            "https://18birdies.com:444/file.js",
        ):
            url = path if path.startswith("http") else f"https://18birdies.com{path}"
            with self.subTest(url=url):
                with self.assertRaises(RetrievalError):
                    d._public_get(url, deadline, connection_factory=factory)
        factory.assert_not_called()

    def test_recorded_public_get_has_no_body_token_or_cookie(self):
        seen = {}

        def factory(host, timeout):
            connection = self.connection({"status": 200, "data": b"asset"})
            original = connection.request.side_effect

            def request(method, path, body=None, headers=None):
                seen["call"] = (method, path, body, headers)
                return original(method, path, body=body, headers=headers)

            connection.request.side_effect = request
            seen["connection"] = connection
            self.assertEqual(host, "18birdies.com")
            self.assertGreater(timeout, 0)
            return connection

        self.assertEqual(
            d._public_get(
                "https://18birdies.com/download-account-data/?v=1",
                d.time.monotonic() + 30,
                connection_factory=factory,
            ),
            "asset",
        )
        method, path, body, headers = seen["call"]
        self.assertEqual(method, "GET")
        self.assertEqual(path, "/download-account-data/?v=1")
        self.assertIsNone(body)
        self.assertNotIn("Token", headers)
        self.assertNotIn("Cookie", headers)
        self.assertNotIn("Authorization", headers)
        seen["connection"].close.assert_called_once()
        seen["connection"].set_debuglevel.assert_called_once_with(0)

    def test_public_get_refuses_off_host_redirect_and_send_code_redirect(self):
        for location in (
            "https://evil.example/steal.js",
            "https://18birdies.com/usercentral/api/user/sendVerificationCode",
            "https://18birdies.com/usercentral/api/user/userLogin",
        ):
            with self.subTest(location=location):
                calls = []

                def factory(host, timeout, location=location, calls=calls):
                    calls.append(host)
                    return self.connection({"status": 302, "headers": {"Location": location}})

                with self.assertRaises(RetrievalError):
                    d._public_get(
                        "https://18birdies.com/download-account-data/",
                        d.time.monotonic() + 30,
                        connection_factory=factory,
                    )
                self.assertEqual(calls, ["18birdies.com"])

    def test_public_get_follows_one_same_host_redirect(self):
        specs = [
            {
                "status": 302,
                "headers": {"Location": "https://18birdies.com/_astro/SignIn.example.js"},
            },
            {"status": 200, "data": b"c.password=p"},
        ]
        calls = []

        def factory(host, timeout):
            calls.append(host)
            return self.connection(specs.pop(0))

        text = d._public_get(
            "https://18birdies.com/download-account-data/",
            d.time.monotonic() + 30,
            connection_factory=factory,
        )
        self.assertEqual(text, "c.password=p")
        self.assertEqual(calls, ["18birdies.com", "18birdies.com"])

    def test_public_get_stops_after_too_many_redirects(self):
        calls = []

        def factory(host, timeout):
            calls.append(host)
            return self.connection(
                {
                    "status": 302,
                    "headers": {"Location": "https://18birdies.com/download-account-data/"},
                }
            )

        with self.assertRaisesRegex(RetrievalError, "Redirect refused"):
            d._public_get(
                "https://18birdies.com/download-account-data/",
                d.time.monotonic() + 30,
                connection_factory=factory,
            )
        self.assertEqual(len(calls), d._MAX_PUBLIC_REDIRECTS + 1)
        self.assertTrue(all(host == "18birdies.com" for host in calls))

    def test_public_get_refuses_bad_responses_without_keeping_a_body(self):
        cases = [
            {"status": 500, "data": b"SECRET-BODY"},
            {"status": 200, "headers": {"Content-Encoding": "gzip"}, "data": b"SECRET-BODY"},
            {"status": 200, "headers": {"Content-Length": "bad"}, "data": b"x"},
            {"status": 200, "headers": {"Content-Length": "0"}, "data": b""},
            {"status": 200, "headers": {"Content-Length": str(d.PUBLIC_ASSET_MAX_BYTES + 1)}},
            {"status": 200, "headers": {"Content-Length": "4"}, "data": b"ab"},
            {"status": 200, "data": b""},
            {"status": 302, "headers": {"Location": "https://18birdies.com/has space.js"}},
        ]
        for spec in cases:
            with self.subTest(spec=spec):
                with self.assertRaises(RetrievalError) as caught:
                    d._public_get(
                        "https://18birdies.com/download-account-data/",
                        d.time.monotonic() + 30,
                        connection_factory=lambda host, timeout, spec=spec: self.connection(spec),
                    )
                self.assertNotIn("SECRET-BODY", str(caught.exception))

    def test_email_verification_page_stops_before_any_post(self):
        pages = {
            "/download-account-data/": (
                '<html><script src="/_astro/DownloadAccountData.example.js"></script></html>'
            ),
            "/_astro/DownloadAccountData.example.js": (
                'import"./SignIn.example.js";e(y,{emailVerification:!0});'
                "/* invented@example.invalid PIN-000000 */"
            ),
            "/_astro/SignIn.example.js": (
                "fetch('/usercentral/api/user/sendVerificationCode',{account:'invented@example.invalid'});"
                "T?(c.verificationCode=p):c.password=p;"
                "fetch('/usercentral/api/user/userLogin',c);"
            ),
        }
        recorded = []

        def factory(host, timeout):
            connection = MagicMock()

            def request(method, path, body=None, headers=None):
                recorded.append((method, path, body, headers))
                connection.path = path

            connection.request.side_effect = request

            def getresponse():
                response = MagicMock()
                response.status = 200
                response.getheader.side_effect = lambda key, default=None: {
                    "Content-Type": "text/html"
                }.get(key, default)
                data = pages[connection.path].encode()
                response.read1.side_effect = [data, b""]
                return response

            connection.getresponse.side_effect = getresponse
            self.assertEqual(host, "18birdies.com")
            return connection

        with patch.object(d, "_credentials") as prompt:
            with patch.object(d, "_post") as post:
                with self.assertRaises(RetrievalError) as caught:
                    d.retrieve_direct(self.output, _connection_factory=factory, _unattended=True)
        self.assertEqual(str(caught.exception), OFFICIAL_FLOW_ERROR)
        self.assertEqual(caught.exception.reason, EMAIL_VERIFICATION_REASON)
        prompt.assert_not_called()
        post.assert_not_called()
        self.assertTrue(recorded)
        for method, path, body, headers in recorded:
            self.assertEqual(method, "GET")
            self.assertIsNone(body)
            self.assertNotIn("Token", headers)
            self.assertNotIn("sendVerificationCode", path)
            self.assertNotIn("userLogin", path)
        joined = "".join(path for _method, path, _body, _headers in recorded)
        self.assertNotIn("invented@example.invalid", joined)
        self.assertNotIn("PIN-000000", joined)
        self.assertFalse(self.output.exists())

    def test_oversized_public_asset_is_refused(self):
        payload = b"x" * (d.PUBLIC_ASSET_MAX_BYTES + 1)
        with self.assertRaisesRegex(RetrievalError, "exceeds its byte limit"):
            d._public_get(
                "https://18birdies.com/download-account-data/",
                d.time.monotonic() + 30,
                connection_factory=lambda host, timeout: self.connection(
                    {"status": 200, "data": payload}
                ),
            )

    def test_expired_deadline_does_not_connect_or_prompt(self):
        with patch.object(d.time, "monotonic", side_effect=[0, 10**9]):
            with patch.object(d, "_credentials") as prompt:
                with patch.object(d.http.client, "HTTPSConnection") as constructor:
                    with self.assertRaisesRegex(RetrievalError, "Network timeout"):
                        d.retrieve_direct(self.output)
        constructor.assert_not_called()
        prompt.assert_not_called()


class EmailVerificationDirectTests(unittest.TestCase):
    FULL_EMAIL_ASSETS = (
        '<html><script src="/_astro/DownloadAccountData.example.js"></script></html>',
        [
            "https://18birdies.com/_astro/DownloadAccountData.example.js",
            "https://18birdies.com/_astro/SignIn.example.js",
        ],
        [
            'import"./SignIn.example.js";e(y,{emailVerification:!0,btnText:"Request My Data"});'
            'fetch("/usercentral/api/user/getMyData",{});',
            'fetch("/usercentral/api/user/sendVerificationCode",{account:"a"});'
            "T?(c.verificationCode=p):c.password=p;"
            'fetch("/usercentral/api/user/userLogin",c);',
        ],
    )

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.output = Path(self.directory.name) / "new.json"

    def test_interactive_email_verification_flow_succeeds(self):
        calls = []

        def fake_post(path, payload, token, deadline, limit):
            calls.append((path, payload, token))
            if path == d.SEND_VERIFICATION_CODE_PATH:
                return json.dumps({"result": "SUCCESS"}).encode()
            if path == d.LOGIN_PATH:
                return json.dumps({"token": TOKEN}).encode()
            if path == d.EXPORT_PATH:
                return SAMPLE.read_bytes()
            raise AssertionError(path)

        stderr = io.StringIO()
        with patch.object(d, "_read_public_assets", return_value=self.FULL_EMAIL_ASSETS):
            with patch.object(d, "_prompt_account", return_value=ACCOUNT):
                with patch.object(d, "_prompt_verification_code", return_value="123456"):
                    with contextlib.redirect_stderr(stderr):
                        result = d.retrieve_direct(self.output, _post_request=fake_post)
        self.assertEqual(result["source"], "18birdies")
        self.assertFalse(result["golf_only"])
        self.assertTrue(self.output.exists())
        self.assertEqual(
            calls,
            [
                (d.SEND_VERIFICATION_CODE_PATH, {"account": ACCOUNT}, None),
                (d.LOGIN_PATH, {"account": ACCOUNT, "verificationCode": "123456"}, None),
                (d.EXPORT_PATH, {}, TOKEN),
            ],
        )
        self.assertIn("Verification code requested; check your email.", stderr.getvalue())
        self.assertNotIn(ACCOUNT, stderr.getvalue())
        self.assertNotIn("123456", stderr.getvalue())

    def test_programmatic_callbacks_flow_succeeds(self):
        calls = []

        def fake_post(path, payload, token, deadline, limit):
            calls.append((path, payload, token))
            if path == d.SEND_VERIFICATION_CODE_PATH:
                return json.dumps({"result": "SUCCESS"}).encode()
            if path == d.LOGIN_PATH:
                return json.dumps({"token": TOKEN}).encode()
            return SAMPLE.read_bytes()

        with patch.object(d, "_read_public_assets", return_value=self.FULL_EMAIL_ASSETS):
            result = d.retrieve_direct(
                self.output,
                account_provider=lambda: f"  {ACCOUNT}  ",
                verification_code_provider=lambda: "  654321  ",
                _post_request=fake_post,
            )
        self.assertEqual(result["source"], "18birdies")
        self.assertEqual(calls[0], (d.SEND_VERIFICATION_CODE_PATH, {"account": ACCOUNT}, None))
        self.assertEqual(
            calls[1], (d.LOGIN_PATH, {"account": ACCOUNT, "verificationCode": "654321"}, None)
        )

    def test_two_step_request_and_complete_skips_second_send(self):
        sent = []

        def fake_post(path, payload, token, deadline, limit):
            sent.append((path, payload, token))
            if path == d.SEND_VERIFICATION_CODE_PATH:
                return json.dumps({"result": "SUCCESS"}).encode()
            if path == d.LOGIN_PATH:
                return json.dumps({"token": TOKEN}).encode()
            return SAMPLE.read_bytes()

        with patch.object(d, "_read_public_assets", return_value=self.FULL_EMAIL_ASSETS):
            step1 = d.request_verification_code(account=ACCOUNT, _post_request=fake_post)
            step2 = d.retrieve_direct(
                self.output,
                account=ACCOUNT,
                verification_code="998877",
                _post_request=fake_post,
                _unattended=True,
            )
        self.assertEqual(
            step1,
            {
                "source": "18birdies",
                "status": "verification_code_sent",
                "method": "email_verification",
            },
        )
        self.assertEqual(step2["source"], "18birdies")
        self.assertEqual(
            [c[0] for c in sent],
            [d.SEND_VERIFICATION_CODE_PATH, d.LOGIN_PATH, d.EXPORT_PATH],
        )

    def test_unattended_without_code_stops_before_sending_email(self):
        with patch.object(d, "_read_public_assets", return_value=self.FULL_EMAIL_ASSETS):
            with patch.object(d, "_post") as post:
                with self.assertRaises(RetrievalError) as caught:
                    d.retrieve_direct(self.output, account=ACCOUNT, _unattended=True)
        self.assertEqual(str(caught.exception), OFFICIAL_FLOW_ERROR)
        self.assertEqual(caught.exception.reason, EMAIL_VERIFICATION_REASON)
        post.assert_not_called()

    def test_send_verification_code_error_results_do_not_retry_or_leak(self):
        cases = [
            ({"result": "REQUEST_TOO_OFTEN"}, "rate limited"),
            ({"result": "TOO_MANY_ATTEMPTS"}, "Too many verification attempts"),
            ({"result": "UNKNOWN_ERROR", "detail": ACCOUNT}, "request was rejected"),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                calls = []

                def fake_post(path, payload, token, deadline, limit, body=body, calls=calls):
                    calls.append(path)
                    return json.dumps(body).encode()

                with patch.object(d, "_read_public_assets", return_value=self.FULL_EMAIL_ASSETS):
                    with self.assertRaisesRegex(RetrievalError, expected) as caught:
                        d.request_verification_code(account=ACCOUNT, _post_request=fake_post)
                self.assertEqual(calls, [d.SEND_VERIFICATION_CODE_PATH])
                self.assertNotIn(ACCOUNT, str(caught.exception))

    def test_verification_login_error_results_do_not_retry_or_leak(self):
        cases = [
            ({"result": "VERIFICATION_CODE_NOT_MATCH"}, "Verification code rejected"),
            ({"result": "INVALID_ACCOUNT_OR_PASSWORD"}, "Account or verification code rejected"),
            ({"result": "REQUEST_TOO_OFTEN"}, "Authentication rate limited"),
            ({"result": "TOO_MANY_ATTEMPTS"}, "Too many authentication attempts"),
            ({"captchaRequired": True}, OFFICIAL_FLOW_ERROR),
            ({"result": "OK"}, "No usable token"),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                calls = []

                def fake_post(path, payload, token, deadline, limit, body=body, calls=calls):
                    calls.append(path)
                    return json.dumps(body).encode()

                with patch.object(d, "_read_public_assets", return_value=self.FULL_EMAIL_ASSETS):
                    with self.assertRaisesRegex(RetrievalError, expected) as caught:
                        d.retrieve_direct(
                            self.output,
                            account=ACCOUNT,
                            verification_code="111222",
                            _post_request=fake_post,
                        )
                self.assertEqual(calls, [d.LOGIN_PATH])
                self.assertNotIn("111222", str(caught.exception))
                self.assertNotIn(ACCOUNT, str(caught.exception))

    def test_validate_account_and_verification_code_reject_bad_inputs(self):
        for bad in (None, "", "no-at-sign", "a b@example.invalid", "a" * 321):
            with self.subTest(account=bad):
                with self.assertRaises(RetrievalError):
                    d.validate_account(bad)
        for bad in (None, "", "   ", "12 34", "12\n34", "0" * 65):
            with self.subTest(code=bad):
                with self.assertRaises(RetrievalError):
                    d.validate_verification_code(bad)

    def test_cli_request_code_and_have_code_and_option_validation(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(
            d,
            "request_verification_code",
            return_value={
                "source": "18birdies",
                "status": "verification_code_sent",
                "method": "email_verification",
            },
        ) as req:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = client.main(["retrieve", "--request-code"])
        self.assertEqual(code, 0)
        req.assert_called_once()
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(json.loads(stdout.getvalue())["status"], "verification_code_sent")

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(
            d,
            "retrieve_direct",
            return_value={
                "source": "18birdies",
                "bytes": 10,
                "sha256": "a" * 64,
                "golf_only": False,
            },
        ) as ret:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = client.main(["retrieve", "--have-code", "--output", str(self.output)])
        self.assertEqual(code, 0)
        self.assertTrue(ret.call_args.kwargs["have_code"])
        self.assertIn("Saved the full account archive", stderr.getvalue())

        bad_invocations = [
            ["retrieve"],
            ["retrieve", "--request-code", "--output", str(self.output)],
            ["retrieve", "--request-code", "--have-code"],
            ["retrieve", "--request-code", "--method", "browser"],
            ["retrieve", "--have-code", "--method", "browser", "--output", str(self.output)],
        ]
        for argv in bad_invocations:
            with self.subTest(argv=argv):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = client.main(argv)
                self.assertEqual(rc, 2)
                self.assertEqual(out.getvalue(), "")
