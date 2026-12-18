"""Browser-free email/password export protocol observed in official public assets.

Default terminal mode uses no cookies, credential files, proxies, retries, or
endpoint discovery. Credential POSTs never follow redirects. A credential-free
GET may follow same-host redirects while it reads the public export page, and
that read finishes before any password POST. Private injection seams support
offline cloud adapter tests. HTTP and provider errors never include response
payloads.
"""

import getpass
import http.client
import json
from pathlib import Path
import sys
import time
from typing import Any
from urllib.parse import urljoin, urlsplit
import warnings

from .client import MAX_BYTES
from .protocol_assets import (
    OFFICIAL_EXPORT_PAGE,
    PUBLIC_ASSET_MAX_BYTES,
    SEND_VERIFICATION_CODE_PATH,
    collect_same_host_scripts,
    email_verification_enabled,
    password_login_replaced,
)
from .retrieval import (
    EMAIL_VERIFICATION_REASON,
    OFFICIAL_FLOW_ERROR,
    RetrievalError,
    check_destination,
    save_json,
)

HOST = "18birdies.com"
LOGIN_PATH = "/usercentral/api/user/userLogin"
EXPORT_PATH = "/usercentral/api/user/getMyData"
AUTH_MAX_BYTES = 64 * 1024
_MAX_PUBLIC_REDIRECTS = 5


def validate_login(account: object, password: object) -> tuple[str, str]:
    """Accept one email-shaped account and one nonempty password.

    Opaque cloud placeholders do not use this check. Terminal input and
    cloud-env both do, before any request is sent.
    """
    if (
        not isinstance(account, str)
        or not isinstance(password, str)
        or not 3 <= len(account) <= 320
        or "@" not in account
        or any(character.isspace() for character in account)
        or not 1 <= len(password) <= 4096
    ):
        raise RetrievalError("An email address and nonempty password are required")
    return account, password


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return min(30.0, remaining)


def _set_timeout(connection: Any, deadline: float, transport: Any = None) -> None:
    timeout = _remaining(deadline)
    transport = transport if transport is not None else connection.sock
    if transport is not None:
        transport.settimeout(timeout)


def _post(
    path: str,
    payload: dict,
    token: str | None,
    deadline: float,
    limit: int,
    *,
    _connection_factory: Any = None,
) -> bytes:
    """One TLS POST to the fixed official host. Never follow any redirect."""
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Encoding": "identity",
    }
    if token is not None:
        headers["Token"] = token
    if path not in (LOGIN_PATH, EXPORT_PATH):
        raise RetrievalError("Unsupported retrieval path")
    factory = _connection_factory or http.client.HTTPSConnection
    connection = factory(HOST, timeout=_remaining(deadline))
    response = None
    try:
        connection.set_debuglevel(0)
        connection.connect()
        _set_timeout(connection, deadline)
        connection.request("POST", path, body=json.dumps(payload).encode("utf-8"), headers=headers)
        _set_timeout(connection, deadline)
        # Keep the transport reference even when getresponse detaches it for
        # a Connection: close response; body reads still need the deadline.
        transport = connection.sock
        response = connection.getresponse()
        if response.status == 401:
            raise RetrievalError("Authentication rejected or expired; no retry was attempted")
        if response.status in (403, 429):
            raise RetrievalError(
                "Access denied, rate limited, or security action required; direct retrieval stopped"
            )
        if 300 <= response.status < 400:
            raise RetrievalError(
                "Redirect refused; direct retrieval requires the official HTTPS flow"
            )
        if response.status != 200:
            raise RetrievalError("Official service returned an error; no retry was attempted")
        content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise RetrievalError(
                "Expected JSON; a sign-in challenge or unsupported response requires official action"
            )
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise RetrievalError("Compressed HTTP responses are unsupported; no archive was saved")
        length = response.getheader("Content-Length")
        if length is not None:
            try:
                length = int(length)
            except ValueError:
                raise RetrievalError("Invalid response size; no archive was saved") from None
            if not 0 < length <= limit:
                raise RetrievalError("Official response is empty or exceeds its byte limit")
        chunks = bytearray()
        while True:
            _set_timeout(connection, deadline, transport)
            chunk = response.read1(min(65536, limit + 1 - len(chunks)))
            _remaining(deadline)
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > limit:
                raise RetrievalError("Official response exceeds its byte limit")
        if not chunks or (length is not None and len(chunks) != length):
            raise RetrievalError("Official response is empty or incomplete")
        return bytes(chunks)
    finally:
        try:
            if response is not None:
                response.close()
        finally:
            connection.close()


def _public_target(url: str) -> str:
    """Return a same-host path, or refuse login, export, and send-code URLs."""
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.hostname != HOST
        or parts.port not in (None, 443)
        or parts.username is not None
        or parts.password is not None
    ):
        raise RetrievalError("Redirect refused; direct retrieval requires the official HTTPS flow")
    path = parts.path or "/"
    if (
        path.startswith(LOGIN_PATH)
        or path.startswith(EXPORT_PATH)
        or path.startswith(SEND_VERIFICATION_CODE_PATH)
        or "sendVerificationCode" in path
    ):
        raise RetrievalError("Unsupported retrieval path")
    if parts.query:
        return f"{path}?{parts.query}"
    return path


def _public_get(url: str, deadline: float, *, connection_factory: Any = None) -> str:
    """GET one public asset. No body, token, cookie, or credential."""
    current = url
    redirects = 0
    while True:
        target = _public_target(current)
        factory = connection_factory or http.client.HTTPSConnection
        connection = factory(HOST, timeout=_remaining(deadline))
        response = None
        try:
            connection.set_debuglevel(0)
            connection.connect()
            _set_timeout(connection, deadline)
            connection.request(
                "GET",
                target,
                body=None,
                headers={
                    "Accept": "text/html,application/javascript,*/*",
                    "Accept-Encoding": "identity",
                },
            )
            _set_timeout(connection, deadline)
            transport = connection.sock
            response = connection.getresponse()
            status = response.status
            if 300 <= status < 400:
                location = response.getheader("Location")
                redirects += 1
                if (
                    redirects > _MAX_PUBLIC_REDIRECTS
                    or not isinstance(location, str)
                    or not location.strip()
                    or any(character.isspace() for character in location.strip())
                ):
                    raise RetrievalError(
                        "Redirect refused; direct retrieval requires the official HTTPS flow"
                    )
                current = urljoin(current, location.strip())
                continue
            if status != 200:
                raise RetrievalError("Official service returned an error; no retry was attempted")
            encoding = response.getheader("Content-Encoding", "identity")
            if not isinstance(encoding, str) or encoding.lower() != "identity":
                raise RetrievalError(
                    "Compressed HTTP responses are unsupported; no archive was saved"
                )
            declared: int | None = None
            length = response.getheader("Content-Length")
            if length is not None:
                try:
                    declared = int(length)
                except ValueError:
                    raise RetrievalError("Invalid response size; no archive was saved") from None
                if declared <= 0 or declared > PUBLIC_ASSET_MAX_BYTES:
                    raise RetrievalError("Official response is empty or exceeds its byte limit")
            chunks = bytearray()
            while True:
                _set_timeout(connection, deadline, transport)
                chunk = response.read1(min(65536, PUBLIC_ASSET_MAX_BYTES + 1 - len(chunks)))
                _remaining(deadline)
                if not chunk:
                    break
                chunks.extend(chunk)
                if len(chunks) > PUBLIC_ASSET_MAX_BYTES:
                    raise RetrievalError("Official response exceeds its byte limit")
            if not chunks or (declared is not None and len(chunks) != declared):
                raise RetrievalError("Official response is empty or incomplete")
            return bytes(chunks).decode("utf-8", errors="replace")
        finally:
            try:
                if response is not None:
                    response.close()
            finally:
                connection.close()


def _read_public_assets(
    deadline: float,
    *,
    connection_factory: Any = None,
) -> tuple[str, list[str], list[str]]:
    """GET the public export page and its same-host scripts. No credentials."""

    def read(asset_url: str) -> str:
        return _public_get(asset_url, deadline, connection_factory=connection_factory)

    page = read(OFFICIAL_EXPORT_PAGE)
    urls, bodies = collect_same_host_scripts(page, read)
    return page, urls, bodies


def _reject_replaced_password_login(
    page: str,
    bodies: list[str],
    *,
    unattended: bool,
) -> None:
    """Stop before userLogin when the public page no longer posts a password."""
    if email_verification_enabled(page, *bodies) or password_login_replaced(page, *bodies):
        raise RetrievalError(
            OFFICIAL_FLOW_ERROR,
            reason=EMAIL_VERIFICATION_REASON if unattended else None,
        )
    if not bodies:
        raise RetrievalError("Official service returned an error; no retry was attempted")


def _credentials() -> tuple[str, str]:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise RetrievalError("Direct retrieval requires an interactive terminal with hidden input")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            account = getpass.getpass("18Birdies email (hidden): ").strip()
            password = getpass.getpass("18Birdies password (hidden): ")
    except (getpass.GetPassWarning, EOFError, OSError):
        raise RetrievalError(
            "Secure hidden terminal input unavailable; no request was sent"
        ) from None
    return validate_login(account, password)


def retrieve_direct(
    destination: Path,
    *,
    timeout: int = 300,
    _credential_provider: Any = None,
    _post_request: Any = None,
    _validate_login: bool = True,
    _connection_factory: Any = None,
    _unattended: bool = False,
) -> dict[str, Any]:
    """Prompt securely, authenticate once, fetch once, and discard session state.

    `_validate_login` is false only for the offline opaque-placeholder seam.
    Live terminal and cloud-env retrieval always validate. Both read the public
    export page before any password POST.
    """
    check_destination(destination, timeout)
    account = password = token = ""
    try:
        page, _script_urls, bodies = _read_public_assets(
            time.monotonic() + timeout,
            connection_factory=_connection_factory,
        )
        _reject_replaced_password_login(page, bodies, unattended=_unattended)
        account, password = (_credential_provider or _credentials)()
        if _validate_login:
            account, password = validate_login(account, password)
        post = _post_request or _post
        # Human input is not counted against the network deadline. Never time out
        # a user halfway through typing a password or expose it to a fallback.
        deadline = time.monotonic() + timeout
        authentication = post(
            LOGIN_PATH, {"account": account, "password": password}, None, deadline, AUTH_MAX_BYTES
        )
        account = password = ""
        try:
            document = json.loads(authentication)
        except (ValueError, UnicodeError, RecursionError):
            raise RetrievalError(
                "Invalid sign-in response; direct retrieval is unsupported"
            ) from None
        authentication = b""
        if not isinstance(document, dict):
            raise RetrievalError("Unsupported sign-in response; use the official account flow")
        if document.get("result") == "INVALID_ACCOUNT_OR_PASSWORD":
            raise RetrievalError("Email/password rejected; no retry was attempted")
        result = document.get("result")
        challenge_fields = (
            "captcha",
            "captchaRequired",
            "mfaRequired",
            "twoFactorRequired",
            "challenge",
            "requiresVerification",
            "verificationRequired",
        )
        if any(document.get(field) for field in challenge_fields) or (
            isinstance(result, str)
            and any(
                marker in result.upper()
                for marker in ("CAPTCHA", "MFA", "CHALLENGE", "VERIFICATION", "TWO_FACTOR")
            )
        ):
            raise RetrievalError(OFFICIAL_FLOW_ERROR)
        received = document.get("token")
        document.clear()
        if (
            not isinstance(received, str)
            or not 1 <= len(received) <= 4096
            or any(not 33 <= ord(character) <= 126 for character in received)
        ):
            raise RetrievalError(
                "No usable token; MFA, CAPTCHA, verification, or another official action may be required"
            )
        token = received
        archive = post(EXPORT_PATH, {}, token, deadline, MAX_BYTES)
        token = ""
        return save_json(archive, destination)
    except RetrievalError:
        raise
    except KeyboardInterrupt:
        raise RetrievalError("Retrieval cancelled; no authentication retry was attempted") from None
    except TimeoutError:
        raise RetrievalError("Network timeout; no authentication retry was attempted") from None
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        raise RetrievalError("Secure HTTP request failed; no retry was attempted") from None
    finally:
        # References are discarded; Python cannot guarantee erasure of process memory.
        account = password = token = ""
