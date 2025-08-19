# data_fetcher.py
from __future__ import annotations
import time
from typing import Optional
from pydexcom import Dexcom
from db_manager import DBManager
from config import DEXCOM_USERNAME, DEXCOM_PASSWORD, DEXCOM_OUS_STATE  # or DEXCOM_OUS_STATE

class DataFetcher:
    def __init__(self, username: Optional[str], password: Optional[str], region: str = "ous"):
        self.username = username
        self.password = password
        self.region = region
        self.dexcom: Optional[Dexcom] = None
        self._init_client()

    def _init_client(self):
        try:
            if self.username and self.password:
                self.dexcom = Dexcom(username=self.username, password=self.password, region=self.region)
                print("Dexcom client initialized.")
            else:
                print("Dexcom credentials missing.")
        except Exception as e:
            self.dexcom = None
            print(f"Dexcom init failed: {e}")

    def fetch_and_store_glucose_data(self, db_manager: DBManager):
        if not self.dexcom:
            self._init_client()
        if not self.dexcom:
            print("Dexcom connection not established. Skipping fetch.")
            return

        try:
            # If table empty -> bootstrap last 24h
            total = db_manager.count_rows()
            if total == 0:
                print("Bootstrapping with last 24 hours from Dexcom…")
                readings = self.dexcom.get_glucose_readings(minutes=1440, max_count=288)
                inserted = db_manager.insert_readings(readings)
                print(f"Bootstrap done: inserted {inserted}")
                return

            # Otherwise every run: just the current reading (approx every 5 min)
            reading = self.dexcom.get_current_glucose_reading()
            if reading:
                inserted = db_manager.insert_one(reading)
                print(f"Current reading processed: inserted {inserted}")
            else:
                print("No current reading returned.")
        except Exception as e:
            print(f"Error fetching glucose data: {e}")
