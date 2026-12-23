"""Browser-free export protocol observed in official public assets.

Supports both email-verification code login (sendVerificationCode + userLogin)
and password login (userLogin), selected from the public export page assets.
Default terminal mode uses no cookies, credential files, proxies, retries, or
endpoint discovery. Credential POSTs never follow redirects. A credential-free
GET may follow same-host redirects while it reads the public export page, and
that read finishes before any authentication POST. Unattended runs stop before
requesting a verification code unless a verification code or callback is
explicitly supplied. HTTP and provider errors never include response payloads.
"""

from collections.abc import Callable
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
    login_mode,
    verification_code_supported,
)
from .retrieval import (
    EMAIL_VERIFICATION_REASON,
    OFFICIAL_FLOW_ERROR,
    RetrievalError,
    check_destination,
    check_environment,
    save_json,
)

HOST = "18birdies.com"
LOGIN_PATH = "/usercentral/api/user/userLogin"
EXPORT_PATH = "/usercentral/api/user/getMyData"
AUTH_MAX_BYTES = 64 * 1024
_MAX_PUBLIC_REDIRECTS = 5
_ALLOWED_POST_PATHS = (LOGIN_PATH, EXPORT_PATH, SEND_VERIFICATION_CODE_PATH)


def validate_account(account: object) -> str:
    """Accept one email-shaped account address."""
    if not isinstance(account, str):
        raise RetrievalError("A valid email address is required")
    cleaned = account.strip()
    if (
        not 3 <= len(cleaned) <= 320
        or "@" not in cleaned
        or any(character.isspace() for character in cleaned)
    ):
        raise RetrievalError("A valid email address is required")
    return cleaned


def validate_verification_code(code: object) -> str:
    """Accept one nonempty printable verification code."""
    if not isinstance(code, str):
        raise RetrievalError("A nonempty verification code is required")
    cleaned = code.strip()
    if not 1 <= len(cleaned) <= 64 or any(not 33 <= ord(character) <= 126 for character in cleaned):
        raise RetrievalError("A nonempty verification code is required")
    return cleaned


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
    if path not in _ALLOWED_POST_PATHS:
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


def _require_tty() -> None:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise RetrievalError("Direct retrieval requires an interactive terminal with hidden input")


def _hidden_prompt(prompt: str) -> str:
    _require_tty()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(prompt)
    except (getpass.GetPassWarning, EOFError, OSError):
        raise RetrievalError(
            "Secure hidden terminal input unavailable; no request was sent"
        ) from None


def _prompt_account() -> str:
    return validate_account(_hidden_prompt("18Birdies email (hidden): "))


def _prompt_verification_code() -> str:
    return validate_verification_code(_hidden_prompt("18Birdies verification code (hidden): "))


def _credentials() -> tuple[str, str]:
    _require_tty()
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


def _parse_json_object(
    raw: bytes,
    *,
    invalid_message: str,
    unsupported_message: str,
) -> dict[str, Any]:
    try:
        document = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise RetrievalError(invalid_message) from None
    if not isinstance(document, dict):
        raise RetrievalError(unsupported_message)
    return document


def _send_verification_code(account: str, *, post: Any, deadline: float) -> None:
    """Request one email verification code. Never retries."""
    raw = post(SEND_VERIFICATION_CODE_PATH, {"account": account}, None, deadline, AUTH_MAX_BYTES)
    document = _parse_json_object(
        raw,
        invalid_message="Invalid verification code response; direct retrieval is unsupported",
        unsupported_message="Unsupported verification code response; use the official account flow",
    )
    result = document.get("result")
    document.clear()
    if result == "SUCCESS":
        return
    if result == "REQUEST_TOO_OFTEN":
        raise RetrievalError("Verification code rate limited; wait before retrying")
    if result == "TOO_MANY_ATTEMPTS":
        raise RetrievalError("Too many verification attempts; no retry was attempted")
    raise RetrievalError("Verification code request was rejected; no retry was attempted")


def _extract_token(document: dict[str, Any], *, mode: str) -> str:
    """Validate one userLogin JSON response and return its token."""
    result = document.get("result")
    if result == "VERIFICATION_CODE_NOT_MATCH":
        document.clear()
        raise RetrievalError("Verification code rejected; no retry was attempted")
    if result == "REQUEST_TOO_OFTEN":
        document.clear()
        raise RetrievalError("Authentication rate limited; wait before retrying")
    if result == "TOO_MANY_ATTEMPTS":
        document.clear()
        raise RetrievalError("Too many authentication attempts; no retry was attempted")
    if result == "INVALID_ACCOUNT_OR_PASSWORD":
        document.clear()
        if mode == "email_verification":
            raise RetrievalError("Account or verification code rejected; no retry was attempted")
        raise RetrievalError("Email/password rejected; no retry was attempted")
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
        document.clear()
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
    return received


def request_verification_code(
    *,
    account: str | None = None,
    timeout: int = 300,
    account_provider: Callable[[], str] | None = None,
    _post_request: Any = None,
    _connection_factory: Any = None,
) -> dict[str, Any]:
    """Request one email verification code for the official export login flow.

    Reads the public export page first to confirm the sendVerificationCode path
    is active, then sends one request and discards the account address.
    """
    check_environment(timeout)
    resolved_account = ""
    try:
        page, _script_urls, bodies = _read_public_assets(
            time.monotonic() + timeout,
            connection_factory=_connection_factory,
        )
        if not bodies:
            raise RetrievalError("Official service returned an error; no retry was attempted")
        if not verification_code_supported(page, *bodies):
            raise RetrievalError(OFFICIAL_FLOW_ERROR)
        if account is not None:
            resolved_account = account
        elif account_provider is not None:
            resolved_account = account_provider()
        else:
            resolved_account = _prompt_account()
        resolved_account = validate_account(resolved_account)
        post = _post_request or _post
        _send_verification_code(
            resolved_account,
            post=post,
            deadline=time.monotonic() + timeout,
        )
        return {
            "source": "18birdies",
            "status": "verification_code_sent",
            "method": "email_verification",
        }
    except RetrievalError:
        raise
    except KeyboardInterrupt:
        raise RetrievalError("Retrieval cancelled; no authentication retry was attempted") from None
    except TimeoutError:
        raise RetrievalError("Network timeout; no authentication retry was attempted") from None
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        raise RetrievalError("Secure HTTP request failed; no retry was attempted") from None
    finally:
        resolved_account = ""


def retrieve_direct(
    destination: Path,
    *,
    timeout: int = 300,
    account: str | None = None,
    verification_code: str | None = None,
    account_provider: Callable[[], str] | None = None,
    verification_code_provider: Callable[[], str] | None = None,
    have_code: bool = False,
    _credential_provider: Any = None,
    _post_request: Any = None,
    _validate_login: bool = True,
    _connection_factory: Any = None,
    _unattended: bool = False,
) -> dict[str, Any]:
    """Prompt securely, authenticate once, fetch once, and discard session state.

    Reads the public export page first to select email-verification code login
    or password login. Unattended calls fail closed before sending any
    verification email unless a verification code or code provider is explicitly
    supplied. `_validate_login` is false only for the offline opaque-placeholder
    seam.
    """
    check_destination(destination, timeout)
    resolved_account = password = code = token = ""
    try:
        page, _script_urls, bodies = _read_public_assets(
            time.monotonic() + timeout,
            connection_factory=_connection_factory,
        )
        if not bodies:
            raise RetrievalError("Official service returned an error; no retry was attempted")
        mode = login_mode(page, *bodies)
        code_requested = (
            have_code or verification_code is not None or verification_code_provider is not None
        )
        post = _post_request or _post
        if mode == "email_verification" or code_requested:
            if not verification_code_supported(page, *bodies):
                raise RetrievalError(
                    OFFICIAL_FLOW_ERROR,
                    reason=EMAIL_VERIFICATION_REASON if _unattended else None,
                )
            if _unattended and verification_code is None and verification_code_provider is None:
                raise RetrievalError(
                    OFFICIAL_FLOW_ERROR,
                    reason=EMAIL_VERIFICATION_REASON,
                )
            if account is not None:
                resolved_account = account
            elif account_provider is not None:
                resolved_account = account_provider()
            elif _credential_provider is not None:
                resolved_account, _ = _credential_provider()
            else:
                resolved_account = _prompt_account()
            if _validate_login:
                resolved_account = validate_account(resolved_account)
            if verification_code is not None:
                code = verification_code
            elif have_code:
                code = (
                    verification_code_provider()
                    if verification_code_provider is not None
                    else _prompt_verification_code()
                )
            else:
                _send_verification_code(
                    resolved_account,
                    post=post,
                    deadline=time.monotonic() + timeout,
                )
                if verification_code_provider is not None:
                    code = verification_code_provider()
                else:
                    print("Verification code requested; check your email.", file=sys.stderr)
                    code = _prompt_verification_code()
            if _validate_login:
                code = validate_verification_code(code)
            deadline = time.monotonic() + timeout
            authentication = post(
                LOGIN_PATH,
                {"account": resolved_account, "verificationCode": code},
                None,
                deadline,
                AUTH_MAX_BYTES,
            )
            resolved_account = code = ""
            document = _parse_json_object(
                authentication,
                invalid_message="Invalid sign-in response; direct retrieval is unsupported",
                unsupported_message="Unsupported sign-in response; use the official account flow",
            )
            authentication = b""
            token = _extract_token(document, mode="email_verification")
        else:
            resolved_account, password = (_credential_provider or _credentials)()
            if _validate_login:
                resolved_account, password = validate_login(resolved_account, password)
            # Human input is not counted against the network deadline. Never time out
            # a user halfway through typing a password or expose it to a fallback.
            deadline = time.monotonic() + timeout
            authentication = post(
                LOGIN_PATH,
                {"account": resolved_account, "password": password},
                None,
                deadline,
                AUTH_MAX_BYTES,
            )
            resolved_account = password = ""
            document = _parse_json_object(
                authentication,
                invalid_message="Invalid sign-in response; direct retrieval is unsupported",
                unsupported_message="Unsupported sign-in response; use the official account flow",
            )
            authentication = b""
            token = _extract_token(document, mode="password")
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
        resolved_account = password = code = token = ""
