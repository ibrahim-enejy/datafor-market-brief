from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import brief


class FakeDataforClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.balance = 1000.0

    def _charge(self, name: str, cost: float, result: object, **kwargs: object) -> dict:
        self.calls.append((name, dict(kwargs)))
        self.balance -= cost
        return {
            "correlation_id": f"corr_{len(self.calls)}",
            "transaction_id": f"tx_{len(self.calls)}",
            "script_name": name,
            "cost": cost,
            "result": result,
            "balance_after": self.balance,
        }

    def google_serp(self, **kwargs: object) -> dict:
        return self._charge(
            "google_serp",
            5.0,
            {
                "organic": [
                    {
                        "title": "Unresolved Redirect",
                        "link": "https://www.google.com/url?q=blocked",
                        "link_resolved": False,
                    },
                    {
                        "title": "Wallbox Pulsar Plus",
                        "link": "https://example.com/wallbox",
                        "link_resolved": True,
                        "snippet": "Compact home EV charger.",
                    },
                    {
                        "title": "ChargePoint Home Flex",
                        "link": "https://example.com/chargepoint",
                        "link_resolved": True,
                        "snippet": "Wi-Fi enabled Level 2 charger.",
                    },
                ]
            },
            **kwargs,
        )

    def google_keyword_suggestor(self, **kwargs: object) -> dict:
        return self._charge(
            "google_keyword_suggestor",
            5.0,
            {"suggestions": ["ev home charger cost", "best ev home charger 2027"]},
            **kwargs,
        )

    def google_ads_keyword_planner(self, **kwargs: object) -> dict:
        return self._charge(
            "google_ads_keyword_planner",
            5.0,
            {"keywords": [{"keyword": "ev home charger", "avg_monthly_searches": 18100}]},
            **kwargs,
        )

    def url_scraper(self, **kwargs: object) -> dict:
        return self._charge(
            "url_scraper",
            5.0,
            {"pricing_model": "One-time hardware", "target_audience": "EV owners"},
            **kwargs,
        )


class BriefTests(unittest.TestCase):
    def test_resolve_ads_locale_maps_us_en(self) -> None:
        self.assertEqual(brief.resolve_ads_locale("us", "en"), ("2840", "1000"))
        self.assertEqual(brief.resolve_ads_locale("TR", "tr"), ("2792", "1037"))

    def test_resolve_ads_locale_rejects_unknown(self) -> None:
        with self.assertRaises(ValueError):
            brief.resolve_ads_locale("xx", "en")

    def test_extract_organic_skips_unresolved_redirects(self) -> None:
        raw = {
            "organic": [
                {"title": "Skip Me", "link": "https://google.com/url?q=1", "link_resolved": False},
                {"title": "Keep Me", "link": "https://example.com/a", "link_resolved": True},
                {"title": "Implicit OK", "link": "https://example.com/b"},
            ]
        }
        resolved, skipped = brief.extract_organic_results(raw)
        self.assertEqual(skipped, 1)
        self.assertEqual([r["link"] for r in resolved], ["https://example.com/a", "https://example.com/b"])

    def test_run_brief_tracks_credits_and_aligns_locale(self) -> None:
        client = FakeDataforClient()
        result = brief.run_brief(client, "ev home charger", "us", "en", top_n=2)

        self.assertEqual(result["total_cost"], 25.0)
        self.assertEqual(result["balance_after"], 975.0)
        self.assertEqual(result["skipped_unresolved_redirects"], 1)
        self.assertEqual(len(result["scraped_pages"]), 2)

        planner_call = next(params for name, params in client.calls if name == "google_ads_keyword_planner")
        self.assertEqual(planner_call["geo_target_constant"], "2840")
        self.assertEqual(planner_call["language_constant"], "1000")

        md = brief.render_markdown(result)
        self.assertIn("# Market brief: ev home charger", md)
        self.assertIn("Wallbox Pulsar Plus", md)
        self.assertNotIn("Unresolved Redirect", md)

    def test_audit_openapi_defaults_detects_mismatches(self) -> None:
        sample_spec = {
            "info": {"version": "1.1.0"},
            "paths": {
                "/v1/run": {
                    "post": {
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "oneOf": [
                                            {
                                                "title": "google_serp",
                                                "properties": {
                                                    "params": {
                                                        "properties": {
                                                            "country": {"default": "us"},
                                                            "language": {"default": "en"},
                                                        }
                                                    }
                                                },
                                            },
                                            {
                                                "title": "google_keyword_suggestor",
                                                "properties": {
                                                    "params": {
                                                        "properties": {
                                                            "country": {"default": "tr"},
                                                            "language": {"default": "tr"},
                                                        }
                                                    }
                                                },
                                            },
                                            {
                                                "title": "google_ads_keyword_planner",
                                                "properties": {
                                                    "params": {
                                                        "properties": {
                                                            "geo_target_constant": {"default": "2792"},
                                                            "language_constant": {"default": "1037"},
                                                        }
                                                    }
                                                },
                                            },
                                            {
                                                "title": "ev_stations",
                                                "properties": {
                                                    "params": {"properties": {"operator": {"type": "string"}}}
                                                },
                                            },
                                        ]
                                    }
                                }
                            }
                        }
                    }
                },
                "/v1/scripts": {},
            },
        }
        report = brief.audit_openapi_defaults(sample_spec)
        self.assertTrue(report["locale_mismatch_detected"])
        self.assertFalse(report["has_rest_balance_endpoint"])
        self.assertFalse(report["ev_stations_has_operator_enum"])

    def test_slugify_and_output_roundtrip(self) -> None:
        self.assertEqual(brief.slugify("EV Home Charger (US)!"), "ev-home-charger-us")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "brief.json"
            result = brief.run_brief(FakeDataforClient(), "ev home charger", "us", "en", top_n=1)
            p.write_text(json.dumps(result), encoding="utf-8")
            loaded = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual(loaded["total_cost"], 20.0)

    def test_extract_suggestions_reads_nested_layers(self) -> None:
        raw = {
            "layers": [
                {"depth": 1, "suggestions": ["ev home charger", "ev home charger cost"]},
                {"depth": 2, "suggestions": ["ev home charger cost", "ev charger rebate"]},
            ]
        }
        self.assertEqual(
            brief.extract_suggestions(raw),
            ["ev home charger", "ev home charger cost", "ev charger rebate"],
        )

    def test_planner_summary_captures_currency_warning(self) -> None:
        raw = {
            "metadata": {"geo_target_constant": "2840", "currency_code": "TRY"},
            "ideas": [{"text": "evse charger", "avg_monthly_searches": 74000, "competition": "MEDIUM", "low_top_of_page_bid": 38.61, "high_top_of_page_bid": 262.47}],
        }
        rows, meta = brief.extract_planner_summary(raw)
        self.assertEqual(len(rows), 1)
        self.assertEqual(meta["currency_code"], "TRY")
        md = brief.render_markdown(
            {
                "topic": "ev home charger",
                "country": "us",
                "language": "en",
                "google_ads_geo_target_constant": "2840",
                "google_ads_language_constant": "1000",
                "total_cost": 20.0,
                "balance_after": 980.0,
                "skipped_unresolved_redirects": 9,
                "ledger": [],
                "suggestions": ["ev home charger cost"],
                "keyword_planner_currency": "TRY",
                "keyword_planner_rows": rows,
                "scraped_pages": [],
            }
        )
        self.assertIn("Do not display these figures as USD", md)


if __name__ == "__main__":
    unittest.main()
