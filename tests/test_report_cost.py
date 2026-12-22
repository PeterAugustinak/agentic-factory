"""Tests for skills/paf-shared/paf-report-cost.py.

Covers the module's pure functions — timestamp parsing, model-id family/version
handling, snapshot-date canonicalisation, the same-family price fallback, the
token-display helpers — plus `cost_from_transcripts`, which decides what a
`/paf:` run actually costs, and the two CLI commands that report it. Transcript
fixtures are written to a temporary directory, and the module's `LEDGER_ROOT` /
`MARK_ROOT` / `PRICING_PATH` are redirected there for the CLI tests: no real
session data is read and the real ~/.claude ledger is never touched.
"""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tests.support import chdir, REPO_ROOT, REPORT_COST, load_module

cost = load_module(REPORT_COST, "paf_report_cost")

# A minimal stand-in for pricing.json's "models" block. Rates are round numbers so
# expected costs stay checkable by hand.
PRICING = {
    "claude-haiku-4-5": {
        "input": 1.0, "output": 5.0,
        "cache_write_5m": 1.25, "cache_write_1h": 2.0, "cache_read": 0.1,
    },
    "claude-sonnet-5": {
        "input": 3.0, "output": 15.0,
        "cache_write_5m": 3.75, "cache_write_1h": 6.0, "cache_read": 0.3,
    },
    "claude-sonnet-5-1": {
        "input": 4.0, "output": 20.0,
        "cache_write_5m": 5.0, "cache_write_1h": 8.0, "cache_read": 0.4,
    },
    "claude-opus-4-8": {
        "input": 5.0, "output": 25.0,
        "cache_write_5m": 6.25, "cache_write_1h": 10.0, "cache_read": 0.5,
    },
}

# A prompt-length-tiered stand-in, shaped like pricing.json's claude-haiku-5-5:
# up to 1M prompt tokens one rate, over it ten times that, so which tier priced a
# message is obvious from the cost.
TIERED_PRICING = {
    "claude-haiku-9": {
        "prompt_tiers": [
            {"max_prompt_tokens": 1_000_000, "input": 1.0, "output": 1.0,
             "cache_write_5m": 1.0, "cache_write_1h": 1.0, "cache_read": 1.0},
            {"input": 10.0, "output": 10.0,
             "cache_write_5m": 10.0, "cache_write_1h": 10.0, "cache_read": 10.0},
        ],
    },
}

SHIPPED_PRICING_PATH = REPO_ROOT / "skills" / "paf-shared" / "pricing.json"


def shipped_models():
    """The "models" block of the real pricing.json PAF ships."""
    with open(SHIPPED_PRICING_PATH) as fh:
        return json.load(fh)["models"]


def record(timestamp, model, mid=None, **usage):
    """One transcript line, in the shape Claude Code writes."""
    return {
        "timestamp": timestamp,
        "message": {"id": mid, "model": model, "usage": usage},
    }


class ParseTsTests(unittest.TestCase):
    def test_parses_offset_form(self):
        self.assertEqual(
            cost.parse_ts("2026-07-25T10:00:00+00:00"),
            datetime(2026, 7, 25, 10, 0, tzinfo=timezone.utc),
        )

    def test_parses_z_suffix(self):
        self.assertEqual(
            cost.parse_ts("2026-07-25T10:00:00Z"),
            datetime(2026, 7, 25, 10, 0, tzinfo=timezone.utc),
        )

    def test_none_input(self):
        self.assertIsNone(cost.parse_ts(None))

    def test_empty_string(self):
        self.assertIsNone(cost.parse_ts(""))

    def test_garbage_string(self):
        self.assertIsNone(cost.parse_ts("not-a-timestamp"))

    def test_non_string(self):
        self.assertIsNone(cost.parse_ts(12345))


class ModelFamilyTests(unittest.TestCase):
    def test_opus(self):
        self.assertEqual(cost.model_family("claude-opus-4-8"), "opus")

    def test_sonnet(self):
        self.assertEqual(cost.model_family("claude-sonnet-5"), "sonnet")

    def test_haiku_with_date_suffix(self):
        self.assertEqual(cost.model_family("claude-haiku-4-5-20251001"), "haiku")

    def test_unknown_family(self):
        self.assertIsNone(cost.model_family("claude-fable-5"))


class CanonicalModelTests(unittest.TestCase):
    def test_strips_a_snapshot_date(self):
        self.assertEqual(cost.canonical_model("claude-haiku-4-5-20251001"), "claude-haiku-4-5")

    def test_leaves_a_dateless_id_alone(self):
        self.assertEqual(cost.canonical_model("claude-haiku-4-5"), "claude-haiku-4-5")

    def test_leaves_a_two_segment_version_alone(self):
        # The minor version must not be mistaken for a truncated date.
        self.assertEqual(cost.canonical_model("claude-sonnet-5-1"), "claude-sonnet-5-1")

    def test_leaves_a_seven_digit_tail_alone(self):
        self.assertEqual(cost.canonical_model("claude-sonnet-5-2025100"), "claude-sonnet-5-2025100")

    def test_leaves_a_nine_digit_tail_alone(self):
        self.assertEqual(
            cost.canonical_model("claude-sonnet-5-202510012"), "claude-sonnet-5-202510012"
        )

    def test_strips_only_the_trailing_segment(self):
        # An 8-digit segment that is not at the end is not a snapshot date.
        self.assertEqual(cost.canonical_model("claude-20251001-sonnet-5"), "claude-20251001-sonnet-5")


class TokenBreakdownTests(unittest.TestCase):
    TOKENS = {
        "input": 100, "output": 20,
        "cache_read": 5, "cache_write_5m": 3, "cache_write_1h": 2,
    }

    def test_cached_sums_the_three_cache_fields(self):
        self.assertEqual(cost.token_breakdown(self.TOKENS)["cached"], 10)

    def test_total_is_in_plus_out_plus_cached(self):
        b = cost.token_breakdown(self.TOKENS)
        self.assertEqual(b["total"], b["in"] + b["out"] + b["cached"])
        self.assertEqual(b["total"], 130)

    def test_in_and_out_pass_through(self):
        b = cost.token_breakdown(self.TOKENS)
        self.assertEqual((b["in"], b["out"]), (100, 20))


class AbbrevTokensTests(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(cost.abbrev_tokens(0), "0")

    def test_below_one_thousand_is_exact(self):
        self.assertEqual(cost.abbrev_tokens(999), "999")

    def test_one_thousand_boundary(self):
        self.assertEqual(cost.abbrev_tokens(1_000), "1.0k")

    def test_thousands(self):
        self.assertEqual(cost.abbrev_tokens(48_231), "48.2k")

    def test_just_below_the_rounded_million_boundary(self):
        self.assertEqual(cost.abbrev_tokens(999_949), "999.9k")

    def test_rounds_up_to_a_million_rather_than_rendering_1000k(self):
        self.assertEqual(cost.abbrev_tokens(999_950), "1.0M")

    def test_one_million_boundary(self):
        self.assertEqual(cost.abbrev_tokens(1_000_000), "1.0M")

    def test_millions(self):
        self.assertEqual(cost.abbrev_tokens(1_400_000), "1.4M")


class ModelVersionTests(unittest.TestCase):
    def test_single_segment(self):
        self.assertEqual(cost.model_version("claude-sonnet-5"), (5,))

    def test_two_segments(self):
        self.assertEqual(cost.model_version("claude-sonnet-5-1"), (5, 1))

    def test_haiku_four_five(self):
        self.assertEqual(cost.model_version("claude-haiku-4-5"), (4, 5))

    def test_unknown_family_yields_empty_tuple(self):
        self.assertEqual(cost.model_version("claude-fable-5"), ())

    def test_ordering_across_id_shapes(self):
        self.assertLess(cost.model_version("claude-sonnet-5"), cost.model_version("claude-sonnet-5-1"))
        self.assertGreater(cost.model_version("claude-opus-4-8"), cost.model_version("claude-haiku-4-5"))


class LatestPricedInFamilyTests(unittest.TestCase):
    def test_picks_the_highest_version(self):
        self.assertEqual(cost.latest_priced_in_family("sonnet", PRICING), "claude-sonnet-5-1")

    def test_single_candidate(self):
        self.assertEqual(cost.latest_priced_in_family("opus", PRICING), "claude-opus-4-8")

    def test_no_candidate(self):
        self.assertIsNone(cost.latest_priced_in_family("fable", PRICING))


class TierRatesTests(unittest.TestCase):
    TIERED = TIERED_PRICING["claude-haiku-9"]

    def test_flat_entry_applies_at_every_length(self):
        flat = PRICING["claude-sonnet-5"]
        self.assertIs(cost.tier_rates(flat, 0), flat)
        self.assertIs(cost.tier_rates(flat, 10_000_000), flat)

    def test_at_the_cap_is_the_lower_tier(self):
        # "up to" the cap is inclusive.
        self.assertEqual(cost.tier_rates(self.TIERED, 1_000_000)["input"], 1.0)

    def test_over_the_cap_is_the_higher_tier(self):
        self.assertEqual(cost.tier_rates(self.TIERED, 1_000_001)["input"], 10.0)

    def test_zero_length_is_the_lowest_tier(self):
        self.assertEqual(cost.tier_rates(self.TIERED, 0)["input"], 1.0)

    def test_every_tier_capped_falls_through_to_the_last(self):
        capped = {"prompt_tiers": [{"max_prompt_tokens": 10, "input": 1.0},
                                   {"max_prompt_tokens": 20, "input": 2.0}]}
        self.assertEqual(cost.tier_rates(capped, 21)["input"], 2.0)


class LoadConfigTests(unittest.TestCase):
    """`load_config` enforces the dateless-keys invariant `canonical_model`
    relies on, so a dated key can never silently reintroduce the false
    "not in pricing.json" fallback this change fixes."""

    def write_pricing(self, models):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "pricing.json"
        path.write_text(json.dumps({"models": models, "usd_to_eur": 0.9}))
        return path

    def test_rejects_a_dated_model_key(self):
        path = self.write_pricing({"claude-haiku-4-5-20251001": {"input": 1, "output": 1}})
        with mock.patch.object(cost, "PRICING_PATH", path):
            with self.assertRaises(SystemExit):
                cost.load_config()

    def test_accepts_dateless_keys(self):
        path = self.write_pricing({"claude-haiku-4-5": {"input": 1, "output": 1}})
        with mock.patch.object(cost, "PRICING_PATH", path):
            config = cost.load_config()
        self.assertIn("claude-haiku-4-5", config["models"])


class ShippedPricingFileTests(unittest.TestCase):
    """The real pricing.json PAF ships (not the test PRICING stand-in above)
    must itself satisfy the dateless-keys invariant `load_config` enforces."""

    def test_shipped_pricing_json_has_only_dateless_keys(self):
        pricing_path = REPO_ROOT / "skills" / "paf-shared" / "pricing.json"
        with open(pricing_path) as fh:
            models = json.load(fh)["models"]
        dated = [m for m in models if cost._SNAPSHOT_SUFFIX.search(m)]
        self.assertEqual(dated, [], f"dated model key(s) in pricing.json: {dated}")

    # Five rates in the order input / 5m write / 1h write / cache read / output,
    # USD per MTok, from https://platform.claude.com/docs/en/about-claude/pricing
    # (read 2026-12-22).
    EXPECTED = {
        "claude-fable-5-2": (8.0, 10.0, 16.0, 0.20, 40.0),
        "claude-mythos-5-2": (8.0, 10.0, 16.0, 0.20, 40.0),
        "claude-fable-5-1": (10.0, 12.50, 20.0, 0.25, 50.0),
        "claude-mythos-5-1": (10.0, 12.50, 20.0, 0.25, 50.0),
        "claude-fable-5": (10.0, 12.50, 20.0, 1.0, 50.0),
        "claude-mythos-5": (10.0, 12.50, 20.0, 1.0, 50.0),
        "claude-opus-5-6": (4.0, 5.0, 8.0, 0.20, 20.0),
        "claude-opus-5-5": (4.0, 5.0, 8.0, 0.20, 20.0),
        "claude-opus-5": (5.0, 6.25, 10.0, 0.50, 25.0),
        "claude-opus-4-8": (5.0, 6.25, 10.0, 0.50, 25.0),
        "claude-opus-4-7": (5.0, 6.25, 10.0, 0.50, 25.0),
        "claude-opus-4-6": (5.0, 6.25, 10.0, 0.50, 25.0),
        "claude-opus-4-5": (5.0, 6.25, 10.0, 0.50, 25.0),
        "claude-opus-4-1": (15.0, 18.75, 30.0, 1.50, 75.0),
        "claude-opus-4": (15.0, 18.75, 30.0, 1.50, 75.0),
        "claude-sonnet-5-6": (2.0, 2.50, 4.0, 0.10, 10.0),
        "claude-sonnet-5-5": (2.0, 2.50, 4.0, 0.10, 10.0),
        "claude-sonnet-5": (2.0, 2.50, 4.0, 0.20, 10.0),
        "claude-sonnet-4-6": (3.0, 3.75, 6.0, 0.30, 15.0),
        "claude-sonnet-4-5": (3.0, 3.75, 6.0, 0.30, 15.0),
        "claude-sonnet-4": (3.0, 3.75, 6.0, 0.30, 15.0),
        "claude-haiku-4-5": (1.0, 1.25, 2.0, 0.10, 5.0),
    }
    HAIKU_5_5_TIERS = (
        (100_000, (0.10, 0.125, 0.20, 0.01, 0.50)),
        (None, (0.50, 0.625, 1.0, 0.05, 2.50)),
    )

    @staticmethod
    def five(rates):
        return tuple(rates[k] for k in
                     ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output"))

    def test_flat_entries_match_the_pricing_page(self):
        models = shipped_models()
        for model, expected in self.EXPECTED.items():
            with self.subTest(model=model):
                self.assertEqual(self.five(models[model]), expected)

    def test_haiku_5_5_tiers_match_the_pricing_page(self):
        tiers = shipped_models()["claude-haiku-5-5"]["prompt_tiers"]
        self.assertEqual(
            [(t.get("max_prompt_tokens"), self.five(t)) for t in tiers],
            list(self.HAIKU_5_5_TIERS),
        )

    def test_sonnet_5_introductory_pricing_note_is_gone(self):
        self.assertNotIn("_note", shipped_models()["claude-sonnet-5"])

    def test_there_is_no_haiku_5(self):
        self.assertNotIn("claude-haiku-5", shipped_models())

    def test_comment_no_longer_claims_fixed_cache_multipliers(self):
        with open(REPO_ROOT / "skills" / "paf-shared" / "pricing.json") as fh:
            comment = json.load(fh)["_comment"]
        self.assertNotIn("cache read = 0.1x input", comment)
        self.assertNotIn("follow the documented multipliers", comment)

    def test_opus_and_sonnet_5_5_and_5_6_cache_reads_are_0_05x_input(self):
        models = shipped_models()
        for model in ("claude-opus-5-6", "claude-opus-5-5",
                      "claude-sonnet-5-6", "claude-sonnet-5-5"):
            with self.subTest(model=model):
                rates = models[model]
                self.assertAlmostEqual(rates["cache_read"], 0.05 * rates["input"])
                self.assertNotAlmostEqual(rates["cache_read"], 0.1 * rates["input"])


class ShippedPricingCostTests(unittest.TestCase):
    """Runs on the 5.x models priced through the real pricing.json: each at its
    own rates, never a same-family fallback."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.models = shipped_models()

    def price(self, model, **usage):
        path = Path(self._tmp.name) / "main.jsonl"
        path.write_text(json.dumps(record("2026-10-09T10:00:00Z", model, mid="m1", **usage)) + "\n")
        return cost.cost_from_transcripts([path], self.models)

    ALL_FIELDS_1M = dict(
        input_tokens=1_000_000, output_tokens=1_000_000, cache_read_input_tokens=1_000_000,
        cache_creation={"ephemeral_5m_input_tokens": 1_000_000,
                        "ephemeral_1h_input_tokens": 1_000_000},
    )

    def test_flat_models_price_at_their_own_rates(self):
        for model, expected in (
            ("claude-opus-5-6", 37.2),      # 4 + 20 + 5 + 8 + 0.20
            ("claude-opus-5-5", 37.2),      # 4 + 20 + 5 + 8 + 0.20
            ("claude-sonnet-5-6", 18.6),    # 2 + 10 + 2.50 + 4 + 0.10
            ("claude-sonnet-5-5", 18.6),    # 2 + 10 + 2.50 + 4 + 0.10
            ("claude-sonnet-5", 18.7),      # 2 + 10 + 2.50 + 4 + 0.20
        ):
            with self.subTest(model=model):
                result = self.price(model, **self.ALL_FIELDS_1M)
                self.assertAlmostEqual(result["total_cost_usd"], expected)
                self.assertEqual(result["fallback_models"], [])
                self.assertEqual(result["unknown_models"], [])

    def test_haiku_5_5_up_to_100k_prompt_tokens(self):
        # 50k input + 40k cache read = 90k prompt: the lower tier.
        result = self.price("claude-haiku-5-5", input_tokens=50_000,
                            cache_read_input_tokens=40_000, output_tokens=10_000)
        # 0.05 * 0.10 + 0.04 * 0.01 + 0.01 * 0.50
        self.assertAlmostEqual(result["total_cost_usd"], 0.0104)
        self.assertEqual(result["fallback_models"], [])

    def test_haiku_5_5_over_100k_prompt_tokens_counting_cache_reads(self):
        # 50k input alone is under the threshold; the 60k cache read takes the
        # prompt to 110k, so the WHOLE request is billed at the higher tier.
        result = self.price("claude-haiku-5-5", input_tokens=50_000,
                            cache_read_input_tokens=60_000, output_tokens=10_000)
        # 0.05 * 0.50 + 0.06 * 0.05 + 0.01 * 2.50
        self.assertAlmostEqual(result["total_cost_usd"], 0.053)
        self.assertEqual(result["fallback_models"], [])

    def test_haiku_5_5_over_100k_counting_cache_writes(self):
        result = self.price("claude-haiku-5-5", input_tokens=1,
                            cache_creation={"ephemeral_5m_input_tokens": 100_000,
                                            "ephemeral_1h_input_tokens": 0})
        # 100,001 prompt tokens: 0.000001 * 0.50 + 0.1 * 0.625
        self.assertAlmostEqual(result["total_cost_usd"], 0.0625)

    def test_haiku_5_5_exactly_100k_prompt_is_the_lower_tier(self):
        result = self.price("claude-haiku-5-5", input_tokens=100_000)
        self.assertAlmostEqual(result["total_cost_usd"], 0.01)  # 0.1 * 0.10, not 0.05

    def test_haiku_5_5_over_100k_counting_1h_cache_writes(self):
        result = self.price("claude-haiku-5-5", input_tokens=1,
                            cache_creation={"ephemeral_5m_input_tokens": 0,
                                            "ephemeral_1h_input_tokens": 100_000})
        # 100,001 prompt tokens, higher tier: 0.000001 * 0.50 + 0.1 * 1.0
        self.assertAlmostEqual(result["total_cost_usd"], 0.1, places=5)

    def test_haiku_5_5_over_100k_counting_unbroken_cache_creation(self):
        result = self.price("claude-haiku-5-5", input_tokens=1,
                            cache_creation_input_tokens=100_000)
        # No TTL breakdown: priced as 5m writes, higher tier.
        self.assertAlmostEqual(result["total_cost_usd"], 0.0625)

    def test_dated_snapshot_of_haiku_5_5_is_not_a_fallback(self):
        result = self.price("claude-haiku-5-5-20260901", input_tokens=1_000_000)
        self.assertEqual(result["fallback_models"], [])
        self.assertAlmostEqual(result["total_cost_usd"], 0.5)  # 1M prompt: the higher tier

    def test_a_genuinely_missing_model_still_falls_back(self):
        result = self.price("claude-opus-6", input_tokens=1_000_000)
        self.assertEqual(
            result["fallback_models"],
            [{"model": "claude-opus-6", "priced_as": "claude-opus-5-6", "family": "opus"}],
        )
        self.assertAlmostEqual(result["total_cost_usd"], 4.0)


class CostFromTranscriptsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write(self, name, records):
        path = self.dir / name
        with open(path, "w") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")
        return path

    def test_prices_a_single_message(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="m1",
                   input_tokens=1_000_000, output_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 18.0)  # 1M * 3 + 1M * 15
        self.assertEqual(result["tokens"]["input"], 1_000_000)
        self.assertEqual(result["tokens"]["output"], 1_000_000)

    def test_deduplicates_by_message_id(self):
        # One assistant turn is written across several lines (thinking, tool_use,
        # ...) with the SAME usage copied onto each — it must be counted once.
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="m1", input_tokens=1_000_000),
            record("2026-07-25T10:00:01Z", "claude-sonnet-5", mid="m1", input_tokens=1_000_000),
            record("2026-07-25T10:00:02Z", "claude-sonnet-5", mid="m1", input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["tokens"]["input"], 1_000_000)
        self.assertEqual(result["total_cost_usd"], 3.0)

    def test_sums_across_multiple_transcripts(self):
        # Subagent transcripts live in separate files and typically dominate a run.
        main = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="m1", input_tokens=1_000_000),
        ])
        sub = self.write("sub.jsonl", [
            record("2026-07-25T10:00:05Z", "claude-haiku-4-5", mid="s1", input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([main, sub], PRICING)
        self.assertEqual(result["tokens"]["input"], 2_000_000)
        self.assertEqual(result["total_cost_usd"], 4.0)  # 3.0 + 1.0

    def test_since_slices_to_the_invocation(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T09:00:00Z", "claude-sonnet-5", mid="before", input_tokens=1_000_000),
            record("2026-07-25T11:00:00Z", "claude-sonnet-5", mid="after", input_tokens=1_000_000),
        ])
        since = cost.parse_ts("2026-07-25T10:00:00Z")
        result = cost.cost_from_transcripts([path], PRICING, since=since)
        self.assertEqual(result["tokens"]["input"], 1_000_000)
        self.assertEqual(result["total_cost_usd"], 3.0)

    def test_since_drops_untimestamped_lines(self):
        # A line that cannot be placed on the timeline is not attributable to this
        # invocation, so slicing excludes it.
        path = self.write("main.jsonl", [
            {"message": {"id": "no-ts", "model": "claude-sonnet-5", "usage": {"input_tokens": 1_000_000}}},
        ])
        since = cost.parse_ts("2026-07-25T10:00:00Z")
        result = cost.cost_from_transcripts([path], PRICING, since=since)
        self.assertEqual(result["tokens"]["input"], 0)

    def test_until_excludes_messages_at_or_after_it(self):
        # The slice is half-open: a message stamped exactly at `until` belongs to
        # the run that starts there, not to the stopped run that ends there.
        path = self.write("main.jsonl", [
            record("2026-07-25T09:00:00Z", "claude-sonnet-5", mid="inside", input_tokens=1),
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="at", input_tokens=10),
            record("2026-07-25T11:00:00Z", "claude-sonnet-5", mid="after", input_tokens=100),
        ])
        until = cost.parse_ts("2026-07-25T10:00:00Z")
        result = cost.cost_from_transcripts([path], PRICING, until=until)
        self.assertEqual(result["tokens"]["input"], 1)

    def test_until_drops_untimestamped_lines(self):
        path = self.write("main.jsonl", [
            {"message": {"id": "no-ts", "model": "claude-sonnet-5", "usage": {"input_tokens": 1_000_000}}},
        ])
        until = cost.parse_ts("2026-07-25T10:00:00Z")
        result = cost.cost_from_transcripts([path], PRICING, until=until)
        self.assertEqual(result["tokens"]["input"], 0)

    def test_skips_synthetic_models(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "<synthetic>", mid="x", input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 0.0)
        self.assertEqual(result["unknown_models"], [])

    def test_skips_lines_without_usage_or_model(self):
        path = self.write("main.jsonl", [
            {"timestamp": "2026-07-25T10:00:00Z", "message": {"id": "a", "model": "claude-sonnet-5"}},
            {"timestamp": "2026-07-25T10:00:00Z", "message": {"id": "b", "usage": {"input_tokens": 99}}},
            {"timestamp": "2026-07-25T10:00:00Z"},
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 0.0)
        self.assertEqual(result["tokens"]["input"], 0)

    def test_tolerates_blank_and_malformed_lines(self):
        path = self.dir / "main.jsonl"
        with open(path, "w") as fh:
            fh.write("\n")
            fh.write("{not json\n")
            fh.write(json.dumps(
                record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="m1", input_tokens=1_000_000)
            ) + "\n")
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 3.0)

    def test_cache_creation_ttl_breakdown(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="m1",
                   cache_creation={"ephemeral_5m_input_tokens": 1_000_000,
                                   "ephemeral_1h_input_tokens": 1_000_000}),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["tokens"]["cache_write_5m"], 1_000_000)
        self.assertEqual(result["tokens"]["cache_write_1h"], 1_000_000)
        self.assertEqual(result["total_cost_usd"], 9.75)  # 3.75 + 6.00

    def test_cache_creation_without_breakdown_prices_at_the_5m_rate(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="m1",
                   cache_creation_input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["tokens"]["cache_write_5m"], 1_000_000)
        self.assertEqual(result["tokens"]["cache_write_1h"], 0)
        self.assertEqual(result["total_cost_usd"], 3.75)

    def test_cache_read_is_priced(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-haiku-4-5", mid="m1",
                   cache_read_input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 0.1)

    def test_unpriced_model_falls_back_to_the_latest_in_its_family(self):
        # An unpriced model's tokens are never silently dropped.
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-opus-5", mid="m1", input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 5.0)  # priced as claude-opus-4-8
        self.assertEqual(result["unknown_models"], [])
        self.assertEqual(
            result["fallback_models"],
            [{"model": "claude-opus-5", "priced_as": "claude-opus-4-8", "family": "opus"}],
        )

    def test_dated_snapshot_of_a_priced_model_is_an_exact_match(self):
        # claude-haiku-4-5-20251001 IS claude-haiku-4-5: pricing is per model, not
        # per snapshot, so this must not be recorded as a fallback.
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-haiku-4-5-20251001", mid="m1",
                   input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 1.0)
        self.assertEqual(result["fallback_models"], [])
        self.assertEqual(result["unknown_models"], [])

    def test_dated_and_aliased_ids_share_one_bucket(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-haiku-4-5-20251001", mid="m1",
                   input_tokens=1_000_000),
            record("2026-07-25T10:00:01Z", "claude-haiku-4-5", mid="m2",
                   input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["tokens"]["input"], 2_000_000)
        self.assertEqual(result["total_cost_usd"], 2.0)
        self.assertEqual(result["fallback_models"], [])

    def test_dated_snapshot_of_an_unpriced_model_still_falls_back(self):
        # Stripping the date is a prior step, not a replacement for the fallback:
        # claude-3-5-sonnet is genuinely absent from the price table.
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-3-5-sonnet-20241022", mid="m1",
                   input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 4.0)  # priced as claude-sonnet-5-1
        self.assertEqual(
            result["fallback_models"],
            [{"model": "claude-3-5-sonnet", "priced_as": "claude-sonnet-5-1", "family": "sonnet"}],
        )

    def test_model_with_no_family_match_is_reported_as_unknown(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-fable-5", mid="m1", input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["total_cost_usd"], 0.0)
        self.assertEqual(result["unknown_models"], ["claude-fable-5"])
        # Its tokens are still surfaced in the totals, so the omission is visible.
        self.assertEqual(result["tokens"]["input"], 1_000_000)

    def test_dated_snapshot_of_an_unknown_family_model_is_reported_dateless(self):
        # Canonicalisation composes with the unknown-family path: the dateless
        # id, not the dated one, is what lands in unknown_models.
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-fable-5-20260101", mid="m1",
                   input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["unknown_models"], ["claude-fable-5"])
        self.assertEqual(result["fallback_models"], [])

    def test_messages_without_an_id_are_all_counted(self):
        # No id means no de-duplication key; each line is counted on its own.
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", input_tokens=1_000_000),
            record("2026-07-25T10:00:01Z", "claude-sonnet-5", input_tokens=1_000_000),
        ])
        result = cost.cost_from_transcripts([path], PRICING)
        self.assertEqual(result["tokens"]["input"], 2_000_000)

    def test_each_message_is_priced_at_its_own_tier(self):
        # One message at the cap (lower tier), one over it (higher tier). Priced
        # in aggregate, 2.2M prompt tokens would all land in the higher tier (22.0).
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-haiku-9", mid="m1", input_tokens=1_000_000),
            record("2026-07-25T10:00:01Z", "claude-haiku-9", mid="m2",
                   input_tokens=600_000, cache_read_input_tokens=600_000),
        ])
        result = cost.cost_from_transcripts([path], TIERED_PRICING)
        self.assertEqual(result["total_cost_usd"], 13.0)  # 1M * 1 + 1.2M * 10

    def test_unpriced_model_falling_back_onto_a_tiered_entry_is_tiered(self):
        path = self.write("main.jsonl", [
            record("2026-07-25T10:00:00Z", "claude-haiku-10", mid="m1", input_tokens=1_000_000),
            record("2026-07-25T10:00:01Z", "claude-haiku-10", mid="m2", input_tokens=1_100_000),
        ])
        result = cost.cost_from_transcripts([path], TIERED_PRICING)
        self.assertEqual(result["total_cost_usd"], 12.0)  # 1M * 1 + 1.1M * 10
        self.assertEqual(
            result["fallback_models"],
            [{"model": "claude-haiku-10", "priced_as": "claude-haiku-9", "family": "haiku"}],
        )

def tokens(inp=0, out=0, cache_read=0, cache_write_5m=0, cache_write_1h=0):
    """A ledger entry's `tokens` dict, in the shape `cmd_record` writes."""
    return {
        "input": inp, "output": out, "cache_read": cache_read,
        "cache_write_5m": cache_write_5m, "cache_write_1h": cache_write_1h,
    }


class CliTestCase(unittest.TestCase):
    """Base for the CLI-command tests.

    `LEDGER_ROOT`, `MARK_ROOT` and `PRICING_PATH` are module-level and derived
    from `Path.home()`, so they are redirected onto a temporary directory —
    otherwise these tests would write to the developer's real ~/.claude ledger.
    """

    PROJECT = "test-project"
    ISSUE = "56"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

        pricing_file = self.dir / "pricing.json"
        pricing_file.write_text(json.dumps({"models": PRICING, "usd_to_eur": 0.5}))

        ledger_root = self.dir / "costs"
        for name, value in (
            ("LEDGER_ROOT", ledger_root),
            ("MARK_ROOT", ledger_root / ".marks"),
            ("PRICING_PATH", pricing_file),
        ):
            patcher = mock.patch.object(cost, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_command(self, func, **kwargs):
        """Call a cmd_* function and return everything it printed. `--branch`
        defaults to absent, as on a command line that omits it."""
        kwargs.setdefault("branch", None)
        kwargs.setdefault("issues", None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            func(argparse.Namespace(**kwargs))
        return out.getvalue()

    def write_ledger(self, entries):
        path = cost.ledger_path(self.PROJECT, self.ISSUE)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as fh:
            for entry in entries:
                fh.write(json.dumps(entry) + "\n")
        return path

    def aggregate(self, cleanup=False):
        return self.run_command(
            cost.cmd_aggregate, issue=self.ISSUE, project=self.PROJECT, cleanup=cleanup
        )


class AggregateTableTests(CliTestCase):
    def entry(self, skill, eur, tok):
        return {"skill": skill, "issue": self.ISSUE, "total_cost_eur": eur,
                "total_cost_usd": eur * 2, "tokens": tok, "timestamp": "2026-07-25T10:00:00Z"}

    def test_header_and_alignment_row(self):
        self.write_ledger([self.entry("create-issue", 0.31, tokens(inp=1))])
        out = self.aggregate()
        self.assertIn("| Skill | In | Out | Cached | Total | Cost (EUR) |", out)
        # Every numeric column is right-aligned; the Skill column is not.
        self.assertIn("|---|---:|---:|---:|---:|---:|", out)

    def test_one_row_per_invocation(self):
        self.write_ledger([
            self.entry("create-issue", 0.10, tokens(inp=1)),
            self.entry("implement-issue", 0.20, tokens(inp=2)),
            self.entry("implement-issue", 0.30, tokens(inp=3)),
        ])
        out = self.aggregate()
        # A re-run of a skill produces a second row rather than being merged.
        self.assertEqual(out.count("| implement-issue |"), 2)

    def test_cells_carry_the_breakdown_abbreviated(self):
        self.write_ledger([self.entry(
            "implement-issue", 1.87,
            tokens(inp=48_231, out=9_700, cache_read=1_000_000,
                   cache_write_5m=300_000, cache_write_1h=100_000),
        )])
        out = self.aggregate()
        # cached = 1.0M + 300k + 100k = 1.4M; total = 1.4M + 48.2k + 9.7k = 1.5M
        self.assertIn("| implement-issue | 48.2k | 9.7k | 1.4M | 1.5M | €1.87 |", out)

    def test_total_row_bolds_all_four_token_columns_and_the_cost(self):
        self.write_ledger([
            self.entry("create-issue", 0.50, tokens(inp=1_000, out=100, cache_read=2_000)),
            self.entry("check-out", 0.25, tokens(inp=1_000, out=100, cache_write_5m=2_000)),
        ])
        out = self.aggregate()
        self.assertIn("| **Total** | **2.0k** | **200** | **4.0k** | **6.2k** | **€0.75** |", out)

    def test_totals_come_from_raw_counts_not_rounded_cells(self):
        # 1_440 abbreviates to "1.4k"; two of them total 2_880 -> "2.9k", NOT the
        # "2.8k" a sum of the rounded cells would give. The drift is deliberate:
        # the total must stay the real total.
        self.write_ledger([
            self.entry("create-issue", 0.10, tokens(inp=1_440)),
            self.entry("implement-issue", 0.10, tokens(inp=1_440)),
        ])
        out = self.aggregate()
        self.assertIn("| create-issue | 1.4k | 0 | 0 | 1.4k | €0.10 |", out)
        self.assertIn("| implement-issue | 1.4k | 0 | 0 | 1.4k | €0.10 |", out)
        self.assertIn("| **Total** | **2.9k** | **0** | **0** | **2.9k** | **€0.20** |", out)

    def test_cleanup_removes_the_ledger(self):
        path = self.write_ledger([self.entry("check-out", 0.10, tokens(inp=1))])
        self.aggregate(cleanup=True)
        self.assertFalse(path.exists())

    def test_rejects_a_skill_field_that_would_break_the_markdown_table(self):
        # Defense in depth: the ledger is re-read here, not trusted from the
        # write path, and this table is pasted verbatim into a PR/MR
        # description — re-validate exactly as the write path does.
        self.write_ledger([self.entry("create-issue | ) malicious", 0.10, tokens(inp=1))])
        with self.assertRaises(SystemExit):
            self.aggregate()


class RecordOutputTests(CliTestCase):
    SINCE = "2026-07-25T00:00:00Z"

    def record_run(self, records, skill="implement-issue"):
        path = self.dir / "transcript.jsonl"
        with open(path, "w") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")
        with mock.patch.object(cost, "find_transcripts", lambda _session: [path]):
            return self.run_command(
                cost.cmd_record, session="sess1", skill=skill, issue=self.ISSUE,
                project=self.PROJECT, since=self.SINCE,
            )

    def test_prints_the_token_breakdown_beside_the_cost(self):
        out = self.record_run([
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="m1",
                   input_tokens=48_231, output_tokens=9_700,
                   cache_read_input_tokens=1_400_000),
        ])
        self.assertIn("Tokens: 48.2k in · 9.7k out · 1.4M cached · 1.5M total", out)
        # (48_231*3 + 9_700*15 + 1_400_000*0.3) / 1e6 (per MTok) = 0.710193 USD ->
        # €0.3551 (usd_to_eur=0.5) -> displayed €0.36.
        self.assertIn("Cost: €0.36", out)

    def test_writes_the_ledger_entry_to_the_redirected_root(self):
        self.record_run([
            record("2026-07-25T10:00:00Z", "claude-sonnet-5", mid="m1", input_tokens=1_000_000),
        ])
        path = cost.ledger_path(self.PROJECT, self.ISSUE)
        entry = json.loads(path.read_text().strip())
        self.assertEqual(entry["skill"], "implement-issue")
        self.assertEqual(entry["total_cost_usd"], 3.0)
        self.assertEqual(entry["total_cost_eur"], 1.5)
        self.assertEqual(entry["tokens"]["input"], 1_000_000)

    def test_no_note_for_a_dated_snapshot_of_a_priced_model(self):
        # The false positive this fixes: the run used to be reported as unpriced.
        out = self.record_run([
            record("2026-07-25T10:00:00Z", "claude-haiku-4-5-20251001", mid="m1",
                   input_tokens=1_000_000),
        ])
        self.assertNotIn("NOTE:", out)
        self.assertIn("Cost: €0.50", out)

    def test_fallback_note_names_the_dateless_id_and_asks_for_a_dateless_key(self):
        out = self.record_run([
            record("2026-07-25T10:00:00Z", "claude-opus-6-20260101", mid="m1",
                   input_tokens=1_000_000),
        ])
        self.assertIn("NOTE: claude-opus-6 is not in pricing.json", out)
        self.assertIn("latest known opus rate (claude-opus-4-8)", out)
        self.assertIn('Add the dateless key "claude-opus-6"', out)

    def test_unknown_model_warning_asks_for_dateless_keys(self):
        out = self.record_run([
            record("2026-07-25T10:00:00Z", "claude-fable-5", mid="m1", input_tokens=1_000_000),
        ])
        self.assertIn("WARNING: no pricing and no same-family fallback", out)
        self.assertIn("(dateless keys)", out)

    def test_fallback_note_for_the_3_5_sonnet_acceptance_criterion(self):
        # The issue's own acceptance-criterion model: a pre-4.6 dated snapshot
        # that is genuinely absent from the price table (not an alias of a
        # priced model) still gets a clear same-family-fallback NOTE at the CLI
        # level, keyed by its dateless id. `cost_from_transcripts` already
        # covers this; this confirms cmd_record's printed NOTE text too.
        out = self.record_run([
            record("2026-07-25T10:00:00Z", "claude-3-5-sonnet-20241022", mid="m1",
                   input_tokens=1_000_000),
        ])
        self.assertIn("NOTE: claude-3-5-sonnet is not in pricing.json", out)
        self.assertIn("latest known sonnet rate (claude-sonnet-5-1)", out)
        self.assertIn('Add the dateless key "claude-3-5-sonnet"', out)



class ShippedPricingRecordOutputTests(CliTestCase):
    """`cmd_record` against the real pricing.json's models: a 5.5 or 5.6 run prints no
    fallback NOTE, and a genuinely missing model still does."""

    SINCE = RecordOutputTests.SINCE
    record_run = RecordOutputTests.record_run

    def setUp(self):
        super().setUp()
        cost.PRICING_PATH.write_text(json.dumps({"models": shipped_models(), "usd_to_eur": 0.5}))

    def test_no_note_for_the_5_5_and_5_6_models(self):
        for model, eur in (("claude-opus-5-6", "2.00"), ("claude-sonnet-5-6", "1.00"),
                           ("claude-opus-5-5", "2.00"), ("claude-sonnet-5-5", "1.00"),
                           ("claude-haiku-5-5", "0.25")):
            with self.subTest(model=model):
                out = self.record_run([
                    record("2026-07-25T10:00:00Z", model, mid="m1", input_tokens=1_000_000),
                ])
                self.assertIn(f"Cost: €{eur}", out)
                self.assertNotIn("NOTE:", out)
                self.assertNotIn("WARNING", out)

    def test_note_still_fires_for_a_missing_model(self):
        out = self.record_run([
            record("2026-07-25T10:00:00Z", "claude-sonnet-6", mid="m1", input_tokens=1_000_000),
        ])
        self.assertIn("NOTE: claude-sonnet-6 is not in pricing.json", out)
        self.assertIn("latest known sonnet rate (claude-sonnet-5-6)", out)


class StoppedRunTests(CliTestCase):
    """A run that STOPs never calls `record`; its open marker is recovered as a
    `<skill>-stopped` row by the next same-skill `mark` or by `aggregate`.

    The clock (`utc_now`) and the transcript lookup (`transcript_paths`) are
    patched, so every boundary lands at a chosen time and each session's
    transcript is a fixture. Message input-token counts are distinct powers of
    ten, so which messages a slice priced is readable straight off its total.
    """

    def setUp(self):
        super().setUp()
        self.transcripts = {}
        self.now = None
        for name, value in (
            ("utc_now", lambda: self.now),
            ("transcript_paths", lambda session: self.transcripts.get(session, [])),
        ):
            patcher = mock.patch.object(cost, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def transcript(self, session, *messages):
        """Write `session`'s transcript: (timestamp, input_tokens) pairs."""
        path = self.dir / f"{session}.jsonl"
        with open(path, "w") as fh:
            for i, (ts, inp) in enumerate(messages):
                fh.write(json.dumps(record(ts, "claude-sonnet-5", mid=f"{session}-{i}", input_tokens=inp)) + "\n")
        self.transcripts[session] = [path]

    def at(self, ts):
        self.now = cost.parse_ts(ts)

    def mark(self, ts, session="sess1", skill="implement-issue", issue=CliTestCase.ISSUE,
             project=CliTestCase.PROJECT, branch=None):
        self.at(ts)
        return self.run_command(cost.cmd_mark, session=session, skill=skill, issue=issue,
                                branch=branch, project=project)

    def record_run(self, ts, session="sess1", skill="implement-issue", issue=CliTestCase.ISSUE,
                   branch=None):
        self.at(ts)
        return self.run_command(cost.cmd_record, session=session, skill=skill, issue=issue,
                                branch=branch, project=self.PROJECT, since=None)

    def aggregate_at(self, ts, issue=CliTestCase.ISSUE, branch=None):
        self.at(ts)
        return self.run_command(cost.cmd_aggregate, issue=issue, branch=branch,
                                project=self.PROJECT, cleanup=False)

    def rows(self, key=CliTestCase.ISSUE):
        """The ledger of feature `key` as (skill, input tokens) pairs, in write order."""
        path = cost.ledger_path(self.PROJECT, key)
        if not path.exists():
            return []
        entries = [json.loads(line) for line in path.read_text().splitlines() if line]
        return [(e["skill"], e["tokens"]["input"]) for e in entries]

    def test_mark_stores_session_skill_project_issue_and_start(self):
        self.mark("2026-07-25T10:00:00+00:00")
        marker = json.loads(cost.mark_path("sess1", "implement-issue").read_text())
        self.assertEqual(marker, {
            "session": "sess1", "skill": "implement-issue", "project": self.PROJECT,
            "issue": self.ISSUE, "branch": None, "start": "2026-07-25T10:00:00+00:00",
        })

    def test_mark_and_record_each_append_a_boundary(self):
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1))
        self.mark("2026-07-25T10:00:00Z")
        self.record_run("2026-07-25T10:02:00Z")
        self.assertEqual(cost.read_boundaries("sess1"), [
            cost.parse_ts("2026-07-25T10:00:00Z"), cost.parse_ts("2026-07-25T10:02:00Z"),
        ])

    def test_a_stop_then_remark_records_a_stopped_row(self):
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1), ("2026-07-25T10:03:00Z", 10))
        self.mark("2026-07-25T10:00:00Z")
        out = self.mark("2026-07-25T10:02:00Z")  # the first run stopped; this is the re-run
        self.assertEqual(self.rows(), [("implement-issue-stopped", 1)])
        self.assertIn("Recovered stopped run: implement-issue-stopped", out)
        # The re-run's own marker replaces the recovered one.
        marker = cost.read_marker(cost.mark_path("sess1", "implement-issue"))
        self.assertEqual(marker["start"], cost.parse_ts("2026-07-25T10:02:00Z"))

    def test_the_stopped_row_passes_safe_and_aggregates(self):
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1))
        self.mark("2026-07-25T10:00:00Z")
        self.mark("2026-07-25T10:02:00Z", skill="check-out")
        self.record_run("2026-07-25T10:03:00Z", skill="check-out")
        self.assertTrue(cost._SAFE.match("implement-issue-stopped"))
        out = self.aggregate_at("2026-07-25T10:04:00Z")
        self.assertIn("| implement-issue-stopped |", out)

    def test_stopped_implement_issue_then_check_out_in_one_session_is_disjoint(self):
        # implement-issue stops; check-out runs in the same session and records;
        # its aggregate recovers implement-issue, sliced only to the first later
        # boundary (check-out's mark), and never yields a check-out-stopped row.
        self.transcript(
            "sess1",
            ("2026-07-25T10:01:00Z", 1),     # stopped implement-issue
            ("2026-07-25T10:03:00Z", 10),    # check-out
        )
        self.mark("2026-07-25T10:00:00Z")
        self.mark("2026-07-25T10:02:00Z", skill="check-out")
        self.record_run("2026-07-25T10:04:00Z", skill="check-out")
        out = self.aggregate_at("2026-07-25T10:05:00Z")
        self.assertEqual(self.rows(), [("check-out", 10), ("implement-issue-stopped", 1)])
        self.assertNotIn("check-out-stopped", out)
        self.assertFalse(cost.mark_path("sess1", "implement-issue").exists())

    def test_a_normal_mark_and_record_is_not_double_counted(self):
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1))
        self.mark("2026-07-25T10:00:00Z")
        self.record_run("2026-07-25T10:02:00Z")
        out = self.mark("2026-07-25T10:03:00Z")  # a later re-run finds no open marker
        self.assertEqual(self.rows(), [("implement-issue", 1)])
        self.assertNotIn("Recovered", out)

    def test_another_projects_marker_with_the_same_issue_is_ignored(self):
        self.transcript("sess2", ("2026-07-25T10:01:00Z", 1))
        self.mark("2026-07-25T10:00:00Z", session="sess2", project="other-project")
        out = self.aggregate_at("2026-07-25T10:02:00Z")
        self.assertIn("No cost ledger found", out)
        self.assertTrue(cost.mark_path("sess2", "implement-issue").exists())

    def test_another_sessions_marker_ends_at_the_close_and_a_later_record_starts_there(self):
        # An open marker in another session with no later boundary is priced up
        # to the close and the close is logged as its boundary — so if that run
        # was still going and records later, it does not re-price the slice.
        self.transcript("sess2", ("2026-07-25T10:01:00Z", 1), ("2026-07-25T10:05:00Z", 10))
        self.mark("2026-07-25T10:00:00Z", session="sess2")
        self.aggregate_at("2026-07-25T10:02:00Z")
        self.assertEqual(self.rows(), [("implement-issue-stopped", 1)])
        self.assertIn(cost.parse_ts("2026-07-25T10:02:00Z"), cost.read_boundaries("sess2"))
        out = self.record_run("2026-07-25T10:06:00Z", session="sess2")
        self.assertEqual(self.rows(), [("implement-issue-stopped", 1), ("implement-issue", 10)])
        self.assertNotIn("WHOLE session", out)

    def test_a_marker_without_an_issue_is_discarded_on_remark(self):
        # create-issue marks before the issue exists: a stopped create-issue
        # has no ledger to land in.
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1))
        self.mark("2026-07-25T10:00:00Z", skill="create-issue", issue=None)
        out = self.mark("2026-07-25T10:02:00Z", skill="create-issue", issue=None)
        self.assertIn("cannot be attributed", out)
        self.assertEqual(list(cost.LEDGER_ROOT.glob("*/*.jsonl")), [])

    def test_unsafe_or_non_ascii_attribution_is_discarded(self):
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1))
        for field, bad in (("project", ".."), ("skill", "../x"), ("issue", "\u0667")):
            with self.subTest(field=field):
                path = cost.mark_path("sess1", "implement-issue")
                path.unlink(missing_ok=True)
                self.mark("2026-07-25T10:00:00Z")
                data = json.loads(path.read_text())
                data[field] = bad
                path.write_text(json.dumps(data))
                out = self.mark("2026-07-25T10:02:00Z")
                self.assertIn("cannot be attributed", out)
                self.assertEqual(list(cost.LEDGER_ROOT.glob("*/*.jsonl")), [])
                self.assertEqual(json.loads(path.read_text())["start"], "2026-07-25T10:02:00+00:00")

    def test_mark_tolerates_a_non_numeric_issue(self):
        # A feature need not have an issue: an unusable --issue is ignored with a
        # warning, never an exit, and the marker falls back to the branch.
        for bad in ("#87", "87 --fast", "", "\u0667"):
            with self.subTest(issue=bad):
                out = self.mark("2026-07-25T10:00:00Z", issue=bad, branch="feature/x")
                self.assertIn("ignoring invalid --issue", out)
                marker = cost.read_marker(cost.mark_path("sess1", "implement-issue"))
                self.assertIsNone(marker["issue"])
                self.assertEqual(marker["branch"], "feature/x")

    def test_mark_without_any_feature_key_still_marks(self):
        out = self.mark("2026-07-25T10:00:00Z", issue=None)
        self.assertTrue(cost.mark_path("sess1", "implement-issue").exists())
        self.assertIn("cannot be attributed", out)

    def test_a_feature_without_an_issue_is_keyed_by_its_branch(self):
        # A branch-only feature: a stopped implement-issue on the branch, then
        # check-out — both keyed by the branch, with the same disjoint slicing.
        branch = "feature/paf-init-fixes"
        key = cost.feature_key(None, branch)
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1), ("2026-07-25T10:03:00Z", 10))
        self.mark("2026-07-25T10:00:00Z", issue=None, branch=branch)
        self.mark("2026-07-25T10:02:00Z", skill="check-out", issue=None, branch=branch)
        self.record_run("2026-07-25T10:04:00Z", skill="check-out", issue=None, branch=branch)
        out = self.aggregate_at("2026-07-25T10:05:00Z", issue=None, branch=branch)
        self.assertEqual(self.rows(key), [("check-out", 10), ("implement-issue-stopped", 1)])
        self.assertIn("## Factory run cost — feature `feature/paf-init-fixes`", out)
        # One filename, inside the project's ledger directory.
        self.assertEqual(cost.ledger_path(self.PROJECT, key).parent, cost.LEDGER_ROOT / self.PROJECT)

    def test_an_issue_wins_over_the_branch(self):
        # Issue-keyed features stay keyed by issue even when the branch is passed
        # too, so create-issue (no branch) and check-out (both) share one ledger.
        self.assertEqual(cost.feature_key("56", "feature/56-x"), "56")
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1))
        self.mark("2026-07-25T10:00:00Z", skill="check-out", branch="feature/56-x")
        self.record_run("2026-07-25T10:02:00Z", skill="check-out", branch="feature/56-x")
        self.assertEqual(self.rows(), [("check-out", 1)])

    def test_unusable_branches_give_no_key(self):
        for bad in ("../x", "a/../b", "/x", "x/", "a b", "x`y", "x|y", ".", ""):
            with self.subTest(branch=bad):
                self.assertIsNone(cost.feature_key(None, bad))

    def test_record_without_any_feature_key_reports_but_writes_no_ledger(self):
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1))
        self.mark("2026-07-25T10:00:00Z", issue=None)
        out = self.record_run("2026-07-25T10:02:00Z", issue=None)
        self.assertIn("Cost: €", out)
        self.assertIn("not added to any feature ledger", out)
        self.assertEqual(list(cost.LEDGER_ROOT.glob("*/*.jsonl")), [])

    def test_aggregate_without_any_feature_key_does_not_fail(self):
        out = self.aggregate_at("2026-07-25T10:00:00Z", issue=None)
        self.assertIn("no feature cost ledger to aggregate", out)

    def test_a_naive_boundary_line_is_ignored(self):
        cost.boundary_path("sess1").parent.mkdir(parents=True, exist_ok=True)
        cost.boundary_path("sess1").write_text("2026-07-25T10:00:00\n2026-07-25T10:01:00+00:00\n")
        self.assertEqual(cost.read_boundaries("sess1"), [cost.parse_ts("2026-07-25T10:01:00Z")])

    def test_record_notes_the_boundary_fallback(self):
        self.transcript("sess1", ("2026-07-25T10:01:00Z", 1))
        self.mark("2026-07-25T10:00:00Z", skill="check-out")
        out = self.record_run("2026-07-25T10:02:00Z")
        self.assertIn("last boundary", out)

    def test_a_legacy_bare_timestamp_marker(self):
        self.transcript("sess1", ("2026-07-25T09:59:00Z", 100), ("2026-07-25T10:01:00Z", 1))
        legacy = cost.mark_path("sess1", "implement-issue")
        legacy.parent.mkdir(parents=True, exist_ok=True)
        with self.subTest("record still slices from it"):
            legacy.write_text("2026-07-25T10:00:00+00:00")
            self.record_run("2026-07-25T10:02:00Z")
            self.assertEqual(self.rows(), [("implement-issue", 1)])
        with self.subTest("a re-mark discards it unattributed"):
            legacy.write_text("2026-07-25T10:00:00+00:00")
            out = self.mark("2026-07-25T10:03:00Z")
            self.assertIn("cannot be attributed", out)
            self.assertEqual(self.rows(), [("implement-issue", 1)])

    def test_a_missing_transcript_does_not_abort_aggregate(self):
        self.mark("2026-07-25T10:00:00Z", session="gone")
        out = self.aggregate_at("2026-07-25T10:01:00Z")
        self.assertIn("WARNING: no transcript for session gone", out)
        self.assertIn("No cost ledger found", out)
        self.assertFalse(cost.mark_path("gone", "implement-issue").exists())


class SharedRepositoryLedgerTests(CliTestCase):
    """With no `--project`, as the skills call it, the ledger is the shared
    repository's, whichever worktree or subdirectory a run starts in."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        root = Path(os.path.realpath(self.dir))
        self.repo, self.wt = root / "repo", root / "wt"
        (self.repo / "sub").mkdir(parents=True)
        self.git("init", "-q", "-b", "develop")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com",
                 "commit", "-q", "--allow-empty", "-m", "base")
        self.git("worktree", "add", "-q", "-b", "feature/56-x", str(self.wt))

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def slug_from(self, folder):
        with chdir(folder):
            return cost.project_slug()

    def test_every_folder_of_the_repository_gives_one_ledger(self):
        expected = str(self.repo).replace("/", "-")
        for folder in (self.repo, self.repo / "sub", self.wt):
            with self.subTest(folder=folder.name):
                self.assertEqual(self.slug_from(folder), expected)

    def test_falls_back_to_the_current_folder_when_git_cannot_answer(self):
        plain = self.repo.parent / "plain"
        plain.mkdir()
        self.assertEqual(self.slug_from(plain), str(plain).replace("/", "-"))
        with mock.patch.dict(os.environ, {"PATH": str(plain)}):
            self.assertEqual(self.slug_from(self.wt), str(self.wt).replace("/", "-"))

    def test_worktree_runs_are_totalled_and_removed_in_the_main_checkout(self):
        transcript = self.dir / "sess1.jsonl"
        transcript.write_text(json.dumps(
            record("2026-07-25T10:01:00Z", "claude-sonnet-5", mid="m", input_tokens=1)) + "\n")
        run = {"session": "sess1", "issue": self.ISSUE, "project": None}
        with mock.patch.object(cost, "transcript_paths", lambda session: [transcript]):
            with chdir(self.wt):
                self.run_command(cost.cmd_mark, skill="implement-issue", **run)
                self.run_command(cost.cmd_record, skill="implement-issue", since=None, **run)
                # This one stops: its open marker is all it leaves behind.
                self.run_command(cost.cmd_mark, skill="upgrade-issue-to-paf", **run)
            with chdir(self.repo):
                out = self.run_command(cost.cmd_aggregate, issue=self.ISSUE, project=None,
                                       cleanup=True)
        self.assertIn("| implement-issue |", out)
        self.assertIn("| upgrade-issue-to-paf-stopped |", out)
        self.assertEqual(list(cost.LEDGER_ROOT.glob("*/*.jsonl")), [])
        self.assertEqual(list(cost.MARK_ROOT.glob("*.start")), [])


class ChildSessionTests(CliTestCase):
    """Headless agent runs (#154) are sessions of their own, logged under the parent
    session; their transcripts are priced into the parent run's row, sliced by time
    like every other message. `Path.home()` is redirected so transcripts are found
    under a scratch `~/.claude/projects/`."""

    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        self.projects = self.home / ".claude" / "projects" / "proj"
        self.projects.mkdir(parents=True)
        self.now = None
        for target, name, value in ((Path, "home", lambda: self.home),
                                    (cost, "utc_now", lambda: self.now)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def transcript(self, relpath, *messages):
        path = self.projects / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as fh:
            for i, (ts, inp) in enumerate(messages):
                fh.write(json.dumps(record(ts, "claude-sonnet-5", mid=f"{relpath}-{i}", input_tokens=inp)) + "\n")
        return path

    def at(self, ts):
        self.now = cost.parse_ts(ts)

    def rows(self):
        path = cost.ledger_path(self.PROJECT, self.ISSUE)
        if not path.exists():
            return []
        return [(e["skill"], e["tokens"]["input"]) for e in map(json.loads, path.read_text().splitlines())]

    def test_register_and_read_children(self):
        cost.register_child("parent", "child-1")
        cost.register_child("parent", "child-2")
        self.assertEqual(cost.read_children("parent"), ["child-1", "child-2"])
        self.assertEqual(cost.read_children("other"), [])

    def test_unsafe_ids_are_rejected(self):
        for session, child in (("../x", "c"), ("p", "a/b"), ("p", ".."), ("p", "")):
            with self.subTest(session=session, child=child):
                with self.assertRaises(ValueError):
                    cost.register_child(session, child)

    def test_a_registered_child_adds_no_stopped_row_and_is_not_counted_twice(self):
        self.transcript("parent.jsonl", ("2026-11-20T09:00:00+00:00", 1),
                        ("2026-11-20T10:00:30+00:00", 2))
        self.transcript("child-1.jsonl", ("2026-11-20T10:01:00+00:00", 10))
        cost.register_child("parent", "child-1")
        cost.register_child("parent", "child-1")
        self.at("2026-11-20T10:00:00+00:00")
        self.run_command(cost.cmd_mark, session="parent", skill="implement-issue",
                         issue=self.ISSUE, project=self.PROJECT)
        self.at("2026-11-20T10:05:00+00:00")
        self.run_command(cost.cmd_record, session="parent", skill="implement-issue",
                         issue=self.ISSUE, project=self.PROJECT, since=None)
        self.assertEqual(self.rows(), [("implement-issue", 12)])

    def test_transcript_paths_include_children_and_their_subagents(self):
        main = self.transcript("parent.jsonl", ("2026-11-20T10:00:00+00:00", 1))
        child = self.transcript("child-1.jsonl", ("2026-11-20T10:01:00+00:00", 10))
        nested = self.transcript("child-1/subagents/agent-a.jsonl", ("2026-11-20T10:02:00+00:00", 100))
        cost.register_child("parent", "child-1")
        cost.register_child("parent", "missing-child")  # never started: no transcript, skipped
        self.assertEqual(sorted(cost.transcript_paths("parent")), sorted([main, child, nested]))

    def test_no_main_transcript_means_none(self):
        self.transcript("child-1.jsonl", ("2026-11-20T10:01:00+00:00", 10))
        cost.register_child("parent", "child-1")
        self.assertEqual(cost.transcript_paths("parent"), [])

    def test_record_prices_a_child_run_into_the_parent_row(self):
        self.transcript("parent.jsonl", ("2026-11-20T09:00:00+00:00", 1),
                        ("2026-11-20T10:00:30+00:00", 2))
        self.transcript("child-1.jsonl", ("2026-11-20T10:01:00+00:00", 10))
        cost.register_child("parent", "child-1")
        self.at("2026-11-20T10:00:00+00:00")
        self.run_command(cost.cmd_mark, session="parent", skill="implement-issue",
                         issue=self.ISSUE, project=self.PROJECT)
        self.at("2026-11-20T10:05:00+00:00")
        self.run_command(cost.cmd_record, session="parent", skill="implement-issue",
                         issue=self.ISSUE, project=self.PROJECT, since=None)
        self.assertEqual(self.rows(), [("implement-issue", 12)])

    def test_a_stopped_run_includes_its_child_runs(self):
        self.transcript("parent.jsonl", ("2026-11-20T10:00:30+00:00", 1),
                        ("2026-11-20T11:00:30+00:00", 1000))
        self.transcript("child-1.jsonl", ("2026-11-20T10:01:00+00:00", 10))
        self.transcript("child-2.jsonl", ("2026-11-20T11:01:00+00:00", 100))
        cost.register_child("parent", "child-1")
        cost.register_child("parent", "child-2")
        for ts in ("2026-11-20T10:00:00+00:00", "2026-11-20T11:00:00+00:00"):
            self.at(ts)
            self.run_command(cost.cmd_mark, session="parent", skill="implement-issue",
                             issue=self.ISSUE, project=self.PROJECT)
        self.at("2026-11-20T11:05:00+00:00")
        self.run_command(cost.cmd_record, session="parent", skill="implement-issue",
                         issue=self.ISSUE, project=self.PROJECT, since=None)
        self.assertEqual(self.rows(), [("implement-issue-stopped", 11), ("implement-issue", 1100)])


class SplitEquallyTests(unittest.TestCase):
    def test_remainder_goes_to_the_first_share(self):
        self.assertEqual(cost.split_equally(10, 3), [4, 3, 3])

    def test_even_split_has_no_remainder(self):
        self.assertEqual(cost.split_equally(9, 3), [3, 3, 3])

    def test_fewer_units_than_shares(self):
        self.assertEqual(cost.split_equally(2, 3), [2, 0, 0])

    def test_one_share_is_the_whole(self):
        self.assertEqual(cost.split_equally(1234, 1), [1234])
        self.assertEqual(cost.split_equally(0.3551, 1, 10_000), [0.3551])

    def test_scaled_shares_add_up_in_units(self):
        shares = cost.split_equally(0.001, 3, 10_000)
        self.assertEqual([round(s * 10_000) for s in shares], [4, 3, 3])


class RecordSplitTests(CliTestCase):
    """`record --issues`: one create-issue run that posted several issues."""

    SINCE = "2026-07-25T00:00:00Z"
    # claude-haiku-4-5 at $1/MTok in, $5/MTok out: 2_000 in + 2 out = $0.00201,
    # stored as $0.002 (4 dp) -> 20 units of 1e-4; EUR (0.5) = €0.001 -> 10 units.
    TRANSCRIPT = [
        record("2026-07-25T10:00:00Z", "claude-haiku-4-5", mid="m1",
               input_tokens=2_000, output_tokens=2),
    ]

    def record_split(self, issues, issue=None):
        path = self.dir / "transcript.jsonl"
        with open(path, "w") as fh:
            for rec in self.TRANSCRIPT:
                fh.write(json.dumps(rec) + "\n")
        with mock.patch.object(cost, "find_transcripts", lambda _session: [path]):
            return self.run_command(
                cost.cmd_record, session="sess1", skill="create-issue", issue=issue,
                issues=issues, project=self.PROJECT, since=self.SINCE,
            )

    def entries(self, key):
        path = cost.ledger_path(self.PROJECT, key)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line]

    def test_writes_one_row_per_issue(self):
        self.record_split("57,58,59")
        for key in ("57", "58", "59"):
            rows = self.entries(key)
            self.assertEqual(len(rows), 1, key)
            self.assertEqual(rows[0]["skill"], "create-issue")
            self.assertEqual(rows[0]["feature"], key)

    def test_token_shares_are_equal_with_the_remainder_on_the_first(self):
        self.record_split("57,58,59")
        toks = [self.entries(k)[0]["tokens"] for k in ("57", "58", "59")]
        self.assertEqual([t["input"] for t in toks], [668, 666, 666])
        self.assertEqual([t["output"] for t in toks], [2, 0, 0])
        for field in cost.TOKEN_FIELDS:
            total = {"input": 2_000, "output": 2}.get(field, 0)
            self.assertEqual(sum(t[field] for t in toks), total, field)

    def test_cost_shares_add_up_to_the_exact_total(self):
        self.record_split("57,58,59")
        rows = [self.entries(k)[0] for k in ("57", "58", "59")]
        eur_units = [round(r["total_cost_eur"] * 10_000) for r in rows]
        usd_units = [round(r["total_cost_usd"] * 10_000) for r in rows]
        self.assertEqual(eur_units, [4, 3, 3])
        self.assertEqual(usd_units, [8, 6, 6])

    def test_prints_one_cost_block_with_the_run_total(self):
        out = self.record_split("57,58,59")
        self.assertEqual(out.count("--- create-issue — cost ---"), 1)
        self.assertEqual(out.count("Cost: €"), 1)
        # The run total, not a share (a share would read 668 or 666 in).
        self.assertIn("Tokens: 2.0k in · 2 out · 0 cached · 2.0k total", out)
        self.assertNotIn("not added to any feature ledger", out)

    def test_invalid_and_duplicate_items_are_ignored(self):
        out = self.record_split("57, x,57,58")
        self.assertIn("ignoring invalid --issues item 'x'", out)
        self.assertEqual(len(self.entries("57")), 1)
        self.assertEqual(len(self.entries("58")), 1)
        # Split in two, not three: the duplicate is not a share.
        self.assertEqual(self.entries("57")[0]["tokens"]["input"], 1_000)
        self.assertEqual(sorted(p.name for p in cost.LEDGER_ROOT.glob("*/*.jsonl")),
                         ["57.jsonl", "58.jsonl"])

    def test_no_valid_issue_writes_no_ledger(self):
        out = self.record_split("x")
        self.assertIn("Cost: €", out)
        self.assertIn("not added to any feature ledger", out)
        self.assertEqual(list(cost.LEDGER_ROOT.glob("*/*.jsonl")), [])

    def test_a_single_issue_in_issues_matches_the_issue_form(self):
        self.record_split(None, issue="57")
        self.record_split("58")
        single, listed = self.entries("57")[0], self.entries("58")[0]
        for row in (single, listed):
            del row["timestamp"], row["feature"]
        self.assertEqual(single, listed)

    def test_cli_parses_issues_and_writes_one_row_each(self):
        path = self.dir / "transcript.jsonl"
        path.write_text(json.dumps(self.TRANSCRIPT[0]) + "\n")
        argv = ["paf-report-cost.py", "record", "--session", "sess1", "--skill", "create-issue",
                "--issues", "57,58", "--project", self.PROJECT, "--since", self.SINCE]
        out = io.StringIO()
        with mock.patch.object(cost, "find_transcripts", lambda _session: [path]), \
                mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
            cost.main()
        self.assertEqual(len(self.entries("57")), 1)
        self.assertEqual(len(self.entries("58")), 1)

    def test_cli_rejects_issue_together_with_issues(self):
        argv = ["paf-report-cost.py", "record", "--session", "s", "--skill", "create-issue",
                "--issue", "57", "--issues", "58"]
        with mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cost.main()

    def test_issues_take_precedence_over_branch(self):
        path = self.dir / "transcript.jsonl"
        path.write_text(json.dumps(self.TRANSCRIPT[0]) + "\n")
        with mock.patch.object(cost, "find_transcripts", lambda _session: [path]):
            self.run_command(
                cost.cmd_record, session="sess1", skill="create-issue", issue=None,
                issues="57,58", branch="feature/9-x", project=self.PROJECT, since=self.SINCE,
            )
        self.assertEqual(sorted(p.name for p in cost.LEDGER_ROOT.glob("*/*.jsonl")),
                         ["57.jsonl", "58.jsonl"])

    def test_empty_issues_writes_no_ledger(self):
        out = self.record_split("")
        self.assertIn("not added to any feature ledger", out)
        self.assertEqual(list(cost.LEDGER_ROOT.glob("*/*.jsonl")), [])

    def test_shares_sum_to_the_total_for_two_seven_and_more_shares_than_units(self):
        for n in (2, 7, 25):
            keys = [str(100 * n + i) for i in range(n)]
            self.record_split(",".join(keys))
            rows = [self.entries(k)[0] for k in keys]
            self.assertEqual(sum(round(r["total_cost_usd"] * 10_000) for r in rows), 20, n)
            self.assertEqual(sum(round(r["total_cost_eur"] * 10_000) for r in rows), 10, n)
            self.assertEqual(sum(r["tokens"]["input"] for r in rows), 2_000, n)
            self.assertTrue(all(r["total_cost_usd"] >= 0 for r in rows), n)

    def test_the_issue_form_still_records_the_whole_run(self):
        self.record_split(None, issue="57")
        row = self.entries("57")[0]
        self.assertEqual(row["tokens"]["input"], 2_000)
        self.assertEqual(row["total_cost_usd"], 0.002)
        self.assertEqual(row["total_cost_eur"], 0.001)


if __name__ == "__main__":
    unittest.main()
