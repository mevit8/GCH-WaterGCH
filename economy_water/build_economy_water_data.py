"""
economy_water/build_economy_water_data.py — Builds the small tables behind the
"Economy & Water" tab from the WaterReqGCH × GTAP-E archive (revision 1, v1.0).

Run locally, once, whenever the archive's results change; commit the CSV/JSON
files it writes next to this script.

    python economy_water/build_economy_water_data.py \
        --archive "../../WaterReqGCH_GTAP-E_R1_v1.0" \
        --shp data/pfaf_lev06_merged.shp

Writes (all for the central case exp50_tau1_calibrated: λ = 50%, τ = 1,
calibrated cooling mix):
  gtap_sector_changes.csv   GTAP-E output change by region × sector (BAU and NC, 2017→2050)
  national_water.csv        withdrawal by country × use category: 2017, BAU 2050, NC 2050
  category_totals.csv       global withdrawal by use category (headline basins)
  basin_stress.csv          basin water stress, BAU vs NC (channel S1), with centroids
  basin_shapes.geojson      simplified outlines of the 7,332 mapped basins (world map)
  headline.json             headline numbers (decomposition + stressed-basin counts)
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

PREFIX = "exp50_tau1_calibrated"
LAMBDA = 50
THRESHOLD = 0.40  # high stress: WS >= 0.40 (as in the paper and 06_decompose.py)

OUT = Path(__file__).resolve().parent

ap = argparse.ArgumentParser()
ap.add_argument("--archive", required=True, help="root of WaterReqGCH_GTAP-E_R1_v1.0")
ap.add_argument("--shp", default="data/pfaf_lev06_merged.shp",
                help="HydroBASINS level-6 shapefile, for basin centroids")
args = ap.parse_args()

A = Path(args.archive)
I, C, R = A / "01_inputs", A / "02_concordances", A / "04_results"

# ── 1. GTAP-E: output change by region × sector ───────────────────────────────
g = pd.read_csv(I / f"GTAP_128x28_EXP{LAMBDA}.csv")
iso = pd.read_csv(C / "ISO3_to_GTAP128.csv").drop_duplicates("GTAP_region")
g = g.merge(iso, left_on="region", right_on="GTAP_region", how="left")
assert g.ISO3.notna().all(), g[g.ISO3.isna()].region.unique()

gt = pd.DataFrame({
    "region": g.region,
    "ISO3": g.ISO3,
    "sector": g.sector,
    # within-region share of 2017 output value (%), see the archive README
    "share2017_pct": g.Q2017,
    "Q_BAU": g[f"Q_BAU_EXP{LAMBDA}"],
    "Q_NC": g[f"Q_NDC_EXP{LAMBDA}"],
    "bau_growth_pct": (g[f"BAU_factor_EXP{LAMBDA}"] - 1) * 100,
    "nc_growth_pct": (g[f"NDC_factor_EXP{LAMBDA}"] - 1) * 100,
    "nc_vs_bau_pct": (g[f"NDC_BAU_ratio_EXP{LAMBDA}"] - 1) * 100,
})
gt.round(6).to_csv(OUT / "gtap_sector_changes.csv", index=False)

# ── 2. National withdrawal by use category ────────────────────────────────────
n = pd.read_csv(R / f"{PREFIX}__National_Sector_Water.csv")
n = n[n.headline_include]
nw = (n.groupby(["ISO3", "GTAP_region", "category"], as_index=False)
        [["baseline_withdrawal_km3_per_year", "BAU2050_withdrawal_km3_per_year",
          "NDC2050_withdrawal_km3_per_year"]].sum()
        .rename(columns={"GTAP_region": "region",
                         "baseline_withdrawal_km3_per_year": "W2017",
                         "BAU2050_withdrawal_km3_per_year": "BAU2050",
                         "NDC2050_withdrawal_km3_per_year": "NC2050"}))
nw.round(5).to_csv(OUT / "national_water.csv", index=False)

cat = pd.read_csv(R / f"{PREFIX}__Category_Table.csv")
cat[cat.universe == "headline_basins"].to_csv(OUT / "category_totals.csv", index=False)

# ── 3. Basin stress, BAU vs NC ────────────────────────────────────────────────
b = pd.read_csv(R / f"{PREFIX}__Final_Basin_Channels.csv")
link = pd.read_csv(C / "Basin_Country_GTAP_Link.csv",
                   usecols=["PFAF_ID", "ADMIN", "ISO3", "dominant_country"])
link = link[link.dominant_country].drop_duplicates("PFAF_ID")[["PFAF_ID", "ISO3", "ADMIN"]]
b = b.merge(link, on="PFAF_ID", how="left")

ok = b.headline_clean & b.bau50_ws_x_r.notna() & b.S1_stress_ratio.notna()
bau_s = b.bau50_ws_x_r >= THRESHOLD
nc_s = b.S1_stress_ratio >= THRESHOLD
b["change_class"] = np.select(
    [~ok, bau_s & ~nc_s, ~bau_s & nc_s, bau_s & nc_s],
    ["excluded", "relieved", "newly stressed", "stays stressed"],
    "not stressed",
)

try:
    import geopandas as gpd
    shp = gpd.read_file(args.shp)[["PFAF_ID", "geometry"]]
    shp["PFAF_ID"] = pd.to_numeric(shp.PFAF_ID, errors="coerce")
    pts = shp.geometry.representative_point()
    cent = pd.DataFrame({"PFAF_ID": shp.PFAF_ID, "lon": pts.x, "lat": pts.y}).drop_duplicates("PFAF_ID")
    b = b.merge(cent, on="PFAF_ID", how="left")
except Exception as e:  # centroids are needed for the global map
    raise SystemExit(f"Could not read basin centroids from {args.shp}: {e}")

bs = pd.DataFrame({
    "PFAF_ID": b.PFAF_ID,
    "ISO3": b.ISO3,
    "country": b.ADMIN,
    "lon": b.lon.round(3),
    "lat": b.lat.round(3),
    "D_BAU": b.D_BAU_km3_per_year,
    "D_NC": b.D_NDC_km3_per_year,
    "D_comp": b.D_comp_km3_per_year,
    "ws_BAU": b.bau50_ws_x_r.where(ok),
    "ws_NC": b.S1_stress_ratio.where(ok),
    "headline_clean": b.headline_clean,
    "change_class": b.change_class,
})
bs.round(6).to_csv(OUT / "basin_stress.csv", index=False)

# Basin outlines for the world map (paper Fig. 5): only basins that carry a result
# (Aqueduct headline-clean, BAU 2050 withdrawal >= 1 Mm3/yr). The rest is drawn as
# grey land. Simplified (0.12°) and rounded (0.01°) to keep the file small.
import shapely
mapped = bs[bs.headline_clean & (bs.D_BAU >= 0.001)].PFAF_ID
geo = shp[shp.PFAF_ID.isin(mapped)].dissolve("PFAF_ID").reset_index()
geo["geometry"] = shapely.transform(geo.geometry.simplify(0.12), lambda c: np.round(c, 2))
geo = geo[~geo.geometry.is_empty]
geo["id"] = geo.PFAF_ID.astype(int).astype(str)
gj = json.loads(geo[["id", "geometry"]].to_json(drop_id=True))
for f in gj["features"]:  # feature id at top level (what Plotly matches on), no properties
    f["id"] = f.pop("properties")["id"]
(OUT / "basin_shapes.geojson").write_text(json.dumps(gj, separators=(",", ":")))

# ── 4. Headline numbers ───────────────────────────────────────────────────────
d = pd.read_csv(R / f"{PREFIX}__Decomposition.csv").iloc[0]
counts = bs.change_class.value_counts().to_dict()
assert counts.get("newly stressed", 0) == d.S1_new, (counts, d.S1_new)
assert counts.get("relieved", 0) == d.S1_relieved, (counts, d.S1_relieved)
assert counts.get("relieved", 0) + counts.get("stays stressed", 0) == d.S1_BAUstressed

head = {
    "scenario": PREFIX,
    "D_BAU_km3": float(d.D_BAU_km3),
    "D_NC_km3": float(d.D_NDC_km3),
    "D_comp_km3": float(d.D_comp_km3),
    "total_change_pct": float(d.total_change_pct),
    "composition_change_pct": float(d.composition_change_pct),
    "composition_share_pct": float(d.composition_share_pct),
    "scale_share_pct": float(d.scale_share_pct),
    "elec_BAU2050_km3": float(d.elec_BAU2050_km3),
    "elec_NC2050_km3": float(d.elec_NDC2050_km3),
    "elec_share_of_BAU_pct": float(d.elec_share_of_BAU_pct),
    "S1_BAU_stressed": int(d.S1_BAUstressed),
    "S1_new": int(d.S1_new),
    "S1_relieved": int(d.S1_relieved),
    "headline_basins": int(bs.headline_clean.sum()),
    "threshold": THRESHOLD,
}
(OUT / "headline.json").write_text(json.dumps(head, indent=2))

for f in sorted(OUT.glob("*.csv")) + [OUT / "headline.json", OUT / "basin_shapes.geojson"]:
    print(f"  {f.name:28s} {f.stat().st_size / 1e3:8.1f} kB")
print("counts:", counts)
