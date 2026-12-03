#!/usr/bin/env python3
"""Pull the Countdown to Christmas 2026 campaign and write data.json.

Delivery (spend, impressions, clicks, checkouts) comes from the STS Meta account. Purchases and
revenue come from Hyros (last click, ad set level), not Meta's pixel.

FB_TOKEN and HYROS_API_KEY come from the environment only. Stdlib only. data.json holds ad set names, ids,
schedule, budget and counts: nothing personal.
"""
import json, os, sys, time, datetime as dt, urllib.request, urllib.parse, urllib.error
from zoneinfo import ZoneInfo

CAMPAIGN = "120257432978580602"
GRAPH = "https://graph.facebook.com/v21.0"
HYROS = "https://api.hyros.com/v1/api/v1.0/attribution"
LAUNCH = dt.date(2026, 12, 1)  # first day Hyros is asked about (ad sets start 12-02)
FB, HK = os.environ.get("FB_TOKEN", "").strip(), os.environ.get("HYROS_API_KEY", "").strip()
if not FB or not HK:
    sys.exit("FB_TOKEN and HYROS_API_KEY must be set")

# Ad sets 08-12 are unpublished drafts in Ads Manager; the API cannot see drafts, so their
# planned schedule comes from the launch log (2026-12-02). Live data replaces a row once published.
DRAFTS = [
    ("120257433040080602", "12-14-26 | Christmas 2026 | 08 Raising Pastured Meat Chickens", "2026-12-14T05:19:00-08:00", "2026-12-20T23:59:00-08:00"),
    ("120257433040710602", "12-16-26 | Christmas 2026 | 09 Everyday Bread Baking", "2026-12-16T05:19:00-08:00", "2026-12-22T23:59:00-08:00"),
    ("120257433040780602", "12-18-26 | Christmas 2026 | 10 Vegetable Fermentation", "2026-12-18T05:19:00-08:00", "2026-12-24T23:59:00-08:00"),
    ("120257433040980602", "12-21-26 | Christmas 2026 | 11 Bulk Pantry", "2026-12-21T05:19:00-08:00", "2026-12-27T23:59:00-08:00"),
    ("120257433041150602", "12-23-26 | Christmas 2026 | 12 Survival Gardening", "2026-12-23T05:19:00-08:00", "2026-12-29T23:59:00-08:00"),
]


def get(url, headers=None, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read()[:300]
            if i == tries - 1 or e.code in (400, 401, 403):
                sys.exit(f"HTTP {e.code} from {url.split('?')[0]}: {body!r}")
        except Exception as e:
            if i == tries - 1:
                sys.exit(f"{type(e).__name__} from {url.split('?')[0]}: {e}")
        time.sleep(3 * (i + 1))


def graph(path, **p):
    p["access_token"] = FB
    out, url = [], f"{GRAPH}/{path}?" + urllib.parse.urlencode(p)
    while url:
        r = get(url)
        out += r.get("data", [])
        url = r.get("paging", {}).get("next")
    return out


def hyros(ids, start, end):
    """Hyros last-click sales and revenue per ad set for start..end (dates in the account's Pacific time)."""
    out = {}
    for i in range(0, len(ids), 20):
        q = urllib.parse.urlencode({"startDate": start, "endDate": end, "attributionModel": "last_click",
                                    "level": "facebook_adset", "fields": "sales,revenue", "ids": ",".join(ids[i:i + 20])})
        for r in get(f"{HYROS}?{q}", {"API-Key": HK, "Accept": "application/json"}).get("result", []):
            out[str(r["id"])] = (int(float(r.get("sales") or 0)), float(r.get("revenue") or 0))
    return out


def act(row, key, kind):
    for a in row.get(key, []) or []:
        if a.get("action_type") == kind:
            return float(a.get("value") or 0)
    return 0.0


def ts(v):  # 2026-12-02T05:19:00-0800 -> 2026-12-02T05:19:00-08:00
    return v[:-2] + ":" + v[-2:] if v and v[-5] in "+-" and ":" not in v[-5:] else v


sets = graph(f"{CAMPAIGN}/adsets", fields="id,name,effective_status,start_time,end_time,lifetime_budget", limit=100)
ins = {r["adset_id"]: r for r in graph(
    f"{CAMPAIGN}/insights", level="adset", date_preset="maximum", limit=100,
    fields="adset_id,spend,impressions,reach,actions,action_values")}

rows = []
for s in sets:
    r = ins.get(s["id"], {})
    rows.append({
        "id": s["id"], "name": s["name"], "effective_status": s.get("effective_status"),
        "start_time": ts(s.get("start_time")), "end_time": ts(s.get("end_time")),
        "lifetime_budget": int(s.get("lifetime_budget") or 0) / 100,  # API gives cents
        "amount_spent": float(r.get("spend") or 0), "impressions": int(r.get("impressions") or 0),
        "reach": int(r.get("reach") or 0),
        "link_click": act(r, "actions", "link_click"),
        "landing_page_view": act(r, "actions", "landing_page_view"),
        "omni_initiated_checkout": act(r, "actions", "omni_initiated_checkout"),
        "omni_purchase": act(r, "actions", "omni_purchase"),
        "omni_purchase_values": act(r, "action_values", "omni_purchase"),
    })
live = {r["id"] for r in rows}
for i, n, st, en in DRAFTS:
    if i not in live:
        rows.append({"id": i, "name": n, "effective_status": "DRAFT", "start_time": st, "end_time": en,
                     "lifetime_budget": 400.0, "amount_spent": 0, "impressions": 0, "reach": 0, "link_click": 0,
                     "landing_page_view": 0, "omni_initiated_checkout": 0, "omni_purchase": 0, "omni_purchase_values": 0,
                     "hyros_sales": 0, "hyros_revenue": 0.0})

# Hyros: one pull for the whole run (headline + table), then one per day for the daily chart.
# Every calendar day launch..today gets asked, because Hyros can book a sale on a day Meta has no row for.
today = dt.datetime.now(ZoneInfo("America/Los_Angeles")).date()
ids = [r["id"] for r in rows]
tot = hyros(ids, LAUNCH.isoformat(), today.isoformat())
for r in rows:
    r["hyros_sales"], r["hyros_revenue"] = tot.get(r["id"], (0, 0.0))

meta_daily = [{
    "date": r["date_start"], "id": r["adset_id"],
    "amount_spent": float(r.get("spend") or 0),
    "omni_purchase": act(r, "actions", "omni_purchase"),
    "omni_purchase_values": act(r, "action_values", "omni_purchase"),
} for r in graph(f"{CAMPAIGN}/insights", level="adset", date_preset="maximum", time_increment=1, limit=500,
                 fields="adset_id,spend,actions,action_values")]
daily = {(d["date"], d["id"]): dict(d, hyros_sales=0, hyros_revenue=0.0) for d in meta_daily}
d = LAUNCH
while d <= today:
    ds = d.isoformat()
    for i, (n, v) in hyros(ids, ds, ds).items():
        if not (n or v) and (ds, i) not in daily:
            continue
        row = daily.setdefault((ds, i), {"date": ds, "id": i, "amount_spent": 0.0, "omni_purchase": 0.0,
                                         "omni_purchase_values": 0.0, "hyros_sales": 0, "hyros_revenue": 0.0})
        row["hyros_sales"], row["hyros_revenue"] = n, v
    d += dt.timedelta(days=1)
daily = sorted(daily.values(), key=lambda x: (x["date"], x["id"]))

out = {"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "adsets": rows, "daily": daily}
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json"), "w"), indent=1)
print(f"{len(rows)} ad sets, {len(daily)} daily rows, spend ${sum(r['amount_spent'] for r in rows):.2f}, "
      f"Hyros {sum(r['hyros_sales'] for r in rows)} sales ${sum(r['hyros_revenue'] for r in rows):.2f} "
      f"(daily sum {sum(x['hyros_sales'] for x in daily)} / ${sum(x['hyros_revenue'] for x in daily):.2f})")
