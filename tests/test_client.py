"""Synthetic-only regression coverage for the private official-export client."""

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from eighteenbirdies import client as api


def fixture():
    return {
        "myData": {
            "accountData": {"syntheticSensitiveField": "DO-NOT-COPY"},
            "friendData": {"private": "DO-NOT-COPY"},
            "clubData": {
                "playedClubs": [{"clubId": "course-a", "name": "Synthetic Course"}],
                "followedClubs": [{"private": "DO-NOT-COPY"}],
            },
            "activityData": {
                "roundCount": 2,
                "rounds": [
                    {
                        "id": "round-a",
                        "timestamp": 1762041600000,
                        "clubId": {"id": "course-a"},
                        "strokes": 9,
                        "score": 1,
                        "holeStrokes": [4, 5, 0],
                        "roundHandicap": "12.0",
                        "stats": {
                            "putts": 4,
                            "puttHoleCount": 0,
                            "fairwayHoleCount": 1,
                            "fairwayMiddles": 0,
                            "gir": 1,
                            "girHoleCount": 2,
                            "strokeGainOverall": 100,
                            "strokeGainTeeToGreen": 100,
                            "recommendedStats": [
                                {"type": "SG_PUTTING", "noStats": False, "value": -1.5}
                            ],
                        },
                        "shotEntries": [
                            {
                                "timestamp": 1762041600000,
                                "holeNumber": 1,
                                "distanceInYards": 240,
                                "stickTypeAndNumber": {
                                    "type": "WOOD",
                                    "number": "1",
                                    "loftAngle": 10,
                                },
                                "startPoint": {"latitude": 0, "longitude": 0},
                                "endPoint": {"latitude": 0.001, "longitude": 0},
                            },
                            {
                                "holeNumber": 1,
                                "distanceInYards": 120,
                                "stickTypeAndNumber": {"type": "IRON", "number": "7"},
                            },
                        ],
                    },
                    {
                        "id": "round-b",
                        "timestamp": 1762128000000,
                        "clubId": {"id": "course-a"},
                        "strokes": 36,
                        "score": 0,
                        "holeStrokes": [4] * 9,
                        "stats": {
                            "putts": 0,
                            "fairwayHoleCount": 0,
                            "fairwayMiddles": 0,
                            "gir": 0,
                            "girHoleCount": 0,
                        },
                        "shotEntries": None,
                    },
                ],
            },
        }
    }


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "official.json"
        self.store = Path(self.directory.name) / "private" / "golf.json"
        self.data = fixture()
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.data), encoding="utf-8")

    def client(self):
        self.write()
        return api.EighteenBirdiesClient.from_export(self.path, timezone_name="America/Los_Angeles")

    def test_source_namespace_order_and_pacific_date(self):
        client = self.client()
        rounds = client.rounds.list()
        self.assertEqual(
            [r["id"] for r in rounds], ["18birdies:round:round-b", "18birdies:round:round-a"]
        )
        item = client.rounds.get("round-a")
        self.assertEqual(item["source"], "18birdies")
        self.assertEqual(item["date"], "2025-11-01")
        self.assertEqual(item["date_utc"], "2025-11-02")
        self.assertEqual(item["timestamp_ms"], 1762041600000)
        self.assertEqual(item["course_id"], "18birdies:course:course-a")
        self.assertEqual(item["course"], "Synthetic Course")

    def test_strokes_are_not_relative_score_or_shot_entries(self):
        item = self.client().get_round("round-a")
        self.assertEqual(item["strokes"], 9)
        self.assertEqual(item["score_to_par"], 1)
        self.assertEqual(len(item["shots"]), 2)
        self.assertEqual(item["coverage"]["shot_count_is_scoring_strokes"], False)
        self.assertIsNone(item["coverage"]["shot_tracking_complete"])

    def test_partial_nine_and_eighteen_are_preserved(self):
        item = self.client().get_round("round-a")
        self.assertEqual(item["hole_slots"], 3)
        self.assertEqual(item["holes_scored"], 2)
        self.assertIsNone(item["holes"][2]["strokes"])
        self.assertIn("unscored_hole_slots", item["coverage"]["issues"])
        self.assertEqual(self.client().get_round("round-b")["holes_scored"], 9)
        self.data["myData"]["activityData"]["rounds"][1].update(holeStrokes=[4] * 18, strokes=72)
        self.assertEqual(self.client().get_round("round-b")["holes_scored"], 18)

    def test_hole_stats_not_invented_from_round_totals(self):
        item = self.client().get_round("round-a")
        self.assertEqual(item["stats"]["putts"], 4)
        for hole in item["holes"]:
            for key in ("putts", "fairway", "green_in_regulation"):
                self.assertIsNone(hole[key])
        self.assertIsNone(item["stats"]["putts_per_hole"])
        self.assertIsNone(item["stats"]["putt_hole_count"])

    def test_zero_denominators_are_unknown_but_real_zero_hit_is_known(self):
        client = self.client()
        self.assertEqual(client.get_round("round-a")["stats"]["fairway_pct"], 0)
        self.assertEqual(client.get_round("round-a")["stats"]["gir_pct"], 50)
        for key in (
            "putts",
            "fairways_hit",
            "fairways_possible",
            "gir",
            "gir_possible",
            "fairway_pct",
            "gir_pct",
        ):
            self.assertIsNone(client.get_round("round-b")["stats"][key])

    def test_sg_sentinel_and_recommended_availability(self):
        stats = self.client().get_round("round-a")["stats"]["strokes_gained"]
        self.assertIsNone(stats["overall"])
        self.assertIsNone(stats["tee_to_green"])
        self.assertEqual(stats["putting"], -1.5)
        raw = self.data["myData"]["activityData"]["rounds"][0]["stats"]
        raw["strokeGainOverall"] = -3
        raw["recommendedStats"] = [{"type": "SG_OVERALL", "noStats": True, "value": -3}]
        self.assertIsNone(self.client().get_round("round-a")["stats"]["strokes_gained"]["overall"])
        raw["recommendedStats"] = [{"type": "SG_OVERALL", "noStats": False, "value": 100}]
        self.assertIsNone(self.client().get_round("round-a")["stats"]["strokes_gained"]["overall"])
        raw["recommendedStats"][0]["value"] = -2
        self.assertEqual(
            self.client().get_round("round-a")["stats"]["strokes_gained"]["overall"], -2
        )

    def test_shots_and_coverage_are_first_class(self):
        item = self.client().get_round("round-a")
        self.assertEqual(item["holes"][0]["shots"], item["shots"])
        self.assertEqual(item["shots"][0]["club"]["type"], "WOOD")
        self.assertEqual(item["shots"][0]["distance_yards"], 240)
        self.assertEqual(item["coverage"]["scored_holes_without_shots"], [2])
        self.assertEqual(item["coverage"]["holes_with_shots"], 1)
        self.assertEqual(self.client().coverage()["rounds_with_shots"], 1)

    def test_missing_shot_fields_and_unmatched_hole_are_flagged(self):
        self.data["myData"]["activityData"]["rounds"][0]["shotEntries"].append({"holeNumber": 18})
        item = self.client().get_round("round-a")
        self.assertIn("shots_without_matching_hole_slot", item["coverage"]["issues"])
        self.assertIn("shots_missing_distance", item["coverage"]["issues"])
        self.assertIn("shots_missing_club", item["coverage"]["issues"])
        self.assertEqual(len(item["shots"]), 3)

    def test_score_mismatch_is_visible_and_excluded_from_score_average(self):
        self.data["myData"]["activityData"]["rounds"][0]["strokes"] = 10
        client = self.client()
        self.assertIn(
            "reported_strokes_differ_from_scored_holes",
            client.get_round("round-a")["coverage"]["issues"],
        )
        self.assertIsNone(client.summary()["scoring_by_holes"][0]["average_strokes"])
        self.assertIsNone(client.summary()["scoring_by_holes"][0]["average_score_to_par"])
        self.assertIsNone(client.summary()["scoring_by_holes"][0]["best_score_to_par"])

    def test_summary_does_not_mix_nine_and_partial(self):
        summary = self.client().summary()
        self.assertEqual(summary["scored_holes"], 11)
        self.assertEqual(summary["exported_shots"], 2)
        unknown_scoring = {name: {"total": None, "rounds": 0} for _, name, _ in api.SCORING_FIELDS}
        unknown_fairways = {
            name: {"total": None, "rounds": 0} for _, name in api.FAIRWAY_DIRECTION_FIELDS
        }
        unknown_gir = {name: {"total": None, "rounds": 0} for _, name in api.GIR_DIRECTION_FIELDS}
        self.assertEqual(
            summary["scoring_by_holes"],
            [
                {
                    "holes_scored": 2,
                    "rounds": 1,
                    "scored_rounds": 1,
                    "average_strokes": 9,
                    "best_strokes": 9,
                    "average_score_to_par": 1,
                    "best_score_to_par": 1,
                    "average_putts_per_round": 4,
                    "putt_rounds": 1,
                    "fairway_pct": 0,
                    "fairway_rounds": 1,
                    "gir_pct": 50,
                    "gir_rounds": 1,
                    "scoring": unknown_scoring,
                    "fairway_directions": unknown_fairways,
                    "gir_directions": unknown_gir,
                },
                {
                    "holes_scored": 9,
                    "rounds": 1,
                    "scored_rounds": 1,
                    "average_strokes": 36,
                    "best_strokes": 36,
                    "average_score_to_par": 0,
                    "best_score_to_par": 0,
                    "average_putts_per_round": None,
                    "putt_rounds": 0,
                    "fairway_pct": None,
                    "fairway_rounds": 0,
                    "gir_pct": None,
                    "gir_rounds": 0,
                    "scoring": unknown_scoring,
                    "fairway_directions": unknown_fairways,
                    "gir_directions": unknown_gir,
                },
            ],
        )
        self.assertEqual(summary["scoring"], unknown_scoring)
        self.assertEqual(summary["fairway_rounds"], 1)
        self.assertEqual(summary["putt_rounds"], 1)
        self.assertEqual(summary["average_putts_per_round"], 4)
        self.assertIsNone(summary["putts_per_hole"])
        trends = self.client().trends()
        self.assertEqual(len(trends["months"]), 1)
        self.assertEqual(trends["last_10"]["rounds"], 2)
        self.assertEqual(trends["last_20"]["rounds"], 2)
        self.assertEqual(self.client().courses.get("course-a")["rounds"], 2)

    def test_clubs_use_actual_recorded_distance_not_smart_distance(self):
        clubs = self.client().clubs.smart_distances()
        self.assertEqual(len(clubs), 2)
        self.assertEqual(sorted(c["average_distance"] for c in clubs), [120, 240])
        self.assertTrue(all(c["smart_distance"] is None for c in clubs))
        self.assertTrue(all(c["distance_samples"] == 1 for c in clubs))
        self.assertTrue(
            all(c["percentile_25"] is None and c["percentile_75"] is None for c in clubs)
        )
        self.assertTrue(all(c["minimum_yards"] is None for c in clubs))
        self.assertTrue(all(c["includes_partial_shots"] is None for c in clubs))

    def test_import_is_private_golf_only_and_preserves_provenance(self):
        client = api.EighteenBirdiesClient.import_export(
            self.path, store_path=self.store, acquired_at="2026-10-18T01:13:00Z"
        )
        saved = self.store.read_text()
        self.assertNotIn("DO-NOT-COPY", saved)
        self.assertNotIn("accountData", saved)
        self.assertNotIn("friendData", saved)
        self.assertNotIn("followedClubs", saved)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.store.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.store.parent.stat().st_mode), 0o700)
        self.assertEqual(client.provenance["acquired_at"], "2026-10-18T01:13:00+00:00")
        self.assertEqual(client.provenance["source_bytes"], self.path.stat().st_size)
        self.assertNotEqual(client.provenance["imported_at"], client.snapshot()["last_fetched"])
        self.assertEqual(
            api.EighteenBirdiesClient(store_path=self.store).snapshot(), client.snapshot()
        )

    def test_import_time_never_becomes_acquisition_time(self):
        client = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertIsNone(client.snapshot()["last_fetched"])
        self.assertIsNotNone(client.snapshot()["imported_at"])

    def test_read_only_export_and_defensive_copies(self):
        client = self.client()
        self.assertFalse(self.store.exists())
        item = client.get_round("round-a")
        item["shots"].clear()
        self.assertEqual(len(client.get_round("round-a")["shots"]), 2)
        p = client.provenance
        p["acquired_at"] = "invalid"
        self.assertIsNone(client.provenance["acquired_at"])

    def test_reimport_replaces_snapshot_and_failure_preserves_old_store(self):
        api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        old = self.store.read_bytes()
        self.data["myData"]["activityData"]["rounds"][0]["score"] = 2
        self.write()
        with patch.object(api.os, "replace", side_effect=OSError("synthetic failure")):
            with self.assertRaises(OSError):
                api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(self.store.read_bytes(), old)
        self.assertEqual(list(self.store.parent.glob(".18birdies-*")), [])
        self.data["myData"]["activityData"]["rounds"].pop()
        self.data["myData"]["activityData"]["roundCount"] = 1
        self.write()
        with self.assertRaises(api.EighteenBirdiesError):
            api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(self.store.read_bytes(), old)

    def test_shortened_archive_requires_a_separate_store(self):
        api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        original = self.store.read_bytes()
        self.data["myData"]["activityData"]["rounds"].pop()
        self.data["myData"]["activityData"]["roundCount"] = 1
        self.write()
        with self.assertRaises(api.ReducedArchiveError):
            api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(self.store.read_bytes(), original)
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            code = api.main(["--store", str(self.store), "import", str(self.path)])
        self.assertEqual(code, 2)
        self.assertIn("--store PATH import EXPORT --new-store", error.getvalue())
        self.assertNotIn(str(self.store), error.getvalue())
        self.assertNotIn(str(self.path), error.getvalue())
        separate = self.store.with_name("shorter.json")
        shortened = api.EighteenBirdiesClient.import_export(
            self.path, store_path=separate, new_store=True
        )
        self.assertEqual(len(shortened.list_rounds()), 1)
        self.assertEqual(self.store.read_bytes(), original)
        with self.assertRaises(api.EighteenBirdiesError):
            api.EighteenBirdiesClient.import_export(self.path, store_path=separate, new_store=True)
        self.assertEqual(len(api.EighteenBirdiesClient(store_path=separate).list_rounds()), 1)

    def test_redact_coordinates_keeps_scores_and_nulls_points(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(
                api.main(["--export", str(self.path), "--redact-coordinates", "snapshot"]), 0
            )
        redacted = json.loads(output.getvalue())
        shots = [shot for round_ in redacted["rounds"] for shot in round_["shots"]]
        self.assertTrue(shots)
        self.assertTrue(
            all(shot["start_point"] is None and shot["end_point"] is None for shot in shots)
        )
        self.assertEqual(redacted["summary"]["rounds"], 2)
        self.assertNotIn("latitude", output.getvalue())
        located = [
            shot["start_point"]
            for round_ in self.client().snapshot()["rounds"]
            for shot in round_["shots"]
            if shot["start_point"]
        ]
        self.assertEqual(located[0]["latitude"], 0)
        summary = io.StringIO()
        with contextlib.redirect_stdout(summary):
            self.assertEqual(
                api.main(["--export", str(self.path), "--redact-coordinates", "summary"]), 0
            )
        self.assertEqual(json.loads(summary.getvalue())["rounds"], 2)
        trends = io.StringIO()
        with contextlib.redirect_stdout(trends):
            self.assertEqual(
                api.main(["--export", str(self.path), "--redact-coordinates", "trends"]), 0
            )
        self.assertEqual(json.loads(trends.getvalue())["months"][0]["rounds"], 2)

    def test_entire_approved_subtrees_preserved_including_future_fields(self):
        raw = self.data["myData"]["activityData"]["rounds"][0]
        raw["future_round_field"] = {"preserve": [None, 0, False, "future"]}
        raw["stats"]["future_stat"] = 9
        raw["shotEntries"][0]["future_shot_field"] = True
        raw["shotEntries"][0]["stickTypeAndNumber"]["future_club_field"] = "x"
        self.data["myData"]["activityData"]["future_activity"] = {"v": 1}
        self.data["myData"]["clubData"]["playedClubs"][0]["future_course"] = "x"
        self.write()
        client = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(
            client.raw_golf_data(),
            {
                "activityData": self.data["myData"]["activityData"],
                "playedClubs": self.data["myData"]["clubData"]["playedClubs"],
            },
        )
        self.assertNotIn("DO-NOT-COPY", self.store.read_text())
        returned = client.raw_golf_data()
        returned["activityData"]["rounds"].clear()
        self.assertEqual(len(client.raw_golf_data()["activityData"]["rounds"]), 2)

    def test_identical_import_does_not_advance_metadata_or_rewrite(self):
        client = api.EighteenBirdiesClient.import_export(
            self.path, store_path=self.store, acquired_at="2026-10-18T01:13:00Z"
        )
        content = self.store.read_bytes()
        before = self.store.stat().st_mtime_ns
        with patch.object(api, "_atomic_write", side_effect=AssertionError("must not rewrite")):
            repeated = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(repeated.provenance, client.provenance)
        self.assertEqual(self.store.read_bytes(), content)
        self.assertEqual(self.store.stat().st_mtime_ns, before)
        reacquired = api.EighteenBirdiesClient.import_export(
            self.path, store_path=self.store, acquired_at="2026-10-19T01:13:00Z"
        )
        self.assertEqual(reacquired.provenance["imported_at"], client.provenance["imported_at"])
        self.assertEqual(reacquired.provenance["acquired_at"], "2026-10-19T01:13:00+00:00")
        with self.assertRaises(api.EighteenBirdiesError):
            api.EighteenBirdiesClient.import_export(
                self.path, store_path=self.store, acquired_at="2026-10-17T01:13:00Z"
            )

    def test_explicit_available_zero_putts_preserved(self):
        raw = self.data["myData"]["activityData"]["rounds"][1]["stats"]
        raw["recommendedStats"] = [{"type": "TOTAL_PUTTS", "noStats": False, "value": 0}]
        self.assertEqual(self.client().get_round("round-b")["stats"]["putts"], 0)

    def test_import_uses_private_regular_lock_and_allows_shot_corrections(self):
        api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        lock = self.store.with_name(self.store.name + ".lock")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o600)
        self.data["myData"]["activityData"]["rounds"][0]["shotEntries"].pop()
        self.write()
        updated = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(len(updated.get_round("round-a")["shots"]), 1)

    def test_bad_new_export_preserves_prior_store(self):
        api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        previous = self.store.read_bytes()
        self.path.write_text("{truncated")
        with self.assertRaises(api.EighteenBirdiesError):
            api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(self.store.read_bytes(), previous)

    def test_invalid_schema_variants(self):
        original = copy.deepcopy(self.data)
        changes = [
            lambda d: d["myData"]["activityData"].update(roundCount=3),
            lambda d: d["myData"]["activityData"]["rounds"][1].update(id="round-a"),
            lambda d: d["myData"]["activityData"]["rounds"][0].update(strokes=True),
            lambda d: d["myData"]["activityData"]["rounds"][0].update(holeStrokes=[-1]),
            lambda d: d["myData"]["activityData"]["rounds"][0].update(holeStrokes=[4] * 19),
            lambda d: d["myData"]["activityData"]["rounds"][0].update(shotEntries={}),
            lambda d: d["myData"]["activityData"]["rounds"][0].update(timestamp="not-ms"),
            lambda d: d["myData"]["activityData"]["rounds"][0]["shotEntries"][0].update(
                distanceInYards=-1
            ),
            lambda d: d["myData"]["activityData"]["rounds"][0]["shotEntries"][0].update(
                holeNumber=0
            ),
            lambda d: d["myData"]["activityData"]["rounds"][0]["shotEntries"][0][
                "startPoint"
            ].update(latitude=91),
            lambda d: d["myData"]["activityData"]["rounds"][0]["stats"].update(putts=-1),
            lambda d: d["myData"]["activityData"]["rounds"][0]["stats"].update(
                recommendedStats=[{"type": "SG_OVERALL", "noStats": "false"}]
            ),
        ]
        for index, change in enumerate(changes):
            with self.subTest(index=index):
                self.data = copy.deepcopy(original)
                change(self.data)
                with self.assertRaises(api.EighteenBirdiesError):
                    self.client()

    def test_size_nonfinite_duplicate_keys_and_invalid_json(self):
        for data in (
            '{"myData":{}, "myData":{}}',
            '{"x":NaN}',
            '{"x":Infinity}',
            '{"x":1e999}',
            "[1]",
            "not json",
        ):
            with self.subTest(data=data):
                self.path.write_text(data)
                with self.assertRaises(api.EighteenBirdiesError):
                    api.EighteenBirdiesClient.from_export(self.path)
        self.write()
        with patch.object(api, "MAX_BYTES", 10):
            with self.assertRaises(api.EighteenBirdiesError):
                api.EighteenBirdiesClient.from_export(self.path)

    def test_missing_file_entity_and_invalid_limits(self):
        with self.assertRaises(api.EighteenBirdiesError):
            api.EighteenBirdiesClient(store_path=self.store)
        client = self.client()
        with self.assertRaises(api.EighteenBirdiesError):
            client.get_round("missing")
        with self.assertRaises(api.EighteenBirdiesError):
            client.courses.get("missing")
        for value in (-1, True, "2"):
            with self.assertRaises(api.EighteenBirdiesError):
                client.list_rounds(value)
        self.assertEqual(client.list_rounds(0), [])

    def test_unsupported_nesting_is_a_domain_error(self):
        nested = {}
        for _ in range(130):
            nested = {"next": nested}
        self.data["myData"]["activityData"]["future_field"] = nested
        with self.assertRaises(api.EighteenBirdiesError):
            self.client()

    def test_acquisition_time_requires_timezone_and_source_is_not_overwritten(self):
        for value in ("2026-10-18", "invalid", 12):
            with self.assertRaises(api.EighteenBirdiesError):
                api.EighteenBirdiesClient.import_export(
                    self.path, store_path=self.store, acquired_at=value
                )
        original = self.path.read_bytes()
        with self.assertRaises(api.EighteenBirdiesError):
            api.EighteenBirdiesClient.import_export(self.path, store_path=self.path)
        self.assertEqual(self.path.read_bytes(), original)

    def test_empty_export_supported_without_invented_values(self):
        self.data["myData"]["activityData"] = {"roundCount": 0, "rounds": []}
        client = self.client()
        self.assertEqual(client.list_rounds(), [])
        self.assertIsNone(client.summary()["fairway_pct"])
        self.assertEqual(client.clubs.smart_distances(), [])
        self.assertIsNone(client.coverage()["latest_round"])
        self.assertEqual(client.stats.strokes_gained()["overall"], {"mean": None, "rounds": 0})

    def test_capabilities_do_not_claim_live_feed_or_unavailable_stats(self):
        capabilities = self.client().capabilities()
        for key in (
            "live_api",
            "automatic_refresh",
            "smart_distances",
            "hole_putts",
            "hole_fairways",
            "hole_gir",
            "ghin_handicap",
        ):
            self.assertFalse(capabilities[key])

    def test_cli_json_and_redacted_errors(self):
        for command in (
            "list",
            "summary",
            "trends",
            "courses",
            "clubs",
            "coverage",
            "handicap",
            "strokes-gained",
            "capabilities",
            "snapshot",
        ):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = api.main(["--export", str(self.path), command, "--json"])
            self.assertEqual(code, 0)
            json.loads(output.getvalue())
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            code = api.main(["--export", str(self.path), "round", "private-identifier", "--json"])
        self.assertEqual(code, 2)
        self.assertNotIn("private-identifier", error.getvalue())
        self.assertNotIn(str(self.path), error.getvalue())

    def test_unicode_store_is_utf8_and_remains_readable_within_cap(self):
        api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.data["myData"]["activityData"]["future_text"] = "\u00e9" * 3500
        self.path.write_text(
            json.dumps(self.data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        self.assertLess(self.path.stat().st_size, 10000)
        with patch.object(api, "MAX_BYTES", 10000):
            client = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
            reopened = api.EighteenBirdiesClient(store_path=self.store)
        self.assertEqual(client.raw_golf_data(), reopened.raw_golf_data())
        self.assertLessEqual(self.store.stat().st_size, 10000)
        self.assertNotIn(b"\\u00e9", self.store.read_bytes())

    def test_encoded_store_overhead_rejected_before_replacement(self):
        api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        old = self.store.read_bytes()
        root = self.data["myData"]
        self.data = {
            "myData": {
                "activityData": root["activityData"],
                "clubData": {"playedClubs": root["clubData"]["playedClubs"]},
            }
        }
        self.data["myData"]["activityData"]["future_text"] = "x" * 4000
        self.path.write_text(json.dumps(self.data, separators=(",", ":")), encoding="utf-8")
        cap = self.path.stat().st_size
        self.assertLess(len(old), cap)
        with patch.object(api, "MAX_BYTES", cap):
            with patch.object(api.os, "replace") as replace:
                with self.assertRaisesRegex(api.EighteenBirdiesError, "Encoded store"):
                    api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
                replace.assert_not_called()
        self.assertEqual(self.store.read_bytes(), old)

    def test_candidate_normalization_failure_preserves_previous_store(self):
        api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        old = self.store.read_bytes()
        self.data["myData"]["activityData"]["future_marker"] = "reject-normalization"
        self.write()
        initialize = api.EighteenBirdiesClient._initialize

        def reject(candidate, envelope, *arguments):
            if envelope["golf"]["activityData"].get("future_marker") == "reject-normalization":
                raise api.EighteenBirdiesError("Synthetic normalization failure")
            return initialize(candidate, envelope, *arguments)

        with patch.object(api.EighteenBirdiesClient, "_initialize", new=reject):
            with patch.object(api, "_atomic_write") as write:
                with self.assertRaisesRegex(api.EighteenBirdiesError, "normalization"):
                    api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
                write.assert_not_called()
        self.assertEqual(self.store.read_bytes(), old)

    def test_resource_budgets_reject_before_any_golf_deep_copy(self):
        cases = (
            ("MAX_TOTAL_SHOTS", 1, "total shot"),
            ("MAX_ROUNDS", 1, "too many rounds"),
            ("MAX_JSON_NODES", 10, "node limit"),
            ("MAX_JSON_DEPTH", 1, "nesting"),
        )
        for constant, cap, message in cases:
            with self.subTest(constant=constant):
                with patch.object(api, constant, cap):
                    with patch.object(
                        api.copy, "deepcopy", side_effect=AssertionError("Unexpected copy")
                    ):
                        with self.assertRaisesRegex(api.EighteenBirdiesError, message):
                            self.client()
        with patch.object(api, "MAX_TOTAL_SHOTS", 2):
            self.assertEqual(self.client().coverage()["exported_shots"], 2)
            self.assertEqual(self.client().coverage()["exported_shots"], 2)

    def test_aggregate_shot_budget_rejects_large_multi_round_export(self):
        rounds = self.data["myData"]["activityData"]["rounds"]
        rounds[:] = [
            {"id": f"synthetic-{index}", "shotEntries": [{}] * 10000} for index in range(11)
        ]
        self.data["myData"]["activityData"]["roundCount"] = len(rounds)
        self.write()
        with patch.object(api.copy, "deepcopy", side_effect=AssertionError("Unexpected copy")):
            with self.assertRaisesRegex(api.EighteenBirdiesError, "total shot"):
                api.EighteenBirdiesClient.from_export(self.path)

    def test_huge_integer_is_domain_error_and_sanitized_cli_error(self):
        self.data["myData"]["activityData"]["rounds"][0]["stats"]["strokeGainOverall"] = 10**400
        self.write()
        with self.assertRaises(api.EighteenBirdiesError):
            api.EighteenBirdiesClient.from_export(self.path)
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            self.assertEqual(api.main(["--export", str(self.path), "summary", "--json"]), 2)
        self.assertNotIn("Traceback", error.getvalue())
        self.assertNotIn(str(10**400), error.getvalue())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO inputs are POSIX-specific")
    def test_fifo_input_rejected_without_waiting_for_a_writer(self):
        import subprocess
        import sys

        fifo = Path(self.directory.name) / "untrusted-input"
        os.mkfifo(fifo)
        module = api.__name__
        directory = Path(api.__file__).parent
        if module.endswith(".client"):
            directory = directory.parent
        code = (
            "import importlib, sys; sys.path.insert(0, sys.argv[1]); "
            "raise SystemExit(importlib.import_module(sys.argv[2]).main(sys.argv[3:]))"
        )
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                code,
                str(directory),
                module,
                "--export",
                str(fifo),
                "summary",
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(str(fifo), result.stderr)

    def test_trends_and_courses_group_in_one_round_pass(self):
        class CountedRounds(list):
            iterations = 0

            def __iter__(self):
                self.iterations += 1
                return super().__iter__()

        client = self.client()
        template = client.get_round("round-b")
        rounds = []
        for index in range(50):
            item = copy.deepcopy(template)
            item.update(
                id=f"round-{index}",
                course_id=f"18birdies:course:{index}",
                date=f"{2000 + index:04d}-01-01",
            )
            rounds.append(item)
        client._rounds = CountedRounds(rounds)
        trends = client.trends()
        self.assertEqual(len(trends["months"]), 50)
        self.assertEqual(trends["last_10"]["rounds"], 10)
        self.assertEqual(trends["last_20"]["rounds"], 20)
        self.assertEqual(client._rounds.iterations, 1)
        client._rounds.iterations = 0
        self.assertEqual(len(client.course_history()), 50)
        self.assertEqual(client._rounds.iterations, 1)

    def test_json_complexity_rejected_before_decoder_allocation(self):
        self.path.write_text('{"items":[' + ",".join(["{}"] * 20) + "]}", encoding="utf-8")
        with patch.object(api, "MAX_JSON_NODES", 10):
            with patch.object(api.json, "loads", side_effect=AssertionError("Unexpected decode")):
                with self.assertRaisesRegex(api.EighteenBirdiesError, "node limit"):
                    api.EighteenBirdiesClient.from_export(self.path)
        self.path.write_text('{"item":' + "[" * 10 + "0" + "]" * 10 + "}", encoding="utf-8")
        with patch.object(api, "MAX_JSON_DEPTH", 3):
            with patch.object(api.json, "loads", side_effect=AssertionError("Unexpected decode")):
                with self.assertRaisesRegex(api.EighteenBirdiesError, "nesting"):
                    api.EighteenBirdiesClient.from_export(self.path)

    def test_json_complexity_guard_ignores_escaped_string_contents(self):
        text = 'quoted"slash\\' + "[" * 200 + "}" * 200
        self.data["myData"]["activityData"]["future_text"] = text
        self.write()
        with patch.object(api, "MAX_JSON_DEPTH", 12):
            client = api.EighteenBirdiesClient.from_export(self.path)
        self.assertEqual(client.raw_golf_data()["activityData"]["future_text"], text)

    def test_utf16_and_utf32_inputs_are_rejected_without_decoder_autodetection(self):
        text = json.dumps(self.data)
        for encoding in ("utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be"):
            with self.subTest(encoding=encoding):
                self.path.write_bytes(text.encode(encoding))
                with self.assertRaises(api.EighteenBirdiesError):
                    api.EighteenBirdiesClient.from_export(self.path)
                error = io.StringIO()
                with contextlib.redirect_stderr(error):
                    self.assertEqual(api.main(["--export", str(self.path), "summary", "--json"]), 2)
                self.assertNotIn("Traceback", error.getvalue())

    def test_utf8_signature_is_supported(self):
        self.path.write_bytes(json.dumps(self.data).encode("utf-8-sig"))
        self.assertEqual(api.EighteenBirdiesClient.from_export(self.path).coverage()["rounds"], 2)

    def test_scoring_and_direction_counts_keep_zero_and_no_stats(self):
        stats = self.data["myData"]["activityData"]["rounds"][0]["stats"]
        stats.update(
            birdies=2,
            pars=0,
            bogeys=1,
            fairwayLefts=1,
            fairwayRights=0,
            girLefts=1,
            girNoChances=0,
        )
        parsed = self.client().get_round("round-a")["stats"]
        self.assertEqual(parsed["scoring"]["birdies"], 2)
        self.assertEqual(parsed["scoring"]["pars"], 0)
        self.assertIsNone(parsed["scoring"]["eagles"])
        self.assertEqual(
            parsed["fairway_directions"], {"left": 1, "right": 0, "short": None, "long": None}
        )
        self.assertEqual(parsed["gir_directions"]["left"], 1)
        self.assertEqual(parsed["gir_directions"]["no_chance"], 0)
        self.assertIsNone(parsed["putts_per_hole"])
        totals = self.client().summary()["scoring"]["birdies"]
        self.assertEqual(totals, {"total": 2, "rounds": 1})
        stats["recommendedStats"] = [{"type": "BIRDIES", "noStats": True, "value": 2}]
        self.assertIsNone(self.client().get_round("round-a")["stats"]["scoring"]["birdies"])
        stats["recommendedStats"] = [{"type": "FAIRWAY_HIT_PERCENTAGE", "noStats": True}]
        hidden = self.client().get_round("round-a")["stats"]
        self.assertIsNone(hidden["fairways_hit"])
        self.assertTrue(all(value is None for value in hidden["fairway_directions"].values()))
        stats["recommendedStats"] = []
        stats["fairwayLefts"] = 5
        self.assertIsNone(self.client().get_round("round-a")["stats"]["fairway_directions"]["left"])
        self.assertEqual(self.client().get_round("round-a")["stats"]["fairways_hit"], 0)

    def test_course_hole_strokes_count_ties_and_skip_unscored_slots(self):
        holes = self.client().courses.get("course-a")["hole_strokes"]
        by_number = {hole["number"]: hole for hole in holes}
        self.assertEqual(by_number[1]["average_strokes"], 4)
        self.assertEqual(by_number[1]["times_highest_score"], 1)
        self.assertEqual(by_number[2]["average_strokes"], 4.5)
        self.assertEqual(by_number[2]["times_highest_score"], 2)
        self.assertEqual(by_number[3]["rounds"], 1)
        self.assertNotIn(0, by_number)
        self.assertEqual(len(holes), 9)

    def test_handicap_series_keeps_missing_values_and_is_not_ghin(self):
        series = self.client().handicap_series()
        self.assertFalse(series["ghin"])
        self.assertEqual(series["source"], "round_handicap")
        self.assertEqual(
            [(item["date"], item["round_handicap"]) for item in series["rounds"]],
            [("2025-11-02", None), ("2025-11-01", "12.0")],
        )
        self.assertEqual(
            [item["round_handicap_number"] for item in series["rounds"]],
            [None, 12.0],
        )
        self.assertEqual(series["numeric_rounds"], 1)
        self.assertIsNone(series["newest_minus_oldest"])

    def test_round_filters_use_selected_dates_course_holes_and_last(self):
        client = self.client()
        self.data["myData"]["activityData"]["rounds"].append(
            {"id": "undated", "clubId": {"id": "course-a"}, "strokes": 4, "holeStrokes": [4]}
        )
        self.data["myData"]["activityData"]["roundCount"] = 3
        client = self.client()
        dated = client.select_rounds(since="2025-11-02", until="2025-11-02")
        self.assertEqual([item["source_id"] for item in dated], ["round-b"])
        self.assertEqual(
            [item["source_id"] for item in client.select_rounds(course="course-a", holes=9)],
            ["round-b"],
        )
        self.assertEqual(
            [
                item["source_id"]
                for item in client.select_rounds(course="18birdies:course:course-a")
            ],
            ["round-b", "round-a", "undated"],
        )
        self.assertEqual(client.select_rounds(course="missing-course"), [])
        self.assertEqual([item["source_id"] for item in client.select_rounds(last=1)], ["round-b"])
        self.assertIsNone(client.select_rounds())
        with self.assertRaises(api.EighteenBirdiesError):
            client.select_rounds(since="2025/11/02")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(
                api.main(
                    [
                        "--export",
                        str(self.path),
                        "--timezone",
                        "America/Los_Angeles",
                        "--holes",
                        "9",
                        "--last",
                        "1",
                        "list",
                    ]
                ),
                0,
            )
        self.assertEqual([item["source_id"] for item in json.loads(output.getvalue())], ["round-b"])

    def test_club_percentiles_and_optional_minimum_yardage(self):
        shots = self.data["myData"]["activityData"]["rounds"][0]["shotEntries"]
        shots[:] = [
            {
                "holeNumber": 1,
                "distanceInYards": distance,
                "stickTypeAndNumber": {"type": "IRON", "number": "7"},
            }
            for distance in (100, 200, 300, 400)
        ]
        clubs = self.client().club_distances()
        self.assertEqual(len(clubs), 1)
        self.assertEqual(clubs[0]["distance_samples"], 4)
        self.assertEqual(clubs[0]["percentile_25"], 175)
        self.assertEqual(clubs[0]["percentile_75"], 325)
        self.assertIsNone(clubs[0]["smart_distance"])
        filtered = self.client().club_distances(minimum_yards=150)
        self.assertEqual(filtered[0]["total_shots"], 4)
        self.assertEqual(filtered[0]["distance_samples"], 3)
        self.assertEqual(filtered[0]["minimum_yards"], 150)
        self.assertEqual(filtered[0]["average_distance"], 300)
        with self.assertRaises(api.EighteenBirdiesError):
            self.client().club_distances(minimum_yards=0)

    def test_identity_redaction_nulls_names_ids_and_handicap_only(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(
                api.main(["--export", str(self.path), "--redact-identity", "snapshot"]), 0
            )
        text = output.getvalue()
        redacted = json.loads(text)
        self.assertNotIn("Synthetic Course", text)
        self.assertNotIn("round-a", text)
        self.assertNotIn("course-a", text)
        self.assertNotIn("12.0", text)
        self.assertIsNone(redacted["rounds"][1]["course"])
        self.assertIsNone(redacted["rounds"][1]["round_handicap"])
        self.assertIsNone(redacted["handicap_series"]["rounds"][1]["round_handicap_number"])
        self.assertEqual(redacted["summary"]["rounds"], 2)
        self.assertEqual(
            redacted["rounds"][1]["shots"][0]["start_point"]["latitude"],
            0,
        )
        both = io.StringIO()
        with contextlib.redirect_stdout(both):
            self.assertEqual(
                api.main(
                    [
                        "--export",
                        str(self.path),
                        "--redact-identity",
                        "--redact-coordinates",
                        "round",
                        "round-a",
                    ]
                ),
                0,
            )
        hidden = json.loads(both.getvalue())
        self.assertIsNone(hidden["id"])
        self.assertIsNone(hidden["shots"][0]["start_point"])
        self.assertEqual(hidden["strokes"], 9)

    def test_cli_distinguishes_not_found_invalid_json_and_unwritable_store(self):
        missing = io.StringIO()
        with contextlib.redirect_stderr(missing):
            self.assertEqual(
                api.main(["--export", str(self.path), "round", "private-identifier"]), 2
            )
        self.assertEqual(missing.getvalue().strip(), "18Birdies export error: round not found.")
        self.assertNotIn("private-identifier", missing.getvalue())
        self.path.write_text("{", encoding="utf-8")
        invalid = io.StringIO()
        with contextlib.redirect_stderr(invalid):
            self.assertEqual(api.main(["--export", str(self.path), "summary"]), 2)
        self.assertEqual(
            invalid.getvalue().strip(), "18Birdies export error: export is not valid JSON."
        )
        self.write()
        blocked = io.StringIO()
        with contextlib.redirect_stderr(blocked):
            with patch.object(api.os, "replace", side_effect=PermissionError("synthetic")):
                code = api.main(["--store", str(self.store), "import", str(self.path)])
        self.assertEqual(code, 2)
        self.assertEqual(
            blocked.getvalue().strip(), "18Birdies export error: store path is not writable."
        )
        self.assertNotIn(str(self.store), blocked.getvalue())
        self.assertNotIn(str(self.path), blocked.getvalue())
        refused = io.StringIO()
        with contextlib.redirect_stderr(refused):
            self.assertEqual(
                api.main(["--export", str(self.path), "--since", "2025/11/02", "summary"]), 2
            )
        self.assertIn("Since date must be YYYY-MM-DD", refused.getvalue())
        self.assertNotIn("2025/11/02", refused.getvalue())
        yardage = io.StringIO()
        with contextlib.redirect_stderr(yardage):
            self.assertEqual(
                api.main(["--export", str(self.path), "--minimum-yards", "100", "summary"]), 2
            )
        self.assertIn("Minimum yardage applies to clubs and snapshot", yardage.getvalue())

    def test_putt_average_stays_in_buckets_and_not_across_lengths(self):
        self.data["myData"]["activityData"]["rounds"][1]["stats"]["putts"] = 18
        summary = self.client().summary()
        by_holes = {bucket["holes_scored"]: bucket for bucket in summary["scoring_by_holes"]}
        self.assertEqual(by_holes[2]["average_putts_per_round"], 4)
        self.assertEqual(by_holes[2]["putt_rounds"], 1)
        self.assertEqual(by_holes[9]["average_putts_per_round"], 18)
        self.assertEqual(by_holes[9]["putt_rounds"], 1)
        self.assertIsNone(summary["average_putts_per_round"])
        self.assertEqual(summary["putt_rounds"], 2)
        self.assertEqual(summary["fairway_pct"], 0)
        self.assertIsNone(summary["putts_per_hole"])
        nine = self.data["myData"]["activityData"]["rounds"][1]
        nine.update(holeStrokes=[4, 4], strokes=8, score=0)
        nine["stats"]["putts"] = 10
        same_length = self.client().summary()
        self.assertEqual(same_length["average_putts_per_round"], 7)
        self.assertEqual(same_length["scoring_by_holes"][0]["holes_scored"], 2)
        self.assertEqual(same_length["scoring_by_holes"][0]["average_putts_per_round"], 7)

    def test_import_counts_added_and_changed_rounds_without_values(self):
        first = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        changes = first.import_changes
        self.assertEqual(
            changes,
            {
                "store_rewritten": True,
                "rounds_added": 2,
                "rounds_changed": 0,
                "changed_rounds": {
                    "strokes": 0,
                    "holeStrokes": 0,
                    "shotEntries": 0,
                    "roundHandicap": 0,
                },
            },
        )
        self.assertIsNone(api.EighteenBirdiesClient(store_path=self.store).import_changes)
        dated = api.EighteenBirdiesClient.import_export(
            self.path, store_path=self.store, acquired_at="2026-10-19T01:13:00Z"
        )
        self.assertTrue(dated.import_changes["store_rewritten"])
        self.assertEqual(dated.import_changes["rounds_added"], 0)
        self.assertEqual(dated.import_changes["rounds_changed"], 0)
        self.assertEqual(dated.provenance["acquired_at"], "2026-10-19T01:13:00+00:00")
        compact = json.dumps(self.data, separators=(",", ":"))
        self.path.write_text(compact, encoding="utf-8")
        rewritten = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(rewritten.import_changes["store_rewritten"], True)
        self.assertEqual(rewritten.import_changes["rounds_added"], 0)
        self.assertEqual(rewritten.import_changes["rounds_changed"], 0)
        self.data["myData"]["activityData"]["rounds"][0]["score"] = 3
        self.write()
        score_only = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(score_only.import_changes["store_rewritten"], True)
        self.assertEqual(score_only.import_changes["rounds_changed"], 0)
        raw = self.data["myData"]["activityData"]["rounds"][0]
        raw["strokes"] = 10
        raw["holeStrokes"] = [4, 6, 0]
        raw["roundHandicap"] = "11.0"
        raw["shotEntries"].pop()
        self.write()
        changed = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(
            changed.import_changes,
            {
                "store_rewritten": True,
                "rounds_added": 0,
                "rounds_changed": 1,
                "changed_rounds": {
                    "strokes": 1,
                    "holeStrokes": 1,
                    "shotEntries": 1,
                    "roundHandicap": 1,
                },
            },
        )
        self.assertNotIn("round-a", json.dumps(changed.import_changes))
        self.assertNotIn("Synthetic", json.dumps(changed.import_changes))
        self.assertNotIn("11.0", json.dumps(changed.import_changes))
        added = {
            "id": "round-c",
            "timestamp": 1762214400000,
            "clubId": {"id": "course-a"},
            "strokes": 4,
            "score": 0,
            "holeStrokes": [4],
        }
        self.data["myData"]["activityData"]["rounds"].append(added)
        self.data["myData"]["activityData"]["roundCount"] = 3
        self.write()
        grown = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(grown.import_changes["rounds_added"], 1)
        self.assertEqual(grown.import_changes["rounds_changed"], 0)
        before = self.store.read_bytes()
        repeated = api.EighteenBirdiesClient.import_export(self.path, store_path=self.store)
        self.assertEqual(
            repeated.import_changes,
            {
                "store_rewritten": False,
                "rounds_added": 0,
                "rounds_changed": 0,
                "changed_rounds": {
                    "strokes": 0,
                    "holeStrokes": 0,
                    "shotEntries": 0,
                    "roundHandicap": 0,
                },
            },
        )
        self.assertEqual(self.store.read_bytes(), before)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(
                api.main(["--store", str(self.store), "import", str(self.path), "--json"]),
                0,
            )
        imported = json.loads(output.getvalue())
        self.assertFalse(imported["store_rewritten"])
        self.assertEqual(imported["rounds_added"], 0)
        self.assertEqual(imported["imported_rounds"], 3)
        self.assertEqual(set(imported["changed_rounds"]), set(api._CHANGED_ROUND_FIELDS))

    def test_coverage_counts_discarded_stats_keys_issues_and_missing_courses(self):
        coverage = self.client().coverage()
        self.assertEqual(
            coverage["putt_hole_count"],
            {"missing": 1, "zero": 1, "positive": 0, "positive_equals_holes_scored": 0},
        )
        self.assertEqual(
            coverage["strokes_gained_counts"],
            {
                "overall": {"absent": 1, "exactly_100": 1, "kept": 0},
                "tee_to_green": {"absent": 1, "exactly_100": 1, "kept": 0},
                "putting": {"absent": 1, "exactly_100": 0, "kept": 1},
                "sand": {"absent": 2, "exactly_100": 0, "kept": 0},
            },
        )
        for counts in coverage["strokes_gained_counts"].values():
            self.assertEqual(sum(counts.values()), coverage["rounds"])
        self.assertIsNone(self.client().get_round("round-a")["stats"]["putts_per_hole"])
        self.assertIsNone(self.client().get_round("round-a")["stats"]["putt_hole_count"])
        self.assertFalse(self.client().handicap_series()["ghin"])
        self.assertEqual(
            coverage["recognized_keys"]["rounds"],
            {
                "id": 2,
                "timestamp": 2,
                "clubId": 2,
                "score": 2,
                "strokes": 2,
                "holeStrokes": 2,
                "stats": 2,
                "roundHandicap": 1,
                "shotEntries": 2,
            },
        )
        self.assertEqual(
            coverage["recognized_keys"]["shot_entries"],
            {"holeNumber": 2, "stickTypeAndNumber": 2, "distanceInYards": 2},
        )
        self.assertEqual(
            coverage["issue_counts"],
            {
                "scored_holes_without_shots": 2,
                "shots_without_matching_hole_slot": 0,
                "shots_missing_distance": 0,
                "shots_missing_club": 0,
                "reported_strokes_differ_from_scored_holes": 0,
                "unscored_hole_slots": 1,
                "hole_scores_unavailable": 0,
            },
        )
        self.assertEqual(list(coverage["issue_counts"]), list(api.COVERAGE_ISSUES))
        self.assertEqual(coverage["rounds_without_course"], 0)
        nine = self.client().coverage(self.client().select_rounds(holes=9))
        self.assertEqual(nine["recognized_keys"]["rounds"]["roundHandicap"], 0)
        self.assertEqual(nine["recognized_keys"]["shot_entries"]["distanceInYards"], 0)
        self.assertEqual(nine["putt_hole_count"]["missing"], 1)
        self.assertEqual(nine["strokes_gained_counts"]["putting"]["kept"], 0)
        rounds = self.data["myData"]["activityData"]["rounds"]
        rounds[0]["stats"]["puttHoleCount"] = 2
        rounds[1]["stats"]["puttHoleCount"] = 4
        rounds[0]["stats"]["recommendedStats"] = [
            {"type": "SG_OVERALL", "noStats": True, "value": 100},
            {"type": "SG_PUTTING", "noStats": False, "value": -1.5},
        ]
        rounds[1]["stats"]["recommendedStats"] = [
            {"type": "SG_SAND", "noStats": False, "value": 0.4}
        ]
        del rounds[0]["shotEntries"]
        rounds.append(
            {
                "id": "loose",
                "timestamp": 1,
                "strokes": 5,
                "holeStrokes": [5],
                "shotEntries": [{"holeNumber": 9}],
            }
        )
        rounds.append({"id": "blank", "timestamp": 2, "clubId": {"id": "course-a"}})
        rounds.append(
            {
                "id": "mismatch",
                "timestamp": 3,
                "clubId": {"id": "course-a"},
                "strokes": 10,
                "holeStrokes": [4, 5],
            }
        )
        self.data["myData"]["activityData"]["roundCount"] = 5
        client = self.client()
        counted = client.coverage()
        self.assertEqual(
            counted["putt_hole_count"],
            {"missing": 3, "zero": 0, "positive": 2, "positive_equals_holes_scored": 1},
        )
        self.assertEqual(counted["strokes_gained_counts"]["overall"]["absent"], 5)
        self.assertEqual(counted["strokes_gained_counts"]["overall"]["exactly_100"], 0)
        self.assertEqual(counted["strokes_gained_counts"]["sand"]["kept"], 1)
        self.assertEqual(counted["strokes_gained_counts"]["putting"]["kept"], 1)
        self.assertIsNone(client.get_round("round-a")["stats"]["strokes_gained"]["overall"])
        self.assertEqual(counted["recognized_keys"]["rounds"]["shotEntries"], 2)
        self.assertEqual(counted["recognized_keys"]["shot_entries"]["holeNumber"], 1)
        self.assertEqual(len(client.get_round("round-a")["shots"]), 0)
        self.assertEqual(len(client.get_round("round-b")["shots"]), 0)
        self.assertEqual(counted["rounds_without_course"], 1)
        self.assertTrue(all(count >= 1 for count in counted["issue_counts"].values()))
        for round_ in client.list_rounds():
            for issue in round_["coverage"]["issues"]:
                self.assertIn(issue, counted["issue_counts"])
        self.assertEqual(client.summary()["rounds"], 5)
        self.assertEqual(sum(course["rounds"] for course in client.course_history()), 4)

    def test_handicap_numbers_show_direction_and_keep_source_text(self):
        rounds = self.data["myData"]["activityData"]["rounds"]
        rounds[1]["roundHandicap"] = 15
        rounds.append(
            {
                "id": "note",
                "timestamp": 1761955200000,
                "clubId": {"id": "course-a"},
                "strokes": 4,
                "holeStrokes": [4],
                "roundHandicap": "scratch",
            }
        )
        rounds.append(
            {
                "id": "float-value",
                "timestamp": 1761868800000,
                "clubId": {"id": "course-a"},
                "strokes": 4,
                "holeStrokes": [4],
                "roundHandicap": 10.5,
            }
        )
        rounds.append(
            {
                "id": "signed",
                "timestamp": 1761782400000,
                "clubId": {"id": "course-a"},
                "strokes": 4,
                "holeStrokes": [4],
                "roundHandicap": "-1.5",
            }
        )
        rounds.append(
            {
                "id": "labeled",
                "timestamp": 1761696000000,
                "clubId": {"id": "course-a"},
                "strokes": 4,
                "holeStrokes": [4],
                "roundHandicap": "+4",
            }
        )
        self.data["myData"]["activityData"]["roundCount"] = 6
        series = self.client().handicap_series()
        self.assertFalse(series["ghin"])
        by_id = {item["id"].removeprefix("18birdies:round:"): item for item in series["rounds"]}
        self.assertEqual(by_id["round-b"]["round_handicap"], 15)
        self.assertEqual(by_id["round-b"]["round_handicap_number"], 15.0)
        self.assertEqual(by_id["round-a"]["round_handicap"], "12.0")
        self.assertEqual(by_id["round-a"]["round_handicap_number"], 12.0)
        self.assertEqual(by_id["note"]["round_handicap"], "scratch")
        self.assertIsNone(by_id["note"]["round_handicap_number"])
        self.assertEqual(by_id["float-value"]["round_handicap_number"], 10.5)
        self.assertEqual(by_id["signed"]["round_handicap_number"], -1.5)
        self.assertEqual(by_id["labeled"]["round_handicap"], "+4")
        self.assertIsNone(by_id["labeled"]["round_handicap_number"])
        self.assertEqual(series["numeric_rounds"], 4)
        self.assertEqual(series["newest_minus_oldest"], 16.5)
        self.assertEqual(
            [
                item["round_handicap_number"]
                for item in series["rounds"]
                if item["round_handicap_number"] is not None
            ][0],
            15.0,
        )

    def test_strokes_gained_command_uses_the_selected_rounds(self):
        self.data["myData"]["activityData"]["rounds"][1]["stats"]["strokeGainOverall"] = -4
        client = self.client()
        nine = client.select_rounds(holes=9)
        partial = client.select_rounds(holes=2)
        self.assertEqual(client.stats.strokes_gained(nine)["overall"], {"mean": -4, "rounds": 1})
        self.assertEqual(client.strokes_gained(nine), client.stats.strokes_gained(nine))
        self.assertEqual(
            client.stats.strokes_gained(partial)["putting"], {"mean": -1.5, "rounds": 1}
        )
        self.assertEqual(
            client.stats.strokes_gained(partial)["overall"], {"mean": None, "rounds": 0}
        )
        self.assertEqual(client.stats.strokes_gained([])["sand"], {"mean": None, "rounds": 0})
        self.assertEqual(client.stats.strokes_gained()["overall"]["rounds"], 1)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(
                api.main(["--export", str(self.path), "--holes", "9", "strokes-gained"]),
                0,
            )
        self.assertEqual(json.loads(output.getvalue())["overall"], {"mean": -4, "rounds": 1})

    def test_trends_count_undated_rounds_outside_month_buckets(self):
        base = 1762041600000
        rounds = [
            {
                "id": f"d{index}",
                "timestamp": base + index * 86400000,
                "strokes": 4,
                "holeStrokes": [4],
            }
            for index in range(10)
        ]
        rounds.append({"id": "undated", "strokes": 4, "holeStrokes": [4], "stats": {"putts": 30}})
        self.data["myData"]["activityData"]["rounds"] = rounds
        self.data["myData"]["activityData"]["roundCount"] = 11
        trends = self.client().trends()
        self.assertEqual(trends["undated_rounds"], 1)
        self.assertEqual(sum(month["rounds"] for month in trends["months"]), 10)
        self.assertEqual(sum(month["putt_rounds"] for month in trends["months"]), 0)
        self.assertEqual(trends["last_10"]["rounds"], 10)
        self.assertEqual(trends["last_10"]["putt_rounds"], 0)
        self.assertEqual(trends["last_20"]["putt_rounds"], 1)
        self.assertEqual(self.client().summary()["putt_rounds"], 1)

    def test_zero_loft_remains_in_the_club_label(self):
        shots = self.data["myData"]["activityData"]["rounds"][0]["shotEntries"]
        shots.append(
            {
                "holeNumber": 1,
                "distanceInYards": 8,
                "stickTypeAndNumber": {"type": "PUTTER", "number": "1", "loftAngle": 0},
            }
        )
        shots.append(
            {
                "holeNumber": 1,
                "distanceInYards": 90,
                "stickTypeAndNumber": {"type": "WEDGE", "number": "PW"},
            }
        )
        clubs = {club["type"]: club for club in self.client().club_distances()}
        self.assertEqual(clubs["PUTTER"]["loft_angle"], 0)
        self.assertEqual(clubs["PUTTER"]["club"], "PUTTER 1 0deg")
        self.assertIsNone(clubs["WEDGE"]["loft_angle"])
        self.assertEqual(clubs["WEDGE"]["club"], "WEDGE PW")

    def test_club_labels_normalize_equivalent_numeric_lofts(self):
        cases = [
            (0, "WEDGE G 0deg"),
            (60, "WEDGE G 60deg"),
            (0.0, "WEDGE G 0deg"),
            (60.0, "WEDGE G 60deg"),
            (52.5, "WEDGE G 52.5deg"),
            (10.5, "WEDGE G 10.5deg"),
            (None, "WEDGE G"),
        ]
        for loft, expected in cases:
            with self.subTest(loft=loft, kind=type(loft).__name__):
                for round_ in self.data["myData"]["activityData"]["rounds"]:
                    round_["shotEntries"] = []
                shots = self.data["myData"]["activityData"]["rounds"][0]["shotEntries"]
                shots.append(
                    {
                        "holeNumber": 1,
                        "distanceInYards": 90,
                        "stickTypeAndNumber": {
                            "type": "WEDGE",
                            "number": "G",
                            "loftAngle": loft,
                        },
                    }
                )
                clubs = self.client().club_distances()
                self.assertEqual(len(clubs), 1)
                self.assertEqual(clubs[0]["club"], expected)
                self.assertEqual(clubs[0]["loft_angle"], loft)
                self.assertIs(type(clubs[0]["loft_angle"]), type(loft))

    def test_mixed_integer_and_float_lofts_share_one_club(self):
        rounds = self.data["myData"]["activityData"]["rounds"]
        for integer, floating in ((0, 0.0), (60, 60.0)):
            for values in ((integer, floating), (floating, integer)):
                with self.subTest(values=values):
                    for round_, loft in zip(rounds, values, strict=True):
                        round_["shotEntries"] = [
                            {
                                "holeNumber": 1,
                                "distanceInYards": 90,
                                "stickTypeAndNumber": {
                                    "type": "WEDGE",
                                    "number": "L",
                                    "loftAngle": loft,
                                },
                            }
                        ]
                    clubs = self.client().club_distances()
                    self.assertEqual(len(clubs), 1)
                    self.assertEqual(clubs[0]["club"], "WEDGE L " + str(integer) + "deg")
                    self.assertEqual(clubs[0]["total_shots"], 2)

    def test_filter_and_yardage_errors_follow_the_command_tuples(self):
        self.assertIn("strokes-gained", api.FILTER_COMMANDS)
        self.assertEqual(
            api._FILTER_ERROR,
            "Round filters apply to " + api._english_list(api.FILTER_COMMANDS),
        )
        self.assertEqual(
            api._YARDAGE_ERROR,
            "Minimum yardage applies to " + api._english_list(api.YARDAGE_COMMANDS),
        )
        self.assertIn(api._FILTER_ERROR, api._SAFE_CLI_ERRORS)
        self.assertIn(api._YARDAGE_ERROR, api._SAFE_CLI_ERRORS)
        self.assertEqual(api._english_list(("only",)), "only")
        self.assertEqual(
            api._cli_error(api.EighteenBirdiesError(api._FILTER_ERROR)),
            f"18Birdies export error: {api._FILTER_ERROR}",
        )
        self.assertEqual(
            api._cli_error(api.EighteenBirdiesError(api._YARDAGE_ERROR)),
            f"18Birdies export error: {api._YARDAGE_ERROR}",
        )
        self.assertIn(
            "invalid input",
            api._cli_error(api.EighteenBirdiesError("Round filters apply to list")),
        )
        refused = io.StringIO()
        with contextlib.redirect_stderr(refused):
            self.assertEqual(
                api.main(["--export", str(self.path), "--last", "5", "capabilities"]),
                2,
            )
        self.assertIn(api._FILTER_ERROR, refused.getvalue())
        self.assertIn("strokes-gained", refused.getvalue())
        self.assertNotIn("invalid input", refused.getvalue())
        yardage = io.StringIO()
        with contextlib.redirect_stderr(yardage):
            self.assertEqual(
                api.main(["--export", str(self.path), "--minimum-yards", "100", "strokes-gained"]),
                2,
            )
        self.assertIn(api._YARDAGE_ERROR, yardage.getvalue())
        self.assertNotIn("invalid input", yardage.getvalue())


if __name__ == "__main__":
    unittest.main()
