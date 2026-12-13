# Entry schema (`data/<platform>.json`)

```json
{
  "platform": "demo",
  "entries": [
    {
      "domain": "telemetry.example.com",
      "match": "exact",
      "platform": "demo",
      "category": "telemetry",
      "breakage": "unknown",
      "status": "proposed",
      "first_seen": "2026-01-01",
      "last_confirmed": "2026-01-02",
      "notes": "free text; no personal data",
      "evidence": [
        {"type": "contributor-report", "reporter": "github-handle", "date": "2026-01-01",
         "app": "Demo Driver 1.0", "os": "Android 15", "method": "query log while online", "reproduced": false}
      ]
    }
  ]
}
```

## Entry fields

| Field | Values |
|---|---|
| `domain` | a lowercase domain, or a regex when `match` is `regex` |
| `match` | `exact` (default) or `regex` |
| `platform` | the file's own name (`uber`, `lyft`, `doordash`, `instacart`, `grubhub`, `amazon-flex`, `walmart-spark`, `shipt`, …) |
| `category` | `telemetry`, `analytics`, `ads`, `crash-reporting`, `attribution`, `unknown` |
| `breakage` | `safe-to-block-tested`, `unknown` or `breaks:<what>` |
| `status` | `proposed`, `corroborated`, `verified`, `listed`, `delisted` (with `delisted_reason`) |
| `listed_by`, `listed_on` | the maintainer (`MAINTAINER` in `tools/gigl.py`; currently `operator`) and the date, required for `listed` |
| `first_seen`, `last_confirmed` | dates, `YYYY-MM-DD` |

## Evidence types

| Type | Required fields |
|---|---|
| `own-observation` | `maintainer: true` and `reporter` equal to the maintainer when the maintainer saw it (`attestation: true` for a signed-off statement of long-running blocking), plus `app` and `method` |
| `contributor-report` | `reporter`, `app` and `method`; `reproduced: true` when it re-checks someone else's report |
| `public-source` | `url` (https) and `license` |
| `dns-record` | written by `gigl.py record-dns`: `records` (public addresses only), `cname`, and `note` (`resolves` or `blocked-by-local-resolver`) |
