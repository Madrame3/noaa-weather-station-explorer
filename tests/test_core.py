import csv
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import xml.etree.ElementTree as ET

from climate_app.analysis import coverage_summary, monthly_summary, walter_lieth_svg, wind_rose_svg
from climate_app.models import distance_km
from climate_app.db import summarize_failures
from climate_app.jobs import start_job
from climate_app.isd import aggregate_isd_daily, parse_isd_lite, search_isd_stations
from climate_app.noaa import download_to_path, parse_dly


class CoreTests(unittest.TestCase):
    def test_download_falls_back_to_curl_on_socket_access_denied(self):
        denied = OSError("socket access forbidden")
        denied.winerror = 10013
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "station.dly"

            def fake_curl(command, **kwargs):
                Path(command[command.index("--output") + 1]).write_bytes(b"NOAA DATA")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch("climate_app.noaa.urllib.request.urlopen", side_effect=urllib.error.URLError(denied)), \
                    patch("climate_app.noaa.shutil.which", return_value=r"C:\\Windows\\System32\\curl.exe"), \
                    patch("climate_app.noaa.subprocess.run", side_effect=fake_curl):
                self.assertEqual(download_to_path("https://example.test/station.dly", target), target)
            self.assertEqual(target.read_bytes(), b"NOAA DATA")

    def test_distance(self):
        self.assertAlmostEqual(distance_km(0, 0, 0, 1), 111.2, delta=.3)

    def test_job_rejects_non_noaa_source(self):
        with self.assertRaisesRegex(ValueError, "仅允许 NOAA"):
            start_job({"granularity": "daily", "stations": [{"source": "meteostat"}]})

    def test_job_rejects_monthly_granularity(self):
        with self.assertRaisesRegex(ValueError, "仅支持日值"):
            start_job({"granularity": "monthly", "stations": [{"source": "noaa_ghcnd"}]})

    def test_isd_wensu_station_search(self):
        stations, truncated = search_isd_stations({"type": "bbox", "south": 41.2, "west": 80.1,
                                                   "north": 41.4, "east": 80.4})
        station = next(item for item in stations if item["station_id"] == "516280-99999")
        self.assertEqual(station["name"], "WEN-SU")
        self.assertEqual(station["wmo_id"], "51628")
        self.assertEqual(station["hourly_start"], "1956-08-20")
        self.assertFalse(truncated)

    def test_parse_and_aggregate_isd_lite_sample(self):
        sample = Path("data/cache/noaa/isd-lite/1997/516280-99999-1997.gz").read_bytes()
        hourly = parse_isd_lite(sample, {"station_id": "516280-99999"})
        daily = aggregate_isd_daily(hourly)
        self.assertEqual(len(hourly), 596)
        self.assertEqual(len(daily), 339)
        self.assertEqual(hourly[0]["date"], "1997-01-01T00:00:00Z")
        self.assertIn("tmax", daily[0])
        self.assertEqual(daily[0]["source"], "noaa_isd_daily")

    def test_hourly_coverage_expected_hours(self):
        rows = [{"source": "noaa_isd", "station_id": "X", "date": "2020-02-01T00:00:00Z", "tavg": 1}]
        item = next(x for x in coverage_summary(rows, "hourly") if x["variable"] == "tavg")
        self.assertEqual(item["expected"], 29 * 24)

    def test_parse_noaa_dly_with_flags(self):
        groups = ["00123AQS"] + ["-9999   "] * 30
        payload = ("USC00000001202001TMAX" + "".join(groups) + "\n").encode("ascii")
        rows = parse_dly(payload, {"station_id": "USC00000001"}, 2020, 2020, {"TMAX"})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], "2020-01-01")
        self.assertEqual(rows[0]["TMAX"], 12.3)
        self.assertEqual(rows[0]["TMAX_mflag"], "A")
        self.assertEqual(rows[0]["TMAX_qflag"], "Q")
        self.assertEqual(rows[0]["TMAX_sflag"], "S")

    def test_failure_summary_noaa_full_station_file(self):
        rows = [{"chunk_key": "noaa-USC00000001-dly", "error": "HTTP Error 404: Not Found"}]
        request = {"stations": [{"station_id": "USC00000001", "name": "Example NOAA"}]}
        result = summarize_failures(rows, request)
        self.assertEqual(result["details"][0]["station_id"], "USC00000001")
        self.assertEqual(result["details"][0]["station_name"], "Example NOAA")
        self.assertEqual(result["details"][0]["count"], 1)

    def test_analysis_svg(self):
        rows = [{"date": "2020-01-01", "tavg": "10", "prcp": "2", "wdir": "90", "wspd": "4"}]
        self.assertEqual(monthly_summary(rows)[0]["temp"], 10)
        diagram = walter_lieth_svg(rows, "Test station", 51, "1991–2020")
        self.assertIn("<svg", diagram)
        self.assertIn("P=2T", diagram)
        self.assertIn("Test station (51 m)", diagram)
        self.assertIn("Valid / 有效: 1", wind_rose_svg(rows))

    def test_monthly_precipitation_is_multi_year_average(self):
        rows = [
            {"date": "2020-01-01", "tavg": "10", "prcp": "10"},
            {"date": "2021-01-01", "tavg": "12", "prcp": "30"},
        ]
        january = monthly_summary(rows)[0]
        self.assertEqual(january["temp"], 11)
        self.assertEqual(january["prcp"], 20)
        self.assertEqual(january["prcp_year_count"], 2)

    def test_walter_lieth_hatching_only_between_curves(self):
        rows = []
        for month in range(1, 13):
            dry = month <= 6
            for day in range(1, __import__("calendar").monthrange(2020, month)[1] + 1):
                rows.append({"date": f"2020-{month:02d}-{day:02d}", "tavg": "20" if dry else "10",
                             "tmax": "25", "tmin": "5", "prcp": str((20 if dry else 40) / __import__("calendar").monthrange(2020, month)[1])})
        root = ET.fromstring(walter_lieth_svg(rows))
        ns = {"svg": "http://www.w3.org/2000/svg"}
        humid = root.find(".//svg:g[@id='humid-pattern']", ns)
        arid = root.find(".//svg:g[@id='dry-pattern']", ns)
        self.assertGreater(len(list(humid)), 0)
        self.assertGreater(len(list(arid)), 0)
        for line in list(humid) + list(arid):
            self.assertNotEqual(line.attrib["y1"], line.attrib["y2"])

    def test_walter_lieth_monthly_missingness(self):
        rows = [{"date": "2020-01-01", "tavg": "10", "tmax": "12", "tmin": "8", "prcp": "2"}]
        diagram = walter_lieth_svg(rows, "Sparse", period="2020", start_year=2020, end_year=2020)
        root = ET.fromstring(diagram)
        ns = {"svg": "http://www.w3.org/2000/svg"}
        self.assertEqual(len(list(root.find(".//svg:g[@id='missing-temperature']", ns))), 24)
        self.assertEqual(len(list(root.find(".//svg:g[@id='missing-precipitation']", ns))), 24)
        self.assertIn("Overall missing · temperature 99.7% · precipitation 99.7%", diagram)
        self.assertIn("Missingness indicates completeness, not measurement quality", diagram)

    def test_walter_lieth_rejects_incomplete_year_month(self):
        rows = [{"date": f"2020-01-{day:02d}", "tavg": "10", "prcp": "1"} for day in range(1, 11)]
        diagram = walter_lieth_svg(rows, "Incomplete", period="2020", start_year=2020, end_year=2020)
        root = ET.fromstring(diagram)
        ns = {"svg": "http://www.w3.org/2000/svg"}
        temp_curve = list(root.find(".//svg:g[@id='temperature-curve']", ns))
        prcp_curve = list(root.find(".//svg:g[@id='precipitation-curve']", ns))
        self.assertGreater(len(temp_curve), 0)
        self.assertGreater(len(prcp_curve), 0)
        self.assertTrue(all(item.attrib["data-quality"] == "provisional" for item in temp_curve + prcp_curve))
        self.assertIn("observed but below threshold", diagram)

    def test_daily_coverage(self):
        rows = [
            {"source": "x", "station_id": "A", "date": "2020-02-01", "tavg": "1"},
            {"source": "x", "station_id": "A", "date": "2020-02-02", "tavg": ""},
        ]
        item = next(x for x in coverage_summary(rows) if x["variable"] == "tavg")
        self.assertEqual(item["expected"], 29)
        self.assertEqual(item["valid"], 1)

    def test_failure_summary_groups_missing_years(self):
        rows = [
            {"chunk_key": "51720-1991", "error": "HTTP Error 404: Not Found"},
            {"chunk_key": "51720-1992", "error": "HTTP Error 404: Not Found"},
            {"chunk_key": "51720-1994", "error": "HTTP Error 404: Not Found"},
        ]
        request = {"stations": [{"station_id": "51720", "name": "Ch'I-Lan-Tai"}]}
        result = summarize_failures(rows, request)
        self.assertEqual(result["reasons"][0]["code"], "not_found")
        self.assertEqual(result["details"][0]["year_range"], "1991–1992, 1994")


if __name__ == "__main__":
    unittest.main()
