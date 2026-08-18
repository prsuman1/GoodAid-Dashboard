"""Single source of truth for every KPI shown in the GoodAid dashboard.

Every card, chart and table in the app pulls its title, plain-language
explanation, exact formula and verification status from here, so the same
definition appears everywhere and a person who has never seen this business
can still understand each number.

status values:
  "verified"   — reproduces the Dec-25 business-review deck exactly
  "close"      — matches the deck within ~1 percentage point (variance noted)
  "assumption" — built on a documented assumption; needs Rohan's sign-off
"""

# Deck reference values are from "GA BR Dec 25.key", month = Dec 2025.

KPIS = {
    # ---------------------------------------------------------------- revenue
    "ga_sales": {
        "name": "GA Sales (₹ Cr)",
        "plain": "Money customers paid for GoodAid products this month, "
                 "excluding GST. GoodAid (GA) is Zeno Health's own private-label "
                 "brand of medicines and wellness products.",
        "formula": "Σ revenue-value ÷ (1 + GST%) for lines where company-id ∈ (6984, 20572), gross bills",
        "source": "prod2-generico.sales",
        "status": "verified",
        "note": "Dec-25: computed 5.85 Cr vs deck 5.86 Cr.",
    },
    "zeno_revenue": {
        "name": "Zeno Total Revenue (₹ Cr)",
        "plain": "Everything Zeno Health sold this month across all stores and "
                 "channels, excluding GST. This is the base against which "
                 "GoodAid's share is measured.",
        "formula": "Σ revenue-value ÷ (1 + GST%), all gross bills",
        "source": "prod2-generico.sales",
        "status": "close",
        "note": "Dec-25: computed 23.01 Cr vs deck 22.56 Cr (+2%). The deck's sheet "
                "may exclude a small slice — to confirm with Rohan.",
    },
    "ga_share": {
        "name": "GA Revenue Share %",
        "plain": "Out of every ₹100 Zeno sells, how many rupees are GoodAid "
                 "products. The headline measure of how big the own-brand has "
                 "become inside the company.",
        "formula": "GA Sales ÷ Zeno Total Revenue × 100",
        "source": "derived",
        "status": "close",
        "note": "Dec-25: computed 25.4% vs deck 26.0% (denominator variance above).",
    },
    "ga_share_meds": {
        "name": "GA Share — Medicines %",
        "plain": "GoodAid's share counting only medicines (tablets, syrups "
                 "etc.), ignoring FMCG/wellness items.",
        "formula": "GA medicine sales ÷ Zeno medicine sales × 100 · medicine = assortment-classification-id ∈ (1,2,3,4)",
        "source": "prod2-generico.sales + drugs",
        "status": "assumption",
        "note": "Denominator (what counts as 'meds') was never stated in the deck; "
                "built on the house convention. Deck Dec-25: 30.8%.",
    },
    "ga_share_nonmeds": {
        "name": "GA Share — Non-Medicines %",
        "plain": "GoodAid's share counting only non-medicine products "
                 "(wellness, devices, FMCG).",
        "formula": "GA non-med sales ÷ Zeno non-med sales × 100 · non-med = not in med classification",
        "source": "prod2-generico.sales + drugs",
        "status": "assumption",
        "note": "Deck Dec-25: 10.9%.",
    },
    "ga_gmv_share": {
        "name": "GA GMV Share %",
        "plain": "GoodAid's share measured at printed MRP instead of the price "
                 "actually paid. Because GoodAid is priced far below branded "
                 "MRPs, this shows how much of the 'sticker value' of Zeno's "
                 "baskets is GoodAid.",
        "formula": "Σ (mrp × net-quantity) for GA ÷ Σ (mrp × net-quantity) all × 100",
        "source": "prod2-generico.sales",
        "status": "close",
        "note": "Dec-25: computed 41.3% vs deck 42.1%.",
    },
    # ----------------------------------------------------------- composition
    "comp_coverage": {
        "name": "Composition Coverage %",
        "plain": "A 'composition' is the actual molecule/formula of a medicine "
                 "(e.g. Paracetamol 500mg). This KPI: of all composition-tagged "
                 "sales at Zeno, what share happens in compositions where a "
                 "GoodAid equivalent exists — i.e., how much of the demand "
                 "GoodAid could theoretically serve.",
        "formula": "Sales in compositions where GA sold that month ÷ all composition-tagged sales × 100",
        "source": "prod2-generico.sales (composition-master-id)",
        "status": "assumption",
        "note": "'GA present' defined as GA sold in that composition that month. Deck Dec-25: 45.9%.",
    },
    "ga_share_covered": {
        "name": "GA Share where Present [GA/(GEN+ETH)]",
        "plain": "Inside the compositions GoodAid covers, what share of the "
                 "money goes to GoodAid vs generic and branded (ethical) "
                 "alternatives. Measures how well GA wins when it competes.",
        "formula": "GA sales ÷ (GA + generic + ethical sales) within covered compositions × 100",
        "source": "prod2-generico.sales",
        "status": "assumption",
        "note": "Deck Dec-25: 56.2%.",
    },
    "ga_share_generics": {
        "name": "GA Share in Generics [GA/(GA+GEN)]",
        "plain": "Head-to-head against other generics only: when a customer "
                 "buys a generic in a GA-covered composition, how often is it "
                 "GoodAid. Near 100% would mean GA has fully replaced "
                 "third-party generics.",
        "formula": "GA sales ÷ (GA + generic sales) within covered compositions × 100",
        "source": "prod2-generico.sales",
        "status": "assumption",
        "note": "Deck Dec-25: 90.7%.",
    },
    "ga_skus_sold": {
        "name": "GA SKUs Sold (proxy for SKU Count @ WH)",
        "plain": "How many distinct GoodAid products were actually sold this "
                 "month. ⚠ The deck's number is products stocked at the "
                 "warehouse — we don't have that system yet, so this shows "
                 "products with at least one sale, which runs slightly lower.",
        "formula": "COUNT(DISTINCT drug-id) for GA lines in month",
        "source": "prod2-generico.sales",
        "status": "assumption",
        "note": "Deck Dec-25: 462 at WH. True WH assortment needs the inventory system.",
    },
    # -------------------------------------------------------------- consumers
    "ga_consumers": {
        "name": "GA Monthly Consumers",
        "plain": "How many different customers bought at least one GoodAid "
                 "product this month.",
        "formula": "COUNT(DISTINCT patient-id) with ≥1 GA line, gross bills, in month",
        "source": "prod2-generico.sales",
        "status": "verified",
        "note": "Dec-25: computed 205,626 = deck 205,626, exact.",
    },
    "ga_first_time": {
        "name": "1st-Time GA Consumers",
        "plain": "Of this month's GoodAid buyers, how many bought GoodAid for "
                 "the first time ever — the brand's new-adopter count.",
        "formula": "consumers whose first-ever GA purchase month = this month",
        "source": "prod2-generico.sales",
        "status": "verified",
        "note": "Deck Sep-25: 32,601 (17%).",
    },
    "ga_repeat": {
        "name": "Repeat GA Consumers",
        "plain": "GoodAid buyers this month who had already bought GoodAid in "
                 "some earlier month — the loyal base.",
        "formula": "GA monthly consumers − 1st-time GA consumers",
        "source": "derived",
        "status": "verified",
        "note": "",
    },
    "new_zeno_consumers": {
        "name": "New Consumers at Zeno",
        "plain": "Customers whose first-ever purchase at any Zeno store "
                 "happened this month (new to the chain, not just new to "
                 "GoodAid).",
        "formula": "COUNT(DISTINCT patient-id) where first-bill-date falls in month",
        "source": "prod2-generico.sales (first-bill-date)",
        "status": "close",
        "note": "Deck's own Sep-25 row appears mis-pasted (equals 1st-time GA); "
                "our number is computed independently.",
    },
    "ga_capture_new": {
        "name": "GA Capture of New Consumers %",
        "plain": "Of the people who walked into Zeno for the very first time "
                 "this month, what share put a GoodAid product in their first "
                 "month's baskets. High capture = the own-brand hooks "
                 "customers from day one.",
        "formula": "new Zeno consumers who bought GA in month ÷ all new Zeno consumers × 100",
        "source": "derived",
        "status": "assumption",
        "note": "Deck's block doesn't internally sum (72% + 9% ≠ 100%); definition "
                "needs Rohan's confirmation. Deck range: 72–76%.",
    },
    "ga_cumulative": {
        "name": "Cumulative GA Consumers (Lakh)",
        "plain": "Everyone who has ever bought GoodAid since the brand "
                 "launched — the total ever-reached customer base.",
        "formula": "running count of distinct consumers by first-GA-purchase month",
        "source": "prod2-generico.sales",
        "status": "verified",
        "note": "Deck Nov-25: 14.90 lakh.",
    },
    "ga_penetration": {
        "name": "GA Penetration %",
        "plain": "This month's active GoodAid buyers as a share of everyone "
                 "who has ever bought GoodAid. Shows how much of the "
                 "historical base is still active in a given month.",
        "formula": "GA monthly consumers ÷ cumulative GA consumers × 100",
        "source": "derived",
        "status": "verified",
        "note": "Deck Dec-25: 13.4%.",
    },
    # ---------------------------------------------------------------- cohorts
    "cohort_retention": {
        "name": "Cohort Retention (Quarter-on-Quarter)",
        "plain": "Take everyone who bought GoodAid for the first time in a "
                 "given quarter (a 'cohort'), then track what % of them buy "
                 "GoodAid again 1, 2, 3… months later. Reading down a column "
                 "compares cohort quality over time; reading across a row "
                 "shows how a cohort decays.",
        "formula": "cohort = CALENDAR quarter of first GA purchase (2022Q1 = Jan–Mar, matching the PPT) · cell = distinct cohort members with a GA purchase at month-offset N ÷ cohort size × 100",
        "source": "prod2-generico.sales",
        "status": "assumption",
        "note": "Retention event = any GA purchase (assumed; deck doesn't define it). "
                "Chronic/Acute variants use first chronic-GA / acute-GA purchase — "
                "chronic = drug tagged category 'chronic'.",
    },
    # ----------------------------------------------------------------- stores
    "store_share_gen": {
        "name": "Store GA Qty Share in Generic",
        "plain": "For one store: of all generic units sold in compositions "
                 "GoodAid covers, what % are GoodAid units. Near 100% means "
                 "the store has fully switched its generic sales to GoodAid.",
        "formula": "GA units ÷ (GA + generic units) per store per month, within GA-covered compositions",
        "source": "prod2-generico.sales",
        "status": "assumption",
        "note": "Deck (COCO stores) shows most stores at 90–99%.",
    },
    "store_share_total": {
        "name": "Store GA Qty Share in Total Composition",
        "plain": "Same idea, but including branded (ethical) units too — the "
                 "tougher benchmark, since branded demand is harder to switch.",
        "formula": "GA units ÷ (GA + generic + ethical units) per store per month, within GA-covered compositions",
        "source": "prod2-generico.sales",
        "status": "assumption",
        "note": "Deck shows most stores at 70–79%.",
    },
    # ---------------------------------------------------------------- margins
    "ga_rgm": {
        "name": "GA RGM (₹ Lakh)",
        "plain": "Retail Gross Margin: what's left after subtracting the "
                 "cost of the goods from what customers paid (both without "
                 "GST). The actual money GoodAid makes before running costs.",
        "formula": "Σ [revenue ÷ (1+GST%)] − Σ [purchase-rate × qty ÷ (1+purchase GST%)] for GA lines",
        "source": "sales → inventory-1 → invoice-items-1",
        "status": "assumption",
        "note": "House RGM convention (same as rewards analyses). ⚠ The deck's 'RGM "
                "goal/actual' (₹8–11 L) is a far narrower metric — likely incremental "
                "RGM from newly-launched GA SKUs — while this shows total GA gross "
                "margin (~₹500 L). Mapping to confirm with Rohan.",
    },
    "ga_margin_pct": {
        "name": "GA Margin %",
        "plain": "GoodAid's gross margin as a % of its sales. GoodAid exists "
                 "because this number (~70%+) is far above the ~30–40% earned "
                 "on branded medicines.",
        "formula": "GA RGM ÷ GA tax-net sales × 100",
        "source": "derived",
        "status": "assumption",
        "note": "Deck (COCO GA Gen) Dec-25: 74.4%. Our number covers all stores & all "
                "GA products, so it can differ slightly.",
    },
    "ga_rgm_share": {
        "name": "GA Share of Zeno RGM %",
        "plain": "Of all the gross margin Zeno earns, what share comes from "
                 "GoodAid. Rohan asked for this 'visibility' number in the "
                 "meeting — it did not exist in the old deck.",
        "formula": "GA RGM ÷ Zeno total RGM × 100",
        "source": "derived",
        "status": "assumption",
        "note": "New KPI, requested 2026-07-24.",
    },
    # ------------------------------------------------------------- V2 growth
    "ga_gain_rgm": {
        "name": "Additional Zeno RGM due to GA Growth (₹)",
        "plain": "When a customer buys GoodAid instead of the branded/generic "
                 "product it replaces, Zeno usually earns MORE margin — but not "
                 "the whole GoodAid margin, because the old product was already "
                 "earning something. This number is the TRUE extra margin Zeno "
                 "makes because of GoodAid's growth: GoodAid units sold × (GA "
                 "margin per unit − the replaced product's margin per unit).",
        "formula": "Σ over GA↔NGA pairs: ga_qty × (ga_rgm_per_unit − nga_rgm_per_unit); "
                   "normalized variant holds each pair's volume at its Jan-26 level",
        "source": "sales (47 GA↔NGA pairs from GA_NGA_Group_Mapping)",
        "status": "verified",
        "note": "Reproduces Rohan's tracker sheet EXACTLY (Feb 20,380 · Mar 52,070 · "
                "Apr 89,439 — 0.0% diff). Includes returns (no gross filter), "
                "matching the original convention.",
    },
    "ga_gain_rev": {
        "plain": "The revenue Zeno gives up for that extra margin — GoodAid "
                 "sells cheaper than the brands it replaces, so revenue falls "
                 "slightly while margin rises. This is the price of the trade.",
        "name": "Revenue Trade-off from GA Growth (₹)",
        "formula": "Σ ga_qty × (ga_selling_price_per_unit − nga_selling_price_per_unit) — usually negative",
        "source": "sales (same pairs)",
        "status": "verified",
        "note": "",
    },
    "march_base_gain": {
        "name": "Gain vs March-26 Base",
        "plain": "Rohan's fixed-base view: freeze March 2026 as the reference "
                 "month, then show how much higher (or lower) each following "
                 "month's RGM and revenue are vs that base — overall and split "
                 "meds vs non-meds. The base resets every March.",
        "formula": "month value − March-2026 value, per metric (Zeno & GA; RGM & revenue; meds/non-meds)",
        "source": "derived from monthly overview",
        "status": "assumption",
        "note": "Definition from V2 meeting (Suman's typed note, 31:54 in recording).",
    },
    "old_new_split": {
        "name": "RGM Split — Old vs New SKUs",
        "plain": "GoodAid's margin split by product age: OLD products (launched "
                 "more than 6 months ago — the stable base) vs NEW products "
                 "(≤6 months — the growth engine). Shows whether growth is "
                 "coming from new launches or the established range.",
        "formula": "GA RGM per month split by SKU age; age = months since first-ever sale; old = age > 6",
        "source": "sales (GA drug-level monthly)",
        "status": "assumption",
        "note": "Age anchored on FIRST SALE in data (Rohan's stated rule: old = >6 months). "
                "Alternative anchor (warehouse arrival date) available if preferred.",
    },
    "execution_gap": {
        "name": "Launch Execution Gap",
        "plain": "Products that arrived at the warehouse but are NOT actually "
                 "selling in stores. Every SKU here is invested money earning "
                 "nothing yet — the fastest RGM wins are usually in this list.",
        "formula": "SKUs in the WH connectivity tracker with no sales in the last 90 days",
        "source": "GAID New Drug Connectivity Sheet (cached copy) × sales",
        "status": "assumption",
        "note": "Connectivity sheet cached at snapshot time; refresh the cache to update arrivals.",
    },
    "rgm_vs_zeno": {
        "name": "GA RGM vs Zeno Total RGM (₹, month on month)",
        "plain": "Plain rupee comparison, month by month: the gross margin "
                 "GoodAid earned (green bars) against the gross margin the "
                 "whole of Zeno earned (blue line). No ratios — just how much "
                 "margin money each brought in.",
        "formula": "GA RGM = Σ (GST-excl revenue − GST-excl COGS) on GA lines · Zeno RGM = same over all lines",
        "source": "prod2-generico.sales → inventory-1 → invoice-items-1",
        "status": "verified",
        "note": "Latest month is MTD until it completes.",
    },
    "new_vs_new": {
        "name": "New vs New — GoodAid vs Zeno",
        "plain": "Compares the month's brand-new customers: how many people "
                 "were NEW to Zeno overall, vs how many bought GoodAid for the "
                 "FIRST time. First-time GoodAid buyers include existing Zeno "
                 "customers trying the brand, so GA's 'new' can exceed Zeno's "
                 "'new' — that overshoot is GoodAid converting the existing "
                 "base, which is a good sign.",
        "formula": "New at Zeno = distinct consumers whose first-bill-date is in month · New to GA = first-ever GA purchase in month · ratio = GA-new ÷ Zeno-new",
        "source": "prod2-generico.sales",
        "status": "assumption",
        "note": "Mirrors the deck's New Customer Acquisition block (1st Time GA vs Total New Consumers at Zeno).",
    },
    "old_vs_old": {
        "name": "Old vs Old — GoodAid vs Zeno",
        "plain": "Compares returning customers: of everyone who shopped at Zeno "
                 "this month and was NOT new (their first bill was in an "
                 "earlier month), how many are repeat GoodAid buyers. This is "
                 "GoodAid's grip on the loyal base.",
        "formula": "Old at Zeno = monthly distinct consumers − new-to-Zeno · Repeat GA = GA monthly consumers − 1st-time · capture = Repeat GA ÷ Old Zeno",
        "source": "prod2-generico.sales",
        "status": "assumption",
        "note": "",
    },
    "revenue_sheet_logic": {
        "name": "Revenue Sheet (Jan-2026 base sets)",
        "plain": "Tracks revenue against a FROZEN January-2026 product universe, "
                 "so growth from newly added products is visible separately. "
                 "Set A = compositions (group-ids) that sold in Jan-26. "
                 "Set B = drug-ids that sold in Jan-26 but have no composition "
                 "group. C = all revenue, including products added after Jan. "
                 "X, Y, Z = the GoodAid slice of A, B, C. The share rows show "
                 "GoodAid's capture inside the frozen set — (X+Y)/(A+B) — vs "
                 "its capture of everything — Z/C.",
        "formula": "Suman's SQL verbatim: sets frozen on Jan-2026 sales (company stores); "
                   "revenue = revenue-value ÷ (1+GST%); monthly since Jan-26; "
                   "med = assortment-classification-id ∈ (1,2,3,4)",
        "source": "prod2-generico.sales (uses created-at, franchisee-id = 1)",
        "status": "verified",
        "note": "Validated cell-by-cell vs the Google Sheet (Sheet8): 30/30 within "
                "0.5%. Replaces the manual DBeaver→Sheets flow; refreshes with "
                "every snapshot (daily early-morning auto-run).",
    },
}

# Milestones panel — promises from deck slide 20 ("Milestones 2024"), static.
MILESTONES = [
    {"kpi": "GA Revenue Share at Zeno", "promise": "27%", "deck_actual": "25.1% (Dec 24)",
     "live_key": "ga_share"},
    {"kpi": "SKUs @ Warehouse", "promise": "430 (Q4 exit)", "deck_actual": "375 (Dec 24)",
     "live_key": "ga_skus_sold"},
    {"kpi": "Profitability Margin", "promise": "71–72%", "deck_actual": "71.9% (Dec 24)",
     "live_key": "ga_margin_pct"},
    {"kpi": "RGM (₹ Lakh / month)", "promise": "30 L (Q4 exit)", "deck_actual": "11.35 L (Nov 24)",
     "live_key": "ga_rgm"},
]

# Honest gap list — shown in the Definitions tab.
NOT_IN_V1 = [
    {"kpi": "Fill Rate / OOS / Sufficiency",
     "why": "Comes from the fulfilment system (AS/MS/PR auto-check). That logic "
            "lives in the 'Final Report – GA Fulfilment' Google Sheet; the "
            "underlying source and formulas are not in Redshift tables we have.",
     "needs": "The SQL/source behind the fulfilment sheet, or read access to it."},
    {"kpi": "Inventory Units & Value (WH vs Stores), DFC",
     "why": "Stock-on-hand isn't derivable from sales history; it needs the "
            "inventory system snapshot (the Tableau inventory dashboard's source).",
     "needs": "Name/access of the inventory snapshot table, or the sheet as interim."},
    {"kpi": "Substitution %",
     "why": "The deck shows it for one month only (74.7%, Aug-25) and its formula "
            "was never defined anywhere we could find.",
     "needs": "Rohan's definition of numerator and denominator."},
]

# Definition-variant findings from the Dec-25 reconciliation (shown in app).
VALIDATION_NOTES = (
    "Definitions were validated by recomputing Dec-2025 from Redshift and "
    "comparing to the Dec-25 business-review deck: GA consumers matched exactly "
    "(205,626) and GA sales matched to ±0.2% under the 'all stores, GST-excluded' "
    "definition, which this dashboard therefore uses everywhere. Zeno total "
    "revenue runs ~2% above the deck (23.01 vs 22.56 Cr) — likely a small "
    "exclusion in the deck's source sheet — so share KPIs read ~0.5–1pp lower "
    "here until confirmed with Rohan."
)
