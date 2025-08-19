from __future__ import annotations
import sqlite3
import datetime as dt
import pandas as pd
from typing import Any, Iterable, Optional
from config import GLUCOSE_DB_PATH, LOCAL_TZ
from zoneinfo import ZoneInfo


TABLE_NAME = "dexcom_data"  # direct table name, no spaces

class DBManager:
    def __init__(self, db_name: str = GLUCOSE_DB_PATH):
        self.db_name = db_name
        print(f"DBManager initialized for database: {self.db_name}")

    # ---- schema
    def initialize_db(self):
        with sqlite3.connect(self.db_name) as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS dexcom_data (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL UNIQUE,
                    value_mg_dl INTEGER NOT NULL,
                    value_mmol_l REAL NOT NULL,
                    trend INTEGER,
                    trend_description TEXT,
                    trend_arrow TEXT
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_ts ON dexcom_data(timestamp);")
            conn.commit()
        print("Table ensured: dexcom_data")

    # ---- inserts
    def insert_one(self, reading: Any) -> int:
        row = self._reading_to_row(reading)
        if row is None:
            return 0
        try:
            with sqlite3.connect(self.db_name) as conn:
                cur = conn.cursor()
                before = conn.total_changes
                cur.execute(
                    """INSERT OR IGNORE INTO dexcom_data
                       (timestamp, value_mg_dl, value_mmol_l, trend, trend_description, trend_arrow)
                       VALUES (?, ?, ?, ?, ?, ?);""",
                    row
                )
                conn.commit()
                return conn.total_changes - before
        except sqlite3.Error as e:
            print(f"DB error (insert_one): {e}")
            return 0

    def insert_readings(self, readings: Iterable[Any]) -> int:
        rows = []
        for r in readings or []:
            row = self._reading_to_row(r)
            if row is not None:
                rows.append(row)
        if not rows:
            print("No historical readings to insert.")
            return 0

        try:
            with sqlite3.connect(self.db_name) as conn:
                cur = conn.cursor()
                before = conn.total_changes
                cur.executemany(
                    """INSERT OR IGNORE INTO dexcom_data
                       (timestamp, value_mg_dl, value_mmol_l, trend, trend_description, trend_arrow)
                       VALUES (?, ?, ?, ?, ?, ?);""",
                    rows
                )
                conn.commit()
                inserted = conn.total_changes - before
                print(f"Processed {len(rows)} new rows; inserted {inserted}.")
                return inserted
        except sqlite3.Error as e:
            print(f"DB error (insert_readings): {e}")
            return 0

    # ---- reads
    def count_rows(self) -> int:
        try:
            with sqlite3.connect(self.db_name) as conn:
                return conn.execute("SELECT COUNT(*) FROM dexcom_data;").fetchone()[0]
        except Exception:
            return 0

    def get_latest(self):
        try:
            with sqlite3.connect(self.db_name) as conn:
                row = conn.execute(
                    """SELECT timestamp, value_mg_dl, value_mmol_l, trend_description, trend_arrow
                       FROM dexcom_data ORDER BY timestamp DESC LIMIT 1;"""
                ).fetchone()
            if not row:
                return None
            ts = pd.to_datetime(row[0])
            return type("Latest", (), dict(
                timestamp=ts, value=row[1], value_mmol=row[2],
                trend_description=row[3], trend_arrow=row[4]
            ))
        except Exception as e:
            print(f"DB error (get_latest): {e}")
            return None

    def get_data_df(self, minutes_ago: Optional[int] = None) -> pd.DataFrame:
        try:
            with sqlite3.connect(self.db_name) as conn:
                if minutes_ago is None:
                    df = pd.read_sql_query(
                        """SELECT timestamp, value_mg_dl, value_mmol_l, trend_description, trend_arrow
                           FROM dexcom_data ORDER BY timestamp ASC;""",
                        conn
                    )
                else:
                    cutoff = (dt.datetime.utcnow() - dt.timedelta(minutes=minutes_ago)).isoformat()
                    df = pd.read_sql_query(
                        """SELECT timestamp, value_mg_dl, value_mmol_l, trend_description, trend_arrow
                           FROM dexcom_data WHERE timestamp >= ? ORDER BY timestamp ASC;""",
                        conn, params=(cutoff,)
                    )
            if df.empty:
                return df
            df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
            df = df.dropna(subset=["timestamp"]).drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
            return df
        except Exception as e:
            print(f"DB error (get_data_df): {e}")
            return pd.DataFrame(columns=["timestamp","value_mg_dl","value_mmol_l","trend_description","trend_arrow"])

    # ---- helpers
    def _reading_to_row(self, r: Any):
        ts, mgdl, mmol, trend, desc, arrow = self._extract_fields(r)
        if ts is None or mgdl is None:
            return None
        if mmol is None:
            mmol = float(mgdl) / 18.0182
        return (ts.isoformat(), int(mgdl), float(mmol), trend, desc, arrow)

    

    def _extract_fields(self, r):
        # 1) pick a timestamp field
        ts = getattr(r, "time", None) or getattr(r, "datetime", None) or getattr(r, "timestamp", None)

        # 2) parse string to datetime if needed
        if isinstance(ts, str):
            try:
                ts = dt.datetime.fromisoformat(ts)
            except Exception:
                return (None, None, None, None, None, None)
        if ts is None:
            return (None, None, None, None, None, None)

        # 3) convert to LOCAL time and DROP tzinfo so we store *exact local clock time*
        if ts.tzinfo is not None:
            ts = ts.astimezone(ZoneInfo(LOCAL_TZ))
        # now ts is local; make it naive (no offset) and round to minute
        ts = ts.replace(tzinfo=None, second=0, microsecond=0)

        # 4) the rest of the fields
        mgdl  = getattr(r, "value", None) or getattr(r, "mgdl", None)
        mmol  = getattr(r, "mmol_l", None)
        trend = getattr(r, "trend", None)
        desc  = getattr(r, "trend_description", None) or getattr(r, "trendDescription", None)
        arrow = getattr(r, "trend_arrow", None)
        return ts, mgdl, mmol, trend, desc, arrow

