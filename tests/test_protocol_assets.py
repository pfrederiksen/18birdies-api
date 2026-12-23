"""Offline checks for the public export-asset path matcher."""

import unittest

from eighteenbirdies.protocol_assets import (
    EXPORT_PATH,
    LOGIN_PATH,
    collect_same_host_scripts,
    email_verification_enabled,
    imported_scripts,
    linked_scripts,
    password_login_replaced,
    paths_present,
    sign_in_asset_log,
    sign_in_filenames,
)


PAGE = """
<html><head>
<script type="module" src="/_astro/SignIn.example.js"></script>
<script src="https://cdn.example/tracker.js"></script>
<link rel="modulepreload" href="/_astro/DownloadAccountData.example.js">
<astro-island component-url="/_astro/DownloadAccountData.41460882.js" renderer-url="/_astro/client.example.js"></astro-island>
<script src="https://user:secret@18birdies.com/private.js"></script>
<script src="http://18birdies.com/insecure.js"></script>
</head></html>
"""


class ProtocolAssetTests(unittest.TestCase):
    def test_only_same_host_https_scripts_are_kept(self):
        self.assertEqual(
            linked_scripts(PAGE),
            [
                "https://18birdies.com/_astro/SignIn.example.js",
                "https://18birdies.com/_astro/DownloadAccountData.example.js",
                "https://18birdies.com/_astro/DownloadAccountData.41460882.js",
                "https://18birdies.com/_astro/client.example.js",
            ],
        )

    def test_relative_chunk_imports_stay_on_the_official_host(self):
        javascript = (
            'import{b as m}from"./birdiesFetch.example.js";'
            'import{T as h}from"./SignIn.example.js";'
            'const other="https://cdn.example/tracker.js";'
            'const duplicate="_astro/SignIn.example.js";'
            'import "/_astro/hooks.example.js";'
            'import "https://18birdies.com/_astro/client.example.js";'
            'import "https://18birdies.com/_astro/nested/nope.js";'
        )
        self.assertEqual(
            imported_scripts(
                javascript, "https://18birdies.com/_astro/DownloadAccountData.example.js"
            ),
            [
                "https://18birdies.com/_astro/birdiesFetch.example.js",
                "https://18birdies.com/_astro/SignIn.example.js",
                "https://18birdies.com/_astro/hooks.example.js",
                "https://18birdies.com/_astro/client.example.js",
            ],
        )

    def test_required_paths_must_both_be_named(self):
        self.assertEqual(
            paths_present(f"post {LOGIN_PATH}", f"post {EXPORT_PATH}"),
            {LOGIN_PATH: True, EXPORT_PATH: True},
        )
        self.assertFalse(paths_present("no endpoints here")[LOGIN_PATH])
        self.assertFalse(paths_present(LOGIN_PATH)[EXPORT_PATH])

    def test_email_verification_true_is_detected_and_the_default_is_not(self):
        enabled = (
            "e(y,{emailVerification:!0,btnText:'Request My Data'})",
            "emailVerification: true",
            "emailVerification:true",
            "emailVerification: !0",
        )
        disabled = (
            "function c2({emailVerification:i=!1})",
            "emailVerification:!1",
            "emailVerification: false",
            "emailVerification:false",
            "emailVerificationMode:!0",
        )
        for text in enabled:
            with self.subTest(text=text):
                self.assertTrue(email_verification_enabled(text))
        for text in disabled:
            with self.subTest(text=text):
                self.assertFalse(email_verification_enabled(text))

    def test_phone_code_path_does_not_replace_password_login(self):
        both = (
            'fetch("/usercentral/api/user/sendVerificationCode",{account:"invented@example.invalid"});'
            "T?(c.verificationCode=p):c.password=p;"
            'fetch("/usercentral/api/user/userLogin",c);'
        )
        self.assertFalse(password_login_replaced(both))
        self.assertFalse(password_login_replaced("sendVerificationCode only"))
        self.assertFalse(
            password_login_replaced(
                'c.verificationCode=p;fetch("/usercentral/api/user/userLogin",c);'
            )
        )

    def test_send_code_without_password_replaces_the_login(self):
        replaced = (
            'fetch("/usercentral/api/user/sendVerificationCode",{account:"a"});'
            "c.verificationCode=p;"
            'fetch("/usercentral/api/user/userLogin",c);'
        )
        self.assertTrue(password_login_replaced(replaced))
        quoted = (
            'sendVerificationCode("/usercentral/api/user/sendVerificationCode");'
            '{"verificationCode": "000000"};'
            'post("/usercentral/api/user/userLogin");'
        )
        self.assertTrue(password_login_replaced(quoted))

    def test_sign_in_filename_comes_from_the_url_path(self):
        urls = [
            "https://18birdies.com/_astro/SignIn.example.js?token=secret",
            "https://18birdies.com/_astro/DownloadAccountData.example.js",
            "https://18birdies.com/_astro/SignIn.example.js",
            "https://18birdies.com/_astro/NotSignIn.example.js",
        ]
        self.assertEqual(sign_in_filenames(urls), ["SignIn.example.js"])
        self.assertEqual(sign_in_asset_log(urls), "SignIn asset: SignIn.example.js")
        self.assertEqual(sign_in_asset_log([]), "SignIn asset: none")

    def test_collect_follows_same_host_imports_and_stops_at_the_cap(self):
        page = (
            '<script src="/_astro/DownloadAccountData.example.js"></script>'
            '<script src="/_astro/DownloadAccountData.example.js"></script>'
        )
        files = {
            "https://18birdies.com/_astro/DownloadAccountData.example.js": (
                'import"./SignIn.example.js";'
            ),
            "https://18birdies.com/_astro/SignIn.example.js": "login",
        }
        seen = []

        def read(url):
            seen.append(url)
            return files[url]

        urls, bodies = collect_same_host_scripts(page, read, max_scripts=1)
        self.assertEqual(urls, ["https://18birdies.com/_astro/DownloadAccountData.example.js"])
        self.assertEqual(bodies, [files[urls[0]]])
        self.assertEqual(seen, urls)
        followed, followed_bodies = collect_same_host_scripts(page, read)
        self.assertEqual(
            followed,
            [
                "https://18birdies.com/_astro/DownloadAccountData.example.js",
                "https://18birdies.com/_astro/SignIn.example.js",
            ],
        )
        self.assertEqual(followed_bodies[1], "login")


if __name__ == "__main__":
    unittest.main()

    def test_verification_code_supported_and_login_mode(self):
        from eighteenbirdies.protocol_assets import login_mode, verification_code_supported

        full_email = (
            "e(y,{emailVerification:!0});"
            'fetch("/usercentral/api/user/sendVerificationCode",{});'
            "c.verificationCode=p;"
            'fetch("/usercentral/api/user/userLogin",c);'
            'fetch("/usercentral/api/user/getMyData",{});'
        )
        self.assertTrue(verification_code_supported(full_email))
        self.assertEqual(login_mode(full_email), "email_verification")

        password_only = (
            "c.password=p;"
            'fetch("/usercentral/api/user/userLogin",c);'
            'fetch("/usercentral/api/user/getMyData",{});'
        )
        self.assertFalse(verification_code_supported(password_only))
        self.assertEqual(login_mode(password_only), "password")

        missing_send = (
            "e(y,{emailVerification:!0});"
            "c.verificationCode=p;"
            'fetch("/usercentral/api/user/userLogin",c);'
            'fetch("/usercentral/api/user/getMyData",{});'
        )
        self.assertFalse(verification_code_supported(missing_send))
        self.assertEqual(login_mode(missing_send), "email_verification")
