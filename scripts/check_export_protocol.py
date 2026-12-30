#!/usr/bin/env python3
"""Verify the public export page matches a supported login and archive protocol.

No credentials are sent. Responses are size-capped, and redirects that leave
https://18birdies.com are refused. Failure text names any missing path or
unsupported login contract and the SignIn filename. It does not include response
bodies.
"""

import sys
from http.client import HTTPMessage
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from eighteenbirdies.protocol_assets import (
    OFFICIAL_EXPORT_PAGE,
    PUBLIC_ASSET_MAX_BYTES,
    REQUIRED_PATHS,
    SEND_VERIFICATION_CODE_PATH,
    collect_same_host_scripts,
    login_mode,
    paths_present,
    sign_in_asset_log,
    verification_code_supported,
)

TIMEOUT = 20


class _OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> Request | None:
        parts = urlsplit(newurl)
        if parts.scheme != "https" or parts.hostname != "18birdies.com":
            raise URLError("redirect left the official host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _read(url: str) -> str:
    request = Request(  # noqa: S310
        url,
        headers={
            "Accept": "text/html,application/javascript,*/*",
            # The official host answers the default urllib User-Agent with 403.
            "User-Agent": "18birdies-api export protocol check",
        },
    )
    with build_opener(_OfficialRedirect).open(request, timeout=TIMEOUT) as response:  # noqa: S310
        final = urlsplit(response.geturl())
        if final.scheme != "https" or final.hostname != "18birdies.com":
            raise URLError("response left the official host")
        data = response.read(PUBLIC_ASSET_MAX_BYTES + 1)
    if len(data) > PUBLIC_ASSET_MAX_BYTES:
        raise URLError("response exceeds the size limit")
    return data.decode("utf-8", errors="replace")


def main() -> int:
    try:
        page = _read(OFFICIAL_EXPORT_PAGE)
        seen, bodies = collect_same_host_scripts(page, _read)
    except (HTTPError, URLError, TimeoutError, ValueError):
        print("Official export page could not be read.", file=sys.stderr)
        return 1
    print(sign_in_asset_log(seen), file=sys.stderr)
    failed = False
    if not bodies:
        print("Official export page did not link a same-host script.", file=sys.stderr)
        failed = True
    missing = [path for path in REQUIRED_PATHS if not paths_present(page, *bodies)[path]]
    if missing:
        print("Official export assets are missing: " + ", ".join(missing), file=sys.stderr)
        failed = True
    mode = login_mode(page, *bodies)
    if mode == "email_verification" and not verification_code_supported(page, *bodies):
        combined = "\n".join((page, *bodies))
        if SEND_VERIFICATION_CODE_PATH not in combined:
            print(
                f"Official export assets are missing: {SEND_VERIFICATION_CODE_PATH}",
                file=sys.stderr,
            )
        else:
            print(
                "Official export assets do not assign verificationCode for userLogin.",
                file=sys.stderr,
            )
        failed = True
    if failed:
        return 1
    if mode == "email_verification":
        print("Official export assets match the email-verification login and archive paths.")
    else:
        print("Official export assets match the password login and archive paths.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
