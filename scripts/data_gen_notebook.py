# Databricks notebook source
# MAGIC %md
# MAGIC # Store Order Recommendation - Data Generation (runs on serverless)
# MAGIC Generates 12 mock CSV datasets and writes them into the bronze source_files Volume.
# MAGIC Mirrors generate_data.py but runs on-cluster so PyPI installs happen on the workspace.

# COMMAND ----------

# MAGIC %pip install polars numpy mimesis
# COMMAND ----------
dbutils.library.restartPython()

# COMMAND ----------

import os, json
import numpy as np
import polars as pl
from mimesis import Generic
from mimesis.locales import Locale
from datetime import date, timedelta

dbutils.widgets.text("catalog", "store_order_rec")
CATALOG = dbutils.widgets.get("catalog")
VOL = f"/Volumes/{CATALOG}/bronze/source_files"
SEED = 42
rng = np.random.default_rng(SEED)
g = Generic(locale=Locale.EN, seed=SEED)
TODAY = date(2026, 6, 23)
HISTORY_WEEKS = 10
N_REC_DATES = 14

DEPARTMENTS = {
    "Produce": ["Fresh Fruit", "Fresh Vegetables", "Packaged Salads", "Herbs", "Organic Produce"],
    "Dairy": ["Milk", "Yogurt", "Cheese", "Butter & Eggs", "Plant-Based Dairy"],
    "Beverage": ["Soft Drinks", "Water", "Energy Drinks", "Juice", "Sports Drinks"],
    "Bakery": ["Bread", "Rolls & Buns", "Sweet Goods", "Tortillas", "Artisan Bread"],
    "Snacks": ["Chips", "Crackers", "Cookies", "Nuts", "Candy"],
    "Frozen": ["Frozen Meals", "Ice Cream", "Frozen Vegetables", "Frozen Pizza", "Frozen Breakfast"],
    "Deli": ["Sliced Meats", "Prepared Foods", "Cheese Counter", "Rotisserie", "Party Trays"],
}
DEPT_NAMES = list(DEPARTMENTS.keys())
DEPT_PERISHABILITY = {"Produce": "high", "Dairy": "high", "Bakery": "high", "Deli": "high",
                      "Beverage": "low", "Snacks": "low", "Frozen": "medium"}
DEPT_VELOCITY = {"Produce": 9.0, "Dairy": 8.0, "Beverage": 7.0, "Bakery": 6.0,
                 "Snacks": 5.0, "Frozen": 4.0, "Deli": 3.5}
PRICE_RANGES = {"Produce": (0.99, 7.99), "Dairy": (1.49, 9.99), "Beverage": (0.99, 12.99),
                "Bakery": (1.99, 8.99), "Snacks": (1.49, 6.99), "Frozen": (2.49, 11.99),
                "Deli": (3.99, 18.99)}
BANNERS = ["Albertsons", "Safeway", "Vons", "Jewel-Osco"]
REGIONS = ["Southern California", "Northern California", "Intermountain", "Southwest", "Midwest"]
STORE_FORMAT_COUNTS = {"flagship": 6, "standard": 12, "neighborhood": 7}
BRANDS = ["FreshHarvest", "ValleyPride", "GoldenField", "PureCrest", "SunOrchard", "DailyChoice",
          "MeadowLane", "CoastalCo", "PrairieBest", "OrchardView", "SummitFoods", "RiverbendCo",
          "TrueNorth", "GardenSelect", "HarvestMoon"]
SUPPLIERS = ["Pacific Produce Dist", "DairyDirect Logistics", "BevSupply National",
             "GoldenGrain Bakehouse", "SnackWorks Inc", "FrozenLine Cold Chain",
             "DeliCraft Foods", "FreshLink Wholesale", "RegionalDC Supply"]
OVERRIDE_REASONS = {
    "increase": ["LOCAL_EVENT_DEMAND", "PROMO_UPLIFT_EXPECTED", "WEEKEND_TRAFFIC",
                 "HISTORICAL_UNDERFORECAST", "WEATHER_DEMAND", "SEASONAL_PEAK"],
    "decrease": ["SHELF_CAPACITY_LIMIT", "SLOW_SELL_THROUGH", "OVERSTOCK_RISK",
                 "PERISHABLE_SPOILAGE", "BACKROOM_FULL", "PRIOR_OVERORDER"]}

# COMMAND ----------

# ── Stores ──
store_rows, sidx = [], 0
for fmt, count in STORE_FORMAT_COUNTS.items():
    for _ in range(count):
        sidx += 1
        region = str(rng.choice(REGIONS))
        store_rows.append({
            "store_id": f"STR-{sidx:03d}", "store_name": f"{rng.choice(BANNERS)} {g.address.city()}",
            "banner": str(rng.choice(BANNERS)), "region": region,
            "district": f"{region[:3].upper()}-D{rng.integers(1,6):02d}",
            "city": g.address.city(), "state": g.address.state(abbr=True), "store_format": fmt,
            "square_footage": int({"flagship": rng.integers(55000,70000), "standard": rng.integers(38000,55000),
                                   "neighborhood": rng.integers(18000,38000)}[fmt]),
            "manager_name": f"{g.person.first_name()} {g.person.last_name()}", "pilot_flag": sidx <= 8})
store_master = pl.DataFrame(store_rows)

# ── Products ──
N_SKUS = 400
prod_rows = []
for i in range(N_SKUS):
    dept = str(rng.choice(DEPT_NAMES)); category = str(rng.choice(DEPARTMENTS[dept]))
    unit_cost = round(float(rng.uniform(*PRICE_RANGES[dept])), 2)
    prod_rows.append({"sku_id": f"SKU-{10001+i}", "sku_name": f"{rng.choice(BRANDS)} {category}",
        "department": dept, "category": category, "brand": str(rng.choice(BRANDS)),
        "supplier": str(rng.choice(SUPPLIERS)), "perishability": DEPT_PERISHABILITY[dept],
        "unit_cost": unit_cost, "retail_price": round(unit_cost*float(rng.uniform(1.25,1.9)),2),
        "case_pack": int(rng.choice([6,8,12,12,24])), "shelf_capacity": int(rng.integers(24,160))})
product_master = pl.DataFrame(prod_rows)

store_ids = store_master["store_id"].to_list()
store_fmt_map = dict(zip(store_master["store_id"], store_master["store_format"]))
sku_ids = product_master["sku_id"].to_list()
sku_dept_map = dict(zip(product_master["sku_id"], product_master["department"]))
sku_price_map = dict(zip(product_master["sku_id"], product_master["retail_price"]))
sku_shelf_map = dict(zip(product_master["sku_id"], product_master["shelf_capacity"]))
sku_case_map = dict(zip(product_master["sku_id"], product_master["case_pack"]))
FORMAT_MULT = {"flagship": 1.6, "standard": 1.0, "neighborhood": 0.55}
all_pairs = [(s, k) for s in store_ids for k in sku_ids]
active_mask = rng.random(len(all_pairs)) < 0.62
active_pairs = [p for p, keep in zip(all_pairs, active_mask) if keep]
WEEKEND_BEV_STORES = set(store_ids[:5])
def ev(s, k): return DEPT_VELOCITY[sku_dept_map[k]] * FORMAT_MULT[store_fmt_map[s]]

# COMMAND ----------

# ── Sales ──
sales_rows, sell_through_map = [], {}
for (s, k) in active_pairs:
    base = ev(s, k); pair_demand = float(rng.uniform(0.6, 1.5)); recent_st = []
    for w in range(HISTORY_WEEKS):
        week_end = TODAY - timedelta(days=7*w); seasonal = 1.0 + 0.15*np.sin(w/4.0)
        weekly = max(0, int(base*7*pair_demand*seasonal*float(rng.uniform(0.8,1.2))))
        shelf = sku_shelf_map[k]; st = round(min(1.0, weekly/max(shelf*1.5,1)), 3)
        if w < 3: recent_st.append(st)
        sales_rows.append({"store_id": s, "sku_id": k, "week_ending": week_end.isoformat(),
                           "units_sold": weekly, "sell_through_pct": st})
    sell_through_map[(s, k)] = float(np.mean(recent_st)) if recent_st else 0.0
actual_sales = pl.DataFrame(sales_rows)

# ── Inventory ──
inv_rows, on_hand_map = [], {}
for (s, k) in active_pairs:
    vel = ev(s, k); on_hand = max(0, int(vel*float(rng.uniform(2,9)))); on_order = int(vel*float(rng.uniform(0,4)))
    on_hand_map[(s, k)] = on_hand
    inv_rows.append({"store_id": s, "sku_id": k, "snapshot_date": TODAY.isoformat(),
        "on_hand_units": on_hand, "on_order_units": on_order,
        "days_of_supply": round(on_hand/max(vel,0.1),1), "shelf_capacity": sku_shelf_map[k]})
inventory_positions = pl.DataFrame(inv_rows)

# ── Stockouts ──
stockout_rows = []
n_so = int(len(active_pairs)*0.04)
for idx in rng.choice(len(active_pairs), size=n_so, replace=False):
    s, k = active_pairs[idx]; vel = ev(s, k)
    stockout_rows.append({"store_id": s, "sku_id": k,
        "stockout_date": (TODAY-timedelta(days=int(rng.integers(1,60)))).isoformat(),
        "duration_days": int(rng.integers(1,4)), "lost_sales_units": int(vel*rng.uniform(1,4))})
stockouts = pl.DataFrame(stockout_rows)
stockout_pairs = {(r["store_id"], r["sku_id"]) for r in stockout_rows}

# ── Promotions ──
PROMO_TYPES = ["TPR", "BOGO", "Ad Feature", "Digital Coupon", "EDLP"]
promo_rows, promo_pairs = [], {}
for i in range(180):
    s = str(rng.choice(store_ids)); k = str(rng.choice(sku_ids))
    start = TODAY - timedelta(days=int(rng.integers(-7,45))); end = start + timedelta(days=int(rng.integers(7,21)))
    up = round(float(rng.uniform(0.1,0.6)),2)
    promo_rows.append({"promo_id": f"PROMO-{i+1:04d}", "store_id": s, "sku_id": k,
        "promo_type": str(rng.choice(PROMO_TYPES)), "start_date": start.isoformat(),
        "end_date": end.isoformat(), "expected_uplift_pct": up})
    if start <= TODAY <= end: promo_pairs[(s, k)] = up
promotions = pl.DataFrame(promo_rows)

# ── Local events ──
EVENT_TYPES = {"school_event": "Back-to-school / sports event driving snack & beverage demand",
    "festival": "Neighborhood festival shifting beverage and prepared-food mix",
    "weather": "Heat wave / storm changing produce and beverage demand",
    "holiday": "Local holiday driving bakery and deli demand",
    "sports": "Game day driving snack and beverage demand"}
event_rows, event_store_window = [], {}
for i in range(140):
    s = str(rng.choice(store_ids)); et = str(rng.choice(list(EVENT_TYPES.keys())))
    ed = TODAY + timedelta(days=int(rng.integers(-30,14))); impact = round(float(rng.uniform(0.1,0.5)),2)
    event_rows.append({"event_id": f"EVT-{i+1:04d}", "store_id": s, "event_date": ed.isoformat(),
        "event_type": et, "description": EVENT_TYPES[et], "expected_demand_impact_pct": impact})
    event_store_window.setdefault(s, []).append((ed, et, impact))
local_events = pl.DataFrame(event_rows)

# COMMAND ----------

# ── Recommendations ──
LEAD = 3; rec_rows, rec_lookup, rc = [], {}, 0
for (s, k) in active_pairs:
    vel = ev(s, k); oh = on_hand_map[(s, k)]; pu = promo_pairs.get((s, k), 0.0); eu = 0.0
    for ed, et, im in event_store_window.get(s, []):
        if 0 <= (ed-TODAY).days <= 7: eu = max(eu, im)
    forecast = vel*(LEAD+2)*(1+pu+eu); cp = sku_case_map[k]
    rq = int(round(max(0, forecast-oh)/cp))*cp
    conf = 0.9 - 0.25*(pu+eu)
    if (s, k) in stockout_pairs: conf -= 0.15
    if sku_dept_map[k] in ("Produce", "Bakery", "Deli"): conf -= 0.08
    conf += float(rng.uniform(-0.08, 0.08)); cs = round(min(0.98, max(0.30, conf)), 3)
    drivers = {"forecast_units": round(forecast,1), "on_hand_units": oh, "lead_time_days": LEAD,
        "promo_uplift_pct": pu, "event_uplift_pct": round(eu,2),
        "recent_sell_through": round(sell_through_map.get((s,k),0.0),3), "base_daily_velocity": round(vel,2)}
    rc += 1
    rec = {"rec_id": f"REC-{rc:07d}", "store_id": s, "sku_id": k, "rec_date": TODAY.isoformat(),
        "recommended_qty": rq, "forecast_units": round(forecast,1), "on_hand_units": oh,
        "confidence_score": cs, "drivers_json": json.dumps(drivers), "model_version": "rec-engine-v1.3"}
    rec_rows.append(rec); rec_lookup[(s, k)] = rec
order_recommendations = pl.DataFrame(rec_rows)

# ── Historical orders ──
hist_rows, hc = [], 0
for (s, k) in active_pairs:
    vel = ev(s, k); cp = sku_case_map[k]
    for w in range(1, HISTORY_WEEKS):
        od = TODAY - timedelta(days=7*w); sq = int(round(vel*5/cp))*cp
        if rng.random() < 0.3:
            src = "override"; oq = max(0, sq + int(rng.integers(-2,4))*cp)
        else:
            src = "system"; oq = sq
        hc += 1
        hist_rows.append({"order_id": f"ORD-{hc:08d}", "store_id": s, "sku_id": k,
            "order_date": od.isoformat(), "system_recommended_qty": sq, "ordered_qty": oq, "order_source": src})
historical_orders = pl.DataFrame(hist_rows)

# COMMAND ----------

# ── Overrides (with injected patterns) ──
USERS = [f"{g.person.first_name()} {g.person.last_name()}" for _ in range(40)]
APPROVAL_STATES = ["approved", "pending", "rejected"]
override_rows, oc = [], 0
def mk(rec, oq, reason, comment, dt, status):
    global oc; oc += 1
    return {"override_id": f"OVR-{oc:07d}", "rec_id": rec["rec_id"], "store_id": rec["store_id"],
        "sku_id": rec["sku_id"], "rec_date": rec["rec_date"], "original_qty": rec["recommended_qty"],
        "override_qty": int(max(0, oq)), "delta_qty": int(oq-rec["recommended_qty"]),
        "reason_code": reason, "user_comment": comment, "overridden_by": str(rng.choice(USERS)),
        "override_ts": dt.isoformat(), "confidence_score": rec["confidence_score"], "approval_status": status}
for (s, k), rec in rec_lookup.items():
    dept = sku_dept_map[k]; cp = sku_case_map[k]; st = sell_through_map.get((s, k), 0.0)
    dt = TODAY - timedelta(days=int(rng.integers(0, N_REC_DATES)), hours=int(rng.integers(0,24)))
    wknd = dt.weekday() >= 5; ov = None
    if dept == "Produce" and rng.random() < 0.55:
        if rng.random() < 0.6:
            ov = mk(rec, rec["recommended_qty"]+cp*int(rng.integers(1,3)), "LOCAL_EVENT_DEMAND",
                    "Farmers market traffic + weekend ad - bumping produce.", dt,
                    str(rng.choice(APPROVAL_STATES, p=[0.7,0.2,0.1])))
        else:
            ov = mk(rec, max(0, rec["recommended_qty"]-cp), "PERISHABLE_SPOILAGE",
                    "Trimming order - last week's produce had high shrink.", dt, "approved")
    elif dept == "Beverage" and s in WEEKEND_BEV_STORES and wknd and rng.random() < 0.7:
        ov = mk(rec, rec["recommended_qty"]+cp*int(rng.integers(1,4)), "WEEKEND_TRAFFIC",
                "Weekend beverage pull is always under-forecast here.", dt, "approved")
    elif dept == "Dairy" and st > 0.5 and rng.random() < 0.4:
        ov = mk(rec, max(0, rec["recommended_qty"]-cp*int(rng.integers(1,3))), "BACKROOM_FULL",
                "Cutting dairy despite strong sell-through - no cooler space.", dt,
                str(rng.choice(APPROVAL_STATES, p=[0.6,0.3,0.1])))
    elif rng.random() < 0.12:
        if rng.random() < 0.5:
            oq = rec["recommended_qty"]+cp; reason = str(rng.choice(OVERRIDE_REASONS["increase"])); comment = "Manual bump based on recent demand."
        else:
            oq = max(0, rec["recommended_qty"]-cp); reason = str(rng.choice(OVERRIDE_REASONS["decrease"])); comment = "Trimming to avoid overstock."
        status = str(rng.choice(["approved","pending"], p=[0.65,0.35])) if rec["confidence_score"] < 0.5 else str(rng.choice(APPROVAL_STATES, p=[0.7,0.2,0.1]))
        ov = mk(rec, oq, reason, comment, dt, status)
    if ov: override_rows.append(ov)
recommendation_overrides = pl.DataFrame(override_rows)

# ── Tribal knowledge ──
NOTE_TEMPLATES = [
    ("Produce", "Local high school football games every other Friday spike sports-drink and snack demand near {store}. Order heavier on game weeks."),
    ("Beverage", "The neighborhood around {store} skews toward sparkling water and energy drinks - system consistently under-orders these."),
    ("Dairy", "{store} has limited cooler space; large dairy recs back up in the backroom and spoil. Prefer smaller, more frequent orders."),
    ("Bakery", "Sunday morning bakery rush at {store} clears artisan bread by 10am. Front-load weekend bakery orders."),
    ("Frozen", "Heat waves drive ice-cream demand at {store}; watch the 10-day forecast in summer."),
    ("Deli", "Party-tray pre-orders around local festivals near {store} are not in the system - add a buffer."),
    ("Snacks", "Back-to-school weeks lift single-serve snacks at {store}; the recommendation lags the actual lift by a week."),
    ("Produce", "Organic produce at {store} moves slower midweek - Tuesday/Wednesday recs run high and shrink.")]
note_rows = []
for i in range(320):
    dept, tmpl = NOTE_TEMPLATES[int(rng.integers(0, len(NOTE_TEMPLATES)))]
    s = str(rng.choice(store_ids)); sn = store_master.filter(pl.col("store_id")==s)["store_name"][0]
    k = str(rng.choice([x for x in sku_ids if sku_dept_map[x]==dept]))
    note_rows.append({"note_id": f"NOTE-{i+1:05d}", "store_id": s, "department": dept, "sku_id": k,
        "note_text": tmpl.format(store=sn), "author": str(rng.choice(USERS)),
        "tags": json.dumps([dept.lower(), "tribal-knowledge"]),
        "created_ts": (TODAY-timedelta(days=int(rng.integers(0,120)))).isoformat()})
tribal_knowledge_notes = pl.DataFrame(note_rows)

# ── Discussions ──
SCOPE_TYPES = ["store", "department", "sku"]
SNIPPETS = ["Anyone else seeing produce shrink spike this week?", "Bumped beverages for the festival - confirm before cutoff.",
    "Dairy recs look high vs our cooler space, trimming.", "Approved the snack increase, back-to-school is real.",
    "Why did confidence drop on these bakery recs?", "Holding this one for the district call.",
    "Agree - system under-forecasts weekend beverage.", "Let's document this for next cycle."]
disc_rows, dc = [], 0
for t in range(120):
    sct = str(rng.choice(SCOPE_TYPES)); s = str(rng.choice(store_ids)); dept = str(rng.choice(DEPT_NAMES))
    tid = f"THREAD-{t+1:04d}"
    for m in range(int(rng.integers(2,6))):
        dc += 1
        disc_rows.append({"message_id": f"MSG-{dc:06d}", "thread_id": tid, "scope_type": sct,
            "store_id": s, "department": dept, "author": str(rng.choice(USERS)),
            "message_text": str(rng.choice(SNIPPETS)),
            "created_ts": (TODAY-timedelta(days=int(rng.integers(0,21)), hours=int(rng.integers(0,24)))).isoformat()})
peer_discussions = pl.DataFrame(disc_rows)

# COMMAND ----------

# ── Write CSVs to the Volume (one dir per table) ──
tables = {"store_master": store_master, "product_master": product_master,
    "order_recommendations": order_recommendations, "historical_orders": historical_orders,
    "actual_sales": actual_sales, "inventory_positions": inventory_positions, "stockouts": stockouts,
    "promotions": promotions, "local_events": local_events,
    "recommendation_overrides": recommendation_overrides,
    "tribal_knowledge_notes": tribal_knowledge_notes, "peer_discussions": peer_discussions}
for name, df in tables.items():
    d = f"{VOL}/{name}"
    os.makedirs(d, exist_ok=True)
    df.write_csv(f"{d}/{name}.csv")
    print(f"  wrote {name}: {len(df):,} rows -> {d}/{name}.csv")
print("DATA_GEN_COMPLETE")
