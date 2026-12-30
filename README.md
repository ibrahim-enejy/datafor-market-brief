# datafor-market-brief

When you chain web-data endpoints inside a script, three quiet bugs eat credits before you notice. Search results return redirect links, keyword tools default to different countries, and bid figures arrive in unexpected billing currencies.

`brief.py` fixes all three traps in one command. It chains four `datafor.dev` endpoints through the official [`datafor`](https://github.com/Datafor-dev/datafor-sdk) Python SDK (`v0.5.1`), skips unresolved redirects before scraping, aligns Google Ads locales explicitly, and writes an auditable credit ledger to Markdown and JSON.

## How do you run a brief?

You need Python 3.11 or newer and a free API key (1,000 credits, no credit card) from [app.datafor.dev/signup](https://app.datafor.dev/signup). Generate the key under [app.datafor.dev/api-keys](https://app.datafor.dev/api-keys), install the SDK, and run one command:

```bash
pip install datafor
export DATAFOR_API_KEY=sk_your_key_here
python3 brief.py "ev home charger" --country us --language en --top 2
```

If stock macOS Python complains about missing TLS certificates, prefix the command with `SSL_CERT_FILE=/etc/ssl/cert.pem`.

When the script finishes, it saves `out/<slug>.md` and `out/<slug>.json`. Every step records its credit cost, remaining balance, and correlation ID so you can trace every charge back to the API.

## How do you audit the OpenAPI spec with zero credits?

You can inspect the live `datafor.dev` OpenAPI contract without creating an account or spending credits. Run `--audit-defaults`:

```bash
python3 brief.py --audit-defaults
```

That command fetches `https://datafor.dev/openapi.json` and checks three developer-experience traps: mismatched locale defaults across Google tools, missing REST balance parity, and undocumented `ev_stations` operator enums.

## What did one live run return?

I ran `brief.py "ev home charger" --country us --language en --top 2` live against `https://api.datafor.dev` on 30 December 2026. The table below records what each step charged out of 1,000 free credits and which ID identifies that run.

| Step | Cost | Balance after | Correlation ID |
| :--- | ---: | ---: | :--- |
| `google_serp` | 5 | 995 | `ce2750c1-01b1-42b7-a22f-cabef82197d1` |
| `google_keyword_suggestor` | 5 | 990 | `14c56655-4058-4051-847a-f9c582ea9d70` |
| `google_ads_keyword_planner` | 5 | 985 | `71b23416-6a3d-4606-85bd-e6246c487503` |
| `url_scraper` (`https://afdc.energy.gov/fuels/electricity-charging-home`) | 5 | 980 | `cffd1ca2-eea9-42e4-b00d-d2a7809308f3` |

Look at the fourth row in the table above. Although I asked for `--top 2` pages, `url_scraper` ran only once because the first step returned just one resolved URL. The entire run finished in about 27 seconds and cost 20 credits, leaving 980 free credits in the account.

Those three upstream steps returned rich data:

- `google_serp` returned 10 organic results for the United States, and 9 came back marked with `link_resolved: false`. `brief.py` skipped those 9 Google redirect links automatically so `url_scraper` never wasted credits on them.
- `google_keyword_suggestor` returned 10 autocomplete ideas under `layers[0].suggestions`, including `ev home charger installation cost`, `ev home charger rebate`, and `ev home charger tax credit 2026`.
- `google_ads_keyword_planner` returned 1,000 keyword ideas, led by `evse charger` at 74,000 average monthly searches and `tesla home charger` at 27,100.

## What broke when I built this cold?

Running the SDK from scratch surfaced five concrete friction points worth fixing in the product or quickstart docs.

### The three Google tools default to different countries

In OpenAPI `v1.1.0`, `google_serp` defaults to `country="us"` and `language="en"`. Next to it, `google_keyword_suggestor` defaults to `country="tr"` and `language="tr"`, while `google_ads_keyword_planner` defaults to `geo_target_constant="2792"` and `language_constant="1037"`. Those numeric codes point to Turkey and Turkish. If you chain all three tools without overriding every parameter, your script silently mixes US rankings with Turkish keyword demand.

### `google_ads_keyword_planner` returns TRY bids for US queries

Even when you explicitly pass `geo_target_constant="2840"` (United States) and `language_constant="1000"` (English), the response arrives with `metadata.currency_code` set to `"TRY"`. On this live run, `evse charger` returned a high bid of `262.47` in Turkish Lira. Any dashboard that skips `currency_code` displays Lira bids as US dollars.

### Nine of ten search links came back unresolved

On the live US query for `ev home charger`, `google_serp` resolved only 1 of 10 organic URLs; the other 9 pointed at `/goto?url=...` redirects with `link_resolved: false`. The SDK docstring warns against scraping those redirects, and the quickstart guide should highlight that pattern earlier with a filter example.

### The REST API has no free balance endpoint

The MCP server gives agents a free tool called `get_balance`. The REST OpenAPI spec lists only `/v1/run`, `/v1/runs/{correlationId}`, `/v1/scripts`, and `/v1/scripts/{name}`, so standalone scripts cannot check remaining credits before starting a batch job. Meanwhile, `ev_stations.operator` accepts an open string with no enum or discovery list in the schema, forcing callers to hit an error response to discover valid operators.

### Stock macOS Python fails TLS checks without a cert bundle

`datafor-0.5.1` relies on Python's standard `urllib` library with no `certifi` fallback. On stock macOS Python 3.14, every call raises `APIConnectionError` unless you export `SSL_CERT_FILE=/etc/ssl/cert.pem`. Bundling `certifi` or documenting that one-line fix saves new macOS developers from stalling on their first request.

## How do you run the tests?

The test suite mocks every API call, verifies redirect filtering, checks ISO-2 locale mapping, confirms nested suggestion parsing, and checks the OpenAPI audit report. Run it locally with zero credits:

```bash
python3 -m unittest discover -s tests -v
```
