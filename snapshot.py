"""GoodAid dashboard ETL: Redshift -> data/*.parquet.

The Streamlit app never touches Redshift; it reads only the parquet files
written here. Run manually (VPN required):

    ./.venv/bin/python snapshot.py

Definitions follow the Dec-25 deck reconciliation (see kpi_registry.py):
GoodAid = company-id IN (6984, 20572) · revenue is GST-excluded · gross bills.
"""

import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import psycopg2
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
load_dotenv(HERE / ".env")

# Data cutoff: everything runs up to YESTERDAY (T-1). A refresh on the 18th
# holds data through the 17th, and MTD comparisons anchor on that cutoff
# (1–17 this month vs 1–17 last month), never on a partial "today".
AS_OF = (date.today() - timedelta(days=1)).isoformat()

GA_COMPANIES = "(6984, 20572)"
MED_CLASSES = "(1, 2, 3, 4)"
GEN_CLASSES = "(3, 4)"
ETH_CLASSES = "(1, 2)"
REV_NET = ('s."revenue-value" / (1 + (coalesce(s."cgst-rate",0) '
           '+ coalesce(s."sgst-rate",0) + coalesce(s."igst-rate",0)) / 100.0)')
COGS_NET = ('s."purchase-rate" * s."net-quantity" / (1 + (coalesce(ii."cgst-rate",0) '
            '+ coalesce(ii."sgst-rate",0) + coalesce(ii."igst-rate",0)) / 100.0)')
IS_GA = f's."company-id" in {GA_COMPANIES}'


def connect():
    for attempt in range(1, 6):
        try:
            conn = psycopg2.connect(
                host=os.environ["REDSHIFT_HOST"], port=os.environ["REDSHIFT_PORT"],
                dbname=os.environ["REDSHIFT_DB"], user=os.environ["REDSHIFT_USER"],
                password=os.environ["REDSHIFT_PASSWORD"], connect_timeout=20)
            conn.set_session(autocommit=True)
            return conn
        except psycopg2.OperationalError as exc:
            if attempt == 5:
                raise
            wait = 5 * attempt
            print(f"  connection failed ({exc}); retry {attempt}/5 in {wait}s")
            time.sleep(wait)


def run(conn, label, sql):
    t0 = time.time()
    print(f"[{label}] running…", flush=True)
    df = pd.read_sql(sql, conn)
    print(f"[{label}] {len(df):,} rows in {time.time() - t0:.0f}s")
    return df


# --------------------------------------------------------------------------- #
# 1. Monthly overview: revenue, shares, GMV, SKUs, RGM
# --------------------------------------------------------------------------- #
SQL_OVERVIEW = f"""
select date_trunc('month', s."created-date")::date as month,
    sum(case when {IS_GA} then {REV_NET} end)                             as ga_rev,
    sum({REV_NET})                                                        as tot_rev,
    sum(case when {IS_GA}
              and s."assortment-classification-id" in {MED_CLASSES}
             then {REV_NET} end)                                          as ga_rev_med,
    sum(case when s."assortment-classification-id" in {MED_CLASSES}
             then {REV_NET} end)                                          as tot_rev_med,
    sum(case when {IS_GA}
              and (s."assortment-classification-id" not in {MED_CLASSES}
                   or s."assortment-classification-id" is null)
             then {REV_NET} end)                                          as ga_rev_nonmed,
    sum(case when s."assortment-classification-id" not in {MED_CLASSES}
              or s."assortment-classification-id" is null
             then {REV_NET} end)                                          as tot_rev_nonmed,
    sum(case when {IS_GA} then s.mrp * s."net-quantity" end)              as ga_mrp,
    sum(s.mrp * s."net-quantity")                                         as tot_mrp,
    count(distinct case when {IS_GA} then s."drug-id" end)                as ga_skus_sold,
    sum(case when {IS_GA} then {REV_NET} - {COGS_NET} end)                as ga_rgm,
    sum({REV_NET} - {COGS_NET})                                           as tot_rgm
from "prod2-generico".sales s
left join "prod2-generico"."inventory-1" i on s."inventory-id" = i.id
left join "prod2-generico"."invoice-items-1" ii on i."invoice-item-id" = ii.id
where s."bill-flag" = 'gross' and s."created-date" <= '{AS_OF}'
group by 1
order by 1
"""

# --------------------------------------------------------------------------- #
# 2. Composition coverage: month x composition aggregates (post-proc in pandas)
# --------------------------------------------------------------------------- #
SQL_COMPOSITION = f"""
select date_trunc('month', s."created-date")::date as month,
    s."composition-master-id"                                              as comp_id,
    sum({REV_NET})                                                         as rev_all,
    sum(case when {IS_GA} then {REV_NET} end)                              as rev_ga,
    sum(case when not ({IS_GA})
              and s."assortment-classification-id" in {GEN_CLASSES}
             then {REV_NET} end)                                           as rev_gen,
    sum(case when s."assortment-classification-id" in {ETH_CLASSES}
             then {REV_NET} end)                                           as rev_eth
from "prod2-generico".sales s
where s."bill-flag" = 'gross' and s."composition-master-id" is not null
  and s."created-date" <= '{AS_OF}'
group by 1, 2
"""

# --------------------------------------------------------------------------- #
# 3. Consumers: per-patient GA activity months + first months
# --------------------------------------------------------------------------- #
SQL_GA_MONTHLY_CONSUMERS = f"""
with ga_pm as (
    select s."patient-id" as pid,
        date_trunc('month', s."created-date")::date as month
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and {IS_GA} and s."patient-id" is not null
      and s."created-date" <= '{AS_OF}'
    group by 1, 2
),
firsts as (select pid, min(month) as first_ga_month from ga_pm group by 1)
select g.month,
    count(distinct g.pid)                                                  as ga_consumers,
    count(distinct case when f.first_ga_month = g.month then g.pid end)    as ga_first_time
from ga_pm g join firsts f on f.pid = g.pid
group by 1 order by 1
"""

SQL_GA_FIRSTS_HIST = f"""
with ga_pm as (
    select s."patient-id" as pid,
        min(date_trunc('month', s."created-date")::date) as first_ga_month
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and {IS_GA} and s."patient-id" is not null
      and s."created-date" <= '{AS_OF}'
    group by 1
)
select first_ga_month as month, count(*) as new_ga_consumers
from ga_pm group by 1 order by 1
"""

SQL_ZENO_MONTHLY_CONSUMERS = f"""
select date_trunc('month', s."created-date")::date as month,
    count(distinct s."patient-id") as zeno_consumers
from "prod2-generico".sales s
where s."bill-flag" = 'gross' and s."patient-id" is not null
  and s."created-date" <= '{AS_OF}'
group by 1 order by 1
"""

SQL_NEW_ZENO = f"""
with new_pat as (
    select s."patient-id" as pid,
        min(date_trunc('month', s."first-bill-date")::date) as first_month
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and s."patient-id" is not null
      and s."created-date" <= '{AS_OF}'
      and s."first-bill-date" is not null
    group by 1
),
ga_pm as (
    select s."patient-id" as pid,
        date_trunc('month', s."created-date")::date as month
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and {IS_GA} and s."patient-id" is not null
      and s."created-date" <= '{AS_OF}'
    group by 1, 2
)
select n.first_month as month,
    count(distinct n.pid)                                        as new_zeno_consumers,
    count(distinct g.pid)                                        as new_zeno_bought_ga
from new_pat n
left join ga_pm g on g.pid = n.pid and g.month = n.first_month
group by 1 order by 1
"""

# --------------------------------------------------------------------------- #
# 4. Cohorts: FY-quarter of first GA purchase x month offset
#    variant filter: '' (overall) / chronic / acute via drug category
# --------------------------------------------------------------------------- #
def sql_cohort(variant: str) -> str:
    cat = {"overall": "", "chronic": "and s.category = 'chronic'",
           "acute": "and coalesce(s.category, '') <> 'chronic'"}[variant]
    return f"""
with ga_pm as (
    select s."patient-id" as pid,
        date_trunc('month', s."created-date")::date as month
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and {IS_GA} and s."patient-id" is not null {cat}
      and s."created-date" <= '{AS_OF}'
    group by 1, 2
),
firsts as (select pid, min(month) as m0 from ga_pm group by 1)
select f.m0 as first_month,
    datediff(month, f.m0, g.month) as offset,
    count(distinct g.pid) as consumers
from firsts f join ga_pm g on g.pid = f.pid
group by 1, 2
"""

# --------------------------------------------------------------------------- #
# 5. Store-level GA qty share (company stores, within GA-covered compositions)
# --------------------------------------------------------------------------- #
SQL_STORE_SHARE = f"""
with ga_comps as (
    select distinct date_trunc('month', s."created-date")::date as month,
        s."composition-master-id" as comp_id
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and {IS_GA}
      and s."composition-master-id" is not null
      and s."created-date" >= '2025-01-01' and s."created-date" <= '{AS_OF}'
)
select date_trunc('month', s."created-date")::date as month,
    s."store-id" as store_id, max(s."store-name") as store_name,
    sum(case when {IS_GA} then s."net-quantity" end)                       as ga_qty,
    sum(case when not ({IS_GA})
              and s."assortment-classification-id" in {GEN_CLASSES}
             then s."net-quantity" end)                                    as gen_qty,
    sum(case when s."assortment-classification-id" in {ETH_CLASSES}
             then s."net-quantity" end)                                    as eth_qty
from "prod2-generico".sales s
join ga_comps c on c.comp_id = s."composition-master-id"
    and c.month = date_trunc('month', s."created-date")::date
where s."bill-flag" = 'gross' and s."created-date" >= '2025-01-01'
  and s."created-date" <= '{AS_OF}'
  and s."franchisee-id" = 1
group by 1, 2
order by 1, 2
"""


# --------------------------------------------------------------------------- #
# 6. MTD-fair comparison: current partial month vs the SAME day-window of the
#    previous month, so delta chips never compare 29 days against 31.
# --------------------------------------------------------------------------- #
def sql_window(start: str, end: str) -> str:
    return f"""
select
    sum(case when {IS_GA} then {REV_NET} end)                  as ga_rev,
    sum({REV_NET})                                             as tot_rev,
    sum(case when {IS_GA} then s.mrp * s."net-quantity" end)   as ga_mrp,
    sum(s.mrp * s."net-quantity")                              as tot_mrp,
    count(distinct case when {IS_GA} then s."drug-id" end)     as ga_skus_sold,
    count(distinct case when {IS_GA} then s."patient-id" end)  as ga_consumers,
    sum(case when {IS_GA} then {REV_NET} - {COGS_NET} end)     as ga_rgm,
    sum({REV_NET} - {COGS_NET})                                as tot_rgm
from "prod2-generico".sales s
left join "prod2-generico"."inventory-1" i on s."inventory-id" = i.id
left join "prod2-generico"."invoice-items-1" ii on i."invoice-item-id" = ii.id
where s."bill-flag" = 'gross'
  and s."created-date" between '{start}' and '{end}'
"""


def sql_first_time_window(start: str, end: str) -> str:
    return f"""
with fga as (
    select s."patient-id" as pid, min(s."created-date") as d
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and {IS_GA} and s."patient-id" is not null
      and s."created-date" <= '{AS_OF}'
    group by 1
)
select count(*) as ga_first_time from fga where d between '{start}' and '{end}'
"""


def build_mtd_compare(conn) -> pd.DataFrame:
    data_max = pd.read_sql(
        'select max("created-date") as d from "prod2-generico".sales '
        "where \"bill-flag\" = 'gross'", conn)["d"].iloc[0]
    data_max = min(pd.Timestamp(data_max), pd.Timestamp(AS_OF))
    cur_start = data_max.replace(day=1)
    month_complete = data_max == cur_start + pd.offsets.MonthEnd(0)
    prior_start = cur_start - pd.offsets.MonthBegin(1)
    prior_end = min(prior_start + (data_max - cur_start),
                    prior_start + pd.offsets.MonthEnd(0))
    rows = {}
    for tag, s, e in (("cur", cur_start, data_max), ("prior", prior_start, prior_end)):
        s, e = s.date().isoformat(), pd.Timestamp(e).date().isoformat()
        agg = pd.read_sql(sql_window(s, e), conn).iloc[0]
        ft = pd.read_sql(sql_first_time_window(s, e), conn)["ga_first_time"].iloc[0]
        for col, val in agg.items():
            rows[f"{tag}_{col}"] = float(val)
        rows[f"{tag}_ga_first_time"] = float(ft)
        rows[f"{tag}_start"], rows[f"{tag}_end"] = s, e
    rows["month_complete"] = bool(month_complete)
    return pd.DataFrame([rows])


# =========================================================================== #
# V2 — Growth Engine (Req 1), March base (Req 2), SKU age split (Req 3)
# Gain convention = ga_uplift_monthly_workbook.py (per-month per-unit), the one
# whose outputs match Rohan's "Actucal Glidepath Gain" sheet to the rupee.
# =========================================================================== #
BASELINE_MONTH = pd.Timestamp("2026-01-01")   # Jan-26 anchors T_Jan + SQL window
MARCH_BASE = pd.Timestamp("2026-03-01")       # Req 2 frozen base (rolls each April)
MED_TYPES = {"generic", "ethical"}            # pair 'type' → med vs non-med split

SQL_PAIR_SALES = """
select s."drug-id" as did,
       date_trunc('month', s."created-date")::date as mo,
       sum(s."net-quantity")                    as qty,
       sum(s."revenue-value")                   as rev,
       sum(s."net-quantity" * s."purchase-rate") as cogs
from "prod2-generico".sales s
where s."drug-id" in ({ids})
  and s."created-date" >= '{start}' and s."created-date" <= '{as_of}'
group by 1, 2
"""
# NOTE: deliberately NO bill-flag filter — the original workbook convention nets
# returns by summing negative return rows, and its outputs are what Rohan's
# sheet carries. Keep identical for parity.

SQL_GA_DRUG_MONTHLY = f"""
select s."drug-id" as did,
       min(s."drug-name") as drug_name,
       date_trunc('month', s."created-date")::date as mo,
       sum({REV_NET})            as rev,
       sum({REV_NET} - {COGS_NET}) as rgm
from "prod2-generico".sales s
left join "prod2-generico"."inventory-1" i on s."inventory-id" = i.id
left join "prod2-generico"."invoice-items-1" ii on i."invoice-item-id" = ii.id
where s."bill-flag" = 'gross' and s."company-id" in {GA_COMPANIES}
  and s."created-date" <= '{AS_OF}'
group by 1, 3
"""

SQL_GA_FIRST_SALE = f"""
select s."drug-id" as did, min(s."created-date") as first_sale
from "prod2-generico".sales s
where s."bill-flag" = 'gross' and s."company-id" in {GA_COMPANIES}
  and s."created-date" <= '{AS_OF}'
group by 1
"""


def build_gain_engine(conn) -> pd.DataFrame:
    """Req 1: per-pair monthly 'Additional Zeno RGM' (workbook convention)."""
    pairs = pd.read_csv(HERE / "seeds" / "GA_NGA_Group_Mapping.csv")
    pairs = pairs.dropna(subset=["ga_drug_id", "nga_drug_id"]).copy()
    pairs["ga_drug_id"] = pairs["ga_drug_id"].astype(int)
    pairs["nga_drug_id"] = pairs["nga_drug_id"].astype(int)
    ids = sorted(set(pairs["ga_drug_id"]) | set(pairs["nga_drug_id"]))
    sql = SQL_PAIR_SALES.format(ids=",".join(map(str, ids)),
                                start=BASELINE_MONTH.date(), as_of=AS_OF)
    sal = pd.read_sql(sql, conn)
    sal["mo"] = pd.to_datetime(sal["mo"])
    months = pd.date_range(BASELINE_MONTH, sal["mo"].max(), freq="MS")

    def leg(df, id_col, prefix):
        m = (pairs[[id_col]].drop_duplicates().assign(key=1)
             .merge(pd.DataFrame({"mo": months, "key": 1}), on="key")
             .drop(columns="key")
             .merge(sal, left_on=[id_col, "mo"], right_on=["did", "mo"], how="left")
             .drop(columns=["did"]).fillna({"qty": 0, "rev": 0, "cogs": 0}))
        return m.rename(columns={"qty": f"{prefix}_qty", "rev": f"{prefix}_rev",
                                 "cogs": f"{prefix}_cogs"})

    ga = leg(pairs, "ga_drug_id", "ga")
    nga = leg(pairs, "nga_drug_id", "nga")
    df = pairs.merge(ga, on="ga_drug_id").merge(
        nga, on=["nga_drug_id", "mo"], suffixes=("", "_n"))
    df = df.sort_values(["ga_drug_id", "mo"]).reset_index(drop=True)

    # per-unit with most-recent-prior-month fallback (workbook semantics)
    for p in ("ga", "nga"):
        qty, rev, cogs = df[f"{p}_qty"], df[f"{p}_rev"], df[f"{p}_cogs"]
        pu_rgm = ((rev - cogs) / qty).where(qty > 0)
        pu_sp = (rev / qty).where(qty > 0)
        grp = df["ga_drug_id"] if p == "ga" else df["nga_drug_id"]
        df[f"{p}_rgm_pu"] = pu_rgm.groupby(grp).ffill()
        df[f"{p}_sp_pu"] = pu_sp.groupby(grp).ffill()
        df[f"{p}_pu_src"] = "none"
        df.loc[df[f"{p}_rgm_pu"].notna(), f"{p}_pu_src"] = "fallback"
        df.loc[qty > 0, f"{p}_pu_src"] = "this_month"
        df[[f"{p}_rgm_pu", f"{p}_sp_pu"]] = df[[f"{p}_rgm_pu", f"{p}_sp_pu"]].fillna(0)

    # T_Jan anchor; drop pairs with no Jan volume (workbook rule, flagged)
    jan = df[df["mo"] == BASELINE_MONTH]
    t_jan = (jan["ga_qty"] + jan["nga_qty"]).groupby(jan["ga_drug_id"]).sum()
    df["t_jan"] = df["ga_drug_id"].map(t_jan).fillna(0)
    df["pair_excluded_no_jan"] = df["t_jan"] <= 0

    total = df["ga_qty"] + df["nga_qty"]
    df["has_sales"] = total > 0
    scale = (df["t_jan"] / total).where(total > 0, 0)
    rgm_diff = df["ga_rgm_pu"] - df["nga_rgm_pu"]
    sp_diff = df["ga_sp_pu"] - df["nga_sp_pu"]
    live = (~df["pair_excluded_no_jan"]) & df["has_sales"]
    df["gain_rgm_norm"] = (df["ga_qty"] * scale * rgm_diff).where(live, 0)
    df["gain_rgm_actual"] = (
        (df["ga_rev"] - df["ga_cogs"]) + (df["nga_rev"] - df["nga_cogs"])
        - total * df["nga_rgm_pu"]).where(live, 0)
    df["gain_rev_norm"] = (df["ga_qty"] * scale * sp_diff).where(live, 0)
    df["gain_rev_actual"] = (
        df["ga_rev"] + df["nga_rev"] - total * df["nga_sp_pu"]).where(live, 0)
    df["is_med"] = df["type"].str.lower().isin(MED_TYPES)
    df["dead_nga"] = live & (df["nga_rgm_pu"] == 0)
    keep = ["ga_drug_id", "ga_name", "nga_drug_id", "nga_name", "type", "is_med",
            "group_match", "mo", "ga_qty", "nga_qty", "ga_rev", "nga_rev",
            "ga_rgm_pu", "nga_rgm_pu", "ga_pu_src", "nga_pu_src", "t_jan",
            "has_sales", "pair_excluded_no_jan", "dead_nga",
            "gain_rgm_norm", "gain_rgm_actual", "gain_rev_norm", "gain_rev_actual"]
    return df[keep].rename(columns={"mo": "month"})


def build_sku_age(conn) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Req 3: monthly GA RGM/revenue split old (>6 mo since first sale) vs new."""
    dm = pd.read_sql(SQL_GA_DRUG_MONTHLY, conn)
    fs = pd.read_sql(SQL_GA_FIRST_SALE, conn)
    dm["mo"] = pd.to_datetime(dm["mo"])
    fs["first_sale"] = pd.to_datetime(fs["first_sale"])
    dm = dm.merge(fs, on="did")
    age_mo = ((dm["mo"].dt.year - dm["first_sale"].dt.year) * 12
              + (dm["mo"].dt.month - dm["first_sale"].dt.month))
    dm["bucket"] = (age_mo > 6).map({True: "old", False: "new"})
    split = (dm.groupby(["mo", "bucket"])[["rev", "rgm"]].sum()
             .unstack(fill_value=0))
    split.columns = [f"{a}_{b}" for a, b in split.columns]
    split = split.reset_index().rename(columns={"mo": "month"})
    return split, dm


def build_execution_gap(drug_monthly: pd.DataFrame) -> pd.DataFrame:
    """Arrived-at-WH (connectivity sheet cache) vs actually selling (Redshift)."""
    try:
        base = pd.read_excel(HERE / "data" / "cache" / "connectivity_sheet.xlsx",
                             sheet_name="Base Sheet", header=3)
    except Exception:
        return pd.DataFrame()
    base = base.rename(columns=lambda c: str(c).strip())
    base = base.dropna(subset=["Drug id"])
    base["Drug id"] = pd.to_numeric(base["Drug id"], errors="coerce")
    base = base.dropna(subset=["Drug id"])
    base["Drug id"] = base["Drug id"].astype(int)
    sold = set(drug_monthly["did"].unique())
    last90 = drug_monthly[drug_monthly["mo"]
                          >= drug_monthly["mo"].max() - pd.offsets.MonthBegin(3)]
    active = set(last90.loc[last90["rev"] > 0, "did"])
    out = base[["Drug id", "Drug_name_wildcard", "Recieved Date at WH"]].copy()
    out.columns = ["drug_id", "drug_name", "received_at_wh"]
    # sheet dates are a mix of datetimes and dd/mm/yy strings — store as string
    out["received_at_wh"] = out["received_at_wh"].apply(
        lambda v: v.strftime("%d/%m/%Y") if hasattr(v, "strftime")
        else ("" if pd.isna(v) else str(v)))
    out["drug_name"] = out["drug_name"].astype(str)
    out["ever_sold"] = out["drug_id"].isin(sold)
    out["selling_last90d"] = out["drug_id"].isin(active)
    return out


# --------------------------------------------------------------------------- #
# Revenue Sheet (from the Suman/Nishi 2026-08-11 handoff): Suman's SQL verbatim.
# Jan-2026 base sets: A = group-ids sold in Jan-26, B = drug-ids sold in Jan-26
# that have no group, C-A-B = everything that appeared after Jan. Company
# stores, revenue GST-excluded, monthly since Jan-26. Uses created-at (not
# created-date) exactly as the source query does.
# --------------------------------------------------------------------------- #
SQL_REVENUE_SHEET = f"""
with a as (
    select distinct
        case when s."group" is null then 'nan' else s."group" end as "group"
    from "prod2-generico".sales s
    where date(s."created-at") between '2026-01-01' and '2026-01-31'
      and "franchisee-id" = 1),
b as (
    select distinct "drug-id" from "prod2-generico".sales s
    where date(s."created-at") between '2026-01-01' and '2026-01-31'
      and "franchisee-id" = 1 and "group" is null)
select date(date_trunc('month', "created-at")) as month,
    case when b."drug-id" is not null then 'B'
         when a."group" is not null then 'A'
         else 'C-A-B' end as fin_set,
    case when s."assortment-classification-id" in (1,2,3,4)
         then 'med' else 'non-med' end as med_flag,
    case when "company-id" in (6984, 20572) then 1 else 0 end as goodaid,
    sum("revenue-value"/COALESCE((1+((s."cgst-rate" + s."sgst-rate"
        + s."igst-rate")/100)),1)) as rev_wo_tax
from "prod2-generico".sales s
left join a on a."group" = s."group"
left join b on b."drug-id" = s."drug-id"
where "franchisee-id" = 1 and date(s."created-at") >= '2026-01-01'
  and date(s."created-at") <= '{AS_OF}'
group by 1,2,3,4 order by 1
"""


RAMP_CUMULATIVE = {1: 0.05, 2: 0.15, 3: 0.30, 4: 0.50, 5: 0.75, 6: 1.00}
PLAN_END = pd.Timestamp("2027-03-01")


def build_projection() -> pd.DataFrame:
    """Planned Additional RGM, Feb-26→Mar-27 — ramp × Factor × Jan qty model
    from the cached 'Final Sales Data Non-Med NEW – RGM' sheet (Jan-26 base,
    same convention as the Normalized actuals)."""
    xl = pd.read_excel(HERE / "data" / "cache" / "rgm_sheet.xlsx",
                       sheet_name="New SKU Pipeline", header=4)
    xl.columns = [str(c).strip() for c in xl.columns]
    xl = xl.rename(columns={xl.columns[0]: "sr"})
    xl = xl[pd.to_numeric(xl["sr"], errors="coerce").notna()]
    cols = {"Arrival Month": "arrival", "Total Jan Qty": "jan_qty",
            "RGM - GAID": "rgm_ga", "RGM - NON GAID": "rgm_nga",
            "Factor for Volume": "factor"}
    xl = xl[list(cols)].rename(columns=cols)
    for c in ("jan_qty", "rgm_ga", "rgm_nga", "factor"):
        xl[c] = pd.to_numeric(xl[c], errors="coerce")
    xl["arrival"] = pd.to_datetime(xl["arrival"], errors="coerce")
    xl = xl.dropna(subset=["arrival", "jan_qty", "rgm_ga", "rgm_nga"])
    xl["factor"] = xl["factor"].fillna(0.75)
    months = pd.date_range("2026-02-01", PLAN_END, freq="MS")
    rows = []
    for m in months:
        total = 0.0
        for _, r in xl.iterrows():
            ms = (m.year - r["arrival"].year) * 12 + (m.month - r["arrival"].month) + 1
            if ms < 1:
                continue
            ga_qty = RAMP_CUMULATIVE.get(min(ms, 6), 1.0) * r["factor"] * r["jan_qty"]
            total += ga_qty * (r["rgm_ga"] - r["rgm_nga"])
        rows.append({"month": m, "plan_rgm": total})
    return pd.DataFrame(rows)


def build_march_base(ov: pd.DataFrame) -> pd.DataFrame:
    """Req 2: every month vs frozen March-26 base (RGM & revenue, meds/non-meds)."""
    ov = ov.copy()
    ov["month"] = pd.to_datetime(ov["month"])
    base = ov[ov["month"] == MARCH_BASE]
    if base.empty:
        return pd.DataFrame()
    b = base.iloc[0]
    out = ov[ov["month"] >= MARCH_BASE].copy()
    for col, name in [("tot_rgm", "zeno_rgm"), ("ga_rgm", "ga_rgm"),
                      ("tot_rev", "zeno_rev"), ("ga_rev", "ga_rev"),
                      ("tot_rev_med", "zeno_rev_med"),
                      ("tot_rev_nonmed", "zeno_rev_nonmed"),
                      ("ga_rev_med", "ga_rev_med"),
                      ("ga_rev_nonmed", "ga_rev_nonmed")]:
        out[f"{name}_gain_vs_base"] = out[col] - b[col]
    out["base_month"] = MARCH_BASE
    return out[["month", "base_month"] +
               [c for c in out.columns if c.endswith("_gain_vs_base")]]


def build_composition(df: pd.DataFrame) -> pd.DataFrame:
    df = df.fillna(0)
    covered = df[df["rev_ga"] > 0]
    out = df.groupby("month").agg(total=("rev_all", "sum")).reset_index()
    cov = covered.groupby("month").agg(
        covered_rev=("rev_all", "sum"), ga=("rev_ga", "sum"),
        gen=("rev_gen", "sum"), eth=("rev_eth", "sum")).reset_index()
    out = out.merge(cov, on="month", how="left").fillna(0)
    out["comp_coverage_pct"] = 100 * out["covered_rev"] / out["total"]
    denom_all = out["ga"] + out["gen"] + out["eth"]
    out["ga_share_covered_pct"] = 100 * out["ga"] / denom_all.where(denom_all > 0)
    denom_gen = out["ga"] + out["gen"]
    out["ga_share_generics_pct"] = 100 * out["ga"] / denom_gen.where(denom_gen > 0)
    return out[["month", "comp_coverage_pct", "ga_share_covered_pct",
                "ga_share_generics_pct"]]


def cy_quarter(month: pd.Timestamp) -> str:
    """Calendar-year quarter, matching Rohan's PPT labels (2022Q1 = Jan-Mar)."""
    return f"{month.year}Q{(month.month - 1) // 3 + 1}"


def build_cohort(df: pd.DataFrame, variant: str) -> pd.DataFrame:
    df["first_month"] = pd.to_datetime(df["first_month"])
    df["quarter"] = df["first_month"].apply(cy_quarter)
    df["q_start"] = df["first_month"].apply(
        lambda m: pd.Timestamp(m.year, ((m.month - 1) // 3) * 3 + 1, 1))
    base = (df[df["offset"] == 0].groupby("quarter")["consumers"].sum()
            .rename("cohort_size"))
    ret = (df[df["offset"] > 0].groupby(["quarter", "offset"])["consumers"].sum()
           .reset_index())
    ret = ret.merge(base, on="quarter")
    ret["retention_pct"] = 100 * ret["consumers"] / ret["cohort_size"]
    ret["variant"] = variant
    order = (df.groupby("quarter")["first_month"].min().rename("q_min")
             .reset_index())
    ret = ret.merge(order, on="quarter")
    base_df = base.reset_index().merge(order, on="quarter")
    base_df["variant"] = variant
    return ret, base_df


def main():
    started = datetime.now()
    conn = connect()
    print("connected to Redshift")

    ov = run(conn, "overview", SQL_OVERVIEW)
    ov.to_parquet(DATA / "monthly_overview.parquet", index=False)

    comp_raw = run(conn, "composition", SQL_COMPOSITION)
    comp = build_composition(comp_raw)
    comp.to_parquet(DATA / "composition_monthly.parquet", index=False)

    gm = run(conn, "ga_consumers", SQL_GA_MONTHLY_CONSUMERS)
    firsts = run(conn, "ga_firsts", SQL_GA_FIRSTS_HIST)
    nz = run(conn, "new_zeno", SQL_NEW_ZENO)
    zc = run(conn, "zeno_consumers", SQL_ZENO_MONTHLY_CONSUMERS)
    cons = gm.merge(nz, on="month", how="left").merge(zc, on="month", how="left")
    cons["zeno_old"] = cons["zeno_consumers"] - cons["new_zeno_consumers"]
    firsts = firsts.sort_values("month")
    firsts["cumulative_ga_consumers"] = firsts["new_ga_consumers"].cumsum()
    cons = cons.merge(firsts[["month", "cumulative_ga_consumers"]], on="month",
                      how="left")
    cons["cumulative_ga_consumers"] = cons["cumulative_ga_consumers"].ffill()
    cons["ga_repeat"] = cons["ga_consumers"] - cons["ga_first_time"]
    cons["penetration_pct"] = (100 * cons["ga_consumers"]
                               / cons["cumulative_ga_consumers"])
    cons["ga_capture_new_pct"] = (100 * cons["new_zeno_bought_ga"]
                                  / cons["new_zeno_consumers"])
    cons.to_parquet(DATA / "consumers_monthly.parquet", index=False)

    rets, bases = [], []
    for variant in ("overall", "chronic", "acute"):
        cdf = run(conn, f"cohort_{variant}", sql_cohort(variant))
        r, b = build_cohort(cdf, variant)
        rets.append(r)
        bases.append(b)
    pd.concat(rets).to_parquet(DATA / "cohort_retention.parquet", index=False)
    pd.concat(bases).to_parquet(DATA / "cohort_base.parquet", index=False)

    st = run(conn, "store_share", SQL_STORE_SHARE)
    st = st.fillna(0)
    st["share_gen_pct"] = (100 * st["ga_qty"]
                           / (st["ga_qty"] + st["gen_qty"]).where(
                               (st["ga_qty"] + st["gen_qty"]) > 0))
    tot = st["ga_qty"] + st["gen_qty"] + st["eth_qty"]
    st["share_total_pct"] = 100 * st["ga_qty"] / tot.where(tot > 0)
    st.to_parquet(DATA / "store_share_monthly.parquet", index=False)

    # ---------------- V2: gain engine / SKU age / March base ---------------- #
    print("[gain_engine] running…", flush=True)
    gains = build_gain_engine(conn)
    gains.to_parquet(DATA / "ga_actuals_monthly.parquet", index=False)
    print(f"[gain_engine] {len(gains):,} pair-months, "
          f"{gains['ga_drug_id'].nunique()} pairs")

    print("[sku_age] running…", flush=True)
    split, drug_monthly = build_sku_age(conn)
    split.to_parquet(DATA / "sku_age_monthly.parquet", index=False)
    gap = build_execution_gap(drug_monthly)
    gap.to_parquet(DATA / "execution_gap.parquet", index=False)
    print(f"[sku_age] {len(split)} months; execution gap rows: {len(gap)}")

    rev = run(conn, "revenue_sheet", SQL_REVENUE_SHEET)
    rev.to_parquet(DATA / "revenue_sheet.parquet", index=False)

    print("[mtd_compare] running…", flush=True)
    mtd = build_mtd_compare(conn)
    mtd.to_parquet(DATA / "mtd_compare.parquet", index=False)
    print(f"[mtd_compare] windows {mtd['cur_start'][0]}→{mtd['cur_end'][0]} vs "
          f"{mtd['prior_start'][0]}→{mtd['prior_end'][0]}")

    conn.close()

    mb = build_march_base(ov)
    mb.to_parquet(DATA / "march_base.parquet", index=False)
    print(f"[march_base] {len(mb)} months vs {MARCH_BASE.date()} base")

    plan = build_projection()
    plan.to_parquet(DATA / "ga_plan_monthly.parquet", index=False)
    print(f"[plan] {len(plan)} months, steady-state ₹{plan['plan_rgm'].iloc[-1]/1e5:.1f}L/mo")

    # -------- V2 validation: gains vs Rohan's sheet (Actucal Glidepath) ----- #
    g = gains.copy()
    g["month"] = pd.to_datetime(g["month"])
    gm_ = g.groupby("month")["gain_rgm_norm"].sum()
    sheet_ref = {"2026-02-01": 20380.02, "2026-03-01": 52069.68,
                 "2026-04-01": 89439.22}
    print("\n============ V2 gain validation vs Rohan's sheet ============")
    for m, want in sheet_ref.items():
        got = float(gm_.get(pd.Timestamp(m), float("nan")))
        diff = 100 * (got - want) / want
        flag = "✓" if abs(diff) <= 3 else ("~" if abs(diff) <= 10 else "✗")
        print(f"{flag} gain_rgm_norm {m[:7]}  computed {got:12,.0f}  sheet {want:12,.0f}  ({diff:+.1f}%)")

    # ---------------- Dec-25 validation vs deck ---------------- #
    ov["month"] = pd.to_datetime(ov["month"])
    dec = ov[ov["month"] == "2025-12-01"].iloc[0]
    comp["month"] = pd.to_datetime(comp["month"])
    dcomp = comp[comp["month"] == "2025-12-01"].iloc[0]
    cons["month"] = pd.to_datetime(cons["month"])
    dcons = cons[cons["month"] == "2025-12-01"].iloc[0]
    checks = [
        ("GA Sales (Cr)", dec.ga_rev / 1e7, 5.86),
        ("Zeno Revenue (Cr)", dec.tot_rev / 1e7, 22.56),
        ("GA Share %", 100 * dec.ga_rev / dec.tot_rev, 26.0),
        ("GA Share Meds %", 100 * dec.ga_rev_med / dec.tot_rev_med, 30.8),
        ("GA Share Non-Meds %", 100 * dec.ga_rev_nonmed / dec.tot_rev_nonmed, 10.9),
        ("GA GMV Share %", 100 * dec.ga_mrp / dec.tot_mrp, 42.1),
        ("GA SKUs sold (deck=WH 462)", dec.ga_skus_sold, 462),
        ("Comp Coverage %", dcomp.comp_coverage_pct, 45.9),
        ("GA/(GEN+ETH) %", dcomp.ga_share_covered_pct, 56.2),
        ("GA/(GA+GEN) %", dcomp.ga_share_generics_pct, 90.7),
        ("GA Consumers", dcons.ga_consumers, 205626),
        ("Penetration %", dcons.penetration_pct, 13.4),
        ("GA Margin %", 100 * dec.ga_rgm / dec.ga_rev, 74.4),
    ]
    print("\n================ Dec-25 validation vs deck ================")
    rows = []
    for name, got, want in checks:
        diff = 100 * (float(got) - want) / want if want else 0
        flag = "✓" if abs(diff) <= 2 else ("~" if abs(diff) <= 6 else "✗")
        print(f"{flag} {name:34s} computed {float(got):12,.2f}   deck {want:12,.2f}   ({diff:+.1f}%)")
        rows.append({"kpi": name, "computed": float(got), "deck": want,
                     "diff_pct": round(diff, 2), "flag": flag})
    pd.DataFrame(rows).to_parquet(DATA / "validation.parquet", index=False)

    meta = {"generated_at": datetime.now().isoformat(timespec="seconds"),
            "coverage_from": str(pd.to_datetime(ov["month"]).min().date()),
            "coverage_to": AS_OF,
            "runtime_min": round((datetime.now() - started).seconds / 60, 1)}
    (DATA / "snapshot_meta.json").write_text(json.dumps(meta, indent=2))
    print(f"\ndone in {meta['runtime_min']} min → {DATA}")


if __name__ == "__main__":
    main()
