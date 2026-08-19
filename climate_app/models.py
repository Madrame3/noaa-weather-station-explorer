from dataclasses import asdict, dataclass
from math import asin, cos, radians, sin, sqrt


@dataclass(slots=True)
class Station:
    source: str
    station_id: str
    name: str
    country: str
    latitude: float
    longitude: float
    elevation_m: float | None = None
    daily_start: str | None = None
    daily_end: str | None = None
    hourly_start: str | None = None
    hourly_end: str | None = None
    monthly_start: str | None = None
    monthly_end: str | None = None
    normals_start: str | None = None
    normals_end: str | None = None
    model_start: str | None = None
    model_end: str | None = None
    region: str | None = None
    timezone: str | None = None
    national_id: str | None = None
    wmo_id: str | None = None
    icao_id: str | None = None
    distance_km: float | None = None
    data_kind: str = "observation"

    def to_dict(self):
        return asdict(self)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0088
    p1, p2 = radians(lat1), radians(lat2)
    dp = radians(lat2 - lat1)
    dl = radians(lon2 - lon1)
    a = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * radius * asin(sqrt(a))
