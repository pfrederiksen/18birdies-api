# Official export flow: evidence and compatibility

Inspected 2026-10-24 without account credentials. The same public page was
checked again after the asset publish at 2026-12-17 1:01 AM Pacific
(`Last-Modified: Thu, 17 Dec 2026 09:01:00 GMT`). The official entry point is
<https://18birdies.com/download-account-data/>. Public client assets linked by
that page establish the protocol, rather than guessed endpoints.

Two login shapes appear in those assets:

- **Email verification** is what the download page has used since the 2026-12-17
  1:01 AM Pacific publish. The page mounts SignIn with email verification on
  (the published bundle writes that as `emailVerification:!0`). Step 1 posts
  `{"account": "<email>"}` to `/usercentral/api/user/sendVerificationCode` and
  expects `{"result": "SUCCESS"}`. Step 2 posts
  `{"account": "<email>", "verificationCode": "<code>"}` to
  `/usercentral/api/user/userLogin` and expects a JSON object containing
  `token`. Observed error results include `VERIFICATION_CODE_NOT_MATCH`,
  `INVALID_ACCOUNT_OR_PASSWORD`, `REQUEST_TOO_OFTEN`, and `TOO_MANY_ATTEMPTS`.
- **Password login** is still the SignIn component's default when
  `emailVerification` is off. It posts `{"account", "password"}` to
  `/usercentral/api/user/userLogin` and expects a JSON object containing
  `token`. `INVALID_ACCOUNT_OR_PASSWORD` is an observed rejection result.
  Phone verification remains a separate flow.

Direct retrieval reads the public export page and its same-host scripts first
before prompting or posting credentials:

- **Interactive terminal (`18birdies retrieve --output ...`)**: selects the
  active login shape automatically. In email-verification mode it prompts for
  hidden email input, sends one `sendVerificationCode` POST, notifies stderr
  without echoing the email, prompts for the hidden verification code, posts
  `userLogin` with `verificationCode`, and downloads the archive. Use
  `--request-code` and `--have-code` to run those two steps in separate
  commands.
- **Programmatic callers**: `retrieve()` / `retrieve_direct()` accept
  `account_provider` and `verification_code_provider` callbacks, or an already
  received `verification_code` with `account` (skipping `sendVerificationCode`).
  `request_verification_code()` requests a code without downloading an archive.
- **Unattended fail-closed guard**: `retrieve --method cloud-env` never calls
  `sendVerificationCode`. When only email and password are set and the public
  page requires email verification, `cloud-env` stops before any POST with
  `Security verification required; complete the official account flow` and
  `email_verification_required` on the next stderr line. Supplying an already
  received code in `EIGHTEENBIRDIES_VERIFICATION_CODE_ENV` with
  `EIGHTEENBIRDIES_EMAIL_ENV` submits `verificationCode` directly.
- **Browser fallback & blocked cloud mode**: `--method browser` opens the
  official page so a person can complete Verify and select Request My Data.
  `--method cloud` stays blocked and sends no request.

- [HTTP helper](https://18birdies.com/_astro/birdiesFetch.18a6879b.js): uses HTTPS
  on `18birdies.com`, POST, JSON content type, and the `Token` request header
  when a token is supplied.
- Export component: sends `{}` to `/usercentral/api/user/getMyData` with that
  token. On receipt of a `myData` JSON object, the browser serializes the
  response into a UTF-8 `data:text/plain;charset=utf-8,` URL named
  `18Birdies_archive.json`. Asset filenames change; the weekly job logs the
  SignIn filename it actually fetched.

This is the official website's actual protocol, **not a published supported SDK
or API contract**. Assets, schema, authentication requirements, and availability
can change. Nothing here guarantees direct HTTP will be accepted for an account.
Both the email-verification code login and password login above are
implemented for direct retrieval, selected from the public page assets. The page check is a
credential-free GET. The default terminal mode sends no password until hidden
input succeeds in an interactive terminal. Explicit cloud-env input is documented in
[Cloud preparation](CLOUD_PREPARATION.md).
No terminal echo fallback is permitted. Tests use invented accounts and tokens.

Direct HTTP uses the standard library's verified TLS connection, a fixed host
and fixed paths, and disables HTTP debug output. Nonempty `DEBUG`, `PWDEBUG`,
or `SSLKEYLOGFILE` stops retrieval before a prompt or a connection, because
`SSLKEYLOGFILE` records TLS secrets that decrypt the login. Login and export each get one
attempt. The default terminal mode does not use proxies; cloud-env requires a verified
proxy transport. Redirects are never followed; there is no credential/token
refresh, cookie jar, or authentication cache. Status 401, 403, 429, redirects,
non-JSON or compressed responses, missing/invalid tokens, known challenge
indicators, and unknown sign-in results without a usable token stop the flow.
No challenge or access-denial response is followed by an alternate endpoint,
automatic browser fallback, or retry. Error messages never include provider
bodies, identifiers, passwords, tokens, URLs, or exception payloads.

A shared monotonic network deadline covers login and export reads, with each
socket operation capped at 30 seconds. DNS timeout remains controlled by the
operating system. Hidden terminal input precedes that deadline and can be
cancelled with Ctrl-C. No background work or ongoing synchronization is started.
Login JSON is limited to 64 KiB and archives to 64 MiB, regardless of declared
content length. Incomplete declared bodies, unsupported encodings, invalid JSON,
and parser-limit failures never publish an archive.

All acquisition methods share the validated atomic JSON writer. It writes a
same-directory private temporary file, flushes and fsyncs it, validates with the
existing offline parser, then uses a hard link to publish without overwriting an
existing file or symlink. It ignores browser-supplied filenames and never
extracts compressed paths. Temporary files are removed on handled exceptions.
Abrupt termination or filesystem cleanup failure may leave a private temporary
file; a filesystem that does not support hard links is rejected. A failure after
publication can leave a valid archive, so inspect the selected output before
retrying. Existing archives and golf stores are never replaced by retrieval.

A separately authorized cloud-env integration test successfully retrieved and
parsed an official archive through the configured proxy. No real account data
or credentials are included here. Tests use invented data and mocked HTTP/browser
responses; a real Chromium synthetic data-URL download also validated the
optional browser path. That path saves a download only while the page URL is
still `https://18birdies.com/`, and its Chromium process does not inherit
`DEBUG`, `PWDEBUG`, or `SSLKEYLOGFILE`. Service behavior can change independently of this package. A weekly workflow
fetches this public page, same-host `.js` URLs in that HTML (including Astro
`component-url` values), and their `./file.js` and `/_astro/file.js` imports.
It sends no credentials. It fails if `userLogin` or `getMyData` is no longer
named, if the download page enables email verification, or if
`sendVerificationCode` replaces the password login this client sends. It logs
the SignIn filename. Bare `_astro/file.js` strings are ignored because they do
not resolve from a script that already lives in `/_astro`.
Successful retrieval reports `"golf_only": false` because the saved file is the
full account archive.
