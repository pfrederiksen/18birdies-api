# 18birdies-api

[![Test And Build](https://github.com/pfrederiksen/18birdies-api/actions/workflows/ci.yml/badge.svg)](https://github.com/pfrederiksen/18birdies-api/actions/workflows/ci.yml)

![Original illustration of golf scorecards and shot paths processed locally](assets/18birdies-banner.jpg)

**Your golf export. Your machine.**

An unofficial Python SDK and JSON CLI for **official 18Birdies account exports**.
Explore rounds, hole scores, recorded shots, measured club distances, course
history, and trends without uploading an export or handing over credentials.

This is an export-backed client, **not a live API**. Offline commands do not
contact the network. An explicitly invoked retrieval command downloads an export
through the official flow using direct HTTP or an optional browser fallback. It does not sync in the background.
It is not affiliated with, endorsed by, or supported by
18Birdies. The name identifies the compatible export format.

## Install

Requires **Python 3.11 or newer**. The core package has **zero third-party runtime
dependencies**. Optional extras add Playwright (browser retrieval) and `tzdata`
(named IANA zones on platforms without system zone data).

Install from a checkout (the supported distribution path; CI builds and validates
wheels but does not publish them):

```sh
git clone https://github.com/pfrederiksen/18birdies-api.git
cd 18birdies-api
python -m pip install .
```

Editable install with development and timezone extras:

```sh
python -m pip install -e '.[dev,timezones]'
```

Optional retrieval extra (visible Chromium fallback only):

```sh
python -m pip install '.[retrieve]'
python -m playwright install chromium
```

After install, the `18birdies` console script is available. `python -m eighteenbirdies`
runs the same CLI. Windows, macOS, and Linux are covered by a Python
3.11/3.12/3.13/3.14 CI matrix.

There is no Homebrew formula, Go module, release-binary workflow, or Xcode
project for this package.

## Quick Start

The included export is entirely invented. No account or network access is
required to try it:

```sh
18birdies --export examples/synthetic-export.json summary --json
18birdies --version
```

To work with your own data, obtain the JSON through the official 18Birdies
account-data download flow and keep the original outside this repository. A
read-only command does not create a store:

```sh
18birdies --export /private/account-export.json list --limit 5 --json
```

To create a local golf-only store:

```sh
18birdies import /private/account-export.json --json
18birdies list --limit 5 --json
18birdies round '18birdies:round:ROUND_ID' --json
18birdies summary --json
18birdies trends --json
18birdies courses --json
18birdies clubs --json
18birdies coverage --json
18birdies handicap --json
18birdies strokes-gained --json
18birdies capabilities --json
18birdies snapshot --json
```

On Windows, use a normal quoted Windows path for your export.

Round selection also comes before the subcommand and applies to `list`,
`summary`, `trends`, `courses`, `clubs`, `coverage`, `handicap`,
`strokes-gained`, and `snapshot`:

```sh
18birdies --timezone America/Los_Angeles --since 2025-01-01 --until 2025-12-31 summary --json
18birdies --course 18birdies:course:COURSE_ID --holes 18 trends --json
18birdies --last 20 clubs --minimum-yards 100 --json
```

`--since` and `--until` are inclusive `YYYY-MM-DD` dates in the selected
timezone, and since must fall on or before until. A round with no date is left
out of a date window. `--course` accepts the namespaced id or the source id. An
unknown course id returns no rounds. `--holes` matches `holes_scored` from 0
through 18, so 9-hole and 18-hole rounds stay separate. `--last` keeps that
many newest matches. On `list`, `--limit` truncates after those filters.
`--minimum-yards` applies only to `clubs` and `snapshot` and must be a positive
number up to 10000. It drops shorter recorded distances from the average,
median, and percentiles. The shot count stays, and partial shots are still not
classified.

### Command output shapes

`trends` JSON is an object with `undated_rounds`, `months`, `last_10`, and
`last_20`. Each month and each recent window uses the same summary as
`summary`. Rounds with no date stay out of the month buckets.
`strokes-gained` JSON is `{overall, tee_to_green, putting, sand}`, each
`{mean, rounds}`, for the selected rounds. Round scoring counts
are under `stats.scoring`. Fairway and green miss counts are under
`stats.fairway_directions` and `stats.gir_directions`. Each scoring bucket also
includes that hole-count's putt average, fairway percentage, and
green-in-regulation percentage with their round counts. The selection-wide putt
average is null when those putts come from more than one scored-hole count.
Course JSON adds `hole_strokes`, with `number`, `rounds`, `average_strokes`, and
`times_highest_score` for each scored hole. `handicap` JSON is
`{source, ghin, numeric_rounds, newest_minus_oldest, rounds}` and `ghin` is
false. Each round keeps `round_handicap` and adds `round_handicap_number` when
the source value is numeric. `coverage` JSON adds key-presence counts, per-issue
counts, discarded putt-hole and strokes-gained shapes, and
`rounds_without_course`. Import JSON adds `store_rewritten`, `rounds_added`,
`rounds_changed`, and `changed_rounds`.

## Configuration

### Global CLI options

These options come **before** the subcommand:

| Option | Purpose |
| --- | --- |
| `--store PATH` | Local golf-only store path (default below) |
| `--export PATH` | Read an official export without writing a store (not with `retrieve` or `import`) |
| `--timezone ZONE` | IANA zone for round calendar dates (default `UTC`) |
| `--since` / `--until` | Inclusive `YYYY-MM-DD` date window in that timezone |
| `--course ID` | Namespaced or source course id |
| `--holes N` | Match `holes_scored` (`0`–`18`) |
| `--last N` | Keep the newest matching rounds |
| `--minimum-yards N` | For `clubs` and `snapshot` only; positive, up to `10000` |
| `--redact-coordinates` | Null shot coordinates in that command's JSON only |
| `--redact-identity` | Null ids, course names, and handicap fields in that JSON only |
| `--json` | Accepted for clarity; output is always JSON |
| `--version` | Print `18birdies <version>` and exit |

### Subcommand options

| Command | Options |
| --- | --- |
| `retrieve` | `--output PATH` (required unless `--request-code`), `--timeout SECONDS` (30–900, default 300), `--method {direct,browser,cloud,cloud-env}` (default `direct`), `--request-code`, `--have-code` |
| `import` | `PATH`, `--acquired-at ISO8601` (timezone required), `--new-store` |
| `list` | `--limit N` |
| `round` | `ID` |

`--store` is global, so shortened archives use:

```sh
18birdies --store /private/shorter.json import /private/shorter-export.json --new-store
```

`--new-store` fails when that store file already exists. The default import keeps
refusing to drop rounds that are already stored.

### Default store path

The default store is `$XDG_DATA_HOME/eighteenbirdies/export.json` when
`XDG_DATA_HOME` is set to an absolute path; otherwise
`~/.local/share/eighteenbirdies/export.json`. Relative `XDG_DATA_HOME` values
are ignored. The package never writes into the installed package tree.

### Environment variables

| Variable | Role |
| --- | --- |
| `XDG_DATA_HOME` | Absolute base for the default store directory |
| `DEBUG`, `PWDEBUG`, `SSLKEYLOGFILE` | If nonempty, `retrieve` refuses to start; the browser child does not inherit them |
| `EIGHTEENBIRDIES_EMAIL_ENV`, `EIGHTEENBIRDIES_PASSWORD_ENV`, `EIGHTEENBIRDIES_VERIFICATION_CODE_ENV` | Used only by explicit `retrieve --method cloud-env` (see [Cloud preparation](docs/CLOUD_PREPARATION.md)) |
| `HTTPS_PROXY` / `https_proxy` | Required for `cloud-env` (no credential in the proxy URL) |
| `SSL_CERT_FILE` / `SSL_CERT_DIR` | Standard TLS trust overrides for `cloud-env` and direct HTTPS |
| `EIGHTEENBIRDIES_BROWSER_TEST` | Set to `1` only to enable the optional live Chromium download test |

In default terminal `retrieve` mode, credentials are never accepted as
command-line options or read from environment variables, files, credential
stores, or existing browser sessions.

On platforms without IANA time zone data, install
`python -m pip install '.[timezones]'` for named zones. UTC works without this
optional extra.

## Output and exit codes

CLI results are always JSON on stdout (`indent=2`, ASCII-safe, no NaN).
`--json` may follow the subcommand for clarity. Successful commands exit `0`.
Handled failures print a fixed message on stderr and exit `2` without echoing
private input.

Named safe messages include `round not found`, `export is not valid JSON`,
`cannot read the export or store`, and `store path is not writable`. Other fixed
messages cover lock timeouts, filter mistakes, retrieval failures, and reduced
archives. The [API reference](docs/API.md) lists them. Schema failures keep one
generic message. Paths, identifiers, and file contents are not echoed.

Successful `retrieve` also prints a stderr notice that the file is the full
account archive (not a golf-only store) and JSON with byte count, SHA256, and
`"golf_only": false`.

## Retrieve Your Archive

The default retrieval command is **browser-free** and requires no extra packages:

```sh
18birdies retrieve --output /private/18Birdies_archive.json --timeout 300
18birdies --export /private/18Birdies_archive.json summary --json
18birdies import /private/18Birdies_archive.json --json
```

Run it in your own interactive terminal. It checks the public export page first:
when email-code verification is active, it prompts for your hidden email,
requests one verification code via `sendVerificationCode`, prompts for the
hidden code, and downloads the archive. When password login is active, it
prompts for your hidden email and password. Credentials, codes, and tokens
remain in process memory only. No cookies or credentials are saved, and no
automatic authentication retry occurs. Python cannot guarantee erasure of
process memory; files are not encrypted.

Use an existing private local directory and a new filename. Retrieval validates
the complete JSON account archive with the existing parser before atomically
publishing it without replacing any file or symlink. POSIX output uses mode
0600; Windows inherits account ACLs. The local filesystem must support hard
links. Retrieved archives include private account categories beyond golf.
Use `import` explicitly to keep golf data only.

You can also run the email-verification flow in two steps when you want to
request a code first and submit it in a separate command:

```sh
18birdies retrieve --request-code
18birdies retrieve --have-code --output /private/18Birdies_archive.json
```

For programmatic callers, `eighteenbirdies.retrieval.retrieve()` accepts
`account_provider` and `verification_code_provider` callbacks (or an already
received `verification_code` paired with `account`), and
`eighteenbirdies.retrieval.request_verification_code()` requests a code
without downloading an archive. Unattended `cloud-env` runs never call
`sendVerificationCode`: when only email and password are set and the export
page requires email verification, `cloud-env` fails closed with
`Security verification required; complete the official account flow` and
`email_verification_required` on the next stderr line. Passing an already
received code in `EIGHTEENBIRDIES_VERIFICATION_CODE_ENV` with
`EIGHTEENBIRDIES_EMAIL_ENV` submits `verificationCode` directly.
Phone verification, social sign-in, MFA, CAPTCHA, redirects, access denial,
and bot challenges are not automated. Use `--method browser` to complete the
official page yourself. No browser launches automatically.

`--timeout` (30–900 seconds, default 300) sets a shared network deadline after
hidden credential entry. Individual socket operations have at most 30 seconds;
operating-system DNS resolution can have its own timeout. Human terminal input
has no deadline; Ctrl-C cancels cleanly. Responses are bounded (64 KiB for login,
64 MiB for the archive), must be uncompressed JSON, and are not redirected or
retried. Existing parser schema/depth/node/round/shot limits apply before saving.
Interrupted or invalid downloads are not published. Handled failures clean the
temporary file; abrupt process termination can leave a private temporary file.
Existing directory permissions are unchanged. Do not use a shared/synced folder.

An optional **explicit browser fallback** is also available:

```sh
python -m pip install '.[retrieve]'
python -m playwright install chromium
18birdies retrieve --method browser --output /private/18Birdies_archive.json --timeout 900
```

This opens a fresh visible Chromium session at the
[official export page](https://18birdies.com/download-account-data/).
Sign in directly there, complete security checks yourself, then select
**Request My Data**. No browser profile is saved; closing the window cancels.
The archive is saved only while that page is still `https://18birdies.com/`.
A download from any other host is refused and is not written. Social sign-in
may leave the site and return; finish on the official export page.
Its timeout bounds the interactive download wait; startup and initial navigation
each have a separate 30-second limit. It accepts the official UTF-8 JSON data-URL
download only, ignoring the remote filename. Encoded and decoded sizes are
bounded; compressed archives and other download URLs are rejected. Neither
method extracts archive members or accepts server-supplied local paths. Do not
enable Playwright tracing, debug logging, or video recording with private data.
The official website may load its own third-party resources; the package adds
no analytics.

See [protocol evidence and limits](docs/RETRIEVAL.md). Tests use invented data and
mock HTTP/browser responses; a real Chromium synthetic data-URL download was
also verified. A separately authorized cloud-env integration test retrieved and parsed an
official archive; no account data or credentials are included.

Saved cloud environment preparation is documented in
[Cloud preparation](docs/CLOUD_PREPARATION.md). The proposed proxy adapter has
offline synthetic coverage; `retrieve --method cloud` currently stops before
reading secrets or sending requests because proxy JSON substitution is unverified.
The separately selected `retrieve --method cloud-env` uses actual Personal Vault
environment-variable values through the required verified proxy transport. See
the cloud preparation guide for exact keys and scope; never put values in commands.
Offline retrieval testing notes are in [CLOUD_TESTING.md](CLOUD_TESTING.md).

## Python SDK

```python
from eighteenbirdies import EighteenBirdiesClient

client = EighteenBirdiesClient.from_export("examples/synthetic-export.json")

for round_ in client.rounds.list(limit=5):
    print(round_["date"], round_["course"], round_["strokes"])

round_ = client.rounds.get("18birdies:round:demo-round-01")
shots = round_["holes"][0]["shots"]
summary = client.stats.summary()
trends = client.stats.trends()  # {"undated_rounds", "months", "last_10", "last_20"}
gained = client.stats.strokes_gained()  # selected rounds, or every round when omitted
courses = client.courses.list()
distances = client.club_distances(minimum_yards=None)
coverage = client.coverage()
handicap = client.handicap_series()
recent = client.select_rounds(since="2026-01-01", holes=18, last=20)
```

Import explicitly when persistence is useful:

```python
client = EighteenBirdiesClient.import_export(
    "/private/account-export.json",
    store_path="/private/golf.json",
    acquired_at=None,  # Set only when the actual download time is known.
)
client = EighteenBirdiesClient(store_path="/private/golf.json")
snapshot = client.snapshot()
```

Round dates default to UTC. Set `timezone_name="Europe/London"` in the SDK or
global `--timezone Europe/London` in the CLI for local calendar dates; exact
`timestamp_ms` and `date_utc` remain available.

See [the API reference](docs/API.md) for fields, source IDs, resource methods,
storage behavior, and validation limits. A small invented walkthrough lives in
`examples/analyze.py`.

## What The Data Can Tell You

| Available when present in an export | Deliberately not inferred |
| --- | --- |
| Round totals and per-hole scores, numbered by the real hole played even for shotgun or back-nine starts when shots were tracked ([details](docs/API.md#hole-order-for-shotgun-and-back-nine-starts)) | A completed 18-hole round from a partial card |
| Recorded shots, clubs, distances, coordinates | All scoring strokes from the shot-entry count |
| Round putting, fairway and GIR statistics | Per-hole putts, fairways, or GIR |
| Birdies, pars, bogeys, and miss directions | A count hidden by `noStats` or a zero denominator |
| Measured distances, medians, and quartiles | Smart, carry, or full-swing distances |
| Course history, hole-number stroke averages, and scoring by hole count | Nine- and eighteen-hole stroke averages mixed together |
| Valid non-sentinel strokes-gained values | A genuine result from the unvalidated SG=100 marker |
| Source handicap values in date order | An official GHIN handicap |

`null` means unknown. A verified zero remains zero. Invalid/zero denominators
do not become rates. The inspected schema's putt-hole denominators have not
been validated, so putts per hole stays unknown even when round putts exist.

Tracking coverage is explicit: scored holes without shots, missing club or
distance fields, unmatched shot-hole assignments, unscored slots, and score
disagreements are visible. Every hole having a shot still does not prove that
every putt, penalty, or shot was recorded. `shot_tracking_complete` remains null.
Future shot tracking cannot fill historical gaps.

## Local Data Handling

Import preserves the complete `myData.activityData` and
`myData.clubData.playedClubs` subtrees, including future fields. It excludes
other account categories. The retained golf data can still include sensitive
identifiers and precise coordinates. **The original export, imported store,
and CLI output are private data.** They are not encrypted by this package.

Imports use a local advisory lock, temporary file, flush/fsync, and atomic
replacement. POSIX files use mode 0600; new directories use 0700. Windows
inherits the current account's filesystem ACLs. Use a private local directory,
not a shared/network/synced drive. Existing directory permissions are untouched.

Provenance records the source SHA256/size, import time, and actual download time
only when explicitly supplied with `--acquired-at ISO8601`. Import time never
pretends to be download time. Identical exports keep existing metadata and bytes
unless a new, explicit actual acquisition time is supplied. Imports that omit
previously imported round IDs are rejected, preserving the prior store. Normal
edits to existing rounds and shot entries are accepted. Intentional reduced
archives should use a separate store (see `--new-store` above).

`--redact-coordinates` replaces `latitude`, `longitude`, `start_point`,
`end_point`, `startPoint`, and `endPoint` with null in that command's JSON.
Scores, distances, and round totals stay. The store and the saved archive are
unchanged. `--redact-identity` likewise nulls `id`, `source_id`, `course_id`,
`course`, `name`, `round_handicap`, `round_handicap_number`, and `round_ids`
in that command's JSON. Use either flag before pasting output from a terminal
scrollback.

No scheduled acquisition or ongoing-refresh promise is made. Re-export and
import when you need newer data. See [security notes](SECURITY.md) before sharing
logs or reports; bug reports must use invented examples only.

## Development

```sh
python -m venv .venv
# Activate the environment using your shell's usual command.
python -m pip install -e '.[dev,timezones]'
python -m pytest -q --cov=eighteenbirdies --cov-report=term-missing --cov-fail-under=90
ruff check .
ruff format --check .
python -m mypy
python -m build
python -m twine check dist/*
```

CI ([Test And Build](.github/workflows/ci.yml)) runs that suite on three
operating systems and Python 3.11 through 3.14, reports coverage, type-checks
the client and retrieval modules, validates the wheel/source archive and CLI,
and optionally runs a synthetic Chromium data-URL download. It does not publish
packages. Releases and package-index uploads are manual maintainer operations.

Additional workflows:

- [CodeQL](.github/workflows/codeql.yml) analyzes Python on push/PR to `main` and on a weekly schedule.
- [Export Protocol](.github/workflows/protocol.yml) weekly (and on demand) fetches the public export page and same-host scripts with no credentials, and fails if the login or archive path disappears.

See [contributing](CONTRIBUTING.md), [cloud testing](CLOUD_TESTING.md), and
[changelog](CHANGELOG.md).

## License

MIT. See [LICENSE](LICENSE). Copyright (c) 2026 18birdies-api contributors.
