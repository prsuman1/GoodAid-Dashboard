# GoodAid Business Review Dashboard (v1)

Automates the monthly GoodAid business review (previously hand-built in
Google Sheets → Keynote by Rohan's team). Pulls from Redshift, snapshots to
parquet, serves a login-gated Streamlit app. **Every KPI on the dashboard
carries a plain-language definition, exact formula, and verification badge** —
see the 📖 Definitions tab.

## Run

```bash
# 1. refresh data (needs VPN to reach redshift.internal; ~15 min)
./.venv/bin/python snapshot.py

# 2. serve
./.venv/bin/streamlit run app.py
```

Login users come from `.env` (`DASH_USER_n = user:pass`).
`DASH_DISABLE_AUTH=1` skips login for local dev only.

## Files

| File | Role |
|---|---|
| `snapshot.py` | Redshift → `data/*.parquet` (app never touches the DB) |
| `kpi_registry.py` | Single source of truth for every KPI's definition/formula/status |
| `app.py` | Streamlit app — 7 tabs |
| `data/` | Parquet snapshots + `snapshot_meta.json` freshness stamp |

## Definitions & verification

Core definitions (validated against the Dec-25 deck, see Definitions tab
in-app for the full reconciliation table):

- **GoodAid** = `company-id IN (6984, 20572)` (includes Neevayu)
- **Revenue** = GST-excluded, gross bills, all stores
- **RGM** = tax-net revenue − tax-net COGS via `sales → inventory-1 → invoice-items-1`
- **Consumers** = distinct patient-ids with ≥1 GA line in month

Dec-25 reconciliation highlights: GA consumers **exact** (205,626), GA sales
−0.2%, GMV share −1.8pp rel, margin % −1.6% rel; Zeno total revenue +2%
(deck's sheet likely excludes a small slice — flagged for Rohan).

## Known gaps (v1)

Not buildable from Redshift yet (documented in-app with what's needed):
fill rate / OOS / sufficiency, inventory units & value (WH vs stores), DFC,
substitution %. The deck's "RGM goal" milestone tracks incremental
new-SKU RGM, not total GA RGM — mapping to confirm with Rohan.

## Deploy (later)

Same pattern as the GGS dashboard: push to GitHub (data committed, `.env`
NOT), deploy on Streamlit Cloud with `DASH_USER_n` as secrets. Do **not**
put credentials in this README.

## V2 (Aug 2026) — Growth Engine & SKU Engine

- **🚀 Growth Engine** — "Additional Zeno RGM due to GA growth" (Req 1; reproduces
  Rohan's tracker sheet exactly: Feb 20,380 / Mar 52,070 / Apr 89,439, 0.0% diff)
  plus the March-26 fixed-base view (Req 2). Pair-level drill + WhatsApp summary.
- **🧬 SKU Engine** — RGM split old (>6 mo since first sale) vs new SKUs (Req 3),
  new-SKU share trend, and the warehouse-arrived-but-not-selling execution gap
  (connectivity sheet cached in data/cache/).
- Skipped for now (by request): Glidepath & Pipeline tab (Req 4 projection).
- New snapshot outputs: ga_actuals_monthly, sku_age_monthly, execution_gap,
  march_base parquets. Pair mapping seed: seeds/GA_NGA_Group_Mapping.csv.

## Revenue Sheet tab + daily auto-refresh (Aug 2026)

- **📑 Revenue Sheet** — live recreation of the Google-Sheet "Revenue Sheet"
  (Jan-2026 frozen base sets A/B/C and GoodAid slices X/Y/Z, Overall/Med/
  Non-Med, months as columns). Suman's SQL runs verbatim in snapshot.py;
  validated cell-by-cell vs the sheet (30/30 within 0.5%).
- **Daily auto-refresh**: launchd job `com.goodaid.dashboard.refresh`
  (~/Library/LaunchAgents/) runs `daily_refresh.sh` at **04:45 every day**:
  snapshot.py → commit data/ → push → Streamlit Cloud redeploys.
  Requires the laptop to be awake and VPN connected at that hour; on failure
  it logs to refresh.log and the dashboard keeps yesterday's data.
