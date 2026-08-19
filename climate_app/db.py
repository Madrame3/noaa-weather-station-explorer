import json
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime

from .config import DB_PATH


def connect():
    db = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    db.row_factory = sqlite3.Row
    return db


def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
          id TEXT PRIMARY KEY, status TEXT NOT NULL, request_json TEXT NOT NULL,
          progress REAL NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT '',
          export_path TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chunks (
          job_id TEXT NOT NULL, chunk_key TEXT NOT NULL, status TEXT NOT NULL,
          url TEXT NOT NULL, local_path TEXT, error TEXT, bytes_done INTEGER DEFAULT 0,
          PRIMARY KEY(job_id, chunk_key)
        );
        """)
        db.execute("UPDATE jobs SET status='paused', message='应用上次退出，等待恢复' WHERE status='running'")


def create_job(job_id, request):
    now = datetime.now(UTC).isoformat()
    with connect() as db:
        db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)",
                   (job_id, "queued", json.dumps(request, ensure_ascii=False), 0, "等待开始", None, now, now))


def update_job(job_id, **values):
    values["updated_at"] = datetime.now(UTC).isoformat()
    clause = ", ".join(f"{key}=?" for key in values)
    with connect() as db:
        db.execute(f"UPDATE jobs SET {clause} WHERE id=?", (*values.values(), job_id))


def upsert_chunk(job_id, key, status, url, local_path=None, error=None, bytes_done=0):
    with connect() as db:
        db.execute("""INSERT INTO chunks VALUES (?,?,?,?,?,?,?)
          ON CONFLICT(job_id,chunk_key) DO UPDATE SET status=excluded.status,
          local_path=excluded.local_path,error=excluded.error,bytes_done=excluded.bytes_done""",
          (job_id, key, status, url, local_path, error, bytes_done))


def list_jobs():
    with connect() as db:
        rows = db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 100").fetchall()
        chunk_rows = db.execute("SELECT job_id,chunk_key,status,url,error FROM chunks WHERE status IN ('failed','unavailable') ORDER BY job_id,chunk_key").fetchall()
    failures = defaultdict(list)
    for row in chunk_rows:
        failures[row["job_id"]].append(dict(row))
    jobs = []
    for row in rows:
        request = json.loads(row["request_json"])
        job = {**dict(row), "request": request}
        job["failure_summary"] = summarize_failures(failures.get(row["id"], []), request)
        jobs.append(job)
    return jobs


def get_job(job_id):
    with connect() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return ({**dict(row), "request": json.loads(row["request_json"])}) if row else None


def get_chunk(job_id, chunk_key):
    with connect() as db:
        row = db.execute("SELECT * FROM chunks WHERE job_id=? AND chunk_key=?", (job_id, chunk_key)).fetchone()
    return dict(row) if row else None


def _reason(error):
    text = error or "未知错误"
    if "404" in text:
        return "not_found", "上游没有该站点年份的日值文件（HTTP 404）"
    if "429" in text:
        return "rate_limited", "上游请求过多，触发限流（HTTP 429）"
    if "timed out" in text.lower() or "timeout" in text.lower():
        return "timeout", "连接上游超时"
    if "gzip" in text.lower() or "compressed" in text.lower():
        return "invalid_file", "下载文件损坏或不是有效的 gzip 文件"
    if "10013" in text:
        return "local_security", "本机防火墙、安全软件或代理策略拒绝了网络连接（WinError 10013）"
    if "urlopen" in text.lower() or "connection" in text.lower():
        return "network", "网络连接失败"
    return "other", text


def summarize_failures(rows, request):
    station_names = {str(item.get("station_id")): item.get("name") or item.get("station_id") for item in request.get("stations", [])}
    grouped = defaultdict(lambda: {"years": [], "raw_errors": set()})
    reasons = defaultdict(int)
    for row in rows:
        chunk_key = row["chunk_key"]
        if chunk_key.startswith("noaa-") and chunk_key.endswith("-dly"):
            station, year_text = chunk_key[5:-4], "dly"
        else:
            station, _, year_text = chunk_key.rpartition("-")
        code, label = _reason(row.get("error"))
        reasons[(code, label)] += 1
        item = grouped[(station, code, label)]
        try:
            item["years"].append(int(year_text))
        except ValueError:
            pass
        item["raw_errors"].add(row.get("error") or "未知错误")
    details = []
    for (station, code, label), item in sorted(grouped.items()):
        years = sorted(set(item["years"]))
        is_monthly = not years and any(row["chunk_key"] == f"{station}-monthly" for row in rows)
        is_noaa_dly = not years and any(row["chunk_key"] == f"noaa-{station}-dly" for row in rows)
        details.append({
            "station_id": station, "station_name": station_names.get(station, station),
            "reason_code": code, "reason": label, "count": 1 if (is_monthly or is_noaa_dly) else len(years),
            "years": years,
            "year_range": ("完整 NOAA 站点日值文件" if is_noaa_dly else
                           "完整月值时间序列" if is_monthly else _year_ranges(years)),
            "raw_error": "; ".join(sorted(item["raw_errors"])),
        })
    return {
        "total": len(rows),
        "reasons": [{"code": code, "reason": label, "count": count} for (code, label), count in sorted(reasons.items())],
        "details": details,
    }


def _year_ranges(years):
    if not years:
        return ""
    ranges, start, previous = [], years[0], years[0]
    for year in years[1:]:
        if year == previous + 1:
            previous = year
            continue
        ranges.append(str(start) if start == previous else f"{start}–{previous}")
        start = previous = year
    ranges.append(str(start) if start == previous else f"{start}–{previous}")
    return ", ".join(ranges)
