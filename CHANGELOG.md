# Changelog

## Unreleased

## 0.6.1

- Club labels now format equivalent whole-number lofts identically, whether
  the export encodes them as integers (`60`) or floats (`60.0`). Both produce
  `60deg`; fractional lofts such as `52.5deg` are unchanged. Numeric
  `loft_angle` values are preserved.

- The weekly export-protocol check now sends an explicit User-Agent when
  reading the public export page and its scripts. The official host answers the
  default urllib User-Agent with HTTP 403, which made the scheduled check fail
  with "Official export page could not be read."

## 0.6.0

- Direct retrieval now supports the official export page's email-verification
  code login (`sendVerificationCode` + `userLogin` with `verificationCode`)
  alongside password login, selected automatically from the public export page
  assets. Interactive terminal runs prompt for hidden email and verification
  code; two-step CLI flags `--request-code` and `--have-code`, programmatic
  callbacks (`account_provider`, `verification_code_provider`), and
  `request_verification_code()` are also supported.
- Unattended `cloud-env` runs remain fail-closed (never sending verification
  emails automatically) unless `EIGHTEENBIRDIES_VERIFICATION_CODE_ENV` is
  explicitly supplied with an already-received code.
- Updated `scripts/check_export_protocol.py` and `protocol_assets.py` to
  validate the full live email-verification contract (`sendVerificationCode`,
  `verificationCode`, `userLogin`, `getMyData`) as well as password-login
  compatibility.
- Normalized rounds now number `holeStrokes` by the real hole played. The
  export lists hole scores in play order, so shotgun and back-nine starts were
  shifted. The starting hole is inferred from tracked shot hole numbers and
  their order; rounds without usable shot data keep sequential numbering. See
  "Hole Order For Shotgun And Back-Nine Starts" in the API reference.

## 0.5.0

- Direct and `cloud-env` retrieval stop before a password POST when the public
  export page requires email verification or `sendVerificationCode` has replaced
  that password login. Unattended `cloud-env` stderr keeps the official-flow
  sentence and adds `email_verification_required`. The weekly protocol check
  fails on that login change and logs the SignIn filename. This package does
  not call `sendVerificationCode`.

## 0.4.0

- Scoring buckets now include average putts, fairway percentage, and
  green-in-regulation percentage, each with its round count. The selection-wide
  putts average stays null when those putts come from more than one scored-hole
  count. Putts per hole stays null.
- Import JSON reports whether the store was rewritten, how many rounds were
  added, and how many changed, split by strokes, hole scores, shot entries, and
  source handicap. Those counts do not include round ids, course names, or values.
- Coverage counts raw `puttHoleCount` values (missing, zero, positive, and
  positive values equal to scored holes) and, for each strokes-gained category,
  whether the source value was absent, exactly 100, or kept. A value of 100
  stays unknown.
- Coverage reports which recognized round and shot-entry keys were present, how
  many selected rounds have each tracking issue, and how many have no course.
- Handicap entries include a numeric reading for an int, a float, or a plain
  decimal string, plus how many values are numeric and the newest-minus-oldest
  gap. The original text stays, and this is still not GHIN.
- Added a `strokes-gained` command for the selected rounds.
  `stats.strokes_gained` now takes that round list.
- Trends report how many selected rounds have no date. Those rounds stay out of
  the month buckets.
- Filter and minimum-yardage errors are built from the command lists they name.
- A club loft of 0 stays in the club label.

## 0.3.0

- Documented that global `--store` comes before `import --new-store`. The
  shortened-archive error now shows `--store PATH import EXPORT --new-store`.
- Published exported scoring counts and fairway/green miss directions, with the
  existing `noStats` and denominator rules. Putts per hole stays null.
- Added score-to-par averages inside each hole-count bucket, course hole-stroke
  averages, and a source handicap series that remains labeled as not GHIN.
- `trends` now returns `months`, `last_10`, and `last_20`.
- Added round filters (`--since`, `--until`, `--course`, `--holes`, `--last`),
  club distance quartiles, and opt-in `--minimum-yards`.
- Added `coverage` and `handicap` commands, `--redact-identity`, and distinct
  CLI errors for a missing round, invalid JSON, and an unwritable store.
- Type-checked the client, report coverage from pytest, and check Python 3.14.
  Ruff now includes bugbear and pyupgrade. A weekly job checks that the public
  export page still names the login and archive paths.
- Reached POSIX file-mode and directory sync calls through `getattr` so mypy
  passes on Windows, where those attributes are absent.

## 0.2.0

- Added browser-free email/password retrieval, an explicit visible-browser
  fallback, and an explicit `cloud-env` proxy mode. `retrieve --method cloud`
  still stops before secrets or network access.
- Refused nonempty `DEBUG`, `PWDEBUG`, and `SSLKEYLOGFILE` before retrieval.
  The browser process does not inherit those variables, and a download is saved
  only while the page remains on `https://18birdies.com/`.
- Applied one email and password check to terminal input and `cloud-env`.
- Reported `"golf_only": false` for a retrieved archive and stated on stderr
  that the file is the full account export.
- Added `--redact-coordinates` and `import --new-store` for a shortened archive
  in a separate store.
- Added CodeQL, pip Dependabot, Ruff security checks, a mypy check of the
  retrieval modules, and an optional Chromium data-URL job.

## 0.1.0

- Introduced an offline SDK and JSON CLI for official account exports.
- Added rounds, hole scores, shot entries, measured club distances, course
  history, summaries, trends, and explicit capability/coverage diagnostics.
- Preserved unknown values, partial scorecards, source namespaces, and raw golf
  subtrees while excluding unrelated account categories from the local store.
- Added atomic local imports, portable advisory locks, provenance, unchanged
  export detection, and protection against accidentally reducing round history.
- Added synthetic examples and tests, packaging, and a cross-platform CI matrix.
