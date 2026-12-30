#!/usr/bin/env python3
"""Generate a clean, credit-accounted market brief from datafor.dev.

Usage:
  python3 brief.py "ev home charger" --country us --language en --top 2 --out out
  python3 brief.py --audit-defaults
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

OPENAPI_URL = "https://datafor.dev/openapi.json"

GEO_TARGETS: dict[str, str] = {
    "us": "2840",
    "gb": "2826",
    "de": "2276",
    "fr": "2250",
    "ca": "2124",
    "au": "2036",
    "ng": "2566",
    "tr": "2792",
}

LANGUAGE_CONSTANTS: dict[str, str] = {
    "en": "1000",
    "de": "1001",
    "fr": "1002",
    "es": "1003",
    "tr": "1037",
}

EXTRACT_FIELDS = "pricing_model, target_audience, key_differentiator"


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "brief"


def resolve_ads_locale(country: str, language: str) -> tuple[str, str]:
    c = country.lower()
    lang = language.lower()
    if c not in GEO_TARGETS:
        supported = ", ".join(sorted(GEO_TARGETS))
        raise ValueError(f"Unsupported country '{country}' for Google Ads mapping. Supported: {supported}")
    if lang not in LANGUAGE_CONSTANTS:
        supported = ", ".join(sorted(LANGUAGE_CONSTANTS))
        raise ValueError(f"Unsupported language '{language}' for Google Ads mapping. Supported: {supported}")
    return GEO_TARGETS[c], LANGUAGE_CONSTANTS[lang]


def fetch_openapi(url: str = OPENAPI_URL) -> dict[str, Any]:
    """Fetch OpenAPI JSON with urllib and fall back to curl if local SSL certs fail."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "datafor-market-brief/0.1"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError):
        proc = subprocess.run(
            ["curl", "-sSL", "-m", "20", url],
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(proc.stdout)


def audit_openapi_defaults(spec: dict[str, Any]) -> dict[str, Any]:
    """Inspect OpenAPI spec for locale-default mismatches and balance parity gaps."""
    paths = sorted(spec.get("paths", {}).keys())
    run_schema = (
        spec.get("paths", {})
        .get("/v1/run", {})
        .get("post", {})
        .get("requestBody", {})
        .get("content", {})
        .get("application/json", {})
        .get("schema", {})
    )
    scripts = run_schema.get("oneOf", [])
    google_defaults: dict[str, dict[str, Any]] = {}
    ev_has_operator_enum = False

    for entry in scripts:
        name = entry.get("title", "")
        props = entry.get("properties", {}).get("params", {}).get("properties", {})
        if name.startswith("google_"):
            google_defaults[name] = {
                k: v.get("default")
                for k, v in props.items()
                if "default" in v
            }
        if name == "ev_stations":
            ev_has_operator_enum = "enum" in props.get("operator", {})

    country_or_geo_defaults = set()
    for name, defs in google_defaults.items():
        if "country" in defs:
            country_or_geo_defaults.add(f"{name}: country={defs['country']}, language={defs.get('language')}")
        elif "geo_target_constant" in defs:
            country_or_geo_defaults.add(
                f"{name}: geo_target_constant={defs['geo_target_constant']}, "
                f"language_constant={defs.get('language_constant')}"
            )

    return {
        "api_version": spec.get("info", {}).get("version", "unknown"),
        "script_count": len(scripts),
        "paths": paths,
        "has_rest_balance_endpoint": any("balance" in p.lower() for p in paths),
        "google_defaults": google_defaults,
        "locale_mismatch_detected": len(google_defaults) >= 2 and (
            any(d.get("country") == "us" for d in google_defaults.values())
            and any(d.get("country") == "tr" or d.get("geo_target_constant") == "2792" for d in google_defaults.values())
        ),
        "ev_stations_has_operator_enum": ev_has_operator_enum,
        "summary_lines": sorted(country_or_geo_defaults),
    }


def extract_organic_results(serp_result: Any) -> tuple[list[dict[str, str]], int]:
    """Return resolved organic items and count of skipped Google redirect links."""
    candidates: list[dict[str, Any]] = []
    if isinstance(serp_result, dict):
        for key in ("organic", "organic_results", "results", "items"):
            val = serp_result.get(key)
            if isinstance(val, list):
                candidates = val
                break
    elif isinstance(serp_result, list):
        candidates = serp_result

    resolved: list[dict[str, str]] = []
    skipped_redirects = 0
    for item in candidates:
        if not isinstance(item, dict):
            continue
        link = str(item.get("link") or item.get("url") or "").strip()
        if not link:
            continue
        if item.get("link_resolved") is False:
            skipped_redirects += 1
            continue
        resolved.append(
            {
                "title": str(item.get("title") or item.get("site") or link).strip(),
                "link": link,
                "snippet": str(item.get("snippet") or item.get("description") or "").strip(),
            }
        )
    return resolved, skipped_redirects


def extract_suggestions(suggest_result: Any) -> list[str]:
    items: list[Any] = []
    if isinstance(suggest_result, dict):
        layers = suggest_result.get("layers")
        if isinstance(layers, list):
            for layer in layers:
                if isinstance(layer, dict) and isinstance(layer.get("suggestions"), list):
                    items.extend(layer["suggestions"])
        if not items:
            for key in ("suggestions", "keywords", "results", "items"):
                val = suggest_result.get(key)
                if isinstance(val, list):
                    items = val
                    break
    elif isinstance(suggest_result, list):
        items = suggest_result

    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = ""
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            kw = item.get("keyword") or item.get("query") or item.get("suggestion") or item.get("text")
            if kw:
                text = str(kw).strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def extract_planner_summary(planner_result: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[Any] = []
    meta: dict[str, Any] = {}
    if isinstance(planner_result, dict):
        raw_meta = planner_result.get("metadata")
        if isinstance(raw_meta, dict):
            meta = raw_meta
        for key in ("ideas", "keywords", "results", "items", "data"):
            val = planner_result.get(key)
            if isinstance(val, list):
                rows = val
                break
    elif isinstance(planner_result, list):
        rows = planner_result

    cleaned: list[dict[str, Any]] = []
    for row in rows[:10]:
        if isinstance(row, dict):
            cleaned.append(row)
    return cleaned, meta


def run_brief(
    client: Any,
    topic: str,
    country: str,
    language: str,
    top_n: int,
) -> dict[str, Any]:
    geo_id, lang_id = resolve_ads_locale(country, language)
    ledger: list[dict[str, Any]] = []

    def record(step: str, resp: dict[str, Any]) -> Any:
        ledger.append(
            {
                "step": step,
                "script_name": resp.get("script_name", step),
                "cost": resp.get("cost", 0),
                "balance_after": resp.get("balance_after"),
                "correlation_id": resp.get("correlation_id", ""),
            }
        )
        return resp.get("result")

    serp_raw = record(
        "google_serp",
        client.google_serp(query=topic, country=country, language=language, pages=1),
    )
    resolved_links, skipped_redirects = extract_organic_results(serp_raw)

    suggest_raw = record(
        "google_keyword_suggestor",
        client.google_keyword_suggestor(query=topic, country=country, language=language, depth=1),
    )
    suggestions = extract_suggestions(suggest_raw)

    planner_raw = record(
        "google_ads_keyword_planner",
        client.google_ads_keyword_planner(
            keyword=topic,
            geo_target_constant=geo_id,
            language_constant=lang_id,
        ),
    )
    planner_rows, planner_meta = extract_planner_summary(planner_raw)

    scraped_pages: list[dict[str, Any]] = []
    for entry in resolved_links[: max(0, top_n)]:
        url = entry["link"]
        page_raw = record(
            f"url_scraper ({url})",
            client.url_scraper(
                url=url,
                formats="markdown",
                extract_fields=EXTRACT_FIELDS,
                only_main_content=True,
            ),
        )
        scraped_pages.append(
            {
                "title": entry["title"],
                "url": url,
                "snippet": entry["snippet"],
                "data": page_raw,
            }
        )

    total_cost = sum(float(row["cost"] or 0) for row in ledger)
    final_balance = ledger[-1]["balance_after"] if ledger else None

    return {
        "topic": topic,
        "country": country.lower(),
        "language": language.lower(),
        "google_ads_geo_target_constant": geo_id,
        "google_ads_language_constant": lang_id,
        "total_cost": total_cost,
        "balance_after": final_balance,
        "skipped_unresolved_redirects": skipped_redirects,
        "ledger": ledger,
        "top_results": resolved_links[: max(0, top_n)],
        "suggestions": suggestions,
        "keyword_planner_currency": planner_meta.get("currency_code"),
        "keyword_planner_rows": planner_rows,
        "scraped_pages": scraped_pages,
        "raw": {
            "google_serp": serp_raw,
            "google_keyword_suggestor": suggest_raw,
            "google_ads_keyword_planner": planner_raw,
        },
    }


def render_markdown(brief: dict[str, Any]) -> str:
    lines = [
        f"# Market brief: {brief['topic']}",
        "",
        f"- **Locale:** `{brief['country']}` / `{brief['language']}` "
        f"(Google Ads geo `{brief['google_ads_geo_target_constant']}`, "
        f"language `{brief['google_ads_language_constant']}`)",
        f"- **Total credits charged:** `{brief['total_cost']}`",
        f"- **Balance after run:** `{brief['balance_after']}`",
        f"- **Unresolved Google redirects skipped:** `{brief['skipped_unresolved_redirects']}`",
        "",
        "## Credit ledger",
        "",
        "| Step | Cost | Balance after | Correlation ID |",
        "| :--- | ---: | ---: | :--- |",
    ]
    for row in brief["ledger"]:
        lines.append(
            f"| {row['step']} | {row['cost']} | {row['balance_after']} | `{row['correlation_id']}` |"
        )

    lines.extend(["", "## Related keyword suggestions", ""])
    if brief["suggestions"]:
        for s in brief["suggestions"][:15]:
            lines.append(f"- {s}")
    else:
        lines.append("- No suggestions parsed from payload (inspect raw JSON).")

    lines.extend(["", "## Keyword Planner snapshot", ""])
    currency = brief.get("keyword_planner_currency")
    if currency:
        lines.append(f"- **Bid currency returned by API:** `{currency}`")
        if brief.get("country") != "tr" and currency == "TRY":
            lines.append(
                f"  - *Note:* Requested `geo_target_constant={brief['google_ads_geo_target_constant']}` "
                f"(`{brief['country']}`), but bids returned in `TRY` (account billing currency). "
                "Do not display these figures as USD."
            )
        lines.append("")
    if brief["keyword_planner_rows"]:
        bid_hdr = f" ({currency})" if currency else ""
        lines.append(f"| Keyword | Avg monthly searches | Competition | Low bid{bid_hdr} | High bid{bid_hdr} |")
        lines.append("| :--- | ---: | :--- | ---: | ---: |")
        for row in brief["keyword_planner_rows"]:
            kw = row.get("text") or row.get("keyword") or ""
            vol = row.get("avg_monthly_searches", "")
            comp = row.get("competition", "")
            low_b = row.get("low_top_of_page_bid", "")
            high_b = row.get("high_top_of_page_bid", "")
            lines.append(f"| {kw} | {vol} | {comp} | {low_b} | {high_b} |")
    else:
        lines.append("No structured keyword rows parsed (inspect `raw.google_ads_keyword_planner` in JSON).")

    lines.extend(["", "## Extracted top pages", ""])
    if brief["scraped_pages"]:
        for page in brief["scraped_pages"]:
            lines.append(f"### [{page['title']}]({page['url']})")
            if page["snippet"]:
                lines.append(page["snippet"])
            lines.append("")
            data = page["data"]
            if isinstance(data, dict) and ("json" in data or "markdown" in data):
                meta = data.get("metadata") or {}
                ext = meta.get("extraction") or {}
                if ext:
                    lines.append(
                        f"- **Extraction meta:** model `{ext.get('model')}`, "
                        f"input `{ext.get('input_tokens')}` tokens, output `{ext.get('output_tokens')}` tokens, "
                        f"duration `{meta.get('duration_ms')}ms`"
                    )
                if "json" in data:
                    lines.append("")
                    lines.append("```json")
                    lines.append(json.dumps(data["json"], indent=2))
                    lines.append("```")
                md_excerpt = str(data.get("markdown") or "").strip()
                if md_excerpt:
                    lines.append("")
                    lines.append("Markdown excerpt:")
                    lines.append("")
                    lines.append("> " + md_excerpt[:380].replace("\n", "\n> "))
            else:
                lines.append("```json")
                lines.append(json.dumps(data, indent=2)[:2500])
                lines.append("```")
            lines.append("")
    else:
        lines.append("No resolved organic pages were scraped.")

    return "\n".join(lines).strip() + "\n"


def print_audit_report(report: dict[str, Any]) -> None:
    print(f"datafor.dev OpenAPI v{report['api_version']} ({report['script_count']} scripts)")
    print(f"REST paths: {', '.join(report['paths'])}")
    print("\nGoogle tool defaults:")
    for line in report["summary_lines"]:
        print(f"  - {line}")
    print("\nDX findings:")
    print(
        f"  - Locale default mismatch across Google tools: "
        f"{'YES' if report['locale_mismatch_detected'] else 'NO'}"
    )
    print(
        f"  - REST balance endpoint present (parity with MCP get_balance): "
        f"{'YES' if report['has_rest_balance_endpoint'] else 'NO'}"
    )
    print(
        f"  - ev_stations operator enum published in OpenAPI: "
        f"{'YES' if report['ev_stations_has_operator_enum'] else 'NO'}"
    )


def print_ledger(brief: dict[str, Any]) -> None:
    print(f"\nTopic: {brief['topic']} ({brief['country']}/{brief['language']})")
    print(f"Skipped unresolved Google redirects: {brief['skipped_unresolved_redirects']}")
    print("\nStep | Cost | Balance after | Correlation ID")
    print("-" * 72)
    for row in brief["ledger"]:
        print(f"{row['step']} | {row['cost']} | {row['balance_after']} | {row['correlation_id']}")
    print("-" * 72)
    print(f"Total charged: {brief['total_cost']} credits | Balance after: {brief['balance_after']}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a credit-accounted market brief with datafor.dev (or audit OpenAPI defaults)."
    )
    parser.add_argument("topic", nargs="?", help='Search topic, e.g. "ev home charger"')
    parser.add_argument("--country", default="us", help="ISO-2 country code (default: us)")
    parser.add_argument("--language", default="en", help="ISO-2 language code (default: en)")
    parser.add_argument("--top", type=int, default=2, help="Number of resolved organic URLs to scrape (default: 2)")
    parser.add_argument("--out", default="out", help="Output directory (default: out)")
    parser.add_argument(
        "--audit-defaults",
        action="store_true",
        help="Zero-credit mode: inspect https://datafor.dev/openapi.json for DX parity gaps.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.audit_defaults:
        spec = fetch_openapi()
        report = audit_openapi_defaults(spec)
        print_audit_report(report)
        return 0

    if not args.topic:
        print("Error: provide a topic or pass --audit-defaults.", file=sys.stderr)
        return 2

    if not os.environ.get("DATAFOR_API_KEY"):
        print(
            "Error: DATAFOR_API_KEY is not set.\n"
            "1. Sign up free (1,000 credits, no card): https://app.datafor.dev/signup\n"
            "2. Create a key: https://app.datafor.dev/api-keys\n"
            "3. Run: export DATAFOR_API_KEY=sk_...",
            file=sys.stderr,
        )
        return 1

    try:
        from datafor import Datafor
    except ImportError:
        print("Error: official SDK not installed. Run: pip install datafor", file=sys.stderr)
        return 1

    with Datafor() as client:
        brief = run_brief(client, args.topic, args.country, args.language, args.top)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(args.topic)
    json_path = out_dir / f"{slug}.json"
    md_path = out_dir / f"{slug}.md"
    json_path.write_text(json.dumps(brief, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(brief), encoding="utf-8")

    print_ledger(brief)
    print(f"\nSaved:\n  - {md_path}\n  - {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
