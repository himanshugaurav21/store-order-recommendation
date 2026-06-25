"""
Store Order Recommendation System - Mock Data Generator
========================================================
Polars + NumPy + Mimesis → Databricks Connect bridge.

Tables (written to {CATALOG}.bronze.*  and CSVs to the source_files Volume):
  - store_master              (~25 rows)   stores + region/district hierarchy
  - product_master            (~400 rows)  SKU / department / category
  - order_recommendations     (~10,000)    current-cycle recommended order qty + drivers
  - historical_orders         (~80,000)    past order cycles (system vs override source)
  - actual_sales              (~80,000)    weekly units sold + sell-through
  - inventory_positions       (~10,000)    current on-hand / on-order / days-of-supply
  - stockouts                 (~2,500)     stockout events + lost sales
  - promotions                (~180)       promo windows + expected uplift
  - local_events              (~140)       school / festival / weather demand drivers
  - recommendation_overrides  (~3,000)     override qty + reason + comment + approval status
  - tribal_knowledge_notes    (~320)       free-text peer notes (Vector Search corpus)
  - peer_discussions          (~450)       collaboration thread messages

Injected, queryable behavior patterns (so Genie/Canvas have a story):
  - High override rate on Produce in the last 14 days.
  - Beverage orders increased above system rec on weekends at specific stores.
  - Dairy orders reduced despite positive sell-through.
  - Recommendations approved despite low confidence scores.

Run:
  source config.env
  uv run --with polars --with numpy --with mimesis \
         --with "databricks-connect>=16.4,<17.0" generate_data.py
"""

import os
import json
import numpy as np
import polars as pl
from mimesis import Generic
from mimesis.locales import Locale
from datetime import date, timedelta

# ── Config ────────────────────────────────────────────────────────────
CATALOG = os.environ.get("SOR_CATALOG", "store_order_rec")
SCHEMA = "bronze"
SEED = 42
rng = np.random.default_rng(SEED)
g = Generic(locale=Locale.EN, seed=SEED)

TODAY = date(2026, 6, 23)
HISTORY_WEEKS = 10
N_REC_DATES = 14  # last 14 daily order cycles drive "last 14 days" Genie queries

# ── Reference constants ───────────────────────────────────────────────
# Departments span the perishable + center-store mix Albertsons store teams order.
DEPARTMENTS = {
    "Produce":   ["Fresh Fruit", "Fresh Vegetables", "Packaged Salads", "Herbs", "Organic Produce"],
    "Dairy":     ["Milk", "Yogurt", "Cheese", "Butter & Eggs", "Plant-Based Dairy"],
    "Beverage":  ["Soft Drinks", "Water", "Energy Drinks", "Juice", "Sports Drinks"],
    "Bakery":    ["Bread", "Rolls & Buns", "Sweet Goods", "Tortillas", "Artisan Bread"],
    "Snacks":    ["Chips", "Crackers", "Cookies", "Nuts", "Candy"],
    "Frozen":    ["Frozen Meals", "Ice Cream", "Frozen Vegetables", "Frozen Pizza", "Frozen Breakfast"],
    "Deli":      ["Sliced Meats", "Prepared Foods", "Cheese Counter", "Rotisserie", "Party Trays"],
}
DEPT_NAMES = list(DEPARTMENTS.keys())

# Perishability shortens shelf life → higher override sensitivity to local context.
DEPT_PERISHABILITY = {
    "Produce": "high", "Dairy": "high", "Bakery": "high", "Deli": "high",
    "Beverage": "low", "Snacks": "low", "Frozen": "medium",
}

# Baseline daily velocity per department for a typical store (units/day).
DEPT_VELOCITY = {
    "Produce": 9.0, "Dairy": 8.0, "Beverage": 7.0, "Bakery": 6.0,
    "Snacks": 5.0, "Frozen": 4.0, "Deli": 3.5,
}

PRICE_RANGES = {
    "Produce": (0.99, 7.99), "Dairy": (1.49, 9.99), "Beverage": (0.99, 12.99),
    "Bakery": (1.99, 8.99), "Snacks": (1.49, 6.99), "Frozen": (2.49, 11.99),
    "Deli": (3.99, 18.99),
}

BANNERS = ["Albertsons", "Safeway", "Vons", "Jewel-Osco"]
REGIONS = ["Southern California", "Northern California", "Intermountain", "Southwest", "Midwest"]
STORE_FORMATS = ["flagship", "standard", "neighborhood"]
STORE_FORMAT_COUNTS = {"flagship": 6, "standard": 12, "neighborhood": 7}

BRANDS = [
    "FreshHarvest", "ValleyPride", "GoldenField", "PureCrest", "SunOrchard",
    "DailyChoice", "MeadowLane", "CoastalCo", "PrairieBest", "OrchardView",
    "SummitFoods", "RiverbendCo", "TrueNorth", "GardenSelect", "HarvestMoon",
]
SUPPLIERS = [
    "Pacific Produce Dist", "DairyDirect Logistics", "BevSupply National",
    "GoldenGrain Bakehouse", "SnackWorks Inc", "FrozenLine Cold Chain",
    "DeliCraft Foods", "FreshLink Wholesale", "RegionalDC Supply",
]

OVERRIDE_REASONS = {
    "increase": ["LOCAL_EVENT_DEMAND", "PROMO_UPLIFT_EXPECTED", "WEEKEND_TRAFFIC",
                 "HISTORICAL_UNDERFORECAST", "WEATHER_DEMAND", "SEASONAL_PEAK"],
    "decrease": ["SHELF_CAPACITY_LIMIT", "SLOW_SELL_THROUGH", "OVERSTOCK_RISK",
                 "PERISHABLE_SPOILAGE", "BACKROOM_FULL", "PRIOR_OVERORDER"],
}

# ── 1. Store Master ───────────────────────────────────────────────────
print("Generating store_master...")
store_rows = []
sidx = 0
for fmt, count in STORE_FORMAT_COUNTS.items():
    for _ in range(count):
        sidx += 1
        region = rng.choice(REGIONS)
        store_rows.append({
            "store_id": f"STR-{sidx:03d}",
            "store_name": f"{rng.choice(BANNERS)} {g.address.city()}",
            "banner": str(rng.choice(BANNERS)),
            "region": str(region),
            "district": f"{region[:3].upper()}-D{rng.integers(1, 6):02d}",
            "city": g.address.city(),
            "state": g.address.state(abbr=True),
            "store_format": fmt,
            "square_footage": int({"flagship": rng.integers(55000, 70000),
                                   "standard": rng.integers(38000, 55000),
                                   "neighborhood": rng.integers(18000, 38000)}[fmt]),
            "manager_name": f"{g.person.first_name()} {g.person.last_name()}",
            # First 8 stores are the pilot cohort (UC-tagged downstream).
            "pilot_flag": sidx <= 8,
        })
store_master = pl.DataFrame(store_rows)
print(f"  store_master: {len(store_master)} rows")

# ── 2. Product Master ─────────────────────────────────────────────────
print("Generating product_master...")
N_SKUS = 400
prod_rows = []
for i in range(N_SKUS):
    dept = str(rng.choice(DEPT_NAMES))
    category = str(rng.choice(DEPARTMENTS[dept]))
    unit_cost = round(float(rng.uniform(*PRICE_RANGES[dept])), 2)
    prod_rows.append({
        "sku_id": f"SKU-{10001 + i}",
        "sku_name": f"{rng.choice(BRANDS)} {category}",
        "department": dept,
        "category": category,
        "brand": str(rng.choice(BRANDS)),
        "supplier": str(rng.choice(SUPPLIERS)),
        "perishability": DEPT_PERISHABILITY[dept],
        "unit_cost": unit_cost,
        "retail_price": round(unit_cost * float(rng.uniform(1.25, 1.9)), 2),
        "case_pack": int(rng.choice([6, 8, 12, 12, 24])),
        "shelf_capacity": int(rng.integers(24, 160)),
    })
product_master = pl.DataFrame(prod_rows)
print(f"  product_master: {len(product_master)} rows")

# ── Lookups ───────────────────────────────────────────────────────────
store_ids = store_master["store_id"].to_list()
store_fmt_map = dict(zip(store_master["store_id"], store_master["store_format"]))
store_pilot_map = dict(zip(store_master["store_id"], store_master["pilot_flag"]))
sku_ids = product_master["sku_id"].to_list()
sku_dept_map = dict(zip(product_master["sku_id"], product_master["department"]))
sku_cat_map = dict(zip(product_master["sku_id"], product_master["category"]))
sku_price_map = dict(zip(product_master["sku_id"], product_master["retail_price"]))
sku_shelf_map = dict(zip(product_master["sku_id"], product_master["shelf_capacity"]))
sku_case_map = dict(zip(product_master["sku_id"], product_master["case_pack"]))

FORMAT_MULT = {"flagship": 1.6, "standard": 1.0, "neighborhood": 0.55}

# Pick a subset of active store-sku pairs (a store doesn't carry every SKU).
all_pairs = [(s, k) for s in store_ids for k in sku_ids]
active_mask = rng.random(len(all_pairs)) < 0.62
active_pairs = [p for p, keep in zip(all_pairs, active_mask) if keep]
print(f"  active store-sku pairs: {len(active_pairs):,}")

# Stores flagged for the injected "weekend beverage increase" behavior.
WEEKEND_BEV_STORES = set(store_ids[:5])

def expected_velocity(store_id: str, sku_id: str) -> float:
    return DEPT_VELOCITY[sku_dept_map[sku_id]] * FORMAT_MULT[store_fmt_map[store_id]]

# ── 3. Actual Sales (weekly, last HISTORY_WEEKS) ──────────────────────
print("Generating actual_sales...")
sales_rows = []
sell_through_map = {}  # (store,sku) -> recent sell-through pct
for (store_id, sku_id) in active_pairs:
    base = expected_velocity(store_id, sku_id)
    # A persistent demand multiplier per pair (some pairs sell better than expected).
    pair_demand = float(rng.uniform(0.6, 1.5))
    recent_st = []
    for w in range(HISTORY_WEEKS):
        week_end = TODAY - timedelta(days=7 * w)
        seasonal = 1.0 + 0.15 * np.sin(w / 4.0)
        weekly_units = max(0, int(base * 7 * pair_demand * seasonal * float(rng.uniform(0.8, 1.2))))
        shelf = sku_shelf_map[sku_id]
        sell_through = round(min(1.0, weekly_units / max(shelf * 1.5, 1)), 3)
        if w < 3:
            recent_st.append(sell_through)
        sales_rows.append({
            "store_id": store_id,
            "sku_id": sku_id,
            "week_ending": week_end.isoformat(),
            "units_sold": weekly_units,
            "sell_through_pct": sell_through,
        })
    sell_through_map[(store_id, sku_id)] = float(np.mean(recent_st)) if recent_st else 0.0
actual_sales = pl.DataFrame(sales_rows)
print(f"  actual_sales: {len(actual_sales)} rows")

# ── 4. Inventory Positions (current snapshot) ─────────────────────────
print("Generating inventory_positions...")
inv_rows = []
on_hand_map = {}
for (store_id, sku_id) in active_pairs:
    vel = expected_velocity(store_id, sku_id)
    on_hand = max(0, int(vel * float(rng.uniform(2, 9))))
    on_order = int(vel * float(rng.uniform(0, 4)))
    dos = round(on_hand / max(vel, 0.1), 1)
    on_hand_map[(store_id, sku_id)] = on_hand
    inv_rows.append({
        "store_id": store_id,
        "sku_id": sku_id,
        "snapshot_date": TODAY.isoformat(),
        "on_hand_units": on_hand,
        "on_order_units": on_order,
        "days_of_supply": dos,
        "shelf_capacity": sku_shelf_map[sku_id],
    })
inventory_positions = pl.DataFrame(inv_rows)
print(f"  inventory_positions: {len(inventory_positions)} rows")

# ── 5. Stockouts ──────────────────────────────────────────────────────
print("Generating stockouts...")
stockout_rows = []
n_stockouts = int(len(active_pairs) * 0.04)
so_indices = rng.choice(len(active_pairs), size=n_stockouts, replace=False)
for idx in so_indices:
    store_id, sku_id = active_pairs[idx]
    days_ago = int(rng.integers(1, 60))
    vel = expected_velocity(store_id, sku_id)
    stockout_rows.append({
        "store_id": store_id,
        "sku_id": sku_id,
        "stockout_date": (TODAY - timedelta(days=days_ago)).isoformat(),
        "duration_days": int(rng.integers(1, 4)),
        "lost_sales_units": int(vel * rng.uniform(1, 4)),
    })
stockouts = pl.DataFrame(stockout_rows)
stockout_pairs = {(r["store_id"], r["sku_id"]) for r in stockout_rows}
print(f"  stockouts: {len(stockouts)} rows")

# ── 6. Promotions ─────────────────────────────────────────────────────
print("Generating promotions...")
PROMO_TYPES = ["TPR", "BOGO", "Ad Feature", "Digital Coupon", "EDLP"]
promo_rows = []
promo_pairs = {}  # (store,sku) -> uplift pct (active near TODAY)
for i in range(180):
    sku_id = str(rng.choice(sku_ids))
    store_id = str(rng.choice(store_ids))
    start = TODAY - timedelta(days=int(rng.integers(-7, 45)))
    end = start + timedelta(days=int(rng.integers(7, 21)))
    uplift = round(float(rng.uniform(0.1, 0.6)), 2)
    promo_rows.append({
        "promo_id": f"PROMO-{i+1:04d}",
        "store_id": store_id,
        "sku_id": sku_id,
        "promo_type": str(rng.choice(PROMO_TYPES)),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "expected_uplift_pct": uplift,
    })
    if start <= TODAY <= end:
        promo_pairs[(store_id, sku_id)] = uplift
promotions = pl.DataFrame(promo_rows)
print(f"  promotions: {len(promotions)} rows")

# ── 7. Local Events ───────────────────────────────────────────────────
print("Generating local_events...")
EVENT_TYPES = {
    "school_event": "Back-to-school / sports event driving snack & beverage demand",
    "festival": "Neighborhood festival shifting beverage and prepared-food mix",
    "weather": "Heat wave / storm changing produce and beverage demand",
    "holiday": "Local holiday driving bakery and deli demand",
    "sports": "Game day driving snack and beverage demand",
}
event_rows = []
event_store_window = {}  # store -> list of (date, type, impact)
for i in range(140):
    store_id = str(rng.choice(store_ids))
    etype = str(rng.choice(list(EVENT_TYPES.keys())))
    edate = TODAY + timedelta(days=int(rng.integers(-30, 14)))
    impact = round(float(rng.uniform(0.1, 0.5)), 2)
    event_rows.append({
        "event_id": f"EVT-{i+1:04d}",
        "store_id": store_id,
        "event_date": edate.isoformat(),
        "event_type": etype,
        "description": EVENT_TYPES[etype],
        "expected_demand_impact_pct": impact,
    })
    event_store_window.setdefault(store_id, []).append((edate, etype, impact))
local_events = pl.DataFrame(event_rows)
print(f"  local_events: {len(local_events)} rows")

# ── 8. Order Recommendations (current cycle per active pair) ──────────
# recommended_qty derived from forecast demand over lead time minus net on-hand,
# rounded to case pack. Confidence reflects signal agreement + data freshness.
print("Generating order_recommendations...")
LEAD_TIME_DAYS = 3
rec_rows = []
rec_lookup = {}  # (store,sku) -> rec dict for the current cycle
rec_counter = 0
for (store_id, sku_id) in active_pairs:
    vel = expected_velocity(store_id, sku_id)
    on_hand = on_hand_map[(store_id, sku_id)]
    promo_uplift = promo_pairs.get((store_id, sku_id), 0.0)
    # event uplift if any event for this store within the next week
    evt_uplift = 0.0
    for edate, etype, impact in event_store_window.get(store_id, []):
        if 0 <= (edate - TODAY).days <= 7:
            evt_uplift = max(evt_uplift, impact)
    forecast_units = vel * (LEAD_TIME_DAYS + 2) * (1 + promo_uplift + evt_uplift)
    raw_need = max(0, forecast_units - on_hand)
    case_pack = sku_case_map[sku_id]
    recommended_qty = int(round(raw_need / case_pack)) * case_pack

    # Confidence: lower when promo/event uplift is large (more uncertainty),
    # when recently stocked out, or for highly perishable departments.
    conf = 0.9
    conf -= 0.25 * (promo_uplift + evt_uplift)
    if (store_id, sku_id) in stockout_pairs:
        conf -= 0.15
    if sku_dept_map[sku_id] in ("Produce", "Bakery", "Deli"):
        conf -= 0.08
    conf += float(rng.uniform(-0.08, 0.08))
    confidence_score = round(min(0.98, max(0.30, conf)), 3)

    drivers = {
        "forecast_units": round(forecast_units, 1),
        "on_hand_units": on_hand,
        "lead_time_days": LEAD_TIME_DAYS,
        "promo_uplift_pct": promo_uplift,
        "event_uplift_pct": round(evt_uplift, 2),
        "recent_sell_through": round(sell_through_map.get((store_id, sku_id), 0.0), 3),
        "base_daily_velocity": round(vel, 2),
    }
    rec_counter += 1
    rec = {
        "rec_id": f"REC-{rec_counter:07d}",
        "store_id": store_id,
        "sku_id": sku_id,
        "rec_date": TODAY.isoformat(),
        "recommended_qty": recommended_qty,
        "forecast_units": round(forecast_units, 1),
        "on_hand_units": on_hand,
        "confidence_score": confidence_score,
        "drivers_json": json.dumps(drivers),
        "model_version": "rec-engine-v1.3",
    }
    rec_rows.append(rec)
    rec_lookup[(store_id, sku_id)] = rec
order_recommendations = pl.DataFrame(rec_rows)
print(f"  order_recommendations: {len(order_recommendations)} rows")

# ── 9. Historical Orders (past cycles) ────────────────────────────────
print("Generating historical_orders...")
hist_rows = []
hist_counter = 0
for (store_id, sku_id) in active_pairs:
    vel = expected_velocity(store_id, sku_id)
    case_pack = sku_case_map[sku_id]
    for w in range(1, HISTORY_WEEKS):
        order_date = TODAY - timedelta(days=7 * w)
        sys_qty = int(round(vel * 5 / case_pack)) * case_pack
        # ~30% historically overridden
        if rng.random() < 0.3:
            source = "override"
            ordered_qty = max(0, sys_qty + int(rng.integers(-2, 4)) * case_pack)
        else:
            source = "system"
            ordered_qty = sys_qty
        hist_counter += 1
        hist_rows.append({
            "order_id": f"ORD-{hist_counter:08d}",
            "store_id": store_id,
            "sku_id": sku_id,
            "order_date": order_date.isoformat(),
            "system_recommended_qty": sys_qty,
            "ordered_qty": ordered_qty,
            "order_source": source,
        })
historical_orders = pl.DataFrame(hist_rows)
print(f"  historical_orders: {len(historical_orders)} rows")

# ── 10. Recommendation Overrides (last N_REC_DATES days) ──────────────
# Inject the four queryable behavior patterns described in the module docstring.
print("Generating recommendation_overrides...")
USERS = [f"{g.person.first_name()} {g.person.last_name()}" for _ in range(40)]
APPROVAL_STATES = ["approved", "pending", "rejected"]
override_rows = []
ov_counter = 0

def make_override(rec, override_qty, reason, comment, override_dt, approval_status):
    global ov_counter
    ov_counter += 1
    return {
        "override_id": f"OVR-{ov_counter:07d}",
        "rec_id": rec["rec_id"],
        "store_id": rec["store_id"],
        "sku_id": rec["sku_id"],
        "rec_date": rec["rec_date"],
        "original_qty": rec["recommended_qty"],
        "override_qty": int(max(0, override_qty)),
        "delta_qty": int(override_qty - rec["recommended_qty"]),
        "reason_code": reason,
        "user_comment": comment,
        "overridden_by": str(rng.choice(USERS)),
        "override_ts": override_dt.isoformat(),
        "confidence_score": rec["confidence_score"],
        "approval_status": approval_status,
    }

for (store_id, sku_id), rec in rec_lookup.items():
    dept = sku_dept_map[sku_id]
    case_pack = sku_case_map[sku_id]
    st = sell_through_map.get((store_id, sku_id), 0.0)
    override_dt = TODAY - timedelta(days=int(rng.integers(0, N_REC_DATES)),
                                    hours=int(rng.integers(0, 24)))
    is_weekend = override_dt.weekday() >= 5

    override = None
    # Pattern A: Produce overrides are frequent (high override rate).
    if dept == "Produce" and rng.random() < 0.55:
        if rng.random() < 0.6:
            qty = rec["recommended_qty"] + case_pack * int(rng.integers(1, 3))
            override = make_override(rec, qty, "LOCAL_EVENT_DEMAND",
                                     "Farmers market traffic + weekend ad — bumping produce.",
                                     override_dt, str(rng.choice(APPROVAL_STATES, p=[0.7, 0.2, 0.1])))
        else:
            qty = max(0, rec["recommended_qty"] - case_pack)
            override = make_override(rec, qty, "PERISHABLE_SPOILAGE",
                                     "Trimming order — last week's produce had high shrink.",
                                     override_dt, "approved")
    # Pattern B: Weekend beverage increases above system rec at specific stores.
    elif dept == "Beverage" and store_id in WEEKEND_BEV_STORES and is_weekend and rng.random() < 0.7:
        qty = rec["recommended_qty"] + case_pack * int(rng.integers(1, 4))
        override = make_override(rec, qty, "WEEKEND_TRAFFIC",
                                 "Weekend beverage pull is always under-forecast here.",
                                 override_dt, "approved")
    # Pattern C: Dairy reduced despite positive sell-through.
    elif dept == "Dairy" and st > 0.5 and rng.random() < 0.4:
        qty = max(0, rec["recommended_qty"] - case_pack * int(rng.integers(1, 3)))
        override = make_override(rec, qty, "BACKROOM_FULL",
                                 "Cutting dairy despite strong sell-through — no cooler space.",
                                 override_dt, str(rng.choice(APPROVAL_STATES, p=[0.6, 0.3, 0.1])))
    # Baseline overrides elsewhere (~12%).
    elif rng.random() < 0.12:
        direction = "increase" if rng.random() < 0.5 else "decrease"
        if direction == "increase":
            qty = rec["recommended_qty"] + case_pack
            reason = str(rng.choice(OVERRIDE_REASONS["increase"]))
            comment = "Manual bump based on recent demand."
        else:
            qty = max(0, rec["recommended_qty"] - case_pack)
            reason = str(rng.choice(OVERRIDE_REASONS["decrease"]))
            comment = "Trimming to avoid overstock."
        # Pattern D: low-confidence recs sometimes still approved.
        if rec["confidence_score"] < 0.5:
            status = str(rng.choice(["approved", "pending"], p=[0.65, 0.35]))
        else:
            status = str(rng.choice(APPROVAL_STATES, p=[0.7, 0.2, 0.1]))
        override = make_override(rec, qty, reason, comment, override_dt, status)

    if override:
        override_rows.append(override)

recommendation_overrides = pl.DataFrame(override_rows)
print(f"  recommendation_overrides: {len(recommendation_overrides)} rows")

# ── 11. Tribal Knowledge Notes (Vector Search corpus) ─────────────────
print("Generating tribal_knowledge_notes...")
NOTE_TEMPLATES = [
    ("Produce", "Local high school football games every other Friday spike sports-drink and snack demand near {store}. Order heavier on game weeks."),
    ("Beverage", "The neighborhood around {store} skews toward sparkling water and energy drinks — system consistently under-orders these."),
    ("Dairy", "{store} has limited cooler space; large dairy recs back up in the backroom and spoil. Prefer smaller, more frequent orders."),
    ("Bakery", "Sunday morning bakery rush at {store} clears artisan bread by 10am. Front-load weekend bakery orders."),
    ("Frozen", "Heat waves drive ice-cream demand at {store}; watch the 10-day forecast in summer."),
    ("Deli", "Party-tray pre-orders around local festivals near {store} are not in the system — add a buffer."),
    ("Snacks", "Back-to-school weeks lift single-serve snacks at {store}; the recommendation lags the actual lift by a week."),
    ("Produce", "Organic produce at {store} moves slower midweek — Tuesday/Wednesday recs run high and shrink."),
]
note_rows = []
for i in range(320):
    dept, template = NOTE_TEMPLATES[int(rng.integers(0, len(NOTE_TEMPLATES)))]
    store_id = str(rng.choice(store_ids))
    store_name = store_master.filter(pl.col("store_id") == store_id)["store_name"][0]
    sku_id = str(rng.choice([k for k in sku_ids if sku_dept_map[k] == dept]))
    note_text = template.format(store=store_name)
    note_rows.append({
        "note_id": f"NOTE-{i+1:05d}",
        "store_id": store_id,
        "department": dept,
        "sku_id": sku_id,
        "note_text": note_text,
        "author": str(rng.choice(USERS)),
        "tags": json.dumps([dept.lower(), "tribal-knowledge"]),
        "created_ts": (TODAY - timedelta(days=int(rng.integers(0, 120)))).isoformat(),
    })
tribal_knowledge_notes = pl.DataFrame(note_rows)
print(f"  tribal_knowledge_notes: {len(tribal_knowledge_notes)} rows")

# ── 12. Peer Discussions ──────────────────────────────────────────────
print("Generating peer_discussions...")
disc_rows = []
disc_counter = 0
SCOPE_TYPES = ["store", "department", "sku"]
MESSAGE_SNIPPETS = [
    "Anyone else seeing produce shrink spike this week?",
    "Bumped beverages for the festival — confirm before cutoff.",
    "Dairy recs look high vs our cooler space, trimming.",
    "Approved the snack increase, back-to-school is real.",
    "Why did confidence drop on these bakery recs?",
    "Holding this one for the district call.",
    "Agree — system under-forecasts weekend beverage.",
    "Let's document this for next cycle.",
]
for t in range(120):
    scope_type = str(rng.choice(SCOPE_TYPES))
    store_id = str(rng.choice(store_ids))
    dept = str(rng.choice(DEPT_NAMES))
    thread_id = f"THREAD-{t+1:04d}"
    n_msgs = int(rng.integers(2, 6))
    for m in range(n_msgs):
        disc_counter += 1
        disc_rows.append({
            "message_id": f"MSG-{disc_counter:06d}",
            "thread_id": thread_id,
            "scope_type": scope_type,
            "store_id": store_id,
            "department": dept,
            "author": str(rng.choice(USERS)),
            "message_text": str(rng.choice(MESSAGE_SNIPPETS)),
            "created_ts": (TODAY - timedelta(days=int(rng.integers(0, 21)),
                                             hours=int(rng.integers(0, 24)))).isoformat(),
        })
peer_discussions = pl.DataFrame(disc_rows)
print(f"  peer_discussions: {len(peer_discussions)} rows")

# ── Write CSVs locally ────────────────────────────────────────────────
print("\n--- Writing local CSVs ---")
output_dir = "/tmp/store_order_rec_csvs"
os.makedirs(output_dir, exist_ok=True)

tables = {
    "store_master": store_master,
    "product_master": product_master,
    "order_recommendations": order_recommendations,
    "historical_orders": historical_orders,
    "actual_sales": actual_sales,
    "inventory_positions": inventory_positions,
    "stockouts": stockouts,
    "promotions": promotions,
    "local_events": local_events,
    "recommendation_overrides": recommendation_overrides,
    "tribal_knowledge_notes": tribal_knowledge_notes,
    "peer_discussions": peer_discussions,
}
for name, df in tables.items():
    df.write_csv(f"{output_dir}/{name}.csv")
    print(f"  {name}.csv ({len(df):,} rows)")

# ── Write to Unity Catalog via Databricks Connect ────────────────────
print("\n--- Writing to Unity Catalog ---")
profile = os.environ.get("DATABRICKS_PROFILE", "DEFAULT")
os.environ["DATABRICKS_CONFIG_PROFILE"] = profile
print(f"  Using profile: {profile}")

from databricks.connect import DatabricksSession

spark = DatabricksSession.builder.serverless().getOrCreate()

for table_name, df in tables.items():
    print(f"  Writing {CATALOG}.{SCHEMA}.{table_name}...")
    spark_df = spark.createDataFrame(df.to_pandas())
    (spark_df.write.format("delta")
     .mode("overwrite")
     .option("overwriteSchema", "true")
     .saveAsTable(f"{CATALOG}.{SCHEMA}.{table_name}"))
    count = spark.table(f"{CATALOG}.{SCHEMA}.{table_name}").count()
    print(f"    done - {count:,} rows")

# ── Upload CSVs to Volume ────────────────────────────────────────────
print("\n--- Uploading CSVs to Volume ---")
volume_path = f"/Volumes/{CATALOG}/{SCHEMA}/source_files"
for table_name in tables:
    local_path = f"{output_dir}/{table_name}.csv"
    csv_df = spark.read.option("header", "true").option("inferSchema", "true").csv(local_path)
    csv_df.write.mode("overwrite").option("header", "true").csv(f"{volume_path}/{table_name}")
    print(f"  {table_name}.csv -> {volume_path}/{table_name}/")

print("\n=== Data generation complete! ===")
print(f"  Catalog: {CATALOG}")
print(f"  Tables: {', '.join(tables.keys())}")
spark.stop()
