# config.py
import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv() 

BASE_DIR = Path(__file__).resolve().parent

# Dexcom
DEXCOM_USERNAME = os.getenv("DEXCOM_USERNAME")
DEXCOM_PASSWORD = os.getenv("DEXCOM_PASSWORD")
DEXCOM_OUS_STATE = os.getenv("DEXCOM_OUS_STATE", "ous")

# Databases
GLUCOSE_DB_NAME = os.getenv("GLUCOSE_DB_NAME", "glucose_data.db")
DIET_DB_NAME = os.getenv("DIET_DB_NAME", "diet.db")
GLUCOSE_DB_PATH = str(BASE_DIR / GLUCOSE_DB_NAME)
DIET_DB_PATH = str(BASE_DIR / DIET_DB_NAME)

# Fetcher cadence
FETCH_INTERVAL_MINUTES = int(os.getenv("FETCH_INTERVAL_MINUTES", "5"))

# Groq (Diet recommender)
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

LOCAL_TZ=os.getenv("LOCAL_TZ")
