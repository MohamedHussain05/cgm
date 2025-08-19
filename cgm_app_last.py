import os, sys, sqlite3
from pathlib import Path
from datetime import datetime, timedelta
import pandas as pd
import streamlit as st
import plotly.express as px

# ---- Flat layout imports ----
BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.append(str(BASE))

try:
    from db_manager import DBManager  # type: ignore
except Exception:
    DBManager = None  # type: ignore

try:
    from data_fetcher import DataFetcher  # type: ignore
except Exception:
    DataFetcher = None  # type: ignore

try:
    import config  # type: ignore
    DEXCOM_USERNAME = getattr(config, "DEXCOM_USERNAME", "")
    DEXCOM_PASSWORD = getattr(config, "DEXCOM_PASSWORD", "")
    DEXCOM_OUS_STATE = getattr(config, "DEXCOM_OUS_STATE", "")
    GLUCOSE_DB_PATH = getattr(config, "GLUCOSE_DB_PATH", getattr(config, "GLUCOSE_DB_NAME", "glucose_data.db"))
except Exception:
    DEXCOM_USERNAME = DEXCOM_PASSWORD = DEXCOM_OUS_STATE = ""
    GLUCOSE_DB_PATH = "glucose_data.db"

from diet_recommendation import DietRecommender

# ---- Helpers & data layer ----
TIME_CHOICES = ["Last 1 hour", "Last 5 hours", "Last 24 hours", "Last 7 days", "All data"]

def timerange_selector(default="Last 24 hours"):
    if default not in TIME_CHOICES:
        default = "Last 24 hours"
    idx = TIME_CHOICES.index(default)
    choice = st.radio("Time range", TIME_CHOICES, index=idx, horizontal=True)
    now = datetime.now()  # local naive; NO timezone conversion
    starts = {
        "Last 1 hour": now - timedelta(hours=1),
        "Last 5 hours": now - timedelta(hours=5),
        "Last 24 hours": now - timedelta(hours=24),
        "Last 7 days": now - timedelta(days=7),
        "All data": None,
    }
    return {"label": choice, "start": starts[choice], "end": now}

def _load_via_dbmanager():
    if DBManager is None:
        return None
    try:
        db = DBManager()
        if hasattr(db, "get_data_df"):
            return db.get_data_df(minutes_ago=None)
        if hasattr(db, "fetch_all"):
            return db.fetch_all()
    except Exception as e:
        st.warning(f"DBManager path failed: {e}")
    return None

def _fallback_sql():
    db_path = GLUCOSE_DB_PATH
    if not Path(db_path).exists():
        cand = BASE / db_path
        if cand.exists():
            db_path = str(cand)

    if not Path(db_path).exists():
        st.error(f"Database not found at '{db_path}'. Update GLUCOSE_DB_PATH/NAME in config.py.")
        return pd.DataFrame(columns=["timestamp", "value_mg_dl"])

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        table_candidates = ["dexcom_data", "glucose_readings"]
        table, cols_info = None, []
        for t in table_candidates:
            cols_info = cur.execute(f"PRAGMA table_info({t})").fetchall()
            if cols_info:
                table = t
                break
        if not table:
            st.error(f"None of the expected tables found: {table_candidates}")
            return pd.DataFrame(columns=["timestamp", "value_mg_dl"])

        cols = [r[1] for r in cols_info]
        val_col = "value_mg_dl" if "value_mg_dl" in cols else ("value_mgdl" if "value_mgdl" in cols else None)
        if val_col is None:
            st.error(f"Could not find a value column ('value_mg_dl' or 'value_mgdl') in '{table}'.")
            return pd.DataFrame(columns=["timestamp", "value_mg_dl"])

        fields = ["timestamp", val_col]
        if "trend_description" in cols: fields.append("trend_description")
        if "trend_arrow" in cols: fields.append("trend_arrow")
        q = f"SELECT {', '.join(fields)} FROM {table} ORDER BY timestamp"
        df = pd.read_sql_query(q, conn)
    finally:
        try:
            conn.close()
        except Exception:
            pass

    if "value_mgdl" in df.columns and "value_mg_dl" not in df.columns:
        df["value_mg_dl"] = df["value_mgdl"]
    return df

def load_all_df():
    df = _load_via_dbmanager()
    if df is None or df.empty:
        df = _fallback_sql()
    if df.empty:
        return df

    if "value_mg_dl" not in df.columns and "value_mgdl" in df.columns:
        df["value_mg_dl"] = df["value_mgdl"]

    if df["timestamp"].dtype == object:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    try:
        if hasattr(df["timestamp"].dtype, "tz") or str(df["timestamp"].dtype).startswith("datetime64[ns,"):
            df["timestamp"] = df["timestamp"].dt.tz_localize(None)
    except Exception:
        pass

    df["value_mg_dl"] = pd.to_numeric(df["value_mg_dl"], errors="coerce")
    df = df.dropna(subset=["timestamp", "value_mg_dl"]).sort_values("timestamp")
    return df

def filter_df(df, tr):
    if df.empty:
        return df
    if tr["start"] is None:
        return df[df["timestamp"] <= tr["end"]]
    return df[(df["timestamp"] >= tr["start"]) & (df["timestamp"] <= tr["end"])]

def kpis(df):
    last = df.iloc[-1]
    latest_time = last["timestamp"]
    latest_mgdl = float(last["value_mg_dl"])
    trend_desc = last.get("trend_description", "")
    trend_arrow = last.get("trend_arrow", "")
    span = df["timestamp"].max() - df["timestamp"].min()
    in_range = df[(df["value_mg_dl"] >= 70) & (df["value_mg_dl"] <= 180)]
    tir_pct = (len(in_range) / len(df) * 100.0) if len(df) else 0.0
    return {
        "latest_time": latest_time,
        "latest_mgdl": latest_mgdl,
        "trend_desc": trend_desc,
        "trend_arrow": trend_arrow,
        "span_str": str(span),
        "n_rows": len(df),
        "tir_pct": tir_pct,
    }

# ---------- tolerant JSON helpers for the Diet tab ----------
def _norm(s: str) -> str:
    return s.strip().lower().replace("-", "").replace(" ", "")

def _find_key(d: dict, tokens: list[str]) -> str | None:
    """Return the original dict key whose normalized form contains any token."""
    for k in d.keys():
        nk = _norm(k)
        for t in tokens:
            if t in nk:
                return k
    return None

def _as_list(section, period: str | None = None):
    """
    Return a flat list for a section that might be:
      - already a list
      - a dict of lists like {"Breakfast": [...], "Lunch": [...]}
    """
    if isinstance(section, list):
        return section
    if isinstance(section, dict):
        if period:
            # try to find exact/close match for the period key
            wanted = _norm(period)
            for k, v in section.items():
                if _norm(k) == wanted and isinstance(v, list):
                    return v
        # otherwise flatten all list values
        out = []
        for v in section.values():
            if isinstance(v, list):
                out.extend(v)
        return out
    return []

# ---- UI ----
st.set_page_config(page_title="CGM Dashboard", page_icon="🩺", layout="wide")
st.title("CGM Dashboard")
st.caption("Flat-layout friendly. No timezone conversion — timestamps used exactly as stored.")

tab_overview, tab_history, tab_fetch, tab_diet = st.tabs(["Overview", "History", "Fetcher", "Diet Suggestion"])

with tab_overview:
    tr = timerange_selector("Last 24 hours")
    df_all = load_all_df()
    df = filter_df(df_all, tr)

    if df.empty:
        st.warning("No data available for the selected range.")
    else:
        m = kpis(df)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Latest (mg/dL)", f"{m['latest_mgdl']:.0f}")
        c2.metric("Data Points", f"{m['n_rows']:,}")
        c3.metric("Time Span", m["span_str"])
        c4.metric("TIR 70–180", f"{m['tir_pct']:.1f}%")
        st.info(f"Latest at {m['latest_time'].strftime('%Y-%m-%d %H:%M')} — {m['trend_desc']} {m['trend_arrow']}")
        st.plotly_chart(px.line(df, x="timestamp", y="value_mg_dl", markers=True, title="Glucose (mg/dL)"),
                        use_container_width=True)
        st.plotly_chart(px.histogram(df, x="value_mg_dl", nbins=30, title="Distribution (mg/dL)"),
                        use_container_width=True)

with tab_history:
    tr = timerange_selector("Last 7 days")
    df_all = load_all_df()
    df = filter_df(df_all, tr)

    if df.empty:
        st.warning("No data available for the selected range.")
    else:
        st.subheader("Timeline")
        st.plotly_chart(px.line(df, x="timestamp", y="value_mg_dl"), use_container_width=True)
        st.subheader("Distribution")
        st.plotly_chart(px.histogram(df, x="value_mg_dl", nbins=40), use_container_width=True)
        st.subheader("Raw data (latest 1000 rows)")
        st.dataframe(df.tail(1000), use_container_width=True)

with tab_fetch:
    st.subheader("Manual fetch / ingest")
    creds_ok = bool(DEXCOM_USERNAME and DEXCOM_PASSWORD)
    st.write(f"Dexcom credentials present: {'✅' if creds_ok else '❌'}")

    if DataFetcher is None or DBManager is None:
        st.error("DataFetcher/DBManager not found. Keep this file in the SAME folder as your modules.")
    else:
        db = DBManager()
        fetcher = DataFetcher(DEXCOM_USERNAME, DEXCOM_PASSWORD, DEXCOM_OUS_STATE)

        c1, c2 = st.columns(2)
        with c1:
            if st.button("Fetch now (current reading)"):
                try:
                    fetcher.fetch_and_store_glucose_data(db)
                    st.success("Fetch attempted. Check Overview/History for updates.")
                except Exception as e:
                    st.error(f"Fetch failed: {e}")
        with c2:
            if st.button("Ensure tables exist"):
                try:
                    if hasattr(db, "initialize_db"):
                        db.initialize_db()
                    st.success("DB schema ensured.")
                except Exception as e:
                    st.error(f"Init failed: {e}")

with tab_diet:
    st.subheader("Diet Suggestion")
    colA, colB = st.columns(2)
    with colA:
        veg_choice = st.selectbox("Preference", ["Vegetarian", "Non-Vegetarian"], index=0)
    with colB:
        period = st.selectbox("Meal", ["Breakfast", "Lunch", "Dinner"], index=0)

    df_all = load_all_df()
    if df_all.empty:
        st.warning("No glucose data found. Please fetch data first.")
    else:
        latest_glucose = float(df_all.iloc[-1]["value_mg_dl"])
        ts = df_all.iloc[-1]["timestamp"]
        st.info(f"Current (latest) glucose: **{latest_glucose:.0f} mg/dL** at {ts}")

        if st.button("Get diet suggestion"):
            try:
                recommender = DietRecommender()  # pure LLM
                plan = recommender.get_suggestion(latest_glucose, period, veg_choice)
            except Exception as e:
                st.error(f"Failed to initialize or call the diet model: {e}")
                plan = {}

            if plan:
                # --- Figure out the main key the model used (very tolerant) ---
                main_key = None
                if veg_choice.startswith("Veg"):
                    main_key = _find_key(plan, ["vegetarian", "veg"])
                else:
                    main_key = _find_key(plan, ["nonvegetarian", "nonveg", "nonvegetarianoptions"])

                snacks_key = _find_key(plan, ["snack"])
                avoid_key = _find_key(plan, ["avoid"])

                # Debug (optional): show received keys
                with st.expander("Debug: received keys", expanded=False):
                    st.code(list(plan.keys()))

                # --- Render main options (list or nested dict by period) ---
                st.markdown(f"### {veg_choice} {period} options")
                main_list = _as_list(plan.get(main_key, []), period=period)
                if main_list:
                    for i, item in enumerate(main_list, 1):
                        st.write(f"{i}. {item}")
                else:
                    st.write("No options found under the expected keys.")

                # --- Snacks (handle list or nested-by-period dict) ---
                st.markdown("### Snacks")
                snacks_list = _as_list(plan.get(snacks_key, []), period=None)
                if snacks_list:
                    for i, item in enumerate(snacks_list, 1):
                        st.write(f"{i}. {item}")
                else:
                    st.write("No snacks returned.")

                # --- Avoid Foods ---
                st.markdown("### Avoid Foods")
                avoid_list = _as_list(plan.get(avoid_key, []), period=None)
                if avoid_list:
                    for i, item in enumerate(avoid_list, 1):
                        st.write(f"- {item}")
                else:
                    st.write("No avoid list returned.")
            else:
                st.warning("No suggestions returned. The model may have produced invalid JSON or failed to respond.")
