"""Match the public export page against the known login and archive paths.

This module does not open a network connection. A scheduled job fetches the
official page, the same-host scripts it references, and the chunks those
scripts import, then asks these helpers whether the paths are still named.
"""

from collections.abc import Callable, Iterable
from html.parser import HTMLParser
import re
from typing import Literal
from urllib.parse import urljoin, urlsplit

OFFICIAL_ORIGIN = "https://18birdies.com"
OFFICIAL_HOST = urlsplit(OFFICIAL_ORIGIN).hostname
OFFICIAL_EXPORT_PAGE = "https://18birdies.com/download-account-data/"
LOGIN_PATH = "/usercentral/api/user/userLogin"
EXPORT_PATH = "/usercentral/api/user/getMyData"
SEND_VERIFICATION_CODE_PATH = "/usercentral/api/user/sendVerificationCode"
REQUIRED_PATHS = (LOGIN_PATH, EXPORT_PATH)
MAX_PUBLIC_SCRIPTS = 25
PUBLIC_ASSET_MAX_BYTES = 2_000_000

# Published bundles write `true` as `!0`. The default parameter stays `=!1`.
_EMAIL_VERIFICATION_ON = re.compile(
    r"emailVerification\b\s*(?::\s*|\w*\s*=\s*)(?:!\s*0|true)\b",
    re.IGNORECASE,
)
_PASSWORD_ASSIGNMENT = re.compile(r"""\.password\s*=|["']password["']\s*:|\bpassword\s*:""")
_VERIFICATION_CODE_ASSIGNMENT = re.compile(
    r"""\.verificationCode\s*=|["']verificationCode["']\s*:|\bverificationCode\s*:"""
)
_SIGN_IN_FILE = re.compile(r"(?:^|/)(SignIn\.[A-Za-z0-9_-]+\.js)$")


class _ScriptLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for _name, candidate in attrs:
            if isinstance(candidate, str) and candidate.split("?", 1)[0].endswith(".js"):
                self.links.append(candidate)


_JS_REFERENCE = re.compile(r"""["']([^"']+\.js)["']""")


def _same_host(url: str) -> str | None:
    parts = urlsplit(url)
    if (
        parts.scheme == "https"
        and parts.hostname == OFFICIAL_HOST
        and parts.username is None
        and parts.password is None
    ):
        return url
    return None


def linked_scripts(page_html: str, page_url: str = OFFICIAL_EXPORT_PAGE) -> list[str]:
    """Return same-host HTTPS script URLs referenced by the public export page."""
    parser = _ScriptLinks()
    parser.feed(page_html)
    scripts: list[str] = []
    for candidate in parser.links:
        absolute = _same_host(urljoin(page_url, candidate))
        if absolute is not None:
            scripts.append(absolute)
    return scripts


def imported_scripts(javascript: str, script_url: str) -> list[str]:
    """Return same-host scripts named by a public chunk.

    Only `./file.js` and `/_astro/file.js` references are followed. A bare
    `_astro/file.js` string is also present in some bundles and would resolve
    to `/_astro/_astro/file.js` from a chunk that already lives in `/_astro`.
    """
    scripts: list[str] = []
    for candidate in _JS_REFERENCE.findall(javascript):
        if candidate.startswith("./") and "/" not in candidate[2:]:
            absolute = _same_host(urljoin(script_url, candidate))
        elif candidate.startswith("/_astro/") and "/" not in candidate.removeprefix("/_astro/"):
            absolute = _same_host(urljoin(OFFICIAL_ORIGIN, candidate))
        elif candidate.startswith(f"{OFFICIAL_ORIGIN}/_astro/"):
            name = candidate.removeprefix(f"{OFFICIAL_ORIGIN}/_astro/")
            absolute = _same_host(candidate) if "/" not in name else None
        else:
            absolute = None
        if absolute is not None:
            scripts.append(absolute)
    return scripts


def paths_present(*texts: str) -> dict[str, bool]:
    """Report which required export paths appear in the supplied public text."""
    combined = "\n".join(texts)
    return {path: path in combined for path in REQUIRED_PATHS}


def collect_same_host_scripts(
    page_html: str,
    read_script: Callable[[str], str],
    *,
    max_scripts: int = MAX_PUBLIC_SCRIPTS,
    page_url: str = OFFICIAL_EXPORT_PAGE,
) -> tuple[list[str], list[str]]:
    """Fetch same-host scripts linked by the page and imported by those scripts."""
    pending = linked_scripts(page_html, page_url)
    seen: list[str] = []
    bodies: list[str] = []
    while pending and len(seen) < max_scripts:
        url = pending.pop(0)
        if url in seen:
            continue
        seen.append(url)
        body = read_script(url)
        bodies.append(body)
        for child in imported_scripts(body, url):
            if child not in seen and child not in pending:
                pending.append(child)
    return seen, bodies


def email_verification_enabled(*texts: str) -> bool:
    """True when a public asset turns SignIn email verification on."""
    return any(_EMAIL_VERIFICATION_ON.search(text) is not None for text in texts)


def password_login_replaced(*texts: str) -> bool:
    """True when sendVerificationCode is the login and password is no longer sent.

    Phone sign-in already calls sendVerificationCode while the email branch can
    still assign password. That bundle is not a replacement. Replacement is a
    userLogin payload that assigns verificationCode and does not assign password.
    """
    combined = "\n".join(texts)
    if "sendVerificationCode" not in combined or LOGIN_PATH not in combined:
        return False
    has_password = _PASSWORD_ASSIGNMENT.search(combined) is not None
    has_code = _VERIFICATION_CODE_ASSIGNMENT.search(combined) is not None
    return has_code and not has_password


def verification_code_supported(*texts: str) -> bool:
    """True when public assets name the email-code send, login, and archive contract."""
    combined = "\n".join(texts)
    return (
        SEND_VERIFICATION_CODE_PATH in combined
        and LOGIN_PATH in combined
        and EXPORT_PATH in combined
        and _VERIFICATION_CODE_ASSIGNMENT.search(combined) is not None
    )


def login_mode(*texts: str) -> Literal["email_verification", "password"]:
    """Return the login shape currently active on the official export page."""
    if email_verification_enabled(*texts) or password_login_replaced(*texts):
        return "email_verification"
    return "password"


def sign_in_filenames(urls: Iterable[str]) -> list[str]:
    """Return SignIn asset filenames from same-host script URLs, in crawl order."""
    names: list[str] = []
    for url in urls:
        match = _SIGN_IN_FILE.search(urlsplit(url).path)
        if match is not None and match.group(1) not in names:
            names.append(match.group(1))
    return names


def sign_in_asset_log(urls: Iterable[str]) -> str:
    """One secret-free log line naming the SignIn file, or none."""
    names = sign_in_filenames(urls)
    listed = ", ".join(names) if names else "none"
    return f"SignIn asset: {listed}"
