# datafor-market-brief

Turn any search topic into a clean, credit-accounted market brief (Markdown + JSON) in one command using the official [`datafor`](https://github.com/Datafor-dev/datafor-sdk) Python SDK (`v0.5.1`).

## Quick start (3 commands)

```bash
pip install datafor
export DATAFOR_API_KEY=sk_your_key_here
python3 brief.py "ev home charger" --country us --language en --top 2
```

On macOS Python installs lacking bundled root certificates, prefix with `SSL_CERT_FILE=/etc/ssl/cert.pem`.

Get a free API key (1,000 free credits, no credit card) at [app.datafor.dev/signup](https://app.datafor.dev/signup) and [app.datafor.dev/api-keys](https://app.datafor.dev/api-keys).

## Zero-credit OpenAPI defaults audit

Run this without an API key to inspect the live `https://datafor.dev/openapi.json` contract for DX parity gaps:

```bash
python3 brief.py --audit-defaults
```

## Verified live run (`"ev home charger"`, `us`/`en`, 20 credits)

Executed live against `https://api.datafor.dev` on 2026-12-30 (duration ~27s, 20 credits charged, 980 remaining out of 1,000 free credits):

| Step | Cost | Balance after | Correlation ID |
| :--- | ---: | ---: | :--- |
| `google_serp` | 5 | 995 | `ce2750c1-01b1-42b7-a22f-cabef82197d1` |
| `google_keyword_suggestor` | 5 | 990 | `14c56655-4058-4051-847a-f9c582ea9d70` |
| `google_ads_keyword_planner` | 5 | 985 | `71b23416-6a3d-4606-85bd-e6246c487503` |
| `url_scraper` (`https://afdc.energy.gov/fuels/electricity-charging-home`) | 5 | 980 | `cffd1ca2-eea9-42e4-b00d-d2a7809308f3` |

- `google_serp` returned 10 organic results; **9 had `link_resolved: false`** (`/goto?url=...` redirects) and were skipped automatically before calling `url_scraper`.
- `google_keyword_suggestor` returned 10 US autocomplete suggestions under `layers[0].suggestions` (for example `ev home charger installation cost`, `ev home charger rebate`, `ev home charger tax credit 2026`).
- `google_ads_keyword_planner` returned 1,000 keyword ideas (`evse charger` at 74,000 avg monthly searches, `tesla home charger` at 27,100, `level 2 ev charging station` at 27,100, `install electric car charger` at 18,100).

## What I ran into while building this cold

1. **Silent locale default mismatch across Google tools (OpenAPI v1.1.0):** `google_serp` defaults to `country="us", language="en"`, while `google_keyword_suggestor` defaults to `country="tr", language="tr"`, and `google_ads_keyword_planner` defaults to `geo_target_constant="2792"` (Turkey) and `language_constant="1037"` (Turkish). Chaining them without overriding every parameter silently mixes US rankings with Turkish keyword demand.
2. **Keyword Planner bids return in `TRY` even for US queries:** Passing `geo_target_constant="2840"` (United States) and `language_constant="1000"` (English) returned `currency_code: "TRY"` (`evse charger` high bid `262.47`). Any script that forgets to check `metadata.currency_code` displays Turkish Lira bids as US dollars.
3. **Only 1 of 10 `google_serp` links resolved:** On a live US query for `ev home charger`, 9 of 10 organic items came back with `link_resolved: false`. Without defensive filtering, an agent wastes credits trying to scrape Google redirect links.
4. **Missing REST `balance()` parity & `ev_stations` enum:** The MCP server has a free `get_balance` tool, while REST OpenAPI lists only `/v1/run`, `/v1/runs/{correlationId}`, `/v1/scripts`, and `/v1/scripts/{name}`. Meanwhile `ev_stations.operator` is an undocumented string with no enum or discovery endpoint.
5. **macOS Python TLS friction:** `datafor-0.5.1` uses stdlib `urllib` with no `certifi` fallback, causing `APIConnectionError` on stock macOS Python 3.14 unless `SSL_CERT_FILE=/etc/ssl/cert.pem` is set.

## Run unit tests

```bash
python3 -m unittest discover -s tests -v
```
