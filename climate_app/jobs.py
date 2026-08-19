import csv
import hashlib
import json
import threading
import uuid
import zipfile
import urllib.error
from datetime import UTC, datetime
from pathlib import Path

from .analysis import coverage_summary, walter_lieth_svg
from .config import CACHE_DIR, EXPORT_DIR, UTC_METHOD_DOC, WALTER_METHOD_DOC
from .db import create_job, get_chunk, get_job, update_job, upsert_chunk
from .isd import (ISD_DAILY_VARIABLES, ISD_VARIABLES, aggregate_isd_daily,
                  isd_lite_url, parse_isd_lite)
from .noaa import dly_url, download_to_path, parse_dly

_workers = {}
_cancelled = set()


def start_job(request):
    granularity = request.get("granularity", "daily")
    stations = request.get("stations", [])
    sources = {station.get("source") for station in stations}
    if not stations or not sources <= {"noaa_ghcnd", "noaa_isd"}:
        raise ValueError("仅允许 NOAA GHCN-Daily 或 NOAA ISD 站点")
    if len(sources) != 1:
        raise ValueError("一个任务只能使用一种 NOAA 数据源")
    source = next(iter(sources))
    if source == "noaa_ghcnd" and granularity != "daily":
        raise ValueError("NOAA GHCN-Daily 仅支持日值下载")
    if source == "noaa_isd" and granularity not in {"hourly", "daily"}:
        raise ValueError("NOAA ISD 仅支持逐小时或 UTC 日汇总")
    job_id = uuid.uuid4().hex[:12]
    create_job(job_id, request)
    thread = threading.Thread(target=_run, args=(job_id,), daemon=True)
    _workers[job_id] = thread
    thread.start()
    return job_id


def resume_job(job_id):
    job = get_job(job_id)
    if not job or job["status"] not in ("failed", "paused", "cancelled", "partial"):
        return False
    _cancelled.discard(job_id)
    thread = threading.Thread(target=_run, args=(job_id,), daemon=True)
    _workers[job_id] = thread
    thread.start()
    return True


def cancel_job(job_id):
    _cancelled.add(job_id)
    update_job(job_id, status="cancelled", message="已请求取消")


def _write_csv(path, rows):
    if not rows:
        return
    fields = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


NOAA_VARIABLES = [
    {"field": "TMAX", "zh": "日最高气温", "en": "Daily maximum temperature", "unit": "°C"},
    {"field": "TMIN", "zh": "日最低气温", "en": "Daily minimum temperature", "unit": "°C"},
    {"field": "TAVG", "zh": "日平均气温", "en": "Daily average temperature", "unit": "°C"},
    {"field": "PRCP", "zh": "日降水量", "en": "Daily precipitation", "unit": "mm"},
    {"field": "SNOW", "zh": "日降雪量", "en": "Daily snowfall", "unit": "mm"},
    {"field": "SNWD", "zh": "雪深", "en": "Snow depth", "unit": "mm"},
    {"field": "TOBS", "zh": "观测时气温", "en": "Temperature at observation time", "unit": "°C"},
]


def make_archive(job_id):
    export = EXPORT_DIR / job_id
    if not export.is_dir():
        return None
    archive = EXPORT_DIR / f"{job_id}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in export.rglob("*"):
            if file.is_file():
                zf.write(file, file.relative_to(export))
    return archive


def _run(job_id):
    job = get_job(job_id)
    if not job:
        return
    req = job["request"]
    stations = req.get("stations", [])
    source = stations[0].get("source") if stations else "noaa_ghcnd"
    granularity = req.get("granularity", "daily")
    chunks = ([(station, None) for station in stations] if source == "noaa_ghcnd" else
              [(station, year) for station in stations
               for year in range(int(req["start_year"]), int(req["end_year"]) + 1)])
    export = EXPORT_DIR / job_id
    raw_dir = export / "raw"
    normalized = export / "normalized"
    charts = export / "charts"
    for folder in (raw_dir, normalized, charts):
        folder.mkdir(parents=True, exist_ok=True)
    update_job(job_id, status="running", message="正在下载", export_path=str(export))
    all_rows, errors, files = [], [], []
    variable_catalog = (NOAA_VARIABLES if source == "noaa_ghcnd" else
                        ISD_VARIABLES if granularity == "hourly" else ISD_DAILY_VARIABLES)
    selected_variables = req.get("variables") or [item["field"] for item in variable_catalog]
    allowed_variables = {item["field"] for item in variable_catalog}
    selected_variables = [field for field in selected_variables if field in allowed_variables]
    done = 0
    try:
        for station, year in chunks:
            if job_id in _cancelled:
                return
            is_ghcnd = source == "noaa_ghcnd"
            key = f"noaa-{station['station_id']}-dly" if is_ghcnd else f"{station['station_id']}-{year}"
            url = dly_url(station["station_id"]) if is_ghcnd else isd_lite_url(station["station_id"], year)
            previous = get_chunk(job_id, key)
            if previous and (previous["status"] == "unavailable" or "404" in (previous.get("error") or "")):
                errors.append({
                    "station": station["station_id"], "year": "full" if is_ghcnd else year, "url": url,
                    "error": "NOAA 没有该站点的 GHCN-Daily 文件（HTTP 404）" if is_ghcnd else
                             f"NOAA 没有该站点 {year} 年的 ISD-Lite 文件（HTTP 404）",
                })
                upsert_chunk(job_id, key, "unavailable", url, error="HTTP Error 404: Not Found")
                done += 1
                update_job(job_id, progress=done / max(len(chunks), 1), message=f"已完成 {done}/{len(chunks)} 个分片")
                continue
            cached = (CACHE_DIR / "noaa" / "dly" / f"{station['station_id']}.dly" if is_ghcnd else
                      CACHE_DIR / "noaa" / "isd-lite" / str(year) / f"{station['station_id']}-{year}.gz")
            cached.parent.mkdir(parents=True, exist_ok=True)
            try:
                if not cached.exists():
                    label = (f"NOAA GHCN-Daily 站点 {station['station_id']} 文件" if is_ghcnd else
                             f"NOAA ISD-Lite 站点 {station['station_id']} {year} 年文件")
                    download_to_path(url, cached, label)
                payload = cached.read_bytes()
                raw_target = raw_dir / (f"{station['station_id']}.dly" if is_ghcnd else f"{station['station_id']}-{year}.gz")
                if req.get("keep_raw", True) and not raw_target.exists():
                    raw_target.write_bytes(payload)
                if is_ghcnd:
                    rows = parse_dly(payload, station, int(req["start_year"]), int(req["end_year"]), selected_variables, keep_flags=True)
                else:
                    hourly = parse_isd_lite(payload, station, year, year)
                    rows = hourly if granularity == "hourly" else aggregate_isd_daily(hourly)
                base_fields = {"station_id", "source", "date", "prcp_basis"}
                allowed = base_fields | set(selected_variables)
                if is_ghcnd:
                    allowed |= {f"{field}_{flag}" for field in selected_variables for flag in ("mflag", "qflag", "sflag")}
                rows = [{key: value for key, value in row.items() if key in allowed} for row in rows]
                all_rows.extend(rows)
                digest = hashlib.sha256(payload).hexdigest()
                files.append({"station": station["station_id"], "year": year, "granularity": granularity,
                              "source": source, "source_url": url, "sha256": digest, "records": len(rows)})
                upsert_chunk(job_id, key, "done", url, str(cached), bytes_done=len(payload))
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    display_error = ("NOAA 没有该站点的 GHCN-Daily 文件（HTTP 404）" if is_ghcnd else
                                     f"NOAA 没有该站点 {year} 年的 ISD-Lite 文件（HTTP 404）")
                    errors.append({"station": station["station_id"], "year": "full" if is_ghcnd else year, "url": url, "error": display_error})
                    upsert_chunk(job_id, key, "unavailable", url, error="HTTP Error 404: Not Found")
                else:
                    errors.append({"station": station["station_id"], "year": "full" if is_ghcnd else year, "url": url, "error": f"NOAA HTTP 错误 {exc.code}: {exc.reason}"})
                    upsert_chunk(job_id, key, "failed", url, error=str(exc))
            except Exception as exc:
                errors.append({"station": station["station_id"], "year": "full" if is_ghcnd else year, "url": url, "error": str(exc)})
                upsert_chunk(job_id, key, "failed", url, error=str(exc))
            done += 1
            update_job(job_id, progress=done / max(len(chunks), 1), message=f"已完成 {done}/{len(chunks)} 个分片")
        _write_csv(normalized / "data_wide.csv", all_rows)
        _write_csv(export / "stations.csv", stations)
        _write_csv(export / "variables.csv", [item for item in variable_catalog if item["field"] in selected_variables])
        _write_csv(export / "coverage.csv", coverage_summary(all_rows, granularity))
        _write_csv(export / "errors.csv", errors)
        for station in stations:
            station_rows = [row for row in all_rows if row["station_id"] == station["station_id"]]
            if station_rows and granularity == "daily":
                safe_id = "".join(c for c in station["station_id"] if c.isalnum() or c in "-_")
                title = f"{station['name']} · {req['start_year']}–{req['end_year']}"
                (charts / f"walter_lieth_{safe_id}.svg").write_text(
                    walter_lieth_svg(station_rows, station["name"], station.get("elevation_m"),
                                     f"{req['start_year']}–{req['end_year']}",
                                     int(req["start_year"]), int(req["end_year"])), encoding="utf-8")
        manifest = {
            "job_id": job_id, "created_at": job["created_at"], "completed_at": datetime.now(UTC).isoformat(),
            "request": req, "data_kind": "observation", "source": [source],
            "attribution": ("Source: NOAA National Centers for Environmental Information, GHCN-Daily" if source == "noaa_ghcnd" else
                            "Source: NOAA NCEI Integrated Surface Database, ISD-Lite; daily values are UTC-day summaries calculated by this tool"),
            "files": files, "errors": errors, "normalized_records": len(all_rows),
            "notes": ["原始文件与规范化结果分开保存", "缺测值未进行自动填补",
                      "GHCN-Daily 沿用来源气象日；ISD 日值由本工具按 UTC 00:00–23:59 汇总，不等同于本地日"]
        }
        if granularity == "daily":
            manifest["walter_lieth_completeness_policy"] = {
                "isd_daily_min_temperature_observations": 4,
                "isd_daily_min_extreme_observations": 18,
                "year_month_min_temperature_coverage_pct": 80,
                "year_month_min_precipitation_coverage_pct": 90,
                "calendar_month_min_qualified_years_pct": 80,
                "annual_stat_required_qualified_months": 12,
                "below_threshold_curve_behavior": "dashed_provisional",
                "no_observation_curve_behavior": "break",
                "hatching_and_annual_statistics": "qualified_months_only",
            }
        (export / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        readme = f"""Climate Station Explorer 数据包说明 / Data Package Guide

任务 / Job: {job_id}
数据源 / Source: {"NOAA NCEI GHCN-Daily" if source == "noaa_ghcnd" else "NOAA NCEI ISD-Lite"}
时间范围 / Period: {req['start_year']}–{req['end_year']}
时间粒度 / Granularity: {granularity}
选择变量 / Selected variables: {', '.join(selected_variables)}

normalized/data_wide.csv：规范化宽表；GHCN-Daily 保留 mflag/qflag/sflag；ISD 日值按 UTC 日透明汇总。
raw/：NOAA 原始 .dly 或 ISD-Lite .gz 文件，仅在用户勾选后包含；没有经过筛选或改写。
coverage.csv：按站点、月份、变量计算的有效值与缺失率。
variables.csv：所选变量的中英文名称与单位。
stations.csv：站点元数据。
charts/：每个站点单独生成的气候概览 SVG。
manifest.json：请求、来源 URL、校验值、错误与署名。
errors.csv：仅在分片失败时生成。
{"UTC日汇总计算说明.md：ISD 日值公式、日界、缺测处理和局限性。" if source == "noaa_isd" and granularity == "daily" else ""}
{"Walter-Lieth缺测筛选算法说明.md：气候图完整性门槛、断线规则和局限性。" if granularity == "daily" else ""}

空白值表示上游没有提供该站点、日期、变量的有效数据；程序不会把空白自动当作 0。
"""
        (export / "README_DATA.txt").write_text(readme, encoding="utf-8-sig")
        if source == "noaa_isd" and granularity == "daily" and UTC_METHOD_DOC.is_file():
            (export / "UTC日汇总计算说明.md").write_bytes(UTC_METHOD_DOC.read_bytes())
        if granularity == "daily" and WALTER_METHOD_DOC.is_file():
            (export / "Walter-Lieth缺测筛选算法说明.md").write_bytes(WALTER_METHOD_DOC.read_bytes())
        status = "succeeded" if not errors else ("partial" if all_rows else "failed")
        update_job(job_id, status=status, progress=1, message=f"完成：{len(all_rows)} 条记录，{len(errors)} 个失败分片")
        make_archive(job_id)
    except Exception as exc:
        update_job(job_id, status="failed", message=str(exc))
