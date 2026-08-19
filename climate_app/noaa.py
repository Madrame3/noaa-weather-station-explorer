"""NOAA GHCN-Daily station catalog, inventory and .dly parser."""
from __future__ import annotations

from datetime import date
import shutil
import subprocess
import urllib.request

from .config import CACHE_DIR, SEED_DIR, USER_AGENT
from .models import distance_km

BASE = "https://www.ncei.noaa.gov/pub/data/ghcn/daily"
STATIONS_URL = f"{BASE}/ghcnd-stations.txt"
INVENTORY_URL = f"{BASE}/ghcnd-inventory.txt"
COUNTRIES_URL = f"{BASE}/ghcnd-countries.txt"


def download_to_path(url, target, label="NOAA 文件", timeout=30):
    """Stream a NOAA file to disk and retain a resumable .part on failure."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    downloaded = partial.stat().st_size if partial.exists() else 0
    headers = {"User-Agent": USER_AGENT}
    if downloaded:
        headers["Range"] = f"bytes={downloaded}-"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            append = downloaded > 0 and response.status == 206
            if not append:
                downloaded = 0
            with partial.open("ab" if append else "wb") as handle:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    downloaded += len(chunk)
        partial.replace(target)
    except Exception as exc:
        if _socket_access_denied(exc):
            try:
                return _download_with_windows_curl(url, target, partial, label, timeout)
            except Exception as curl_exc:
                raise RuntimeError(
                    f"{label}下载失败；本机安全策略拒绝 Python/EXE 的网络连接（WinError 10013），"
                    f"并且 Windows curl 备用下载也失败：{curl_exc}。请检查防火墙、杀毒软件或代理规则。"
                ) from curl_exc
        raise RuntimeError(
            f"{label}下载失败；已下载 {downloaded / 1024 / 1024:.1f} MB；"
            f"{type(exc).__name__}: {exc}。可稍后重试以续传。"
        ) from exc
    return target


def _socket_access_denied(exc):
    """Recognize WinError 10013 through urllib's nested exception wrappers."""
    pending, seen = [exc], set()
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if getattr(item, "winerror", None) == 10013 or getattr(item, "errno", None) == 10013:
            return True
        for nested in (getattr(item, "reason", None), getattr(item, "__cause__", None), getattr(item, "__context__", None)):
            if isinstance(nested, BaseException):
                pending.append(nested)
    return False


def _download_with_windows_curl(url, target, partial, label, timeout):
    """Use the Windows system curl when an unsigned rebuilt EXE is denied a socket."""
    curl = shutil.which("curl.exe")
    if not curl:
        raise RuntimeError("系统中找不到 curl.exe")
    command = [curl, "--fail", "--location", "--retry", "2", "--connect-timeout", str(timeout),
               "--user-agent", USER_AGENT]
    if partial.exists() and partial.stat().st_size:
        command.extend(["--continue-at", "-"])
    command.extend(["--output", str(partial), url])
    result = subprocess.run(command, capture_output=True, text=True, timeout=max(timeout * 10, 300), shell=False)
    if result.returncode:
        detail = (result.stderr or result.stdout or f"退出码 {result.returncode}").strip()
        raise RuntimeError(detail[-800:])
    if not partial.exists() or partial.stat().st_size == 0:
        raise RuntimeError(f"{label}备用下载完成但文件为空")
    partial.replace(target)
    return target


def _cached(name, url, max_age_days=14):
    target = CACHE_DIR / "noaa" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    seed = SEED_DIR / name if SEED_DIR else None
    if not target.exists() and seed and seed.is_file():
        shutil.copy2(seed, target)
        partial = target.with_suffix(target.suffix + ".part")
        partial.unlink(missing_ok=True)
    if not target.exists() or (date.today().toordinal() - date.fromtimestamp(target.stat().st_mtime).toordinal()) > max_age_days:
        download_to_path(url, target, f"NOAA 元数据 {name}")
    return target


def dly_url(station_id):
    return f"{BASE}/all/{station_id}.dly"


def _countries():
    path = _cached("ghcnd-countries.txt", COUNTRIES_URL)
    return {line[:2]: line[3:].strip() for line in path.read_text(encoding="ascii").splitlines() if len(line) >= 3}


def search_noaa_stations(geometry, limit=500):
    countries = _countries()
    path = _cached("ghcnd-stations.txt", STATIONS_URL)
    matches = []
    for line in path.read_text(encoding="ascii", errors="replace").splitlines():
        if len(line) < 71:
            continue
        try:
            station_id, lat, lon = line[0:11].strip(), float(line[12:20]), float(line[21:30])
            elevation_text = line[31:37].strip()
            elevation = None if elevation_text in ("", "-999.9") else float(elevation_text)
        except ValueError:
            continue
        distance = None
        if geometry.get("type") == "circle":
            distance = distance_km(float(geometry["lat"]), float(geometry["lon"]), lat, lon)
            if distance > float(geometry["radius_km"]):
                continue
        else:
            if not (float(geometry["south"]) <= lat <= float(geometry["north"]) and float(geometry["west"]) <= lon <= float(geometry["east"])):
                continue
        country_code = station_id[:2]
        matches.append({
            "source": "noaa_ghcnd", "station_id": station_id, "name": line[41:71].strip(),
            "country": country_code, "country_name": countries.get(country_code),
            "region": line[38:40].strip() or None, "latitude": lat, "longitude": lon,
            "elevation_m": elevation, "wmo_id": line[80:85].strip() or None,
            "gsn_flag": line[72:75].strip() or None, "hcn_crn_flag": line[76:79].strip() or None,
            "timezone": None, "national_id": None, "icao_id": None,
            "hourly_start": None, "hourly_end": None, "monthly_start": None, "monthly_end": None,
            "normals_start": None, "normals_end": None, "model_start": None, "model_end": None,
            "distance_km": round(distance, 2) if distance is not None else None,
            "data_kind": "observation", "variable_inventory": {},
        })
    matches.sort(key=lambda item: item["distance_km"] if item["distance_km"] is not None else item["station_id"])
    truncated = len(matches) > limit
    matches = matches[:limit]
    _attach_inventory(matches)
    return matches, truncated


def _attach_inventory(stations):
    if not stations:
        return
    wanted = {item["station_id"]: item for item in stations}
    path = _cached("ghcnd-inventory.txt", INVENTORY_URL)
    first, last = {}, {}
    with path.open(encoding="ascii", errors="replace") as handle:
        for line in handle:
            station_id = line[0:11].strip()
            if station_id not in wanted:
                continue
            element = line[31:35].strip()
            try:
                start, end = int(line[36:40]), int(line[41:45])
            except ValueError:
                continue
            wanted[station_id]["variable_inventory"][element] = {"start": str(start), "end": str(end)}
            first[station_id] = min(first.get(station_id, start), start)
            last[station_id] = max(last.get(station_id, end), end)
    for station_id, item in wanted.items():
        item["daily_start"] = f"{first[station_id]}-01-01" if station_id in first else None
        item["daily_end"] = f"{last[station_id]}-12-31" if station_id in last else None


def parse_dly(payload, station, start_year, end_year, variables=None, keep_flags=True):
    variables = set(variables or [])
    records = {}
    for line in payload.decode("ascii", errors="replace").splitlines():
        if len(line) < 269:
            continue
        try:
            year, month, element = int(line[11:15]), int(line[15:17]), line[17:21]
        except ValueError:
            continue
        if not start_year <= year <= end_year or (variables and element not in variables):
            continue
        for day in range(1, 32):
            start = 21 + (day - 1) * 8
            try:
                value = int(line[start:start + 5])
            except ValueError:
                continue
            if value == -9999:
                continue
            try:
                date_value = date(year, month, day).isoformat()
            except ValueError:
                continue
            row = records.setdefault(date_value, {"station_id": station["station_id"], "source": "noaa_ghcnd", "date": date_value})
            row[element] = _convert_value(element, value)
            if keep_flags:
                row[f"{element}_mflag"] = line[start + 5:start + 6].strip()
                row[f"{element}_qflag"] = line[start + 6:start + 7].strip()
                row[f"{element}_sflag"] = line[start + 7:start + 8].strip()
    return [records[key] for key in sorted(records)]


def _convert_value(element, value):
    if element in {"TMAX", "TMIN", "TAVG", "TOBS", "PRCP", "EVAP", "WESD"}:
        return value / 10
    return value
