"""GoodAid Business Review — v1 dashboard.

Reads only local parquet snapshots (see snapshot.py). Every KPI's definition
comes from kpi_registry.py and is surfaced next to the number itself, so the
dashboard is self-explanatory to someone who has never seen this business.
"""

import hmac
import json
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv

from kpi_registry import KPIS, MILESTONES, NOT_IN_V1, VALIDATION_NOTES

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
load_dotenv(HERE / ".env")

# ----------------------------------------------------------------- palette --
# Validated with the dataviz six-checks script (light mode, surface #fcfcfb):
# green -> blue -> orange -> violet, all checks pass.
C = {
    "ga": "#008300",        # series 1 — GoodAid (brand green)
    "zeno": "#2a78d6",      # series 2 — Zeno total
    "s3": "#eb6834",        # series 3
    "s4": "#4a3aa7",        # series 4
    "ink": "#0b0b0b",
    "ink2": "#52514e",
    "muted": "#898781",
    "grid": "#e1e0d9",
    "surface": "#fcfcfb",
    "good": "#0ca30c",
    "warn": "#fab219",
    "crit": "#d03b3b",
}
SEQ_GREEN = ["#e7f3e7", "#c2e0c2", "#9ccd9c", "#74b974", "#4aa54a", "#1d9222",
             "#008300", "#006300"]

st.set_page_config(page_title="GoodAid Business Review", page_icon="🟢",
                   layout="wide", initial_sidebar_state="expanded")

# --------------------------------------------------------------------- css --
st.markdown("""
<style>
  html, body, [class*="css"] { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }
  .block-container { padding-top: 2.6rem; max-width: 1400px; }
  h1, h2, h3 { letter-spacing: -0.01em; }

  .ga-hero { display:flex; align-items:baseline; gap:.6rem; margin-bottom:.2rem; }
  .ga-hero .brand { font-size:1.9rem; font-weight:800; color:#0b0b0b; }
  .ga-hero .brand b { color:#008300; }
  .ga-hero .sub { color:#898781; font-size:.95rem; }

  .kpi-card { background:#fcfcfb; border:1px solid rgba(11,11,11,0.10);
              border-radius:14px; padding:14px 16px 12px; height:100%; }
  .kpi-card .lbl { color:#52514e; font-size:.78rem; font-weight:600;
                   text-transform:uppercase; letter-spacing:.04em; }
  .kpi-card .val { color:#0b0b0b; font-size:1.9rem; font-weight:750; line-height:1.15; }
  .kpi-card .unit { font-size:1.0rem; color:#52514e; font-weight:600; }
  .kpi-card .delta-up { color:#006300; font-size:.82rem; font-weight:650; }
  .kpi-card .delta-dn { color:#d03b3b; font-size:.82rem; font-weight:650; }
  .kpi-card .delta-nt { color:#898781; font-size:.82rem; }

  .badge { display:inline-block; padding:1px 8px; border-radius:999px;
           font-size:.68rem; font-weight:700; letter-spacing:.02em; vertical-align:middle; }
  .badge-verified { background:#e7f3e7; color:#006300; border:1px solid #b8dcb8; }
  .badge-close { background:#fdf3d7; color:#7a5b00; border:1px solid #f0dd9d; }
  .badge-assumption { background:#f0ecfb; color:#4a3aa7; border:1px solid #d5cdf2; }

  .def-box { background:#f9f9f7; border-left:3px solid #008300; border-radius:0 8px 8px 0;
             padding:10px 14px; margin:2px 0 8px; font-size:.88rem; color:#0b0b0b; }
  .def-box .formula { font-family:ui-monospace, Menlo, monospace; font-size:.78rem;
                      color:#52514e; display:block; margin-top:6px; }
  .def-box .src { color:#898781; font-size:.74rem; }

  .stTabs [data-baseweb="tab"] { font-weight:600; }
  div[data-testid="stPopover"] > div > button { border-radius:999px; }
</style>
""", unsafe_allow_html=True)


# ------------------------------------------------------------------- login --
def check_login() -> bool:
    if os.environ.get("DASH_DISABLE_AUTH") == "1":   # local dev/screenshots only
        return True
    if st.session_state.get("authed"):
        return True
    users = {}
    i = 1
    while os.environ.get(f"DASH_USER_{i}"):
        u, _, p = os.environ[f"DASH_USER_{i}"].partition(":")
        users[u.strip()] = p.strip()
        i += 1
    st.markdown('<div class="ga-hero"><span class="brand">🟢 <b>GOODAID</b> Business Review</span></div>',
                unsafe_allow_html=True)
    st.caption("Private dashboard — sign in to continue.")
    with st.form("login"):
        u = st.text_input("Username")
        p = st.text_input("Password", type="password")
        ok = st.form_submit_button("Sign in", type="primary")
    if ok:
        if u in users and hmac.compare_digest(p, users[u]):
            st.session_state["authed"] = True
            st.rerun()
        st.error("Wrong username or password.")
    return False


if not check_login():
    st.stop()


# -------------------------------------------------------------------- data --
@st.cache_data(show_spinner=False)
def load():
    d = {name: pd.read_parquet(DATA / f"{name}.parquet") for name in
         ["monthly_overview", "composition_monthly", "consumers_monthly",
          "cohort_retention", "cohort_base", "store_share_monthly", "validation"]}
    for name in ("ga_actuals_monthly", "sku_age_monthly", "execution_gap",
                 "march_base", "ga_plan_monthly",
                 "revenue_sheet"):                    # V2 tables (optional)
        p = DATA / f"{name}.parquet"
        d[name] = pd.read_parquet(p) if p.exists() else pd.DataFrame()
    for key in ("monthly_overview", "composition_monthly", "consumers_monthly",
                "store_share_monthly", "ga_actuals_monthly", "sku_age_monthly",
                "march_base"):
        if len(d[key]) and "month" in d[key].columns:
            d[key]["month"] = pd.to_datetime(d[key]["month"])
    meta = json.loads((DATA / "snapshot_meta.json").read_text())
    return d, meta


D, META = load()
OV, COMP, CONS = D["monthly_overview"], D["composition_monthly"], D["consumers_monthly"]
RET, BASE, STORES = D["cohort_retention"], D["cohort_base"], D["store_share_monthly"]
VAL = D["validation"]
LAST_FULL = OV["month"].max() - pd.offsets.MonthBegin(1)   # last complete month


# ----------------------------------------------------------------- helpers --
def fmt_cr(x):    return f"{x/1e7:,.2f}"
def fmt_lakh(x):  return f"{x/1e5:,.2f}"
def fmt_pct(x):   return f"{x:,.1f}"
def fmt_int(x):   return f"{x:,.0f}"


def badge(status: str) -> str:
    label = {"verified": "✓ deck-verified", "close": "≈ verified ±1pp",
             "assumption": "assumption"}[status]
    return f'<span class="badge badge-{status}">{label}</span>'


def definition(key: str):
    """The ⓘ content for one KPI — identical wherever the KPI appears."""
    k = KPIS[key]
    st.markdown(
        f"**{k['name']}** {badge(k['status'])}"
        f'<div class="def-box">{k["plain"]}'
        f'<span class="formula">Formula: {k["formula"]}</span>'
        f'<span class="src">Source: {k["source"]}'
        + (f' · {k["note"]}' if k["note"] else "") + "</span></div>",
        unsafe_allow_html=True)


def kpi_card(col, key, value, prev=None, fmt=fmt_pct, unit="", good_up=True,
             delta_label="MoM"):
    k = KPIS[key]
    delta_html = '<span class="delta-nt">—</span>'
    if prev not in (None, 0) and pd.notna(prev):
        ch = (value - prev) / abs(prev) * 100
        cls = "delta-up" if (ch >= 0) == good_up else "delta-dn"
        arrow = "▲" if ch >= 0 else "▼"
        delta_html = f'<span class="{cls}">{arrow} {abs(ch):.1f}% {delta_label}</span>'
    with col:
        st.markdown(
            f'<div class="kpi-card"><div class="lbl">{k["name"]}</div>'
            f'<div class="val">{fmt(value)}<span class="unit"> {unit}</span></div>'
            f'{delta_html}</div>', unsafe_allow_html=True)
        with st.popover("ⓘ what is this?", width="stretch"):
            definition(key)


def base_fig(height=330):
    fig = go.Figure()
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=28, b=8),
        paper_bgcolor=C["surface"], plot_bgcolor=C["surface"],
        font=dict(family='system-ui, -apple-system, "Segoe UI", sans-serif',
                  color=C["ink2"], size=12),
        hovermode="x unified",
        legend=dict(orientation="h", y=1.12, x=0, font=dict(size=12)),
        xaxis=dict(showgrid=False, linecolor=C["grid"], tickfont=dict(color=C["muted"])),
        yaxis=dict(gridcolor=C["grid"], zerolinecolor=C["grid"],
                   tickfont=dict(color=C["muted"])),
    )
    return fig


def line(fig, df, y, name, color, dash=None, pct=False):
    fig.add_trace(go.Scatter(
        x=df["month"], y=df[y], name=name, mode="lines",
        line=dict(color=color, width=2, dash=dash),
        hovertemplate="%{y:,.1f}" + ("%" if pct else "") + "<extra>" + name + "</extra>"))
    return fig


def month_label(m):  return pd.Timestamp(m).strftime("%b %y")


# ------------------------------------------------------------------ header --
st.markdown(
    '<div class="ga-hero"><span class="brand">🟢 <b>GOODAID</b> Business Review</span>'
    f'<span class="sub">auto-refreshed from Redshift · data {META["coverage_from"]} → '
    f'{META["coverage_to"]} · snapshot {META["generated_at"][:16].replace("T", " ")}</span></div>',
    unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### 🟢 GOODAID")
    st.caption("Zeno Health's own private-label brand. This dashboard replaces "
               "the manual monthly business-review deck.")
    months = sorted(OV["month"].unique())
    default_start = months[max(0, len(months) - 25)]
    start, end = st.select_slider(
        "Month range", options=months, value=(default_start, months[-1]),
        format_func=month_label)
    st.caption("The latest month is month-to-date (MTD) until it completes.")
    n_ver = sum(1 for k in KPIS.values() if k["status"] == "verified")
    n_close = sum(1 for k in KPIS.values() if k["status"] == "close")
    n_ass = sum(1 for k in KPIS.values() if k["status"] == "assumption")
    st.markdown("**Definition status**")
    st.markdown(f"{badge('verified')} {n_ver} &nbsp; {badge('close')} {n_close} "
                f"&nbsp; {badge('assumption')} {n_ass}", unsafe_allow_html=True)
    st.caption("Every number carries an ⓘ — open it for a plain-language "
               "definition, the exact formula, and its verification status. "
               "Full glossary in the 📖 Definitions tab.")
    if st.button("Log out"):
        st.session_state.clear()
        st.rerun()

ov = OV[(OV["month"] >= start) & (OV["month"] <= end)].copy()
comp = COMP[(COMP["month"] >= start) & (COMP["month"] <= end)].copy()
cons = CONS[(CONS["month"] >= start) & (CONS["month"] <= end)].copy()

ov["ga_share"] = 100 * ov["ga_rev"] / ov["tot_rev"]
ov["ga_share_meds"] = 100 * ov["ga_rev_med"] / ov["tot_rev_med"]
ov["ga_share_nonmeds"] = 100 * ov["ga_rev_nonmed"] / ov["tot_rev_nonmed"]
ov["gmv_share"] = 100 * ov["ga_mrp"] / ov["tot_mrp"]
ov["ga_margin"] = 100 * ov["ga_rgm"] / ov["ga_rev"]
ov["rgm_share"] = 100 * ov["ga_rgm"] / ov["tot_rgm"]

cur = ov.iloc[-1]
prv = ov.iloc[-2] if len(ov) > 1 else None
mtd = " (MTD)" if pd.Timestamp(cur["month"]).to_period("M") == pd.Timestamp.today().to_period("M") else ""

# MTD-fair comparison: when the latest month is incomplete, delta chips compare
# against the SAME day-window of the previous month (never 29 days vs 31).
MTD_FAIR, FAIR_LBL = {}, "MoM"
_mtd_path = DATA / "mtd_compare.parquet"
if mtd and _mtd_path.exists():
    _m = pd.read_parquet(_mtd_path).iloc[0]
    if not _m["month_complete"] and pd.Timestamp(_m["cur_start"]) == pd.Timestamp(cur["month"]):
        MTD_FAIR = {
            "ga_sales": _m["prior_ga_rev"],
            "ga_share": 100 * _m["prior_ga_rev"] / _m["prior_tot_rev"],
            "ga_gmv_share": 100 * _m["prior_ga_mrp"] / _m["prior_tot_mrp"],
            "ga_margin_pct": 100 * _m["prior_ga_rgm"] / _m["prior_ga_rev"],
            "ga_rgm": _m["prior_ga_rgm"],
            "ga_rgm_share": 100 * _m["prior_ga_rgm"] / _m["prior_tot_rgm"],
            "ga_skus_sold": _m["prior_ga_skus_sold"],
            "ga_consumers": _m["prior_ga_consumers"],
            "ga_first_time": _m["prior_ga_first_time"],
        }
        _d1 = pd.Timestamp(_m["prior_start"]).strftime("%-d")
        _d2 = pd.Timestamp(_m["prior_end"]).strftime("%-d %b")
        FAIR_LBL = f"vs {_d1}–{_d2}"


def fair_prev(key, default):
    """Same-day-window prior value when the month is MTD, else standard MoM."""
    return MTD_FAIR.get(key, default)

GAINS, SKUAGE = D["ga_actuals_monthly"], D["sku_age_monthly"]
EXECGAP, MARCHB = D["execution_gap"], D["march_base"]
PLAN = D["ga_plan_monthly"]
if len(PLAN):
    PLAN["month"] = pd.to_datetime(PLAN["month"])
REVSHEET = D["revenue_sheet"]
if len(REVSHEET):
    REVSHEET["month"] = pd.to_datetime(REVSHEET["month"])

TABS = st.tabs(["📊 Overview", "🧪 Composition & Assortment", "👥 Consumers",
                "📈 Cohorts", "🏬 Stores", "💰 Margins & Milestones",
                "🚀 Growth Engine — Actuals", "📐 Growth Engine — Normalized",
                "🧬 SKU Engine", "📑 Revenue Sheet", "📖 Definitions"])

# ================================================================ overview ==
with TABS[0]:
    st.markdown(f"#### {month_label(cur['month'])}{mtd} at a glance")
    if MTD_FAIR:
        st.caption(f"⚖️ Month in progress — change chips compare like-for-like "
                   f"against the same days of last month ({FAIR_LBL.replace('vs ', '')}), "
                   f"never a partial month against a full one.")
    c1, c2, c3, c4 = st.columns(4)
    kpi_card(c1, "ga_sales", cur["ga_rev"],
             fair_prev("ga_sales", prv["ga_rev"] if prv is not None else None),
             fmt_cr, "₹ Cr", delta_label=FAIR_LBL)
    kpi_card(c2, "ga_share", cur["ga_share"],
             fair_prev("ga_share", prv["ga_share"] if prv is not None else None),
             fmt_pct, "%", delta_label=FAIR_LBL)
    kpi_card(c3, "ga_gmv_share", cur["gmv_share"],
             fair_prev("ga_gmv_share", prv["gmv_share"] if prv is not None else None),
             fmt_pct, "%", delta_label=FAIR_LBL)
    kpi_card(c4, "ga_margin_pct", cur["ga_margin"],
             fair_prev("ga_margin_pct", prv["ga_margin"] if prv is not None else None),
             fmt_pct, "%", delta_label=FAIR_LBL)

    st.markdown("&nbsp;")
    left, right = st.columns(2)
    with left:
        st.markdown("**GA sales vs Zeno total revenue** (₹ Cr, GST-excluded)")
        fig = base_fig()
        fig.add_trace(go.Bar(x=ov["month"], y=ov["ga_rev"] / 1e7, name="GoodAid",
                             marker=dict(color=C["ga"], line=dict(width=0)),
                             hovertemplate="₹%{y:.2f} Cr<extra>GoodAid</extra>"))
        line(fig, ov.assign(tot_cr=ov["tot_rev"] / 1e7), "tot_cr", "Zeno total", C["zeno"])
        st.plotly_chart(fig, width="stretch")
        with st.expander("ⓘ definitions"):
            definition("ga_sales"); definition("zeno_revenue")
    with right:
        st.markdown("**GoodAid share of Zeno revenue** (%)")
        fig = base_fig()
        line(fig, ov, "ga_share", "Overall share", C["ga"], pct=True)
        line(fig, ov, "ga_share_meds", "Within medicines", C["zeno"], pct=True)
        line(fig, ov, "ga_share_nonmeds", "Within non-medicines", C["s3"], pct=True)
        st.plotly_chart(fig, width="stretch")
        with st.expander("ⓘ definitions"):
            definition("ga_share"); definition("ga_share_meds"); definition("ga_share_nonmeds")

    st.markdown("**GMV share — GoodAid at sticker (MRP) value** (%)")
    fig = base_fig(260)
    line(fig, ov, "gmv_share", "GA GMV share", C["ga"], pct=True)
    st.plotly_chart(fig, width="stretch")
    with st.expander("ⓘ definition"):
        definition("ga_gmv_share")

# ============================================================= composition ==
with TABS[1]:
    st.markdown("#### How much of the market GoodAid covers — and how well it wins there")
    c1, c2, c3, c4 = st.columns(4)
    ccur = comp.iloc[-1]; cprv = comp.iloc[-2] if len(comp) > 1 else None
    kpi_card(c1, "comp_coverage", ccur["comp_coverage_pct"],
             cprv["comp_coverage_pct"] if cprv is not None else None, fmt_pct, "%")
    kpi_card(c2, "ga_share_covered", ccur["ga_share_covered_pct"],
             cprv["ga_share_covered_pct"] if cprv is not None else None, fmt_pct, "%")
    kpi_card(c3, "ga_share_generics", ccur["ga_share_generics_pct"],
             cprv["ga_share_generics_pct"] if cprv is not None else None, fmt_pct, "%")
    kpi_card(c4, "ga_skus_sold", cur["ga_skus_sold"],
             fair_prev("ga_skus_sold", prv["ga_skus_sold"] if prv is not None else None),
             fmt_int, "SKUs", delta_label=FAIR_LBL)

    st.markdown("&nbsp;")
    left, right = st.columns(2)
    with left:
        st.markdown("**The composition funnel** (%)")
        fig = base_fig()
        line(fig, comp, "comp_coverage_pct", "Coverage of Zeno demand", C["s3"], pct=True)
        line(fig, comp, "ga_share_covered_pct", "GA share where present", C["zeno"], pct=True)
        line(fig, comp, "ga_share_generics_pct", "GA share of generics", C["ga"], pct=True)
        st.plotly_chart(fig, width="stretch")
        st.caption("Read top-down: how much demand GA could serve → how much it wins "
                   "vs everyone → how completely it has replaced other generics.")
        with st.expander("ⓘ definitions"):
            definition("comp_coverage"); definition("ga_share_covered"); definition("ga_share_generics")
    with right:
        st.markdown("**GA SKUs sold per month** (count)")
        fig = base_fig()
        fig.add_trace(go.Bar(x=ov["month"], y=ov["ga_skus_sold"], name="SKUs sold",
                             marker=dict(color=C["ga"]),
                             hovertemplate="%{y}<extra>SKUs sold</extra>"))
        fig.add_hline(y=430, line=dict(color=C["s4"], width=2, dash="dot"),
                      annotation_text="promise: 430 @ WH",
                      annotation_position="bottom left",
                      annotation_font_color=C["s4"])
        st.plotly_chart(fig, width="stretch")
        with st.expander("ⓘ definition"):
            definition("ga_skus_sold")

# =============================================================== consumers ==
with TABS[2]:
    st.markdown("#### Who buys GoodAid")
    ccur = cons.iloc[-1]; cprv = cons.iloc[-2] if len(cons) > 1 else None
    c1, c2, c3, c4 = st.columns(4)
    kpi_card(c1, "ga_consumers", ccur["ga_consumers"],
             fair_prev("ga_consumers", cprv["ga_consumers"] if cprv is not None else None),
             fmt_int, "", delta_label=FAIR_LBL)
    kpi_card(c2, "ga_first_time", ccur["ga_first_time"],
             fair_prev("ga_first_time", cprv["ga_first_time"] if cprv is not None else None),
             fmt_int, "", delta_label=FAIR_LBL)
    kpi_card(c3, "ga_cumulative", ccur["cumulative_ga_consumers"],
             cprv["cumulative_ga_consumers"] if cprv is not None else None, fmt_lakh, "lakh")
    pen_prev = (100 * MTD_FAIR["ga_consumers"] / cprv["cumulative_ga_consumers"]
                if MTD_FAIR and cprv is not None else
                (cprv["penetration_pct"] if cprv is not None else None))
    kpi_card(c4, "ga_penetration", ccur["penetration_pct"], pen_prev,
             fmt_pct, "%", delta_label=FAIR_LBL)

    st.markdown("&nbsp;")
    left, right = st.columns(2)
    with left:
        st.markdown("**Monthly GoodAid consumers — first-time vs repeat**")
        fig = base_fig()
        fig.add_trace(go.Bar(x=cons["month"], y=cons["ga_repeat"], name="Repeat",
                             marker=dict(color=C["ga"]),
                             hovertemplate="%{y:,.0f}<extra>Repeat</extra>"))
        fig.add_trace(go.Bar(x=cons["month"], y=cons["ga_first_time"], name="First-time",
                             marker=dict(color="#9ccd9c"),
                             hovertemplate="%{y:,.0f}<extra>First-time</extra>"))
        fig.update_layout(barmode="stack", bargap=0.25)
        st.plotly_chart(fig, width="stretch")
        with st.expander("ⓘ definitions"):
            definition("ga_consumers"); definition("ga_first_time"); definition("ga_repeat")
    with right:
        st.markdown("**GA capture of brand-new Zeno customers** (%)")
        fig = base_fig()
        line(fig, cons, "ga_capture_new_pct", "Capture of new customers", C["zeno"], pct=True)
        st.plotly_chart(fig, width="stretch")
        with st.expander("ⓘ definitions"):
            definition("new_zeno_consumers"); definition("ga_capture_new")

    if "zeno_consumers" in cons.columns and cons["zeno_consumers"].notna().any():
        st.markdown("#### New vs New · Old vs Old — GoodAid inside the Zeno base")
        left, right = st.columns(2)
        with left:
            st.markdown("**NEW consumers — Zeno overall vs first-time GoodAid**")
            fig = base_fig()
            fig.add_trace(go.Bar(x=cons["month"], y=cons["new_zeno_consumers"],
                                 name="New at Zeno (overall)",
                                 marker=dict(color=C["zeno"]),
                                 hovertemplate="%{y:,.0f}<extra>New at Zeno</extra>"))
            fig.add_trace(go.Bar(x=cons["month"], y=cons["ga_first_time"],
                                 name="New to GoodAid (1st-time)",
                                 marker=dict(color=C["ga"]),
                                 hovertemplate="%{y:,.0f}<extra>New to GoodAid</extra>"))
            fig.update_layout(barmode="group", bargap=0.25)
            st.plotly_chart(fig, width="stretch", key="nvn_chart")
            nn = 100 * cons["ga_first_time"] / cons["new_zeno_consumers"]
            st.caption(f"New-vs-new ratio, latest month: "
                       f"**{nn.iloc[-1]:.0f}%** — note: 1st-time GA includes "
                       f"existing Zeno customers trying GoodAid for the first "
                       f"time, so this can exceed 100%.")
        with right:
            st.markdown("**OLD consumers — Zeno overall vs repeat GoodAid**")
            fig = base_fig()
            fig.add_trace(go.Bar(x=cons["month"], y=cons["zeno_old"],
                                 name="Old at Zeno (overall)",
                                 marker=dict(color=C["zeno"]),
                                 hovertemplate="%{y:,.0f}<extra>Old at Zeno</extra>"))
            fig.add_trace(go.Bar(x=cons["month"], y=cons["ga_repeat"],
                                 name="Repeat GoodAid",
                                 marker=dict(color=C["ga"]),
                                 hovertemplate="%{y:,.0f}<extra>Repeat GoodAid</extra>"))
            fig.update_layout(barmode="group", bargap=0.25)
            st.plotly_chart(fig, width="stretch", key="ovo_chart")
            oo = 100 * cons["ga_repeat"] / cons["zeno_old"]
            st.caption(f"Old-vs-old capture, latest month: **{oo.iloc[-1]:.0f}%** "
                       f"of Zeno's returning customers bought GoodAid.")
        with st.expander("ⓘ definitions"):
            definition("new_vs_new"); definition("old_vs_old")

    st.markdown("**Ever-reached base and monthly penetration**")
    left, right = st.columns(2)
    with left:
        fig = base_fig(260)
        line(fig, cons.assign(cum_l=cons["cumulative_ga_consumers"] / 1e5),
             "cum_l", "Cumulative consumers (lakh)", C["ga"])
        st.plotly_chart(fig, width="stretch")
    with right:
        fig = base_fig(260)
        line(fig, cons, "penetration_pct", "Penetration %", C["s4"], pct=True)
        st.plotly_chart(fig, width="stretch")
    with st.expander("ⓘ definitions"):
        definition("ga_cumulative"); definition("ga_penetration")

# ================================================================= cohorts ==
with TABS[3]:
    st.markdown("#### Do GoodAid customers come back?")
    with st.expander("ⓘ how to read this table", expanded=False):
        definition("cohort_retention")
    variant = st.radio("Consumer type", ["overall", "chronic", "acute"],
                       horizontal=True, format_func=str.title)
    r = RET[RET["variant"] == variant].copy()
    b = BASE[(BASE["variant"] == variant) & (BASE["cohort_size"] >= 100)].copy()
    max_off = 15
    r = r[r["offset"] <= max_off]
    piv = (r.pivot_table(index="quarter", columns="offset", values="retention_pct")
             .reindex(b.sort_values("q_min")["quarter"]))
    sizes = b.set_index("quarter")["cohort_size"].reindex(piv.index)
    txt = piv.round(0).astype("Int64").astype(object).where(piv.notna(), "")
    heat = go.Figure(go.Heatmap(
        z=piv.values, x=[f"M+{c}" for c in piv.columns],
        y=[f"{q}  ·  {s:,.0f}" for q, s in zip(piv.index, sizes)],
        colorscale=[[i / (len(SEQ_GREEN) - 1), c] for i, c in enumerate(SEQ_GREEN)],
        zmin=0, zmax=max(30, float(pd.DataFrame(piv).max().max() or 30)),
        text=txt.values, texttemplate="%{text}", hoverongaps=False,
        textfont=dict(size=10, color=C["ink2"]),
        hovertemplate="%{y}<br>%{x}: %{z:.1f}% still buying GA<extra></extra>",
        colorbar=dict(title="%", outlinewidth=0)))
    heat.update_layout(
        height=max(420, 24 * len(piv) + 120), margin=dict(l=8, r=8, t=10, b=8),
        paper_bgcolor=C["surface"], plot_bgcolor=C["surface"],
        font=dict(family="system-ui, sans-serif", size=11, color=C["ink2"]),
        yaxis=dict(autorange="reversed", title="Cohort (calendar quarter · size)"),
        xaxis=dict(title="Months after first GoodAid purchase", side="top"))
    st.plotly_chart(heat, width="stretch")
    st.caption("Each row is everyone whose FIRST GoodAid purchase fell in that quarter. "
               "Cells show the % of them buying GoodAid again N months later. "
               "Darker green = stronger retention.")

# ================================================================== stores ==
with TABS[4]:
    st.markdown("#### GoodAid adoption store by store (company stores)")
    sm = sorted(STORES["month"].unique())
    sel = st.select_slider("Month", options=sm, value=sm[-1], format_func=month_label)
    s = STORES[STORES["month"] == sel].copy()

    bins = [-0.001, 0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 99.999, 100]
    labels = ["Zero", "0–9%", "10–19%", "20–29%", "30–39%", "40–49%",
              "50–59%", "60–69%", "70–79%", "80–89%", "90–99%", "100%"]
    c1, c2 = st.columns(2)
    for col, metric, key, color in (
            (c1, "share_gen_pct", "store_share_gen", C["ga"]),
            (c2, "share_total_pct", "store_share_total", C["zeno"])):
        with col:
            st.markdown(f"**{KPIS[key]['name'].replace('Store ', '')}** — stores per band")
            cut = pd.cut(s[metric].fillna(0), bins=bins, labels=labels)
            counts = cut.value_counts().reindex(labels).fillna(0)
            fig = base_fig(300)
            fig.add_trace(go.Bar(x=labels, y=counts.values, marker=dict(color=color),
                                 hovertemplate="%{y:.0f} stores<extra>%{x}</extra>"))
            fig.update_layout(showlegend=False, bargap=0.25)
            st.plotly_chart(fig, width="stretch")
            with st.expander("ⓘ definition"):
                definition(key)

    zero = s[(s["ga_qty"] == 0) | s["share_gen_pct"].isna()]
    st.markdown(f"**{len(s):,} stores in {month_label(sel)}** · "
                f"median GA share in generics **{s['share_gen_pct'].median():.0f}%** · "
                f"<span style='color:{C['crit']};font-weight:650'>{len(zero)} store(s) "
                f"with zero GoodAid sales</span>", unsafe_allow_html=True)
    tbl = (s[["store_name", "ga_qty", "gen_qty", "eth_qty",
              "share_gen_pct", "share_total_pct"]]
           .rename(columns={"store_name": "Store", "ga_qty": "GA units",
                            "gen_qty": "Generic units", "eth_qty": "Ethical units",
                            "share_gen_pct": "GA share in Generic %",
                            "share_total_pct": "GA share in Total %"})
           .sort_values("GA share in Generic %", ascending=False))
    st.dataframe(tbl, width="stretch", hide_index=True,
                 column_config={
                     "GA share in Generic %": st.column_config.ProgressColumn(
                         format="%.0f%%", min_value=0, max_value=100),
                     "GA share in Total %": st.column_config.ProgressColumn(
                         format="%.0f%%", min_value=0, max_value=100)})

# ================================================================= margins ==
with TABS[5]:
    st.markdown("#### The money GoodAid actually makes")
    c1, c2, c3 = st.columns(3)
    kpi_card(c1, "ga_rgm", cur["ga_rgm"],
             fair_prev("ga_rgm", prv["ga_rgm"] if prv is not None else None),
             fmt_lakh, "₹ lakh", delta_label=FAIR_LBL)
    kpi_card(c2, "ga_margin_pct", cur["ga_margin"],
             fair_prev("ga_margin_pct", prv["ga_margin"] if prv is not None else None),
             fmt_pct, "%", delta_label=FAIR_LBL)
    kpi_card(c3, "ga_rgm_share", cur["rgm_share"],
             fair_prev("ga_rgm_share", prv["rgm_share"] if prv is not None else None),
             fmt_pct, "%", delta_label=FAIR_LBL)

    st.markdown("&nbsp;")
    left, right = st.columns(2)
    with left:
        st.markdown("**GA gross margin earned per month** (₹ lakh)")
        fig = base_fig()
        fig.add_trace(go.Bar(x=ov["month"], y=ov["ga_rgm"] / 1e5, name="GA RGM",
                             marker=dict(color=C["ga"]),
                             hovertemplate="₹%{y:.1f} L<extra>GA RGM</extra>"))
        st.plotly_chart(fig, width="stretch")
        st.caption("Note: the deck's 'RGM goal' (₹11–30 L) is the INCREMENTAL "
                   "'Additional Zeno RGM' — now tracked properly in the "
                   "🚀 Growth Engine tab — not the total GA gross margin shown here.")
    with right:
        st.markdown("**Margin quality** (%)")
        fig = base_fig()
        line(fig, ov, "ga_margin", "GA margin %", C["ga"], pct=True)
        line(fig, ov, "rgm_share", "GA share of Zeno RGM", C["zeno"], pct=True)
        st.plotly_chart(fig, width="stretch")
    with st.expander("ⓘ definitions"):
        definition("ga_rgm"); definition("ga_margin_pct"); definition("ga_rgm_share")

    st.markdown("**GA RGM vs Zeno total RGM — month on month** (₹ Cr)")
    fig = base_fig(320)
    fig.add_trace(go.Bar(x=ov["month"], y=ov["ga_rgm"] / 1e7, name="GoodAid RGM",
                         marker=dict(color=C["ga"]),
                         hovertemplate="₹%{y:.2f} Cr<extra>GoodAid RGM</extra>"))
    line(fig, ov.assign(zr=ov["tot_rgm"] / 1e7), "zr", "Zeno total RGM", C["zeno"])
    st.plotly_chart(fig, width="stretch", key="rgm_vs_zeno_chart")
    with st.expander("ⓘ definition"):
        definition("rgm_vs_zeno")

    st.markdown("#### Promise vs actual (from Milestones, deck slide 20)")
    if not GAINS.empty:
        _g = GAINS.groupby("month")["gain_rgm_norm"].sum()
        rgm_live = f"₹{_g.iloc[-1]/1e5:.2f} L Additional RGM ({month_label(_g.index[-1])})"
    else:
        rgm_live = "see 🚀 Growth Engine"
    live = {"ga_share": f"{cur['ga_share']:.1f}%",
            "ga_skus_sold": f"{cur['ga_skus_sold']:.0f} sold",
            "ga_margin_pct": f"{cur['ga_margin']:.1f}%",
            "ga_rgm": rgm_live}
    mt = pd.DataFrame([{
        "KPI": m["kpi"], "Promise": m["promise"],
        "Deck actual (Dec 24)": m["deck_actual"],
        f"Live now ({month_label(cur['month'])}{mtd})": live[m["live_key"]],
    } for m in MILESTONES])
    st.dataframe(mt, width="stretch", hide_index=True)

# ============================================================ growth engine ==
CONV_BLURB = {
    "actual": "Real volumes, real rupees — the money GoodAid's growth actually "
              "put in Zeno's drawer each month.",
    "normalized": "Every pair's volume frozen at its Jan-2026 level — isolates "
                  "pure switching progress with volume growth stripped out. "
                  "This is the convention in Rohan's tracker sheet.",
}


def render_growth(ycol, rcol, conv_lbl, key_sfx):
    st.markdown(f"#### The TRUE extra margin GoodAid earns for Zeno — "
                f"{conv_lbl.title()}")
    st.caption(CONV_BLURB[conv_lbl])
    if GAINS.empty:
        st.info("Run snapshot.py to populate the Growth Engine data.")
    else:
        gm_all = (GAINS.groupby("month")[["gain_rgm_norm", "gain_rgm_actual",
                                          "gain_rev_norm", "gain_rev_actual"]]
                  .sum().reset_index())
        gm_all["cum_rgm"] = gm_all[ycol].cumsum()      # cumulative since Feb-26
        gm = gm_all[(gm_all["month"] >= start) & (gm_all["month"] <= end)]
        if gm.empty:
            gm = gm_all
        g_mtd = gm["month"].max().to_period("M") == pd.Timestamp.today().to_period("M")
        # hero cards headline the latest COMPLETE month; MTD noted separately
        gcur = gm.iloc[-2] if (g_mtd and len(gm) > 1) else gm.iloc[-1]
        gmtd_row = gm.iloc[-1] if g_mtd else None
        glabel = month_label(gcur["month"])

        st.caption(f"Headline month: **{glabel}** (latest complete). "
                   + (f"{month_label(gmtd_row['month'])} MTD so far: "
                      f"₹{gmtd_row[ycol]/1e5:+.2f} L."
                      if gmtd_row is not None else ""))
        c1, c2, c3, c4 = st.columns(4)
        kpi_card(c1, "ga_gain_rgm", gcur[ycol], None, fmt_lakh, "₹ lakh")
        with c2:
            cum_latest = gm_all["cum_rgm"].iloc[-1]
            st.markdown(
                f'<div class="kpi-card"><div class="lbl">Cumulative since Feb-26</div>'
                f'<div class="val">{cum_latest/1e5:,.2f}<span class="unit"> ₹ lakh</span></div>'
                f'<span class="delta-nt">{conv_lbl} · incl. current MTD</span></div>',
                unsafe_allow_html=True)
        with c3:
            pct20 = 100 * gcur[ycol] / 20e5
            st.markdown(
                f'<div class="kpi-card"><div class="lbl">% of ₹20L monthly goal</div>'
                f'<div class="val">{pct20:,.1f}<span class="unit"> %</span></div>'
                f'<span class="delta-nt">aspiration: ₹40L (Chasing Dream)</span></div>',
                unsafe_allow_html=True)
        kpi_card(c4, "ga_gain_rev", gcur[rcol], None, fmt_lakh, "₹ lakh")

        st.markdown("&nbsp;")
        left, right = st.columns(2)
        with left:
            st.markdown("**Additional Zeno RGM per month** (₹ lakh) — "
                        "*Rohan's vocabulary: Real − Plan = Additional*")
            fig = base_fig()
            fig.add_trace(go.Bar(x=gm["month"], y=gm[ycol] / 1e5, name="Additional RGM",
                                 marker=dict(color=C["ga"]),
                                 hovertemplate="₹%{y:.2f} L<extra>Additional RGM</extra>"))
            line(fig, gm.assign(cl=gm["cum_rgm"] / 1e5), "cl", "Cumulative", C["zeno"])
            fig.add_hline(y=20, line=dict(color=C["s4"], width=2, dash="dot"),
                          annotation_text="goal ₹20L", annotation_position="top left",
                          annotation_font_color=C["s4"])
            fig.add_hline(y=40, line=dict(color=C["s3"], width=2, dash="dot"),
                          annotation_text="dream ₹40L", annotation_position="top left",
                          annotation_font_color=C["s3"])
            if key_sfx == "norm" and len(PLAN):
                fig.add_trace(go.Scatter(
                    x=PLAN["month"], y=PLAN["plan_rgm"] / 1e5,
                    name="Plan (Jan-26 base model, to Mar-27)", mode="lines",
                    line=dict(color=C["s4"], width=2, dash="dash"),
                    hovertemplate="₹%{y:.2f} L<extra>Plan</extra>"))
            st.plotly_chart(fig, width="stretch", key=f"gain_chart_{key_sfx}")
            if key_sfx == "norm" and len(PLAN):
                st.caption("Dashed line = the planned glidepath from the launch-"
                           "pipeline model (ramp 5/15/30/50/75/100% × capture "
                           "factor × Jan-26 volume), extended to Mar-2027 — the "
                           "same Jan-26 base as these normalized actuals. It "
                           "reaches ~₹19.6L/month steady state when every "
                           "pipeline SKU is live and ramped.")
            with st.expander("ⓘ definitions"):
                definition("ga_gain_rgm"); definition("ga_gain_rev")
        with right:
            st.markdown("**Gain vs March-26 base** (₹ lakh) — *Req 2, resets every March*")
            if MARCHB.empty:
                st.info("March-base table not yet built.")
            else:
                mb = MARCHB.copy()
                mb = mb[mb["month"] < pd.Timestamp.today().to_period("M").start_time]
                mb = mb[(mb["month"] >= start) & (mb["month"] <= end)]
                fig = base_fig()
                line(fig, mb.assign(z=mb["zeno_rgm_gain_vs_base"] / 1e5), "z",
                     "Zeno RGM vs base", C["zeno"])
                line(fig, mb.assign(g=mb["ga_rgm_gain_vs_base"] / 1e5), "g",
                     "GA RGM vs base", C["ga"])
                line(fig, mb.assign(r=mb["zeno_rev_gain_vs_base"] / 1e5), "r",
                     "Zeno revenue vs base", C["s3"], dash="dot")
                st.plotly_chart(fig, width="stretch", key=f"march_chart_{key_sfx}")
                med = mb.iloc[-1]
                st.caption(f"Latest vs Mar-26 — Zeno revenue: meds "
                           f"{med['zeno_rev_med_gain_vs_base']/1e5:+,.1f}L · non-meds "
                           f"{med['zeno_rev_nonmed_gain_vs_base']/1e5:+,.1f}L · GA meds "
                           f"{med['ga_rev_med_gain_vs_base']/1e5:+,.1f}L · GA non-meds "
                           f"{med['ga_rev_nonmed_gain_vs_base']/1e5:+,.1f}L")
                with st.expander("ⓘ definition"):
                    definition("march_base_gain")

        st.markdown("**Pair-level detail** — which switches earn the margin")
        sel_g = st.select_slider("Month", options=sorted(gm["month"]),
                                 value=gcur["month"], format_func=month_label,
                                 key=f"gain_month_{key_sfx}")
        gp = GAINS[GAINS["month"] == sel_g].copy()
        gp["flags"] = ""
        gp.loc[gp["dead_nga"], "flags"] += "⚠ no NGA baseline "
        gp.loc[gp["ga_pu_src"] == "fallback", "flags"] += "↩ GA price from prior month "
        gp.loc[gp["pair_excluded_no_jan"], "flags"] += "✕ no Jan volume"
        tbl = (gp[["ga_name", "nga_name", "ga_qty", "nga_qty", "ga_rgm_pu",
                   "nga_rgm_pu", "gain_rgm_norm", "flags"]]
               .rename(columns={"ga_name": "GoodAid SKU", "nga_name": "Replaces (NGA)",
                                "ga_qty": "GA qty", "nga_qty": "NGA qty",
                                "ga_rgm_pu": "GA RGM/unit", "nga_rgm_pu": "NGA RGM/unit",
                                "gain_rgm_norm": "Additional RGM ₹", "flags": "Notes"})
               .sort_values("Additional RGM ₹", ascending=False))
        st.dataframe(tbl.round(2), width="stretch", hide_index=True,
                     key=f"pair_table_{key_sfx}")

        with st.expander("📲 WhatsApp summary — copy & send"):
            wa = (f"*GoodAid Growth — {glabel}* ({conv_lbl})\n"
                  f"Additional Zeno RGM: ₹{gcur[ycol]/1e5:.2f} L "
                  f"({100*gcur[ycol]/20e5:.0f}% of ₹20L goal)\n"
                  f"Cumulative since Feb-26: ₹{cum_latest/1e5:.2f} L\n"
                  f"Top pair: {tbl.iloc[0]['GoodAid SKU']} "
                  f"(₹{tbl.iloc[0]['Additional RGM ₹']/1e3:.0f}k)\n"
                  f"— auto-generated from the GoodAid dashboard")
            st.code(wa, language=None)

with TABS[6]:
    render_growth("gain_rgm_actual", "gain_rev_actual", "actual", "act")
with TABS[7]:
    render_growth("gain_rgm_norm", "gain_rev_norm", "normalized", "norm")

# =============================================================== sku engine ==
with TABS[8]:
    st.markdown("#### Where GoodAid's margin comes from — established vs new SKUs")
    if SKUAGE.empty:
        st.info("Run snapshot.py to populate the SKU Engine data.")
    else:
        sk = SKUAGE[(SKUAGE["month"] >= start) & (SKUAGE["month"] <= end)].copy()
        if sk.empty:
            sk = SKUAGE.copy()
        scur = sk.iloc[-1]
        s_mtd = sk["month"].max().to_period("M") == pd.Timestamp.today().to_period("M")
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.markdown(
                f'<div class="kpi-card"><div class="lbl">Old-SKU RGM (>6 mo)</div>'
                f'<div class="val">{scur["rgm_old"]/1e5:,.1f}<span class="unit"> ₹ L</span></div>'
                f'<span class="delta-nt">{month_label(scur["month"])}{" (MTD)" if s_mtd else ""}</span></div>',
                unsafe_allow_html=True)
        with c2:
            st.markdown(
                f'<div class="kpi-card"><div class="lbl">New-SKU RGM (≤6 mo)</div>'
                f'<div class="val">{scur["rgm_new"]/1e5:,.1f}<span class="unit"> ₹ L</span></div>'
                f'<span class="delta-nt">new-launch contribution</span></div>',
                unsafe_allow_html=True)
        share_new = 100 * scur["rgm_new"] / (scur["rgm_new"] + scur["rgm_old"])
        with c3:
            st.markdown(
                f'<div class="kpi-card"><div class="lbl">New-SKU share of RGM</div>'
                f'<div class="val">{share_new:,.1f}<span class="unit"> %</span></div>'
                f'<span class="delta-nt">Rohan\'s rule: old = launched >6 months ago</span></div>',
                unsafe_allow_html=True)
        if not EXECGAP.empty:
            arrived = len(EXECGAP)
            selling = int(EXECGAP["selling_last90d"].sum())
            with c4:
                st.markdown(
                    f'<div class="kpi-card"><div class="lbl">Execution gap</div>'
                    f'<div class="val">{selling}<span class="unit"> / {arrived}</span></div>'
                    f'<span class="delta-nt">WH SKUs selling in last 90 days</span></div>',
                    unsafe_allow_html=True)

        st.markdown("&nbsp;")
        left, right = st.columns(2)
        with left:
            st.markdown("**Monthly GA RGM — old vs new SKUs** (₹ lakh)")
            fig = base_fig()
            fig.add_trace(go.Bar(x=sk["month"], y=sk["rgm_old"] / 1e5, name="Old (>6 mo)",
                                 marker=dict(color=C["ga"]),
                                 hovertemplate="₹%{y:.1f} L<extra>Old</extra>"))
            fig.add_trace(go.Bar(x=sk["month"], y=sk["rgm_new"] / 1e5, name="New (≤6 mo)",
                                 marker=dict(color="#9ccd9c"),
                                 hovertemplate="₹%{y:.1f} L<extra>New</extra>"))
            fig.update_layout(barmode="stack", bargap=0.25)
            st.plotly_chart(fig, width="stretch")
        with right:
            st.markdown("**New-SKU share of GA RGM** (%)")
            sk["share_new"] = 100 * sk["rgm_new"] / (sk["rgm_new"] + sk["rgm_old"])
            fig = base_fig()
            line(fig, sk, "share_new", "New-SKU share", C["s4"], pct=True)
            st.plotly_chart(fig, width="stretch")
        with st.expander("ⓘ definitions"):
            definition("old_new_split"); definition("execution_gap")

        if not EXECGAP.empty:
            lag = EXECGAP[~EXECGAP["selling_last90d"]].copy()
            lag["drug_name"] = lag["drug_name"].replace({"None": "", "nan": ""})
            st.markdown(f"**⚠ Arrived at warehouse but not selling (last 90 days) — "
                        f"{len(lag)} SKUs**")
            st.dataframe(
                lag[["drug_id", "drug_name", "received_at_wh", "ever_sold"]]
                .rename(columns={"drug_id": "Drug ID", "drug_name": "Product",
                                 "received_at_wh": "Received at WH",
                                 "ever_sold": "Ever sold?"}),
                width="stretch", hide_index=True)

# ============================================================ revenue sheet ==
with TABS[9]:
    st.markdown("#### Revenue on the Jan-2026 base — live recreation of the "
                "'Revenue Sheet'")
    st.caption("Previously: SQL run by hand in DBeaver → pasted into Google "
               "Sheets → pivoted. Now: refreshed automatically with every "
               "snapshot. Sets are FROZEN on Jan-2026: A = compositions "
               "(group-ids) that sold in Jan-26 · B = drug-ids that sold in "
               "Jan-26 but have no composition group · C = everything "
               "(including products added after Jan). X/Y/Z = the GoodAid "
               "slice of A/B/C. Company stores only; revenue GST-excluded.")
    if REVSHEET.empty:
        st.info("Run snapshot.py to populate the Revenue Sheet data.")
    else:
        rv = REVSHEET.copy()
        months_r = sorted(rv["month"].unique())
        mtd_last = (pd.Timestamp(months_r[-1]).to_period("M")
                    == pd.Timestamp.today().to_period("M"))

        def agg(df, fin=None, ga=None):
            d = df
            if fin is not None:
                d = d[d["fin_set"].isin(fin)]
            if ga is not None:
                d = d[d["goodaid"] == ga]
            return d.groupby("month")["rev_wo_tax"].sum().reindex(months_r).fillna(0)

        def block(df, full: bool):
            rows = [
                ("Zeno revenue thru group ids of Jan-2026 (A)", agg(df, ["A"])),
                ("Zeno revenue thru no-group drug ids of Jan-2026 (B)", agg(df, ["B"])),
                ("Total revenue thru Jan-2026 set (A+B)", agg(df, ["A", "B"])),
                ("Zeno revenue (C)", agg(df)),
                ("GA revenue thru group ids of Jan-2026 (X)", agg(df, ["A"], 1)),
                ("GA revenue thru no-group drug ids of Jan-2026 (Y)", agg(df, ["B"], 1)),
                ("GA revenue thru Jan-2026 set (X+Y)", agg(df, ["A", "B"], 1)),
                ("GA revenue (Z)", agg(df, None, 1)),
            ]
            if not full:   # med / non-med blocks mirror the sheet's shorter form
                rows = [rows[0], rows[3], rows[4], rows[7]]
            out = pd.DataFrame({lbl: s for lbl, s in rows}).T
            pcts = ([("% share in Jan-2026 set (X+Y)/(A+B)",
                      100 * out.iloc[6] / out.iloc[2]),
                     ("% share Z/C", 100 * out.iloc[7] / out.iloc[3])]
                    if full else
                    [("% share X/A", 100 * out.iloc[2] / out.iloc[0]),
                     ("% share Z/C", 100 * out.iloc[3] / out.iloc[1])])
            for lbl, s in pcts:
                out.loc[lbl] = s
            disp = pd.DataFrame(
                {idx: (out.loc[idx].map(lambda v: f"{v:.1f}%") if idx.startswith("%")
                       else out.loc[idx].map(lambda v: f"{v/1e7:,.2f}"))
                 for idx in out.index}).T
            disp.columns = [month_label(m) + (" (MTD)" if (mtd_last and m == months_r[-1]) else "")
                            for m in months_r]
            return disp

        for title, sub, full in (
                ("Overall (before tax) — ₹ Cr", rv, True),
                ("Med (before tax) — ₹ Cr", rv[rv["med_flag"] == "med"], False),
                ("Non-Med (before tax) — ₹ Cr", rv[rv["med_flag"] == "non-med"], False)):
            st.markdown(f"**{title}**")
            st.dataframe(block(sub, full), width="stretch",
                         key=f"revsheet_{title[:7]}")

        st.download_button("⬇ Download raw data (CSV)",
                           rv.to_csv(index=False).encode(),
                           "revenue_sheet_raw.csv", "text/csv")
        with st.expander("ⓘ definition & method"):
            definition("revenue_sheet_logic")

# ============================================================= definitions ==
with TABS[10]:
    st.markdown("#### Every number on this dashboard, explained")
    st.info(VALIDATION_NOTES, icon="✅")

    st.markdown("##### Dec-2025 reconciliation vs the business-review deck")
    v = VAL.copy()
    v["computed"] = v["computed"].round(2)
    v = v.rename(columns={"kpi": "KPI", "computed": "Computed from Redshift",
                          "deck": "Deck value", "diff_pct": "Diff %", "flag": ""})
    st.dataframe(v[["", "KPI", "Computed from Redshift", "Deck value", "Diff %"]],
                 width="stretch", hide_index=True)

    st.markdown("##### Glossary")
    groups = [
        ("Revenue & share", ["ga_sales", "zeno_revenue", "ga_share", "ga_share_meds",
                             "ga_share_nonmeds", "ga_gmv_share"]),
        ("Composition & assortment", ["comp_coverage", "ga_share_covered",
                                      "ga_share_generics", "ga_skus_sold"]),
        ("Consumers", ["ga_consumers", "ga_first_time", "ga_repeat",
                       "new_zeno_consumers", "ga_capture_new", "ga_cumulative",
                       "ga_penetration", "new_vs_new", "old_vs_old"]),
        ("Cohorts", ["cohort_retention"]),
        ("Stores", ["store_share_gen", "store_share_total"]),
        ("Margins", ["ga_rgm", "ga_margin_pct", "ga_rgm_share"]),
        ("V2 — Growth & SKU Engine", ["ga_gain_rgm", "ga_gain_rev",
                                      "march_base_gain", "old_new_split",
                                      "execution_gap"]),
        ("Revenue Sheet", ["revenue_sheet_logic"]),
    ]
    for title, keys in groups:
        st.markdown(f"###### {title}")
        for key in keys:
            definition(key)

    st.markdown("##### Not in v1 — and why")
    for item in NOT_IN_V1:
        st.markdown(
            f"**{item['kpi']}**"
            f'<div class="def-box" style="border-left-color:#c3c2b7">'
            f'{item["why"]}<span class="src">Needed to build it: {item["needs"]}</span></div>',
            unsafe_allow_html=True)
