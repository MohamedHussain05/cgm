# main.py
from apscheduler.schedulers.background import BackgroundScheduler
from data_fetcher import DataFetcher
from db_manager import DBManager
#from reporter import Reporter
from config import DEXCOM_USERNAME, DEXCOM_PASSWORD, DEXCOM_OUS_STATE, FETCH_INTERVAL_MINUTES
import time



def main():

    db = DBManager()
    db.initialize_db()  # ensure tables exist

    fetcher = DataFetcher(DEXCOM_USERNAME, DEXCOM_PASSWORD, DEXCOM_OUS_STATE)
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        func=fetcher.fetch_and_store_glucose_data,
        trigger="interval",
        minutes=FETCH_INTERVAL_MINUTES,
        args=[db],
        id="fetch_glucose_data",
        name="Fetch Glucose Data Every X Minutes",
        replace_existing=True,
    )
    scheduler.start()
    print(f"Scheduled fetch every {FETCH_INTERVAL_MINUTES} minute(s). Press Ctrl+C to exit.")

    try:
        while True:
            time.sleep(2)
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()
        print("Scheduler shut down. Exiting.")


if __name__ == "__main__":
    main()

