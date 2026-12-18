"""Credential-free checks for the weekly export-protocol script."""

import contextlib
import importlib.util
import io
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from eighteenbirdies.protocol_assets import OFFICIAL_EXPORT_PAGE

PAGE = '<html><script src="/_astro/DownloadAccountData.example.js"></script></html>'
DOWNLOAD_URL = "https://18birdies.com/_astro/DownloadAccountData.example.js"
SIGN_IN_URL = "https://18birdies.com/_astro/SignIn.example.js"
MARKER = "invented@example.invalid"
CODE = "PIN-000000"


def _load_checker():
    path = Path(__file__).resolve().parents[1] / "scripts" / "check_export_protocol.py"
    spec = importlib.util.spec_from_file_location("check_export_protocol", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("protocol checker could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECKER = _load_checker()


class ExportProtocolScriptTests(unittest.TestCase):
    def run_checker(self, files):
        requested = []

        def read(url):
            requested.append(url)
            path = urlsplit(url).path
            if (
                "sendVerificationCode" in path
                or path.endswith("userLogin")
                or path.endswith("getMyData")
            ):
                raise AssertionError(url)
            return files[url]

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(CHECKER, "_read", side_effect=read):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = CHECKER.main()
        return code, stdout.getvalue(), stderr.getvalue(), requested

    def test_password_login_still_passes_and_logs_the_sign_in_filename(self):
        files = {
            OFFICIAL_EXPORT_PAGE: PAGE,
            DOWNLOAD_URL: 'import"./SignIn.example.js";fetch("/usercentral/api/user/getMyData",{});',
            SIGN_IN_URL: (
                f'fetch("/usercentral/api/user/sendVerificationCode",{{account:"{MARKER}"}});'
                "T?(c.verificationCode=p):c.password=p;"
                'fetch("/usercentral/api/user/userLogin",c);'
            ),
        }
        code, stdout, stderr, requested = self.run_checker(files)
        self.assertEqual(code, 0)
        self.assertIn("still name the login and archive paths", stdout)
        self.assertIn("SignIn asset: SignIn.example.js", stderr)
        self.assertNotIn(MARKER, stdout + stderr)
        self.assertNotIn(CODE, stdout + stderr)
        self.assertTrue(all("sendVerificationCode" not in urlsplit(url).path for url in requested))

    def test_email_verification_fails_and_logs_the_sign_in_filename(self):
        for flag in ("emailVerification:!0", "emailVerification: true"):
            with self.subTest(flag=flag):
                files = {
                    OFFICIAL_EXPORT_PAGE: PAGE,
                    DOWNLOAD_URL: (
                        'import"./SignIn.example.js";'
                        f"e(y,{{{flag},btnText:'Request My Data'}});"
                        'fetch("/usercentral/api/user/getMyData",{});'
                        f"/* {MARKER} {CODE} */"
                    ),
                    SIGN_IN_URL: (
                        "T?(c.verificationCode=p):c.password=p;"
                        'fetch("/usercentral/api/user/userLogin",c);'
                    ),
                }
                code, stdout, stderr, _requested = self.run_checker(files)
                self.assertEqual(code, 1)
                self.assertIn("Official export page requires email verification.", stderr)
                self.assertIn("SignIn asset: SignIn.example.js", stderr)
                self.assertNotIn(MARKER, stdout + stderr)
                self.assertNotIn(CODE, stdout + stderr)
                self.assertNotIn("Request My Data", stderr)

    def test_replaced_password_login_fails_and_logs_the_sign_in_filename(self):
        files = {
            OFFICIAL_EXPORT_PAGE: PAGE,
            DOWNLOAD_URL: 'import"./SignIn.example.js";fetch("/usercentral/api/user/getMyData",{});',
            SIGN_IN_URL: (
                f'fetch("/usercentral/api/user/sendVerificationCode",{{account:"{MARKER}"}});'
                f"c.verificationCode={CODE};"
                'fetch("/usercentral/api/user/userLogin",c);'
            ),
        }
        code, stdout, stderr, _requested = self.run_checker(files)
        self.assertEqual(code, 1)
        self.assertIn(
            "Official export login replaced the password POST with sendVerificationCode.",
            stderr,
        )
        self.assertIn("SignIn asset: SignIn.example.js", stderr)
        self.assertNotIn(MARKER, stdout + stderr)
        self.assertNotIn(CODE, stdout + stderr)

    def test_missing_path_still_fails_and_logs_the_sign_in_filename(self):
        files = {
            OFFICIAL_EXPORT_PAGE: PAGE,
            DOWNLOAD_URL: 'import"./SignIn.example.js";',
            SIGN_IN_URL: "c.password=p;",
        }
        code, _stdout, stderr, _requested = self.run_checker(files)
        self.assertEqual(code, 1)
        self.assertIn("Official export assets are missing:", stderr)
        self.assertIn("/usercentral/api/user/userLogin", stderr)
        self.assertIn("/usercentral/api/user/getMyData", stderr)
        self.assertIn("SignIn asset: SignIn.example.js", stderr)

    def test_unreadable_page_does_not_include_a_body(self):
        stdout, stderr = io.StringIO(), io.StringIO()

        def read(_url):
            raise CHECKER.URLError(f"SECRET-BODY {MARKER}")

        with patch.object(CHECKER, "_read", side_effect=read):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = CHECKER.main()
        self.assertEqual(code, 1)
        self.assertEqual(stderr.getvalue().strip(), "Official export page could not be read.")
        self.assertNotIn(MARKER, stdout.getvalue() + stderr.getvalue())
        self.assertNotIn("SECRET-BODY", stderr.getvalue())
