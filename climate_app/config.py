import sys
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
FROZEN = bool(getattr(sys, "frozen", False))
PROJECT_DIR = Path(sys.executable).resolve().parent if FROZEN else APP_DIR.parent
DATA_DIR = PROJECT_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
EXPORT_DIR = DATA_DIR / "exports"
DB_PATH = DATA_DIR / "climate.sqlite3"
STATIC_DIR = (Path(getattr(sys, "_MEIPASS")) / "climate_app" / "static") if FROZEN else APP_DIR / "static"
SEED_DIR = (Path(getattr(sys, "_MEIPASS")) / "climate_app" / "seed_data") if FROZEN else None
UTC_METHOD_DOC = ((Path(getattr(sys, "_MEIPASS")) / "docs" / "UTC日汇总计算说明.md") if FROZEN else
                  PROJECT_DIR / "docs" / "UTC日汇总计算说明.md")
WALTER_METHOD_DOC = ((Path(getattr(sys, "_MEIPASS")) / "docs" / "Walter-Lieth缺测筛选算法说明.md") if FROZEN else
                     PROJECT_DIR / "docs" / "Walter-Lieth缺测筛选算法说明.md")

HOST = os.environ.get("CLIMATE_HOST", "127.0.0.1")
PORT = int(os.environ.get("CLIMATE_PORT", "8765"))
USER_AGENT = "ClimateStationExplorer/0.1 (research and education)"

for directory in (DATA_DIR, CACHE_DIR, EXPORT_DIR):
    directory.mkdir(parents=True, exist_ok=True)
