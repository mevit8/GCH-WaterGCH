"""
app_pages/economy_water.py — Economy & Water: the GTAP-E × WaterReqGCH soft link.

Three steps, read top to bottom:
  1. The economy  — GTAP-E solves 2050 for BAU and for the National Commitments (NC);
                    what each country's sectors produce under NC vs BAU.
  2. Water use    — WaterReqGCH turns those outputs into withdrawals by use.
  3. Water stress — withdrawals are allocated to HydroBASINS level-6 basins and set
                    against Aqueduct 4.0 supply: which basins are relieved, which
                    become stressed, and where.

Data: small tables in economy_water/, built from the WaterReqGCH × GTAP-E archive
(revision 1, v1.0) by economy_water/build_economy_water_data.py. Central case only
(λ = 50%, τ = 1, calibrated cooling mix).
"""
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

DATA_DIR = Path("economy_water")

# ── Labels and colours ────────────────────────────────────────────────────────
# Colours come from the shared GCH theme (.streamlit/config.toml).
BLUE, GREEN, ORANGE, VIOLET, AMBER, SLATE = (
    "#1B6CA8", "#2E9B6E", "#C55A00", "#6A3D9A", "#B08000", "#6E7F8D")
RED_STATUS, GREEN_STATUS = "#C62828", "#1A7F37"
GRID = "#eeeeee"

# Diverging: blue = lower under NC, neutral grey at 0, orange = higher under NC
DIVERGING = [[0.0, BLUE], [0.5, "#EDEDED"], [1.0, ORANGE]]

SECTORS = {  # code: (label, group)
    "Rice": ("Rice", "Agriculture"),
    "Wheat": ("Wheat", "Agriculture"),
    "Grains": ("Other grains", "Agriculture"),
    "Seeds": ("Oilseeds", "Agriculture"),
    "Sugar": ("Sugar crops", "Agriculture"),
    "OtherCrops": ("Other crops", "Agriculture"),
    "Animalprods": ("Animal products", "Agriculture"),
    "Forestry": ("Forestry", "Agriculture"),
    "Coal": ("Coal mining", "Fossil fuels"),
    "Oil": ("Crude oil", "Fossil fuels"),
    "Gas_": ("Natural gas", "Fossil fuels"),
    "Oil_pcts": ("Petroleum products", "Fossil fuels"),
    "CoalBL": ("Coal power", "Fossil power"),
    "GasBL": ("Gas power (base load)", "Fossil power"),
    "GasP": ("Gas power (peak)", "Fossil power"),
    "OilBL": ("Oil power (base load)", "Fossil power"),
    "OilP": ("Oil power (peak)", "Fossil power"),
    "NuclearBL": ("Nuclear power", "Low-carbon power"),
    "HydroBL": ("Hydro power (base load)", "Low-carbon power"),
    "HydroP": ("Hydro power (peak)", "Low-carbon power"),
    "WindBL": ("Wind power", "Low-carbon power"),
    "SolarP": ("Solar power", "Low-carbon power"),
    "OtherBL": ("Other power (base load)", "Low-carbon power"),
    "TnD": ("Transmission & distribution", "Industry & services"),
    "Industries": ("Manufacturing", "Industry & services"),
    "Waterservic": ("Water services", "Industry & services"),
    "Transport": ("Transport", "Industry & services"),
    "Services": ("Services", "Industry & services"),
}
GROUP_COLORS = {
    "Agriculture": GREEN,
    "Fossil fuels": SLATE,
    "Fossil power": ORANGE,
    "Low-carbon power": BLUE,
    "Industry & services": VIOLET,
}
POWER_GROUPS = ("Fossil power", "Low-carbon power")

# Power mix: technologies folded into fuels (fossil = warm shades, listed first)
FUELS = {  # fuel: (sector codes, colour, fossil?)
    "Coal": (("CoalBL",), "#8A3500", True),
    "Gas": (("GasBL", "GasP"), ORANGE, True),
    "Oil": (("OilBL", "OilP"), "#E3A36F", True),
    "Nuclear": (("NuclearBL",), VIOLET, False),
    "Hydro": (("HydroBL", "HydroP"), BLUE, False),
    "Wind": (("WindBL",), GREEN, False),
    "Solar": (("SolarP",), AMBER, False),
    "Other (biomass, geothermal…)": (("OtherBL",), SLATE, False),
}

AGGREGATES = {  # label: predicate on sector code
    "Fossil power (coal, gas, oil)": lambda s: SECTORS[s][1] == "Fossil power",
    "Coal power": lambda s: s == "CoalBL",
    "Low-carbon power (nuclear, hydro, wind, solar, other)": lambda s: SECTORS[s][1] == "Low-carbon power",
    "All power generation": lambda s: SECTORS[s][1] in POWER_GROUPS,
    "Fossil fuel extraction & refining": lambda s: SECTORS[s][1] == "Fossil fuels",
    "Agriculture & forestry": lambda s: SECTORS[s][1] == "Agriculture",
    "Manufacturing": lambda s: s == "Industries",
    "Whole economy": lambda s: True,
}

CATEGORIES = {  # water-use category: (label, colour)
    "irrigation": ("Irrigation", GREEN),
    "electricity": ("Electricity (thermal cooling)", ORANGE),
    "manufacturing": ("Manufacturing", VIOLET),
    "livestock": ("Livestock", AMBER),
    "domestic": ("Domestic", BLUE),
}



# ── Data ──────────────────────────────────────────────────────────────────────

@st.cache_data(show_spinner=False)
def load_tables():
    gt = pd.read_csv(DATA_DIR / "gtap_sector_changes.csv")
    gt["label"] = gt.sector.map(lambda s: SECTORS[s][0])
    gt["group"] = gt.sector.map(lambda s: SECTORS[s][1])
    nw = pd.read_csv(DATA_DIR / "national_water.csv")
    cat = pd.read_csv(DATA_DIR / "category_totals.csv")
    bs = pd.read_csv(DATA_DIR / "basin_stress.csv")
    head = json.loads((DATA_DIR / "headline.json").read_text())
    return gt, nw, cat, bs, head


def aggregate_change(gt: pd.DataFrame, pred) -> pd.DataFrame:
    """NC vs BAU change (%) of an aggregate of sectors, per region.
    Q_BAU / Q_NC are within-region quantities, so sums are only taken within a region."""
    sub = gt[gt.sector.map(pred)]
    agg = sub.groupby(["region", "ISO3"], as_index=False)[["Q_BAU", "Q_NC"]].sum()
    agg = agg[agg.Q_BAU > 0]
    agg["nc_vs_bau_pct"] = (agg.Q_NC / agg.Q_BAU - 1) * 100
    return agg


# ── Chart helpers ─────────────────────────────────────────────────────────────

def _download_html(fig, filename: str):
    buf = io.StringIO()
    fig.write_html(buf, full_html=True, include_plotlyjs="cdn")
    st.download_button(
        label=":material/download: Download interactive chart",
        data=buf.getvalue().encode(),
        file_name=filename,
        mime="text/html",
        key=f"dl_{filename}",
    )


def _chart_col():
    col, _ = st.columns([3, 1])
    return col


def _symmetric_range(values: pd.Series, q: float = 0.95) -> float:
    v = values.abs().dropna()
    return float(max(v.quantile(q), 0.5)) if len(v) else 1.0


def _world_choropleth(df: pd.DataFrame, value_col: str, hover_value: str,
                      colorbar_title: str) -> go.Figure:
    lim = _symmetric_range(df[value_col])
    fig = go.Figure(go.Choropleth(
        locations=df.ISO3,
        locationmode="ISO-3",
        z=df[value_col].clip(-lim, lim),
        customdata=np.stack([df.region, df[value_col]], axis=-1),
        zmin=-lim, zmax=lim,
        colorscale=DIVERGING,
        marker_line_color="white", marker_line_width=0.4,
        colorbar=dict(title=dict(text=colorbar_title, side="right"), thickness=12, len=0.75),
        hovertemplate=f"<b>%{{customdata[0]}}</b><br>{hover_value}: %{{customdata[1]:+.2f}}%<extra></extra>",
    ))
    fig.update_geos(projection_type="natural earth", showframe=False, showcoastlines=False,
                    showland=True, landcolor="#F5F5F5", showcountries=False, bgcolor="white",
                    lataxis_range=[-58, 85])
    fig.update_layout(height=430, margin=dict(t=10, b=10, l=0, r=0), paper_bgcolor="white")
    return fig


def _bar_layout(fig, height, xaxis_title):
    fig.update_layout(
        height=height, margin=dict(t=10, b=40, l=10, r=10),
        plot_bgcolor="white", paper_bgcolor="white",
        xaxis_title=xaxis_title, bargap=0.25,
        legend=dict(orientation="h", y=-0.12 if height > 500 else -0.25),
    )
    fig.update_xaxes(showgrid=True, gridcolor=GRID, zeroline=True, zerolinecolor="#1A2332",
                     zerolinewidth=1)
    fig.update_yaxes(showgrid=False, automargin=True)
    return fig


def _ws_pct(x):
    return "n/a" if pd.isna(x) else f"{100 * x:.0f}%"


# ── World basin map (paper Fig. 5) ────────────────────────────────────────────
WD_CLIP = 10.0                     # colour scale clipped at ±10%
NO_RESULT_GREY = "#C9CDD2"         # land without a basin result
WD_SCALE = [[0.0, BLUE], [0.5, "#F7F7F7"], [1.0, ORANGE]]
CROSS_CLASSES = [  # (class, legend label, colour)
    ("not stressed", "Below 40% in both", "#F3F1EC"),
    ("stays stressed", "Stressed in both", "#F0B27A"),
    ("relieved", "Relieved by NC", GREEN_STATUS),
    ("newly stressed", "Newly stressed under NC", RED_STATUS),
]


@st.cache_data(show_spinner=False)
def _basin_geojson():
    return json.loads((DATA_DIR / "basin_shapes.geojson").read_text())


@st.cache_data(show_spinner=False)
def basin_world_map(view: str):
    """Choropleth of the 7,332 mapped basins. Returns (figure, standalone HTML bytes)."""
    geojson = _basin_geojson()
    ids = {f["id"] for f in geojson["features"]}
    d = bs[bs.PFAF_ID.astype(str).isin(ids)].copy()
    d["id"] = d.PFAF_ID.astype(str)
    d["pct"] = 100 * (d.D_NC / d.D_BAU - 1)
    bau_stressed = d.change_class.isin(["stays stressed", "relieved"])
    cls_label = dict((c, l) for c, l, _ in CROSS_CLASSES)
    d["hover"] = [
        f"<b>{c}</b> · basin {p}<br>Withdrawal NC vs BAU: {x:+.2f}%<br>"
        f"Water stress: BAU {_ws_pct(wb)} → NC {_ws_pct(wn)}<br>{cls_label.get(k, '')}"
        for c, p, x, wb, wn, k in zip(d.country, d.PFAF_ID, d.pct, d.ws_BAU, d.ws_NC, d.change_class)
    ]

    if view == "withdrawal":
        z, zmin, zmax, scale = d.pct.clip(-WD_CLIP, WD_CLIP), -WD_CLIP, WD_CLIP, WD_SCALE
        ticks = np.arange(-WD_CLIP, WD_CLIP + 1, 5)
        colorbar = dict(title=dict(text="NC vs BAU (%)", side="right"), thickness=12, len=0.7,
                        tickvals=ticks,
                        ticktext=[f"≤{t:.0f}" if t == -WD_CLIP else f"≥+{t:.0f}" if t == WD_CLIP
                                  else f"{t:+.0f}" if t else "0" for t in ticks])
        line_color = np.where(bau_stressed, "#1A2332", "rgba(255,255,255,0.5)")
        line_width = np.where(bau_stressed, 0.8, 0.1)
    else:
        code = {c: i for i, (c, _, _) in enumerate(CROSS_CLASSES)}
        z, zmin, zmax = d.change_class.map(code), -0.5, len(CROSS_CLASSES) - 0.5
        n, scale = len(CROSS_CLASSES), []
        for i, (_, _, col) in enumerate(CROSS_CLASSES):
            scale += [[i / n, col], [(i + 1) / n, col]]
        counts = d.change_class.value_counts()
        colorbar = dict(thickness=12, len=0.5, tickvals=list(range(n)),
                        ticktext=[f"{l} ({counts.get(c, 0):,})" for c, l, _ in CROSS_CLASSES])
        crossing = d.change_class.isin(["relieved", "newly stressed"])
        line_color = np.where(crossing, "#1A2332", "rgba(255,255,255,0.5)")
        line_width = np.where(crossing, 1.2, 0.1)

    fig = go.Figure(go.Choropleth(
        geojson=geojson, locations=d.id, z=z, zmin=zmin, zmax=zmax, colorscale=scale,
        marker=dict(line=dict(color=line_color, width=line_width)),
        colorbar=colorbar, hovertext=d.hover, hovertemplate="%{hovertext}<extra></extra>",
    ))
    fig.update_geos(projection_type="robinson", showframe=False, showcoastlines=False,
                    showcountries=True, countrycolor="white", countrywidth=0.3,
                    showland=True, landcolor=NO_RESULT_GREY, showocean=False,
                    bgcolor="white", lataxis_range=[-57, 84])
    fig.update_layout(height=520, margin=dict(t=10, b=10, l=0, r=0), paper_bgcolor="white")
    buf = io.StringIO()
    fig.write_html(buf, full_html=True, include_plotlyjs="cdn")
    return fig, buf.getvalue().encode()


# ── Load ──────────────────────────────────────────────────────────────────────

if not (DATA_DIR / "basin_stress.csv").exists():
    st.error(
        f"Data not found in `{DATA_DIR}/`. Run "
        "`python economy_water/build_economy_water_data.py --archive <path>` "
        "and commit the files it writes."
    )
    st.stop()

gt, nw, cat, bs, head = load_tables()

# ── Intro ─────────────────────────────────────────────────────────────────────

st.markdown("""
Do climate commitments relieve water scarcity? This tab follows one chain of
cause and effect from the economy to the river basin. **First**, the economy-wide
model **GTAP-E** (128 countries, 28 sectors including 11 power-generation
technologies) is solved to 2050 twice: once for **business-as-usual (BAU, SSP2)**
and once for the **National Commitments (NC)** of 127 countries, coded as 2050 caps
on energy-related CO₂. **Then** the water model **WaterReqGCH** converts each
scenario's sectoral output into water withdrawals, places them on 7,607 river
basins, and tells us **what changes in water stress, and where**.
""")

c1, c2, c3 = st.columns(3)
c1.info("**1 · Economy**  \nGTAP-E: what each country produces in 2050, NC vs BAU",
        icon=":material/factory:")
c2.info("**2 · Water use**  \nWaterReqGCH: the withdrawals that output requires",
        icon=":material/water_drop:")
c3.info("**3 · Water stress**  \nBasins: demand ÷ supply, and who crosses the 40% line",
        icon=":material/map:")

regions = sorted(gt.region.unique())
country = st.selectbox(
    "Focus country (for the country panels in each step)",
    options=regions,
    index=regions.index("India") if "India" in regions else 0,
    key="ew_country",
)
iso = gt.loc[gt.region == country, "ISO3"].iloc[0]

st.divider()

# ══ STEP 1 · ECONOMY ══════════════════════════════════════════════════════════

st.header("Step 1 · The economy under National Commitments", divider="gray")
st.markdown("""
Capping CO₂ changes **what** economies produce more than **how much**. Fossil power
and fuels shrink, low-carbon power expands, and most other sectors move by a
percent or two. The map shows the change in 2050 output under NC relative to BAU
for the selected group of sectors.
""")

agg_label = st.selectbox("Sectors shown on the map", list(AGGREGATES), index=0, key="ew_agg")
agg = aggregate_change(gt, AGGREGATES[agg_label])

st.subheader(f"{agg_label}: 2050 output, NC vs BAU")
with _chart_col():
    fig = _world_choropleth(agg, "nc_vs_bau_pct", "NC vs BAU", "NC vs BAU (%)")
    st.plotly_chart(fig, width="stretch")
    st.caption("Colour scale clipped at the 95th percentile; hover shows the exact value. "
               "Iran has no NC cap. Output is a volume index (2017 prices).")
    _download_html(fig, "gtap_nc_vs_bau_map.html")

# Country: sector bars
st.subheader(f"{country}: 2050 output by sector, NC vs BAU")
cs = gt[gt.region == country].copy()
cs = cs[cs.Q_BAU > 0].sort_values("nc_vs_bau_pct")
fig = go.Figure()
for grp, color in GROUP_COLORS.items():
    d = cs[cs.group == grp]
    if d.empty:
        continue
    fig.add_trace(go.Bar(
        y=d.label, x=d.nc_vs_bau_pct.round(2), orientation="h", name=grp,
        marker=dict(color=color, line=dict(color="white", width=1)),
        customdata=np.stack([d.bau_growth_pct, d.nc_growth_pct, d.share2017_pct], axis=-1),
        hovertemplate=("<b>%{y}</b><br>NC vs BAU: %{x:+.2f}%<br>"
                       "Growth 2017→2050: BAU %{customdata[0]:+.1f}%, NC %{customdata[1]:+.1f}%<br>"
                       "Share of 2017 output: %{customdata[2]:.2f}%<extra></extra>"),
    ))
fig.update_yaxes(categoryorder="array", categoryarray=cs.label.tolist())
_bar_layout(fig, max(420, 22 * len(cs)), "Change in 2050 output, NC vs BAU (%)")
with _chart_col():
    st.plotly_chart(fig, width="stretch")
    _download_html(fig, f"gtap_sectors_{iso}.html")

# Country: power mix
pw = cs[cs.group.isin(POWER_GROUPS)]
if pw.Q_BAU.sum() > 0:
    st.subheader(f"{country}: 2050 power-generation mix, BAU and NC")
    st.markdown("""
The power sector is where the economy meets water most directly: thermal plants
need cooling water, wind and solar almost none. A shift in this mix is the main
channel through which climate policy changes water demand.
""")
    tot_bau = pw.Q_BAU.sum()
    fig = go.Figure()
    for fuel, (codes, color, fossil) in FUELS.items():
        d = pw[pw.sector.isin(codes)]
        qb, qn = d.Q_BAU.sum(), d.Q_NC.sum()
        if max(qb, qn) / tot_bau < 0.001:
            continue
        fig.add_trace(go.Bar(
            y=["NC", "BAU"], x=[100 * qn / tot_bau, 100 * qb / tot_bau],
            orientation="h", name=fuel,
            marker=dict(color=color, line=dict(color="white", width=1.5)),
            hovertemplate=f"<b>{fuel}</b><br>%{{y}}: %{{x:.1f}}% of BAU power output<extra></extra>",
        ))
    fig.update_layout(barmode="stack")
    _bar_layout(fig, 260, "Power output, % of BAU 2050 total (value, 2017 prices)")
    fig.update_layout(legend=dict(orientation="h", y=-0.45, traceorder="normal"))
    with _chart_col():
        st.plotly_chart(fig, width="stretch")
        st.caption("Browns and oranges = fossil fuels (left); the rest = low-carbon. Bars are scaled "
                   "to BAU, so a shorter NC bar means less power output in total.")

st.divider()

# ══ STEP 2 · WATER USE ════════════════════════════════════════════════════════

st.header("Step 2 · What that economy needs in water", divider="gray")
st.markdown("""
WaterReqGCH calibrates a 2017 water account to FAO AQUASTAT for every country, by
use, and projects it to 2050 with each sector's GTAP-E output. Electricity is
modelled plant-type by plant-type, as generation times a cooling-water factor.
Domestic use follows SSP2 population, so it is the same in both scenarios.
""")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Withdrawal 2050, BAU", f"{head['D_BAU_km3']:,.0f} km³/yr")
m2.metric("Withdrawal 2050, NC", f"{head['D_NC_km3']:,.0f} km³/yr",
          f"{head['total_change_pct']:+.1f}% vs BAU", delta_color="inverse")
elec_saving = head["elec_BAU2050_km3"] - head["elec_NC2050_km3"]
m3.metric("Saving from electricity", f"{elec_saving:,.0f} km³/yr",
          help="Global change in withdrawal for thermoelectric cooling, NC vs BAU (all countries with a water account).")
m4.metric("Share of saving from the energy mix", f"{head['composition_share_pct']:.0f}%",
          help="Composition effect: the saving that remains when NC's sector mix is applied at BAU output levels. "
               "The rest comes from lower total output (scale effect).")

st.subheader("Change in 2050 withdrawal by use, NC vs BAU (world)")
cg = cat[cat.category != "Total"].copy()
cg["delta"] = cg.NC2050 - cg.BAU2050
cg["label"] = cg.category.map(lambda c: CATEGORIES[c][0])
cg = cg.sort_values("delta", ascending=False)
fig = go.Figure(go.Bar(
    y=cg.label, x=cg.delta.round(1), orientation="h",
    marker=dict(color=[CATEGORIES[c][1] for c in cg.category], line=dict(color="white", width=1)),
    customdata=np.stack([cg.BAU2050, cg.NC2050, cg.NC_vs_BAU_pct, cg.share_of_saving_pct], axis=-1),
    text=[f"{d:+.0f} km³ ({p:+.1f}%)" for d, p in zip(cg.delta, cg.NC_vs_BAU_pct)],
    textposition=["inside" if abs(d) > 0.5 * cg.delta.abs().max() else "outside" for d in cg.delta],
    insidetextanchor="start", insidetextfont=dict(color="white"), cliponaxis=False,
    hovertemplate=("<b>%{y}</b><br>BAU %{customdata[0]:,.0f} → NC %{customdata[1]:,.0f} km³/yr<br>"
                   "Change %{customdata[2]:+.1f}% · %{customdata[3]:.0f}% of the total saving<extra></extra>"),
))
_bar_layout(fig, 300, "Change in withdrawal, NC − BAU (km³/yr)")
fig.update_layout(showlegend=False, margin=dict(l=10, r=120))
with _chart_col():
    st.plotly_chart(fig, width="stretch")
    st.caption(f"Headline basins ({head['headline_basins']:,} basins). Electricity is "
               f"{head['elec_share_of_BAU_pct']:.1f}% of BAU withdrawal but about two-thirds of the saving.")
    _download_html(fig, "water_change_by_use.html")

st.subheader("Change in total 2050 withdrawal by country, NC vs BAU")
tot = nw.groupby(["ISO3", "region"], as_index=False)[["BAU2050", "NC2050"]].sum()
tot = tot[tot.BAU2050 > 0]
tot["nc_vs_bau_pct"] = (tot.NC2050 / tot.BAU2050 - 1) * 100
with _chart_col():
    fig = _world_choropleth(tot, "nc_vs_bau_pct", "Withdrawal NC vs BAU", "NC vs BAU (%)")
    st.plotly_chart(fig, width="stretch")
    _download_html(fig, "water_nc_vs_bau_map.html")

# Country: by use
cw = nw[nw.ISO3 == iso].copy()
if not cw.empty and cw.BAU2050.sum() > 0:
    st.subheader(f"{country}: withdrawal by use, 2017 and 2050")
    order = [c for c in CATEGORIES if c in set(cw.category)]
    cw = cw.set_index("category").loc[order]
    fig = go.Figure()
    for c in order:
        r = cw.loc[c]
        fig.add_trace(go.Bar(
            y=["NC 2050", "BAU 2050", "2017"], x=[r.NC2050, r.BAU2050, r.W2017],
            orientation="h", name=CATEGORIES[c][0],
            marker=dict(color=CATEGORIES[c][1], line=dict(color="white", width=1.5)),
            hovertemplate=f"<b>{CATEGORIES[c][0]}</b><br>%{{y}}: %{{x:,.2f}} km³/yr<extra></extra>",
        ))
    fig.update_layout(barmode="stack")
    _bar_layout(fig, 280, "Withdrawal (km³/yr)")
    fig.update_yaxes(type="category")  # "2017" / "NC 2050" would otherwise be parsed as dates
    fig.update_layout(legend=dict(orientation="h", y=-0.4))
    b_, n_ = cw.BAU2050.sum(), cw.NC2050.sum()
    with _chart_col():
        st.plotly_chart(fig, width="stretch")
        st.caption(f"{country}: BAU {b_:,.1f} km³/yr, NC {n_:,.1f} km³/yr "
                   f"({100 * (n_ / b_ - 1):+.2f}%).")
else:
    st.info(f"{country} has no water account in the headline results.")

st.divider()

# ══ STEP 3 · WATER STRESS ═════════════════════════════════════════════════════

st.header("Step 3 · Where water stress changes", divider="gray")
st.markdown(f"""
Each country's withdrawal is spread over its river basins with sector-specific maps
(irrigated area, power plants, population, livestock, industry). A basin's **water
stress** is its withdrawal divided by the renewable water available to it
(Aqueduct 4.0, 2050). A basin is **highly stressed** when stress is
**{100 * head['threshold']:.0f}% or more**. Under NC each basin's stress is BAU stress
scaled by its demand ratio NC ÷ BAU; water supply is the same in both.
""")

m1, m2, m3 = st.columns(3)
m1.metric("Highly stressed basins in BAU 2050", f"{head['S1_BAU_stressed']:,}")
m2.metric("Relieved by NC", f"{head['S1_relieved']:,}",
          f"{-head['S1_relieved']:,} stressed basins", delta_color="inverse")
m3.metric("Newly stressed under NC", f"{head['S1_new']:,}",
          f"+{head['S1_new']:,} stressed basins", delta_color="inverse")
st.markdown(f"""
NC relieves about **{100 * head['S1_relieved'] / head['S1_BAU_stressed']:.0f}%** of the
basins that are highly stressed under BAU; the other
**{100 - 100 * head['S1_relieved'] / head['S1_BAU_stressed']:.0f}%** stay stressed.
Climate commitments help at the margin, where cooling water for fossil power is a
large part of a basin's demand, but they are not a water-scarcity policy.
""")

st.subheader("River basins, 2050: what NC changes")
view = st.radio(
    "Colour basins by",
    options=["withdrawal", "crossing"],
    format_func=lambda v: {"withdrawal": "Change in withdrawal, NC vs BAU (%)",
                           "crossing": "Basins crossing the 40% stress line"}[v],
    horizontal=True, key="ew_basin_view",
)
with st.spinner("Drawing 7,332 basins…"):
    fig, html = basin_world_map(view)
st.plotly_chart(fig, width="stretch")
if view == "withdrawal":
    st.caption(
        f"Each HydroBASINS level-6 basin is coloured by 100 × (NC ÷ BAU − 1) of its 2050 withdrawal "
        f"(scale clipped at ±{WD_CLIP:.0f}%; hover for the exact value). Dark outline = highly stressed "
        "in BAU (stress ≥ 40%). Grey = no result: outside the modelled regions (Russia, Ukraine, "
        "Australia, New Zealand), flagged arid or low-use by Aqueduct, or BAU withdrawal below 1 Mm³/yr."
    )
else:
    st.caption(
        "Basins stressed under BAU that fall below 40% under NC are green; basins that rise to 40% or "
        "more are red. Crossing basins are often small, so zoom in (scroll or pinch) to find them; the "
        "table below lists every one. Grey = no result (as in the other view)."
    )
st.download_button(
    ":material/download: Download interactive map", html,
    file_name=f"basins_{view}_nc_vs_bau.html", mime="text/html", key=f"dl_basins_{view}",
)

st.subheader("Basins that cross the 40% line")
cross = bs[bs.change_class.isin(["relieved", "newly stressed"])].copy()
cross["Change"] = cross.change_class.map({"relieved": "Relieved", "newly stressed": "Newly stressed"})
cross["Stress BAU (%)"] = (100 * cross.ws_BAU).round(1)
cross["Stress NC (%)"] = (100 * cross.ws_NC).round(1)
cross["Withdrawal NC vs BAU (%)"] = (100 * (cross.D_NC / cross.D_BAU - 1)).round(2)
cross = cross.rename(columns={"country": "Country", "PFAF_ID": "Basin (PFAF_ID)"})
cols = ["Change", "Country", "Basin (PFAF_ID)", "Stress BAU (%)", "Stress NC (%)",
        "Withdrawal NC vs BAU (%)"]
cross = cross.sort_values(["Change", "Country", "Stress BAU (%)"])[cols]

by_country = (cross.groupby(["Country", "Change"]).size().unstack(fill_value=0)
              .reindex(columns=["Relieved", "Newly stressed"], fill_value=0))
by_country = by_country.sort_values(["Relieved", "Newly stressed"], ascending=False)
t1, t2 = st.columns([1, 2])
with t1:
    st.caption("By country")
    st.dataframe(by_country, width="stretch", height=380)
with t2:
    st.caption("Every basin")
    st.dataframe(cross, width="stretch", hide_index=True, height=380)
st.download_button(":material/download: Download table (CSV)", cross.to_csv(index=False).encode(),
                   "basins_crossing_40pct.csv", "text/csv", key="dl_cross")

# Country basin map
st.subheader(f"{country}: change in basin water stress, NC vs BAU")
cb = bs[(bs.ISO3 == iso) & bs.ws_BAU.notna()].copy()
if cb.empty:
    st.info(f"No headline basins for {country}.")
else:
    from utils.data import load_data
    from utils.plots_plotly import _to_geojson

    with st.spinner("Loading basin boundaries…"):
        gdf = load_data()
    geo = gdf[gdf.PFAF_ID.isin(cb.PFAF_ID)][["PFAF_ID", "geometry"]].drop_duplicates("PFAF_ID").copy()
    geo["pfaf_id"] = geo.PFAF_ID.astype(str)
    geojson = _to_geojson(geo[["pfaf_id", "geometry"]])
    cb["pfaf_id"] = cb.PFAF_ID.astype(str)
    cb["d_ws_pp"] = 100 * (cb.ws_NC - cb.ws_BAU)
    lim = _symmetric_range(cb.d_ws_pp, 0.98)
    cls_label = cb.change_class.map({"relieved": "Relieved", "newly stressed": "Newly stressed",
                                     "stays stressed": "Stressed in both",
                                     "not stressed": "Below 40% in both"})
    fig = go.Figure(go.Choropleth(
        geojson=geojson, featureidkey="properties.pfaf_id",
        locations=cb.pfaf_id, z=cb.d_ws_pp.clip(-lim, lim), zmin=-lim, zmax=lim,
        colorscale=DIVERGING, marker_line_color="white", marker_line_width=0.3,
        colorbar=dict(title=dict(text="Stress change<br>(points)", side="right"), thickness=12, len=0.75),
        customdata=np.stack([cb.pfaf_id, cb.ws_BAU.map(_ws_pct), cb.ws_NC.map(_ws_pct),
                             cb.d_ws_pp, cls_label], axis=-1),
        hovertemplate=("<b>Basin %{customdata[0]}</b><br>Water stress: BAU %{customdata[1]} → "
                       "NC %{customdata[2]} (%{customdata[3]:+.2f} points)<br>%{customdata[4]}<extra></extra>"),
    ))
    # outline the basins that cross the line
    for cls, color in (("relieved", GREEN_STATUS), ("newly stressed", RED_STATUS)):
        d = cb[cb.change_class == cls]
        if len(d):
            fig.add_trace(go.Choropleth(
                geojson=geojson, featureidkey="properties.pfaf_id", locations=d.pfaf_id,
                z=np.zeros(len(d)), colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
                showscale=False, marker_line_color=color, marker_line_width=2.5,
                hoverinfo="skip", name=cls,
            ))
    fig.update_geos(fitbounds="locations", visible=False, bgcolor="white")
    fig.update_layout(height=520, margin=dict(t=10, b=10, l=0, r=0), paper_bgcolor="white")
    n_rel = int((cb.change_class == "relieved").sum())
    n_new = int((cb.change_class == "newly stressed").sum())
    n_str = int(cb.change_class.isin(["relieved", "stays stressed"]).sum())
    with _chart_col():
        st.plotly_chart(fig, width="stretch")
        st.caption(f"{country}: {len(cb):,} basins; {n_str:,} highly stressed under BAU; "
                   f"{n_rel} relieved (green outline) and {n_new} newly stressed (red outline) under NC. "
                   "Blue = lower stress under NC; orange = higher. Change is in percentage points of "
                   "stress, so it is largest where stress is already far above 100%.")
        _download_html(fig, f"basin_stress_change_{iso}.html")

# ── Methodology ───────────────────────────────────────────────────────────────
with st.expander(":material/info: How these results were produced", expanded=False):
    _, img_col, _ = st.columns([1, 6, 1])
    with img_col:
        st.image("assets/economy_water_framework.jpg", width="stretch",
                 caption="Modelling framework: from the BAU and NC scenarios through GTAP-E and the "
                         "national water account to basin water stress (Alamanos et al. 2026, Fig. 1).")
    st.markdown(f"""
**Soft link, one way.** GTAP-E (GTAP Data Base v11, benchmark 2017; solved in GEMPACK with
Gragg's method and Richardson extrapolation) gives each region's output by sector in 2050
under BAU and NC. WaterReqGCH turns that output into water:

- **2017 account.** National withdrawal by use, calibrated to FAO AQUASTAT. Electricity has a
  tiered anchor: observed thermoelectric withdrawal for 45 countries, a plant-level inventory for
  China, and a calibrated cooling mix (once-through, recirculating, seawater) elsewhere.
- **2050 projection.** Irrigation, livestock and manufacturing scale with the GTAP-E output of
  their sectors (irrigation split among crops by MIRCA2000 irrigated area). Electricity is
  generation by technology × cooling-water factor (Macknick et al. 2012). Domestic use follows
  SSP2 population.
- **Basins.** National withdrawal is allocated to HydroBASINS level-6 basins with sector-specific
  spatial keys: MIRCA2000 (irrigation), Global Power Plant Database (electricity), GLW3
  (livestock), GHS-POP (domestic), gridded manufacturing withdrawal (Huang et al. 2018).
- **Stress.** Aqueduct 4.0 2050 water stress (SSP3-7.0) is scaled by each basin's demand ratio
  NC ÷ BAU. A basin is highly stressed at stress ≥ 40%. Basins that Aqueduct flags
  (arid or no-data sentinels, capped values) are excluded from the counts.

**What is shown.** The central case only: λ = 50% (activity-reconstruction threshold for the
few GTAP-E cells that fall below −100%), τ = 1 (no autonomous gains in water intensity), and the
calibrated cooling mix. The share of the saving that comes from the change in mix ranges from
22% (all plants recirculating) to 83% (all once-through); see the paper for every sensitivity.

**Shares of 2017 output.** The GTAP Data Base cannot be redistributed, so output is shown only as
changes and as shares within a country, never as dollar values or summed across countries.
""")

with st.expander(":material/menu_book: References", expanded=False):
    st.markdown("""
- Alamanos, A., Challah, E., Arampatzidis, I., & Koundouri, P. (2026). *Does decarbonisation
  relieve water scarcity? A basin-resolved, economy-wide test of the effect of climate commitments
  on water stress.* Hydrology (MDPI), manuscript hydrology-4662442, revision 1.
- Alamanos, A., & Koundouri, P. (2024). *Estimating the water requirements per sector in Europe.*
  5th IAHR Young Professionals Congress, online, 27–29 November 2024.
- Kuzma, S., et al. (2023). *Aqueduct 4.0: Updated decision-relevant global water risk indicators.*
  World Resources Institute. https://doi.org/10.46830/writn.23.00061
- Macknick, J., Newmark, R., Heath, G., & Hallett, K. C. (2012). Operational water consumption and
  withdrawal factors for electricity generating technologies. *Environmental Research Letters*,
  7(4), 045802. https://doi.org/10.1088/1748-9326/7/4/045802
- Portmann, F. T., Siebert, S., & Döll, P. (2010). MIRCA2000. *Global Biogeochemical Cycles*, 24,
  GB1011. https://doi.org/10.1029/2008GB003435
- Lehner, B., & Grill, G. (2013). Global river hydrography and network routing. *Hydrological
  Processes*, 27(15), 2171–2186. https://doi.org/10.1002/hyp.9740
""")
