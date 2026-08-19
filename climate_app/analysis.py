import csv
import calendar
import math
from html import escape
from collections import defaultdict
from datetime import date
from pathlib import Path


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _number(value):
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def monthly_summary(rows):
    months = {i: {"temps": [], "tmax": [], "tmin": [], "absolute_min": [], "prcp_by_year": defaultdict(float),
                  "prcp_days": defaultdict(int)} for i in range(1, 13)}
    for row in rows:
        try:
            date_text = row.get("date") or row.get("time") or ""
            year, month = int(date_text[:4]), int(date_text[5:7])
        except (ValueError, IndexError):
            continue
        bucket = months[month]
        temp = _number(row.get("tavg") or row.get("temp") or row.get("TAVG"))
        tmax = _number(row.get("tmax") if row.get("tmax") not in (None, "") else row.get("TMAX"))
        tmin = _number(row.get("tmin") if row.get("tmin") not in (None, "") else row.get("TMIN"))
        prcp = _number(row.get("prcp") if row.get("prcp") not in (None, "") else row.get("PRCP"))
        if temp is not None:
            bucket["temps"].append(temp)
        if tmax is not None:
            bucket["tmax"].append(tmax)
        if tmin is not None:
            bucket["tmin"].append(tmin)
            bucket["absolute_min"].append(tmin)
        if prcp is not None:
            bucket["prcp_by_year"][year] += prcp
            bucket["prcp_days"][year] += 1
    result = []
    for month, b in months.items():
        yearly_prcp = list(b["prcp_by_year"].values())
        result.append({"month": month, "temp": sum(b["temps"]) / len(b["temps"]) if b["temps"] else None,
                       "tmax": sum(b["tmax"]) / len(b["tmax"]) if b["tmax"] else None,
                       "tmin": sum(b["tmin"]) / len(b["tmin"]) if b["tmin"] else None,
                       "absolute_min": min(b["absolute_min"]) if b["absolute_min"] else None,
                       "prcp": sum(yearly_prcp) / len(yearly_prcp) if yearly_prcp else None,
                       "temp_count": len(b["temps"]), "prcp_count": sum(b["prcp_days"].values()),
                       "prcp_year_count": len(yearly_prcp)})
    return result


def coverage_summary(rows, granularity="daily"):
    """Calculate exact monthly, per-variable coverage for normalized daily rows."""
    grouped = defaultdict(list)
    for row in rows:
        date_value = row.get("date", "")
        if len(date_value) >= 7:
            grouped[(row.get("source", ""), row.get("station_id", ""), date_value[:7])].append(row)
    variables = ["temp", "tavg", "tmin", "tmax", "txmn", "txmx", "rhum", "dwpt", "prcp", "prcp_1h", "prcp_6h",
                 "snwd", "wdir", "wspd", "slp", "pres", "sky", "cldc", "observation_count",
                 "TMAX", "TMIN", "TAVG", "PRCP", "SNOW", "SNWD", "TOBS"]
    result = []
    for (source, station, month), items in sorted(grouped.items()):
        year, month_number = map(int, month.split("-"))
        expected = (1 if granularity == "monthly" else
                    calendar.monthrange(year, month_number)[1] * (24 if granularity == "hourly" else 1))
        for variable in variables:
            valid = sum(1 for row in items if row.get(variable) not in (None, ""))
            if valid or any(variable in row for row in items):
                result.append({
                    "source": source, "station_id": station, "month": month,
                    "variable": variable, "expected": expected, "valid": valid,
                    "missing": expected - valid,
                    "coverage_pct": round(valid / expected * 100, 2),
                })
    return result


def walter_lieth_svg(rows, title="Walter–Lieth climate overview", elevation=None, period=None,
                     start_year=None, end_year=None):
    """Draw a climatol::diagwl-style Walter–Lieth climate diagram as standalone SVG."""
    data = _qualified_climate_months(rows, start_year, end_year)
    width, height, left, right, top, y0 = 640, 745, 132, 512, 112, 478
    step = (right - left) / 11
    xs = [left + i * step for i in range(12)]

    def yt(value):
        return y0 - value * 5.2

    def yp(value):
        return y0 - value * 2.6 if value <= 100 else yt(50) - (value - 100) * .28

    temps = [x["temp"] for x in data if x["temp"] is not None]
    prcps = [x["prcp"] for x in data if x["prcp"] is not None]
    annual_temp = sum(temps) / 12 if len(temps) == 12 else None
    annual_prcp = sum(prcps) if len(prcps) == 12 else None
    hottest = max((x["tmax"] for x in data if x["tmax"] is not None), default=None)
    coldest = min((x["tmin"] for x in data if x["tmin"] is not None), default=None)
    missing = _monthly_missing(rows, start_year, end_year)

    temp_lines = _curve_segments(data, xs, "temp_display", "temp_qualified", yt, "#e81800", "temperature-curve")
    prcp_lines = _curve_segments(data, xs, "prcp_display", "prcp_qualified", yp, "#005ac8", "precipitation-curve")

    # Match climatol::diagwl: interpolate both curves, clip temperature at 0 C
    # for hatching, and draw every hatch strictly between the two curves.
    humid_lines, dry_lines, wet_overflow = [], [], []
    for sample in range(66):
        position = sample * 11 / 65
        lo, hi = int(math.floor(position)), int(math.ceil(position))
        fraction = position - lo
        t0, t1 = data[lo]["temp"], data[hi]["temp"]
        p0, p1 = data[lo]["prcp"], data[hi]["prcp"]
        if None in (t0, t1, p0, p1):
            continue
        temp = t0 + (t1 - t0) * fraction
        precip = p0 + (p1 - p0) * fraction
        x = left + position * step
        temp_pattern_y = yt(max(temp, 0))
        precip_pattern_y = yp(min(precip, 100))
        if precip / 2 > max(temp, 0):
            humid_lines.append(f'<line x1="{x:.1f}" y1="{precip_pattern_y:.1f}" x2="{x:.1f}" y2="{temp_pattern_y:.1f}"/>')
        elif precip / 2 < max(temp, 0):
            dry_lines.append(f'<line x1="{x:.1f}" y1="{precip_pattern_y:.1f}" x2="{x:.1f}" y2="{temp_pattern_y:.1f}"/>')
        if precip > 100:
            wet_overflow.append(f'<line x1="{x:.1f}" y1="{yp(precip):.1f}" x2="{x:.1f}" y2="{yp(100):.1f}"/>')

    frost = []
    for x, item in zip(xs, data):
        color = "#09a0d1" if item["tmin"] is not None and item["tmin"] <= 0 else ("#79e6e8" if item["absolute_min"] is not None and item["absolute_min"] <= 0 else "none")
        if color != "none":
            frost.append(f'<rect x="{x-step/2:.1f}" y="{y0+1}" width="{step:.1f}" height="10" fill="{color}" stroke="#222" stroke-width=".5"/>')

    left_ticks = "".join(f'<line x1="{left-9}" y1="{yt(t):.1f}" x2="{left}" y2="{yt(t):.1f}" stroke="#222"/><text x="{left-16}" y="{yt(t)+5:.1f}" text-anchor="end" fill="#e81800">{t}</text>' for t in range(0, 51, 10))
    right_ticks = "".join(f'<line x1="{right}" y1="{yp(p):.1f}" x2="{right+9}" y2="{yp(p):.1f}" stroke="#222"/><text x="{right+17}" y="{yp(p)+5:.1f}" fill="#005ac8">{p}</text>' for p in range(0, 101, 20))
    high_ticks = "".join(f'<line x1="{right}" y1="{yp(p):.1f}" x2="{right+9}" y2="{yp(p):.1f}" stroke="#222"/><text x="{right+17}" y="{yp(p)+5:.1f}" fill="#005ac8">{p}</text>' for p in (300,))
    labels = "".join(f'<text x="{x:.1f}" y="{y0+42}" text-anchor="middle">{m}</text>' for x, m in zip(xs, "JFMAMJJASOND"))
    completeness = []
    bar_left, cell_width = left, (right - left) / 12
    for row_y, field, group_id in ((542, "temp_missing_pct", "missing-temperature"),
                                   (574, "prcp_missing_pct", "missing-precipitation")):
        cells = []
        for index, item in enumerate(missing):
            pct = item[field]
            shade = round(248 - 205 * pct / 100)
            text_color = "#fff" if pct >= 58 else "#111"
            x = bar_left + index * cell_width
            cells.append(f'<rect x="{x:.1f}" y="{row_y}" width="{cell_width:.1f}" height="24" fill="rgb({shade},{shade},{shade})" stroke="#cbd5e1" stroke-width=".7"/>'
                         f'<text x="{x+cell_width/2:.1f}" y="{row_y+16}" text-anchor="middle" font-size="9" fill="{text_color}">{pct:.0f}%</text>')
        completeness.append(f'<g id="{group_id}">{"".join(cells)}</g>')
    temp_expected = sum(item["expected"] for item in missing)
    temp_valid = sum(item["temp_valid"] for item in missing)
    prcp_valid = sum(item["prcp_valid"] for item in missing)
    temp_missing_total = 100 * (1 - temp_valid / temp_expected) if temp_expected else 100
    prcp_missing_total = 100 * (1 - prcp_valid / temp_expected) if temp_expected else 100
    altitude = f" ({elevation:g} m)" if isinstance(elevation, (int, float)) else ""
    period_text = f'<text x="{(left+right)/2:.1f}" y="62" text-anchor="middle">{escape(str(period))}</text>' if period else ""
    stats = f'{annual_temp:.1f} C        {annual_prcp:.0f} mm' if annual_temp is not None and annual_prcp is not None else "Insufficient temperature or precipitation data"
    extremes = (f'<text x="{left-48}" y="{yt(hottest)+5:.1f}" text-anchor="end">{hottest:.1f}</text>' if hottest is not None else "") + (f'<text x="{left-48}" y="{yt(coldest)+5:.1f}" text-anchor="end">{coldest:.1f}</text>' if coldest is not None else "")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<rect width="100%" height="100%" fill="white"/><g font-family="Arial,Helvetica,sans-serif" font-size="17" fill="#111">
<text x="{left}" y="35" font-size="19">{escape(str(title))}{altitude}</text>{period_text}<text x="{(left+right)/2:.1f}" y="88" text-anchor="middle">{stats}</text>
<line x1="{left}" y1="{top}" x2="{left}" y2="{y0}" stroke="#222" stroke-width="1.5"/><line x1="{right}" y1="{top}" x2="{right}" y2="{y0}" stroke="#222" stroke-width="1.5"/><line x1="{left}" y1="{y0}" x2="{right}" y2="{y0}" stroke="#222" stroke-width="1.5"/><line x1="{left}" y1="{yp(100):.1f}" x2="{right}" y2="{yp(100):.1f}" stroke="#222"/>
<g id="humid-pattern" stroke="#005ac8" stroke-width="1.2">{''.join(humid_lines)}</g>
<g id="dry-pattern" stroke="#e81800" stroke-width="2" stroke-linecap="round" stroke-dasharray="1 5">{''.join(dry_lines)}</g>
<g id="precipitation-over-100" stroke="#005ac8" stroke-width="7">{''.join(wet_overflow)}</g>{''.join(frost)}
{prcp_lines}{temp_lines}
{left_ticks}{right_ticks}{high_ticks}{extremes}{labels}
<text x="{left-56}" y="{top+35}" fill="#e81800">C</text><text x="{right+39}" y="{top+35}" fill="#005ac8">mm</text>
<text x="{left-10}" y="537" text-anchor="end" font-size="11">Temp missing</text><text x="{left-10}" y="569" text-anchor="end" font-size="11">Precip missing</text>
{''.join(completeness)}
<text x="{left}" y="615" font-size="12" fill="#334155">Overall missing · temperature {temp_missing_total:.1f}% · precipitation {prcp_missing_total:.1f}%</text>
<rect x="{left}" y="629" width="18" height="11" fill="#f8f8f8" stroke="#cbd5e1"/><text x="{left+22}" y="639" font-size="10">0%</text><rect x="{left+58}" y="629" width="18" height="11" fill="#2b2b2b"/><text x="{left+80}" y="639" font-size="10">100% missing</text>
<line x1="{left}" y1="657" x2="{left+28}" y2="657" stroke="#475569" stroke-width="2.8"/><text x="{left+35}" y="661" font-size="10.5">qualified</text>
<line x1="{left+118}" y1="657" x2="{left+146}" y2="657" stroke="#475569" stroke-width="2.8" stroke-dasharray="7 5"/><text x="{left+153}" y="661" font-size="10.5">observed but below threshold</text>
<text x="{left}" y="682" font-size="10.5" fill="#64748b">Solid: temp ≥80%, precip ≥90%, and ≥80% of requested years qualify. Dashed: observations exist but fail these thresholds.</text>
<text x="{left}" y="697" font-size="10.5" fill="#64748b">No observation: gap. Hatching and annual statistics use qualified months only; ISD temp needs ≥4 observations/day.</text>
<text x="{left}" y="712" font-size="10.5" fill="#64748b">Missingness indicates completeness, not measurement quality.</text>
<text x="{left}" y="{height-12}" font-size="11" fill="#475569">Walter–Lieth convention · P=2T below 100 mm · precipitation scale compressed above 100 mm</text>
</g></svg>'''


def _qualified_climate_months(rows, start_year=None, end_year=None):
    years_in_rows = []
    for row in rows:
        try:
            years_in_rows.append(int((row.get("date") or row.get("time") or "")[:4]))
        except ValueError:
            pass
    start = int(start_year) if start_year is not None else (min(years_in_rows) if years_in_rows else date.today().year)
    end = int(end_year) if end_year is not None else (max(years_in_rows) if years_in_rows else start)
    if start > end:
        start, end = end, start
    requested_years = list(range(start, end + 1))
    buckets = defaultdict(lambda: {"temp": {}, "temp_raw": {}, "tmax": {}, "tmin": {}, "prcp": {}})
    for row in rows:
        date_text = row.get("date") or row.get("time") or ""
        try:
            year, month = int(date_text[:4]), int(date_text[5:7])
        except (ValueError, IndexError):
            continue
        if not start <= year <= end:
            continue
        day = date_text[:10]
        is_isd = row.get("source") == "noaa_isd_daily"
        count = _number(row.get("observation_count"))
        temp_ok = not is_isd or (count is not None and count >= 4)
        extreme_ok = not is_isd or (count is not None and count >= 18)
        temp = _number(row.get("tavg") or row.get("temp") or row.get("TAVG"))
        tmax = _number(row.get("tmax") if row.get("tmax") not in (None, "") else row.get("TMAX"))
        tmin = _number(row.get("tmin") if row.get("tmin") not in (None, "") else row.get("TMIN"))
        prcp = _number(row.get("prcp") if row.get("prcp") not in (None, "") else row.get("PRCP"))
        bucket = buckets[(year, month)]
        if temp is not None:
            bucket["temp_raw"][day] = temp
            if temp_ok:
                bucket["temp"][day] = temp
        if tmax is not None and extreme_ok:
            bucket["tmax"][day] = tmax
        if tmin is not None and extreme_ok:
            bucket["tmin"][day] = tmin
        if prcp is not None:
            bucket["prcp"][day] = prcp
    result = []
    min_qualified_years = math.ceil(len(requested_years) * .8)
    for month in range(1, 13):
        qualified_temp, qualified_prcp, provisional_temp, provisional_prcp, tmax_values, tmin_values = [], [], [], [], [], []
        for year in requested_years:
            expected = calendar.monthrange(year, month)[1]
            bucket = buckets[(year, month)]
            if bucket["temp_raw"]:
                provisional_temp.append(sum(bucket["temp_raw"].values()) / len(bucket["temp_raw"]))
            if bucket["prcp"]:
                provisional_prcp.append(sum(bucket["prcp"].values()))
            if len(bucket["temp"]) / expected >= .8:
                qualified_temp.append(sum(bucket["temp"].values()) / len(bucket["temp"]))
                tmax_values.extend(bucket["tmax"].values())
                tmin_values.extend(bucket["tmin"].values())
            if len(bucket["prcp"]) / expected >= .9:
                qualified_prcp.append(sum(bucket["prcp"].values()))
        temp_ok = len(qualified_temp) >= min_qualified_years
        prcp_ok = len(qualified_prcp) >= min_qualified_years
        qualified_temp_value = sum(qualified_temp) / len(qualified_temp) if temp_ok else None
        qualified_prcp_value = sum(qualified_prcp) / len(qualified_prcp) if prcp_ok else None
        result.append({
            "month": month,
            "temp": qualified_temp_value,
            "temp_display": qualified_temp_value if temp_ok else (sum(provisional_temp) / len(provisional_temp) if provisional_temp else None),
            "temp_qualified": temp_ok,
            "tmax": sum(tmax_values) / len(tmax_values) if temp_ok and tmax_values else None,
            "tmin": sum(tmin_values) / len(tmin_values) if temp_ok and tmin_values else None,
            "absolute_min": min(tmin_values) if temp_ok and tmin_values else None,
            "prcp": qualified_prcp_value,
            "prcp_display": qualified_prcp_value if prcp_ok else (sum(provisional_prcp) / len(provisional_prcp) if provisional_prcp else None),
            "prcp_qualified": prcp_ok,
            "temp_count": sum(len(buckets[(year, month)]["temp"]) for year in requested_years),
            "prcp_count": sum(len(buckets[(year, month)]["prcp"]) for year in requested_years),
            "temp_year_count": len(qualified_temp), "prcp_year_count": len(qualified_prcp),
        })
    return result


def _curve_segments(data, xs, field, qualified_field, mapper, color, group_id):
    lines = []
    connected = set()
    for index in range(11):
        first, second = data[index], data[index + 1]
        if first[field] is None or second[field] is None:
            continue
        qualified = first[qualified_field] and second[qualified_field]
        quality = "qualified" if qualified else "provisional"
        dash = "" if qualified else ' stroke-dasharray="7 5" opacity=".82"'
        lines.append(f'<line x1="{xs[index]:.1f}" y1="{mapper(first[field]):.1f}" x2="{xs[index+1]:.1f}" y2="{mapper(second[field]):.1f}" stroke="{color}" stroke-width="2.8" data-quality="{quality}"{dash}/>')
        connected.update((index, index + 1))
    for index, item in enumerate(data):
        if item[field] is None or index in connected:
            continue
        qualified = item[qualified_field]
        quality = "qualified" if qualified else "provisional"
        style = f'fill="{color}"' if qualified else f'fill="white" stroke="{color}" stroke-width="2.2" stroke-dasharray="3 2"'
        lines.append(f'<circle cx="{xs[index]:.1f}" cy="{mapper(item[field]):.1f}" r="3.2" {style} data-quality="{quality}"/>')
    return f'<g id="{group_id}">{"".join(lines)}</g>'


def _monthly_missing(rows, start_year=None, end_year=None):
    years = []
    for row in rows:
        try:
            years.append(int((row.get("date") or row.get("time") or "")[:4]))
        except ValueError:
            pass
    start = int(start_year) if start_year is not None else (min(years) if years else date.today().year)
    end = int(end_year) if end_year is not None else (max(years) if years else start)
    if start > end:
        start, end = end, start
    values = {month: {"temp": set(), "prcp": set()} for month in range(1, 13)}
    for row in rows:
        date_text = row.get("date") or row.get("time") or ""
        try:
            year, month = int(date_text[:4]), int(date_text[5:7])
        except (ValueError, IndexError):
            continue
        if not start <= year <= end:
            continue
        day = date_text[:10]
        is_isd = row.get("source") == "noaa_isd_daily"
        observation_count = _number(row.get("observation_count"))
        temp_usable = not is_isd or (observation_count is not None and observation_count >= 4)
        if temp_usable and _number(row.get("tavg") or row.get("temp") or row.get("TAVG")) is not None:
            values[month]["temp"].add(day)
        if _number(row.get("prcp") if row.get("prcp") not in (None, "") else row.get("PRCP")) is not None:
            values[month]["prcp"].add(day)
    result = []
    for month in range(1, 13):
        expected = sum(calendar.monthrange(year, month)[1] for year in range(start, end + 1))
        temp_valid, prcp_valid = len(values[month]["temp"]), len(values[month]["prcp"])
        result.append({"month": month, "expected": expected, "temp_valid": temp_valid, "prcp_valid": prcp_valid,
                       "temp_missing_pct": round(100 * (1 - temp_valid / expected), 1) if expected else 100,
                       "prcp_missing_pct": round(100 * (1 - prcp_valid / expected), 1) if expected else 100})
    return result


def wind_rose_svg(rows, title="Wind rose"):
    sectors = [0] * 16
    valid = calm = 0
    for row in rows:
        direction, speed = _number(row.get("wdir")), _number(row.get("wspd"))
        if direction is None or speed is None:
            continue
        valid += 1
        if speed < 0.5:
            calm += 1
        else:
            sectors[int(((direction + 11.25) % 360) / 22.5)] += 1
    maximum = max(sectors + [1])
    cx = cy = 260
    shapes = []
    for i, count in enumerate(sectors):
        angle = math.radians(i * 22.5 - 90)
        radius = 190 * count / maximum
        x, y = cx + math.cos(angle) * radius, cy + math.sin(angle) * radius
        shapes.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" stroke="#0ea5e9" stroke-width="14" stroke-linecap="round" opacity=".75"/>')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="620" height="560" viewBox="0 0 620 560"><rect width="100%" height="100%" fill="#f8fafc"/>
<text x="310" y="28" text-anchor="middle" font-size="20" font-family="sans-serif">{title}</text>
<circle cx="260" cy="260" r="190" fill="none" stroke="#cbd5e1"/><circle cx="260" cy="260" r="95" fill="none" stroke="#e2e8f0"/>{''.join(shapes)}
<text x="260" y="60" text-anchor="middle">N</text><text x="470" y="265">E</text><text x="260" y="475" text-anchor="middle">S</text><text x="45" y="265">W</text>
<text x="20" y="530" font-family="sans-serif">Valid / 有效: {valid}　 Calm / 静风: {calm}</text></svg>'''
