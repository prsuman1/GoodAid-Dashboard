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
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import psycopg2
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
load_dotenv(HERE / ".env")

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
where s."bill-flag" = 'gross'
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
    group by 1
)
select first_ga_month as month, count(*) as new_ga_consumers
from ga_pm group by 1 order by 1
"""

SQL_NEW_ZENO = f"""
with new_pat as (
    select s."patient-id" as pid,
        min(date_trunc('month', s."first-bill-date")::date) as first_month
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and s."patient-id" is not null
      and s."first-bill-date" is not null
    group by 1
),
ga_pm as (
    select s."patient-id" as pid,
        date_trunc('month', s."created-date")::date as month
    from "prod2-generico".sales s
    where s."bill-flag" = 'gross' and {IS_GA} and s."patient-id" is not null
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
      and s."created-date" >= '2025-01-01'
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
    group by 1
)
select count(*) as ga_first_time from fga where d between '{start}' and '{end}'
"""


def build_mtd_compare(conn) -> pd.DataFrame:
    data_max = pd.read_sql(
        'select max("created-date") as d from "prod2-generico".sales '
        "where \"bill-flag\" = 'gross'", conn)["d"].iloc[0]
    data_max = pd.Timestamp(data_max)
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


def fy_quarter(month: pd.Timestamp) -> str:
    fy_month = (month.month - 4) % 12
    q = fy_month // 3 + 1
    year = month.year if month.month >= 4 else month.year - 1
    return f"FY{str(year + 1)[-2:]} Q{q}"


def build_cohort(df: pd.DataFrame, variant: str) -> pd.DataFrame:
    df["first_month"] = pd.to_datetime(df["first_month"])
    df["quarter"] = df["first_month"].apply(fy_quarter)
    df["q_start"] = df["first_month"].apply(
        lambda m: pd.Timestamp(m.year if m.month >= 4 else m.year - 1, 4, 1))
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
    cons = gm.merge(nz, on="month", how="left")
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

    print("[mtd_compare] running…", flush=True)
    mtd = build_mtd_compare(conn)
    mtd.to_parquet(DATA / "mtd_compare.parquet", index=False)
    print(f"[mtd_compare] windows {mtd['cur_start'][0]}→{mtd['cur_end'][0]} vs "
          f"{mtd['prior_start'][0]}→{mtd['prior_end'][0]}")

    conn.close()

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
            "coverage_to": str(date.today()),
            "runtime_min": round((datetime.now() - started).seconds / 60, 1)}
    (DATA / "snapshot_meta.json").write_text(json.dumps(meta, indent=2))
    print(f"\ndone in {meta['runtime_min']} min → {DATA}")


if __name__ == "__main__":
    main()
