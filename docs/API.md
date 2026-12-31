# API Reference

## Entry Points

```python
from eighteenbirdies import (
    EighteenBirdiesClient,
    EighteenBirdiesError,
    default_store_path,
)

client = EighteenBirdiesClient.from_export("examples/synthetic-export.json")
client = EighteenBirdiesClient.import_export(
    "examples/synthetic-export.json",
    store_path="local-golf.json",
    acquired_at=None,
    timezone_name="UTC",
)
client = EighteenBirdiesClient(store_path="local-golf.json", timezone_name="UTC")
```

Passing both `export_path` and `store_path` to the constructor is an error.
`from_export` is read-only. `import_export` persists a golf-only full snapshot.
`EighteenBirdiesError` derives from `ValueError`; storage failures may raise
`OSError`. No method contacts the network. Result dictionaries/lists and
`client.provenance` are independent deep copies.

| Direct method | Resource-style equivalent |
| --- | --- |
| `list_rounds(limit=None, rounds=None)` | `rounds.list(limit=None, rounds=None)` |
| `get_round(id)` | `rounds.get(id)` |
| `summary(rounds=None)` | `stats.summary(rounds=None)` |
| `trends(rounds=None)` | `stats.trends(rounds=None)` |
| `course_history(rounds=None)` | `courses.list(rounds=None)` |
| `club_distances(rounds=None, minimum_yards=None)` | `clubs.distances(rounds=None, minimum_yards=None)` |

`rounds=None` means the full store. A list, including an empty one, is that
selection only. `minimum_yards` limits which recorded distances enter the
average, median, and quartiles.

Additional methods: `courses.get(id)`, `stats.strokes_gained(rounds=None)`,
`strokes_gained(rounds=None)`, `capabilities()`, `coverage()`, `snapshot()`,
`select_rounds()`, `handicap_series()`, `import_changes`, and `raw_golf_data()`.
`clubs.smart_distances()` is a compatibility alias for measured aggregates;
every `smart_distance` remains null.

## Rounds And Holes

Rounds are newest first, unknown timestamps last. IDs use
`18birdies:round:<source-id>` and courses use `18birdies:course:<source-id>`.
Both namespaced and raw IDs work with get methods.

Round keys:

```text
id, source_id, source, course_id, course,
date, date_utc, timestamp_ms,
strokes, score_to_par, hole_slots, holes_scored, hole_score_total,
round_handicap, holes, stats, shots, coverage
```

`select_rounds(since, until, course, holes, last)` returns a newest-first copy,
or `None` when every argument is unset. Dates are inclusive `YYYY-MM-DD` values
in the selected timezone. A round with no date is excluded from a date window.
`course` matches the namespaced course id or the source id. An id that matches
nothing returns an empty list. `holes` matches `holes_scored` and must be an
integer from 0 through 18. `since` must be on or before `until`. `last` keeps
that many newest matches. Pass the returned list to `summary`, `trends`,
`strokes_gained`, `course_history`, `club_distances`, `coverage`,
`handicap_series`, and `snapshot`. The same filters are global CLI options and
apply to `list`, `summary`, `trends`, `courses`, `clubs`, `coverage`,
`handicap`, `strokes-gained`, and `snapshot`. On `list`, `--limit` truncates
after those filters. `--minimum-yards`
is accepted only by `clubs` and `snapshot`, and only for a positive number up
to 10000. `courses.get` raises a fixed course-not-found error. The CLI has no
course-get command.

`source` is `18birdies`. `date` uses the selected timezone (default UTC).
`strokes` is the export's scoring-stroke total; `score_to_par` is its `score`
field. `round_handicap` retains the source representation and is not GHIN.
Missing values remain null. Zero/missing hole scores become null; scored-hole
counts do not imply completion. There is no default of 18 holes.

Each hole has `number`, `strokes`, `putts`, `fairway`, `green_in_regulation`, and
`shots`. The supported schema has no per-hole putting/fairway/GIR fields; those
remain null rather than distributing round totals across holes. `number` is the real
hole number; see [Hole Order For Shotgun And Back-Nine Starts](#hole-order-for-shotgun-and-back-nine-starts).

## Hole Order For Shotgun And Back-Nine Starts

The export stores each round's `holeStrokes` array in **play order**, not by
hole number. For a round that starts on hole 1, the first slot is hole 1. For a
back-nine start, the first slot is hole 10 and the slots continue 10-18, then
1-9. For a shotgun start, the first slot is the assigned starting hole and the
slots wrap around after hole 18.

Normalized rounds report each hole under its real hole number. `holes` is
sorted by `number`, each hole's `shots` are the shots recorded on that hole,
and `coverage.scored_holes_without_shots` lists real hole numbers. Course
hole-stroke averages therefore group scores by the hole that was played.

The starting hole is not exported, so it is inferred from the tracked shots,
which carry real hole numbers in the order they were played:

1. Only rounds with 9 or 18 `holeStrokes` slots are mapped this way. Other
   slot counts keep slot `i` as hole `i + 1`.
2. An 18-slot round is matched against holes 1-18. A 9-slot round is matched
   against holes 10-18 when every tracked shot is on holes 10-18 (a
   back-nine-only round), otherwise against holes 1-9.
3. Shots are ordered by timestamp, or kept in export order when any shot lacks
   a timestamp. Consecutive shots on the same hole count once.
4. A candidate starting hole fits when the tracked holes advance through the
   play order that begins there, without going backwards.
5. If the first hole of the round (hole 1, or hole 10 for a back-nine-only
   round) fits, slots are numbered from that hole. This keeps rounds that
   started normally but were tracked late, for example only on holes 15-18.
6. Otherwise, if exactly one starting hole fits, that start is used.
7. If several starting holes fit, because the starting holes were not tracked,
   the hole after the last tracked hole is used. That is the starting hole when
   the finishing hole was tracked.

The fallback keeps the previous numbering, slot `i` as hole `i + 1`, when
the round has no tracked shots, no shot carries a hole number, the tracked
holes fall outside the round's holes, or no starting hole fits the tracked
order. A shotgun or back-nine start whose tracked shots never cross from hole
18 to hole 1 cannot be told apart from a normal start tracked late, so it also
keeps sequential numbering. A back-nine-only round without tracked shots is
numbered 1-9.

The stored export is unchanged; the mapping is applied when rounds are
normalized.

## Shots And Distances

Each shot has `id`, `hole_number`, `club: {type, number, loft_angle}`,
`distance_yards`, `timestamp_ms`, `start_point`, and `end_point`. Points retain
latitude/longitude when present. The export provides no independent shot ID;
ordinal shot IDs identify entries within an unchanged export, not stable events
across reordered exports. Reconcile corrections by round and provenance.

Club aggregates group recorded shots by club type, number, and loft. A loft of
0 remains in the `club` label as `0deg`. Whole-number lofts omit any fractional
part in the label, so both `60` and `60.0` become `60deg`, and both `0` and
`0.0` become `0deg`. Fractional lofts are preserved, for example `52.5deg`.
If the loft is missing or null, the label omits the loft entirely. This keeps
club labels stable when exports change between integer and floating-point
representations of the same loft. The numeric `loft_angle` fields preserve the
recorded values; an aggregate uses the value from its first recorded shot. They
provide `club`, `type`, `number`, `loft_angle`, `total_shots`, `distance_samples`,
`average_distance`, `median_distance`, `percentile_25`, `percentile_75`,
`minimum_yards`, `smart_distance`, `distance_unit`, `method`, `full_swing_only`,
and `includes_partial_shots`. Only positive measured distances contribute
samples. `distance_unit` is yards and `method` is `recorded_shot_distance`.
`percentile_25` and `percentile_75` are inclusive sample quartiles. Both stay
null when fewer than two distances qualify. `minimum_yards` is null unless the
caller sets one. A positive minimum drops shorter distances from the average,
median, quartiles, and `distance_samples`. `total_shots` still counts every
recorded shot for that club. Smart, full-swing, and carry classification stay
unavailable, and `includes_partial_shots` stays null.

## Stats And Summaries

Round stats keys are `putts`, `putts_per_hole`, `putt_hole_count`,
`fairways_hit`, `fairways_possible`, `gir`, `gir_possible`, `fairway_pct`,
`gir_pct`, `scoring`, `fairway_directions`, `gir_directions`, and
`strokes_gained: {overall, tee_to_green, putting, sand}`.

`scoring` holds `aces`, `double_eagle_or_better`, `eagles`, `birdies`, `pars`,
`bogeys`, and `double_bogey_or_worse`. `fairway_directions` holds `left`,
`right`, `short`, and `long`. `gir_directions` holds those four plus
`no_chance`.

Zero denominators are unknown. A zero numerator with a positive denominator
remains zero. `noStats: true` suppresses a corresponding stat. Zero putts are
known only with explicit `TOTAL_PUTTS` availability. Putt-hole denominators
remain unvalidated; putts per hole stays null. Recommended SG values require
`noStats: false`; primary non-sentinel values are supported. SG=100 is always
unknown until its meaning is established independently.

A missing scoring or direction field stays null. A present zero stays zero.
`noStats: true` on `ACES`, `DOUBLE_EAGLE_OR_BETTER`, `EAGLES`, `BIRDIES`,
`PARS`, `BOGEYS`, or `DOUBLE_BOGEY_OR_WORSE` hides that scoring count. Fairway
and green directions use the fairway or green denominator and the same
`FAIRWAY_HIT_PERCENTAGE` or `GIR_PERCENTAGE` availability flag. A count above
its denominator is unknown. An impossible fairway-hit or green count still
clears that denominator, and the related directions stay unknown with it.

Summaries group scoring by scored-hole count, excluding round totals that
disagree with the hole sum. Each bucket includes average and best strokes and,
for those same consistent rounds, average and best `score_to_par`. They also
include scoring and miss-direction totals as `{total, rounds}`. A total stays
null when no selected round has that count. Each bucket also includes
`average_putts_per_round`, `putt_rounds`, `fairway_pct`, `fairway_rounds`,
`gir_pct`, and `gir_rounds` for that scored-hole count. The summary repeats
those totals across the whole selection. Putting, fairway, and GIR aggregates
still expose their contributing round counts. Nine-hole and eighteen-hole
stroke averages stay in separate buckets. The selection-wide
`average_putts_per_round` is null when the putts being averaged come from more
than one `holes_scored` value; each bucket keeps its own average. `putts_per_hole`
stays null.

`trends()` returns `{undated_rounds, months, last_10, last_20}`. `months` is the
calendar-month list, each item spread from `summary()` plus `month`. Rounds
with no date stay out of those buckets, and `undated_rounds` counts them.
`last_10` and `last_20` are summaries of the newest matching rounds, including
rounds that have no date when they fall in that newest-first window. Course
history includes round IDs, the same scoring breakdown, and `hole_strokes`.
Each hole entry is `{number, rounds, average_strokes, times_highest_score}`:
average recorded strokes by hole number, the number of rounds that scored that
hole, and how often that hole tied for the highest score in the round. Unscored
slots are omitted. This is the player's own hole strokes, not par, putts,
fairway, or green results. `handicap_series()` returns
`{source: "round_handicap", ghin: false, numeric_rounds, newest_minus_oldest,
rounds: [{id, date, round_handicap, round_handicap_number}]}` in newest-first
order. `round_handicap` keeps the source spelling. `round_handicap_number` is a
finite float only for an int, a float, or a plain decimal string with an
optional leading minus and no units or other text. Anything else stays null.
`numeric_rounds` counts those floats. `newest_minus_oldest` is the first numeric
value minus the last in newest-first order, or null when fewer than two exist.
This is still not GHIN. SG aggregation returns `{mean, rounds}` for each
supported category and uses the same selected round list as `summary`. The CLI
command is `strokes-gained`.

## Capabilities, Coverage And Snapshots

Capabilities describe parser support, not proof that a particular round has
data. Live API, automatic refresh, smart distances, per-hole putting/fairway/GIR,
pace, penalties, and GHIN handicap are not supported. Scoring counts, miss
directions, hole-number stroke averages, and the source handicap series are
supported only as exported or directly aggregated values. The capability keys
for those are `scoring_distribution`, `fairway_directions`, `gir_directions`,
`hole_stroke_averages`, and `source_handicap_series`.

Round coverage identifies scored holes without shot entries, missing club or
distance data, unmatched shot-hole assignments, unscored slots, and score-total
disagreements. Scoring strokes and exported shots are separate counts.
`shot_tracking_complete` stays null. Aggregate coverage includes round/hole/shot
counts, `rounds_without_course` for selected rounds whose course id is null,
and `issue_counts` with a selected-round count for every per-round issue.
`putt_hole_count` counts raw `puttHoleCount` values as `missing`, `zero`,
`positive`, and `positive_equals_holes_scored`. `strokes_gained_counts` counts,
for `overall`, `tee_to_green`, `putting`, and `sand`, whether the source value
`sg()` would read was `absent`, `exactly_100`, or `kept`. A suppressed
`noStats: true` value counts as absent. 100 stays unknown, and putts per hole
stays null. `recognized_keys.rounds` is a round count for each name in
`ROUND_FIELDS`, taken from the raw round. `recognized_keys.shot_entries` counts
shot entries that contain `holeNumber`, `stickTypeAndNumber`, or
`distanceInYards`. A filtered round list keeps these counts on that selection.
Latest-round diagnostics remain.

The CLI flag `--redact-coordinates` replaces `latitude`, `longitude`,
`start_point`, `end_point`, `startPoint`, and `endPoint` with null in that
command's JSON. `--redact-identity` replaces `id`, `source_id`, `course_id`,
`course`, `name`, `round_handicap`, `round_handicap_number`, and `round_ids`
with null. Both are global and come before the subcommand. Scores and distances
remain. The stored subtree is unchanged.

CLI failures that can be named without private data say `round not found`,
`export is not valid JSON`, `cannot read the export or store`,
`store path is not writable`, `timed out waiting for the local store lock`, or
`store lock must be a regular file`. `courses.get` says `course not found`, and
the CLI prints that same sentence if it is raised. Filter and option mistakes
use the same fixed sentences as the SDK: a date must be `YYYY-MM-DD`, since
must be on or before until, holes must be 0 through 18, and last and limit
must be nonnegative. The course filter must be an id. Round filters apply only
to the commands named by the filter sentence, and minimum yardage applies only
to the commands named by the yardage sentence. Those sentences are built from
the same command lists the CLI checks, so a new command stays in the specific
error. `--export` cannot
be combined with `retrieve` or `import`. Schema failures keep one generic
message. None of them echo paths, identifiers, or file contents.

`snapshot()` returns `source`, `date_timezone`, `last_fetched`, `imported_at`,
`provenance`, `total_rounds`, `total_shots`, `recent_rounds` (up to 10), `rounds`,
`clubs`, `summary`, `trends`, `handicap_series`, `capabilities`, `coverage`, and
`strokes_gained`. A selected round list limits the round-derived fields.
Provenance still describes the whole store.
`last_fetched` means actual acquisition time or null, never local sync time.
`total_shots` counts exported shot entries, not scoring strokes.

`raw_golf_data()` returns `{activityData, playedClubs}` with the exact approved
source subtrees, including unknown fields and original zero/null values. The
normalized interface exposes known fields only.

## Import Validation And Persistence

Accepted input has `myData.activityData.rounds` and optional
`myData.clubData.playedClubs`. If `roundCount` is present, it must match the
rounds list. Known fields are validated; unknown fields inside the retained
subtrees are preserved for future parsing. Unrelated account categories are
excluded. The original full source's hash/size remain in provenance, not its
unrelated personal content.

Limits: 64 MiB for both input and the complete encoded store, 10,000
rounds/courses, 18 scorecard slots per round, 10,000 shot entries per round,
100,000 total shot entries, 100 levels of JSON nesting, and 1,000,000 JSON nodes
(containers, keys, and values). Structural complexity is checked before JSON
decoding, then exact bounds and numeric ranges are checked on the parsed tree;
aggregate shot/round limits are checked before raw golf copies or normalization.
Only regular UTF-8 files are accepted (an optional UTF-8 signature is supported);
UTF-16/32 autodetection is disabled. Nonblocking open and file-size checks
precede reading. Invalid JSON/types,
duplicate object keys/entity IDs/recommended stat types, nonfinite numbers,
invalid counts, and out-of-range coordinates/distances are rejected. Positive
timestamps are Unix milliseconds, not guessed seconds. Missing data remains
unknown. Unsupported new schemas should be validated before use.

Imports serialize via a regular-file local advisory lock. They write a private
temporary file, fsync, and atomically replace the store. The candidate is fully
normalized and the complete UTF-8 store is encoded and size-checked before any
replacement. Unicode is retained as UTF-8 rather than expanded ASCII escapes;
encoding, size, or normalization failures preserve the previous bytes.
Identical hashes do not
rewrite bytes or advance freshness. Explicit later actual acquisition times
can update acquisition metadata; backwards times for identical hashes fail.
New snapshots omitting existing round IDs fail rather than erasing history.
The import command's JSON adds `store_rewritten`, `rounds_added`,
`rounds_changed`, and `changed_rounds`. `store_rewritten` is false when the
source hash matches and the bytes stay. `rounds_added` counts source ids that
were not in the previous store, or every round when the store is new.
`rounds_changed` counts rounds present in both whose `strokes`, `holeStrokes`,
`shotEntries`, or `roundHandicap` differ. `changed_rounds` splits that count by
those four field names. A round can increment more than one field. Other field
changes, including `score` and `stats`, do not increment these counts. The
object has no round ids, course names, or values. `import_changes` on the
returned client is the same object; opening a store later returns null.
Pass `new_store=True` (CLI: `--store PATH import EXPORT --new-store`) to write a
shortened archive to a different file. `--store` is global and comes before
`import`. That call fails if the destination already exists, including as a
symlink, and it does not modify the original store. Edits/deleted shot entries inside existing rounds are accepted. The previous
store survives validation/write/replacement errors. An existing corrupt store
is not silently overwritten. Use a separate store for intentional reduced
archives; no deletion override is currently provided.
## Programmatic Retrieval

```python
from pathlib import Path
from eighteenbirdies.retrieval import request_verification_code, retrieve

# One-step callback flow (requests code, invokes callback, downloads archive)
result = retrieve(
    Path("/private/18Birdies_archive.json"),
    account_provider=lambda: "user@example.invalid",
    verification_code_provider=get_code_from_user,
)

# Two-step flow (request code first, submit later without sending a second email)
request_verification_code(account="user@example.invalid")
result = retrieve(
    Path("/private/18Birdies_archive.json"),
    account="user@example.invalid",
    verification_code="123456",
)
```

Both helpers inspect the public export page first and never retry failed
authentication requests. Credentials, codes, and tokens are never included in
returned dictionaries or error messages.
