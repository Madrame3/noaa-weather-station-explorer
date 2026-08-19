"""NOAA ISD station discovery and ISD-Lite parsing/aggregation."""
from __future__ import annotations

import gzip
import math
import shutil
from collections import defaultdict
from datetime import date

from .config import CACHE_DIR, SEED_DIR
from .models import distance_km
from .noaa import download_to_path

ISD_HISTORY_URL = "https://www.ncei.noaa.gov/pub/data/noaa/isd-history.txt"
ISD_LITE_BASE = "https://www.ncei.noaa.gov/pub/data/noaa/isd-lite"

ISD_VARIABLES = [
    {"field": "tavg", "zh": "气温", "en": "Air temperature", "unit": "°C"},
    {"field": "dwpt", "zh": "露点温度", "en": "Dew point temperature", "unit": "°C"},
    {"field": "slp", "zh": "海平面气压", "en": "Sea-level pressure", "unit": "hPa"},
    {"field": "wdir", "zh": "风向", "en": "Wind direction", "unit": "°"},
    {"field": "wspd", "zh": "风速", "en": "Wind speed", "unit": "m/s"},
    {"field": "sky", "zh": "总云量", "en": "Total sky cover", "unit": "okta/code"},
    {"field": "prcp_1h", "zh": "1 小时降水", "en": "One-hour precipitation", "unit": "mm"},
    {"field": "prcp_6h", "zh": "6 小时降水", "en": "Six-hour precipitation", "unit": "mm"},
]

ISD_DAILY_VARIABLES = [
    {"field": "tavg", "zh": "日平均气温（逐小时平均）", "en": "Daily mean temperature", "unit": "°C"},
    {"field": "tmax", "zh": "日最高气温（逐小时最大）", "en": "Daily maximum temperature", "unit": "°C"},
    {"field": "tmin", "zh": "日最低气温（逐小时最小）", "en": "Daily minimum temperature", "unit": "°C"},
    {"field": "dwpt", "zh": "日平均露点温度", "en": "Daily mean dew point", "unit": "°C"},
    {"field": "slp", "zh": "日平均海平面气压", "en": "Daily mean sea-level pressure", "unit": "hPa"},
    {"field": "wdir", "zh": "日平均风向（矢量）", "en": "Daily vector-mean wind direction", "unit": "°"},
    {"field": "wspd", "zh": "日平均风速", "en": "Daily mean wind speed", "unit": "m/s"},
    {"field": "prcp", "zh": "日降水量（UTC 日估算）", "en": "UTC-day precipitation estimate", "unit": "mm"},
    {"field": "observation_count", "zh": "有效气温观测数", "en": "Valid temperature observations", "unit": "count"},
]


def isd_lite_url(station_id, year):
    return f"{ISD_LITE_BASE}/{int(year)}/{station_id}-{int(year)}.gz"


def search_isd_stations(geometry, limit=500):
    path = _isd_history()
    matches = []
    with path.open(encoding="latin1", errors="replace") as handle:
        for line in handle:
            if len(line) < 99 or not line[:6].strip().isdigit():
                continue
            try:
                usaf, wban = line[0:6].strip(), line[7:12].strip()
                lat, lon = float(line[57:64]), float(line[65:73])
                elevation_text = line[74:81].strip()
                elevation = None if not elevation_text else float(elevation_text)
                begin, end = line[82:90].strip(), line[91:99].strip()
            except ValueError:
                continue
            distance = None
            if geometry.get("type") == "circle":
                distance = distance_km(float(geometry["lat"]), float(geometry["lon"]), lat, lon)
                if distance > float(geometry["radius_km"]):
                    continue
            elif not (float(geometry["south"]) <= lat <= float(geometry["north"])
                      and float(geometry["west"]) <= lon <= float(geometry["east"])):
                continue
            station_id = f"{usaf}-{wban}"
            start = _date_text(begin)
            finish = _date_text(end)
            matches.append({
                "source": "noaa_isd", "station_id": station_id,
                "name": line[13:43].strip() or station_id,
                "country": line[43:45].strip() or None, "country_name": line[43:45].strip() or None,
                "region": line[48:50].strip() or None, "latitude": lat, "longitude": lon,
                "elevation_m": elevation, "wmo_id": usaf[:5] if usaf.endswith("0") else None,
                "icao_id": line[51:55].strip() or None, "national_id": None, "timezone": "UTC",
                "daily_start": start, "daily_end": finish, "hourly_start": start, "hourly_end": finish,
                "monthly_start": None, "monthly_end": None, "normals_start": None, "normals_end": None,
                "model_start": None, "model_end": None,
                "distance_km": round(distance, 2) if distance is not None else None,
                "data_kind": "observation", "variable_inventory": {},
                "usaf": usaf, "wban": wban,
            })
    matches.sort(key=lambda item: item["distance_km"] if item["distance_km"] is not None else item["station_id"])
    truncated = len(matches) > limit
    return matches[:limit], truncated


def _isd_history(max_age_days=30):
    target = CACHE_DIR / "noaa" / "isd" / "isd-history.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    seed = SEED_DIR / "isd-history.txt" if SEED_DIR else None
    if not target.exists() and seed and seed.is_file():
        shutil.copy2(seed, target)
    stale = (target.exists() and
             date.today().toordinal() - date.fromtimestamp(target.stat().st_mtime).toordinal() > max_age_days)
    if not target.exists() or stale:
        download_to_path(ISD_HISTORY_URL, target, "NOAA ISD 站史")
    return target


def parse_isd_lite(payload, station, start_year=None, end_year=None):
    """Parse a NOAA ISD-Lite gzip payload into normalized hourly UTC rows."""
    text = gzip.decompress(payload).decode("ascii", errors="replace")
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 12:
            continue
        try:
            year, month, day, hour = map(int, parts[:4])
            timestamp = f"{date(year, month, day).isoformat()}T{hour:02d}:00:00Z"
        except (ValueError, TypeError):
            continue
        if start_year is not None and year < int(start_year):
            continue
        if end_year is not None and year > int(end_year):
            continue
        values = [_scaled(value, 10) for value in parts[4:7]]
        values += [_scaled(parts[7], 1), _scaled(parts[8], 10), _scaled(parts[9], 1),
                   _scaled(parts[10], 10, trace=True), _scaled(parts[11], 10, trace=True)]
        row = {"station_id": station["station_id"], "source": "noaa_isd", "date": timestamp}
        for key, value in zip(("tavg", "dwpt", "slp", "wdir", "wspd", "sky", "prcp_1h", "prcp_6h"), values):
            if value is not None:
                row[key] = value
        rows.append(row)
    return rows


def aggregate_isd_daily(hourly_rows):
    """Create transparent UTC-day summaries from normalized ISD-Lite observations."""
    groups = defaultdict(list)
    for row in hourly_rows:
        if len(row.get("date", "")) >= 10:
            groups[(row["station_id"], row["date"][:10])].append(row)
    daily = []
    for (station_id, day), rows in sorted(groups.items()):
        out = {"station_id": station_id, "source": "noaa_isd_daily", "date": day}
        temperatures = _values(rows, "tavg")
        if temperatures:
            out.update(tavg=_mean(temperatures), tmax=max(temperatures), tmin=min(temperatures),
                       observation_count=len(temperatures))
        for field in ("dwpt", "slp", "wspd"):
            values = _values(rows, field)
            if values:
                out[field] = _mean(values)
        directions = [(row.get("wdir"), row.get("wspd")) for row in rows
                      if row.get("wdir") is not None and row.get("wspd") is not None]
        if directions:
            x = sum(speed * math.sin(math.radians(direction)) for direction, speed in directions)
            y = sum(speed * math.cos(math.radians(direction)) for direction, speed in directions)
            out["wdir"] = round((math.degrees(math.atan2(x, y)) + 360) % 360, 2)
        one_hour = _values(rows, "prcp_1h")
        if one_hour:
            out["prcp"] = round(sum(one_hour), 2)
            out["prcp_basis"] = "sum_1h"
        else:
            six_hour = _values(rows, "prcp_6h")
            if six_hour:
                out["prcp"] = round(sum(six_hour), 2)
                out["prcp_basis"] = "sum_available_6h"
        daily.append(out)
    return daily


def _date_text(value):
    return f"{value[:4]}-{value[4:6]}-{value[6:8]}" if len(value) == 8 and value.isdigit() else None


def _scaled(value, factor, trace=False):
    try:
        number = int(value)
    except ValueError:
        return None
    if number == -9999:
        return None
    if trace and number == -1:
        return 0.0
    return number / factor


def _values(rows, field):
    return [float(row[field]) for row in rows if row.get(field) is not None]


def _mean(values):
    return round(sum(values) / len(values), 3)
