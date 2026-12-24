from pathlib import Path
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Config:
    DATA_DIR = BASE_DIR / "data"
    DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "stock.sqlite3"))
    VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "dev_verify_token")
    WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
    PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID", "")
    GRAPH_API_VERSION = "v21.0"
    ADMIN_PHONE = os.getenv("ADMIN_PHONE", "")
    WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
    PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID", "")
    WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v21.0")
    ADMIN_PHONE = os.getenv("ADMIN_PHONE", "")