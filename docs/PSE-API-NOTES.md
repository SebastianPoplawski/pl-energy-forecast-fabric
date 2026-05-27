# PSE API — characterisation notes

Reference for `pl-energy-forecast-fabric`. Written before any client code so we
don't get surprised mid-implementation.

**Status legend**: ✅ confirmed by probe · ❓ unconfirmed, needs curl probe · 🚩
known gotcha.

---

## 1. Base URL and auth

- **Host**: `https://api.raporty.pse.pl/api/` ✅
- **Legacy host**: `https://v1.api.raporty.pse.pl/api/` — still alive, used by older
  Node-RED community examples. Stick with the unversioned host unless we discover
  it 410s.
- **`v2.api.raporty.pse.pl`** — exists but its role isn't documented. Ignore until
  we have a reason not to.
- **Authentication**: none. Public read. No API key, no header. ✅
- **HTTPS**: required. HTTP redirects to HTTPS.

## 2. Endpoint inventory

| Endpoint | Content | Use in this project |
|---|---|---|
| `/api/rce-pln` | RCE day-ahead clearing prices, 15-min, PLN/MWh | ✅ primary target (label) |
| `/api/kse-load` | KSE realized + forecast demand, 15-min, MW | ✅ predictor feature (use `load_fcst` only, never `load_actual` for target day) |
| `/api/zapotrzebowanie-mocy-kse` | KSE realized demand (older endpoint) | ❌ superseded by `/api/kse-load`, ignore |
| `/api/pdgsz` | Peak-hour flag + usage recommendation | possibly useful, defer to W2 |
| `/api/price-fcst` | PSE's own price forecast | ❌ avoid — would mean predicting PSE's prediction |
| `/api/csdac-pln` | EU day-ahead coupled clearing prices | 📝 note for W2/W3 feature exploration |
| `/api/pk5l-wp` | 1/3/5 year horizon plan | ❌ wrong horizon |

**`/api/kse-load` schema** (same envelope as `/api/rce-pln`):

| Field | Type | Notes |
|---|---|---|
| `dtime`, `dtime_utc` | string | Warsaw local + UTC, end-of-interval |
| `period`, `period_utc` | string | Human-readable interval |
| `load_actual` | number | Realized demand. **Leakage if used for target day.** Ingest to Bronze only; never project to Silver as a feature for predicting that day. |
| `load_fcst` | number | Day-ahead forecast demand. The actual feature we want. |
| `publication_ts`, `publication_ts_utc` | string | When this row was published. Enforces `availability_ts < t`. |
| `business_date` | string | YYYY-MM-DD, Warsaw local. Partition key. |

W1 scope: ingest both `/api/rce-pln` and `/api/kse-load` to Bronze. Defer
`/api/pdgsz` to W2.

## 3. `/api/rce-pln` — response envelope ✅

```json
{
  "value": [ /* array of records, ordered ascending by dtime_utc */ ],
  "nextLink": "https://api.raporty.pse.pl/api/rce-pln?$after=<base64-opaque>"
}
```

- OData-flavoured but **not standard OData**: pagination uses a custom
  `$after=<opaque cursor>` token, not `$skip`/`$top`.
- Default ordering is oldest-first.
- Default page size: unknown, observed ~100 records on a bare request.

## 4. `/api/rce-pln` — record schema ✅

| Field | Type | Example | Notes |
|---|---|---|---|
| `dtime` | string | `"2024-06-14 00:15:00"` | Warsaw local, **end-of-interval**, no TZ marker |
| `period` | string | `"00:00 - 00:15"` | Warsaw local interval, human-readable |
| `rce_pln` | float | `876.10000` | PLN/MWh, 5 dp observed |
| `dtime_utc` | string | `"2024-06-13 22:15:00"` | UTC, end-of-interval, no `Z` suffix |
| `period_utc` | string | `"22:00 - 22:15"` | UTC interval |
| `business_date` | string | `"2024-06-14"` | YYYY-MM-DD, Warsaw local — **partition key** |
| `publication_ts` | string | `"2024-06-13 17:05:05"` | When PSE published this row, Warsaw local |
| `publication_ts_utc` | string | `"2024-06-13 15:05:05.000000"` | Same in UTC, sub-second precision |

🚩 **Time strings lack TZ markers.** Always attach the zone explicitly when
parsing: `dtime` → `Europe/Warsaw`, `dtime_utc` → UTC. Don't let pandas guess.

🚩 **`dtime` is end-of-interval, not start.** The 00:00–00:15 quarter has
`dtime="2024-06-14 00:15:00"`. Match this to whatever convention Silver/Gold use,
and document it.

🚩 **Precision drift on `publication_ts`.** Older rows have second-level
precision (`17:05:05`), recent rows have microsecond (`15:05:05.000000`). Parser
must handle both. Don't rely on string length.

🚩 **Records cross business_date boundaries within a single response page.** A
bare request returned rows for both `2024-06-14` and `2024-06-15`. Without an
explicit filter, you can't trust that "this page = one day."

## 5. DST handling 🚩

Polish electricity day = Warsaw local calendar day. PSE's `business_date`
follows this convention, which means DST transitions break the
"96 records per day" invariant.

- **Spring-forward** (last Sunday of March): 23 hours = **92 records**. The hour
  02:00–03:00 doesn't exist locally.
- **Fall-back** (last Sunday of October): 25 hours = **100 records**. The hour
  02:00–03:00 occurs twice locally; `dtime` will have duplicates while
  `dtime_utc` remains monotonic.

**Rule**: never validate "is this day complete?" by counting to 96. Validate by:

1. Comparing `min(dtime_utc)` and `max(dtime_utc)` against the expected UTC
   window for that `business_date`.
2. Checking `dtime_utc` is strictly monotonic and has no gaps > 15 min.

All downstream Silver work should key off `dtime_utc`. Treat `dtime` and
`period` as presentation fields.

## 6. Publication schedule

Day-ahead RCE is published "shortly after 14:00 Warsaw local" by convention.
One observed row had `business_date=2024-06-14` with
`publication_ts=2024-06-13 17:05:05` — ~3h after the conventional time.

Publication time empirically varies. Log `publication_ts_utc` on every
ingestion. Review the distribution after 2 weeks of data; adjust the schedule
if late publishes are common.

Operational note: the 13:35 UTC trigger leaves 35 min buffer in winter
(14:35 local) and 1h35 in summer (15:35 local) after the conventional 14:00
publication. Idempotent overwrite by date means a late publish lands correctly
on the next day's run regardless.

## 7. Filter syntax — UNCONFIRMED ❓

Based on Node-RED community examples and OData conventions, the expected pattern
is:

```
GET /api/rce-pln?$filter=business_date eq '2026-05-26'
```

URL-encoded properly:
```
GET /api/rce-pln?%24filter=business_date%20eq%20%272026-05-26%27
```

Tests we have not run yet:
1. Does `$filter=business_date eq 'YYYY-MM-DD'` actually filter?
2. Does `business_date ge '...' and business_date le '...'` work for ranges?
3. Does `dtime_utc ge '2026-05-26T00:00:00'` (UTC instant filter) work?
4. Does `$top` or `$first` cap result size?
5. What's the error response shape when the filter is malformed?
6. What's the response when filtering for a future date (empty `value` array, or 404)?

## 8. Rate limiting and resilience — UNCONFIRMED ❓

- No documented limit (community sources say "no key required, watch out for
  bursts").
- Test: burst of 10 sequential `curl` requests, count any 429s.
- Until proven otherwise, assume:
  - Per-day batch of 3 days × 2 endpoints = 6 requests. Negligible load.
  - Retry policy: 3 attempts, exponential backoff (1s, 2s, 4s) with jitter, on
    HTTP 5xx and connection errors. Don't retry 4xx.

## 9. Curl probes for Sebastian

Run these from your local terminal (not from the function — we're
characterizing, not depending). Use `jq` for sanity.

```bash
BASE="https://api.raporty.pse.pl/api/rce-pln"
TODAY=$(date -u +%Y-%m-%d)
YESTERDAY=$(date -u -v -1d +%Y-%m-%d 2>/dev/null || date -u -d 'yesterday' +%Y-%m-%d)

# 1. Bare endpoint: how many records, what date range?
curl -s "$BASE" | jq '{count: (.value | length), dates: [.value[].business_date] | unique, has_next: (.nextLink != null)}'

# 2. Filter by single business_date — does it work?
curl -s --get "$BASE" --data-urlencode "\$filter=business_date eq '$YESTERDAY'" \
  | jq '{count: (.value | length), dates: [.value[].business_date] | unique}'
# Expected: count=96 (or 92/100 if DST day), dates=["YYYY-MM-DD"] single value.
# If count>96 or multiple dates → filter is being ignored. Stop and tell me.

# 3. Range filter
curl -s --get "$BASE" \
  --data-urlencode "\$filter=business_date ge '$YESTERDAY' and business_date le '$TODAY'" \
  | jq '[.value[].business_date] | unique'

# 4. Limit (probe both $top and $first; OData standard is $top)
curl -s --get "$BASE" --data-urlencode "\$top=5" | jq '.value | length'
curl -s --get "$BASE" --data-urlencode "\$first=5" | jq '.value | length'

# 5. Future date — what error or shape?
curl -s --get "$BASE" --data-urlencode "\$filter=business_date eq '2030-01-01'" | jq

# 6. Malformed filter — what error?
curl -s --get "$BASE" --data-urlencode "\$filter=garbage" -o /tmp/pse_err.json -w "%{http_code}\n"
cat /tmp/pse_err.json | jq

# 7. Rate limit probe (10 quick requests, look for 429)
for i in {1..10}; do
  curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" \
    --get "$BASE" --data-urlencode "\$filter=business_date eq '$YESTERDAY'"
done

# 8. Endpoint listing — open in browser, screenshot the list of endpoints
open "https://api.raporty.pse.pl/" 2>/dev/null || xdg-open "https://api.raporty.pse.pl/"
```

When done, paste the **count + dates + has_next** from probes 1-3, the http
codes from probe 7, and the load-forecast endpoint name from probe 8 into the
W1 chat. Then we write `pse_client.py` against confirmed behaviour.

## 10. Open decisions

- [x] Host: `api.raporty.pse.pl` (unversioned). Confirmed working.
- [x] Filter syntax for `business_date`: `$filter=business_date eq 'YYYY-MM-DD'`. Confirmed.
- [x] Pagination: `$first=N` (not `$top`), `nextLink` with `$after` cursor.
      Default page size 100. Confirmed.
- [x] Day-ahead load forecast endpoint: `/api/kse-load`. Use `load_fcst` field.
- [ ] Decide whether to add `/api/pdgsz` (peak hours) to W1 or defer. Current
      plan: defer to W2.
- [ ] Decide whether 13:35 UTC is good enough or if we need a second evening
      pass for late-publish corrections. Revisit after 2 weeks of production
      data.
