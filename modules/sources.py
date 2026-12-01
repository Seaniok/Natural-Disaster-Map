"""Fetching and converting data from USGS, NOAA and NASA EONET.

Each source has a `parse_*` function that takes the raw JSON and returns
NaturalDisaster objects. Parsers never raise on a single bad record; they
skip it, so one odd entry can't break a whole refresh.
"""

import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

from modules.natural_disaster import NaturalDisaster

TIMEOUT = 45  # seconds; NASA EONET regularly takes 20-25 s to answer
HEADERS = {"User-Agent": "natural-disaster-tracker/2.0"}

USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
NOAA_TSUNAMI_URL = "https://www.ngdc.noaa.gov/hazel/hazard-service/api/v1/tsunamis/events"
NOAA_VOLCANO_URL = "https://www.ngdc.noaa.gov/hazel/hazard-service/api/v1/volcanoes"
EONET_URL = "https://eonet.gsfc.nasa.gov/api/v3/events"

USGS_MIN_MAGNITUDE = 5.0
LOOKBACK_DAYS = 365


# ---------- helpers ----------

def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _with_deaths(severity: float, deaths) -> float:
    """Events that killed people should never look minor on the map."""
    if deaths:
        severity = max(severity, _clamp(math.log10(deaths + 1) / 4))
    return round(_clamp(severity), 3)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _noaa_date(item: dict) -> str | None:
    year = item.get("year")
    if not year:
        return None
    try:
        dt = datetime(
            int(year), int(item.get("month") or 1), int(item.get("day") or 1),
            int(item.get("hour") or 0), int(item.get("minute") or 0),
            tzinfo=timezone.utc,
        )
    except (ValueError, TypeError):
        return None
    return _iso(dt)


def _place(*parts) -> str:
    """NOAA writes places in capitals ("BUENOS AIRES PROVINCE"); make them readable."""
    cleaned = []
    for part in parts:
        if part and part not in cleaned:
            cleaned.append(part.title() if part.isupper() else part)
    return ", ".join(cleaned) or "Unknown location"


def fetch_json(url: str, params: dict) -> dict:
    response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


# ---------- USGS: earthquakes ----------

def parse_usgs(payload: dict) -> list[NaturalDisaster]:
    events = []
    for feature in payload.get("features", []):
        try:
            props = feature["properties"]
            lon, lat = feature["geometry"]["coordinates"][:2]
            mag = props.get("mag")
            if mag is None or lat is None or lon is None:
                continue
            events.append(NaturalDisaster(
                source="USGS",
                external_id=feature["id"],
                type="Earthquake",
                title=props.get("place") or "Earthquake",
                lat=lat,
                lon=lon,
                date=_iso(datetime.fromtimestamp(props["time"] / 1000, tz=timezone.utc)),
                magnitude=round(mag, 1),
                magnitude_label=f"M {mag:.1f}",
                severity=_with_deaths(_clamp((mag - 4.5) / 4.5), None),
                url=props.get("url") or "",
            ))
        except (KeyError, TypeError, ValueError) as e:
            print(f"[USGS] Skipped a record: {e}")
    return events


def fetch_usgs() -> list[NaturalDisaster]:
    start = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    payload = fetch_json(USGS_URL, {
        "format": "geojson",
        "starttime": start.strftime("%Y-%m-%d"),
        "minmagnitude": USGS_MIN_MAGNITUDE,
        "orderby": "time",
    })
    return parse_usgs(payload)


# ---------- NOAA: tsunamis and volcanic eruptions ----------

def parse_noaa_tsunamis(payload: dict) -> list[NaturalDisaster]:
    events = []
    for item in payload.get("items", []):
        lat, lon, date = item.get("latitude"), item.get("longitude"), _noaa_date(item)
        if lat is None or lon is None or date is None:
            continue
        height = item.get("maxWaterHeight")
        deaths = item.get("deathsTotal")
        if height is not None:
            label = f"Wave {height:g} m"
            severity = math.log10(height + 1) / math.log10(31)  # a 30 m wave is the top of the scale
        else:
            label, severity = "Wave height unknown", 0.15
        events.append(NaturalDisaster(
            source="NOAA",
            external_id=f"tsunami-{item['id']}",
            type="Tsunami",
            title=_place(item.get("locationName"), item.get("country")),
            lat=lat, lon=lon, date=date,
            magnitude=height,
            magnitude_label=label,
            severity=_with_deaths(severity, deaths),
            deaths=deaths,
            url=f"https://www.ngdc.noaa.gov/hazel/view/hazards/tsunami/event-more-info/{item['id']}",
        ))
    return events


def parse_noaa_volcanoes(payload: dict) -> list[NaturalDisaster]:
    events = []
    for item in payload.get("items", []):
        lat, lon, date = item.get("latitude"), item.get("longitude"), _noaa_date(item)
        if lat is None or lon is None or date is None:
            continue
        vei = item.get("vei")
        deaths = item.get("deathsTotal")
        name = item.get("name") or item.get("locationName")
        events.append(NaturalDisaster(
            source="NOAA",
            external_id=f"volcano-{item['id']}",
            type="Volcano",
            title=_place(name, item.get("country")),
            lat=lat, lon=lon, date=date,
            magnitude=vei,
            magnitude_label=f"VEI {vei}" if vei is not None else "VEI unknown",
            severity=_with_deaths((vei + 1) / 9 if vei is not None else 0.2, deaths),
            deaths=deaths,
            url=f"https://www.ngdc.noaa.gov/hazel/view/hazards/volcano/event-more-info/{item['id']}",
        ))
    return events


def fetch_noaa() -> list[NaturalDisaster]:
    this_year = datetime.now(timezone.utc).year
    params = {"minYear": this_year - 1, "maxYear": this_year}
    return (parse_noaa_tsunamis(fetch_json(NOAA_TSUNAMI_URL, params))
            + parse_noaa_volcanoes(fetch_json(NOAA_VOLCANO_URL, params)))


# ---------- NASA EONET: wildfires ----------

def _point(geometry: dict) -> tuple[float, float] | None:
    coords = geometry.get("coordinates")
    if not coords:
        return None
    if geometry.get("type") == "Point":
        return coords[0], coords[1]
    if geometry.get("type") == "Polygon":   # use the centre of the outer ring
        ring = coords[0]
        return (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))
    return None


def parse_eonet(payload: dict) -> list[NaturalDisaster]:
    events = []
    for item in payload.get("events", []):
        if (item.get("title") or "").lower().startswith("prescribed"):
            continue                               # planned burns, not disasters
        geometries = item.get("geometry") or []   # EONET v3 calls it "geometry" (a list)
        if not geometries:
            continue
        latest = geometries[-1]                    # newest position of the fire
        point = _point(latest)
        if point is None or not latest.get("date"):
            continue
        lon, lat = point
        area = latest.get("magnitudeValue")
        unit = latest.get("magnitudeUnit") or ""
        if area:
            hectares = area * 0.4047 if unit == "acres" else area
            label = f"{hectares:,.0f} ha burned"
            # 100 ha -> 0.05, 10,000 ha -> 0.5, 1,000,000 ha -> 1
            severity = max(0.05, (math.log10(hectares + 1) - 2) / 4)
        else:
            label, severity = "Area unknown", 0.2
        title = re.sub(r"\s+\d{5,}$", "", item.get("title") or "Wildfire")  # drop trailing GDACS ids
        sources = item.get("sources") or []
        events.append(NaturalDisaster(
            source="NASA EONET",
            external_id=item["id"],
            type="Wildfire",
            title=title,
            lat=lat, lon=lon,
            date=latest["date"],
            magnitude=area,
            magnitude_label=label,
            severity=_with_deaths(severity, None),
            url=(sources[0].get("url") if sources else None) or item.get("link", ""),
        ))
    return events


def fetch_eonet() -> list[NaturalDisaster]:
    # Open (still burning) fires active in the last 180 days. Asking for a full
    # year of closed fires too makes EONET time out.
    return parse_eonet(fetch_json(EONET_URL, {"category": "wildfires", "days": 180}))


# ---------- everything ----------

FETCHERS = {"USGS": fetch_usgs, "NOAA": fetch_noaa, "NASA EONET": fetch_eonet}


def fetch_all() -> tuple[list[NaturalDisaster], dict[str, str]]:
    """Fetch every source in parallel. Returns (events, {source: error message})."""
    events, errors = [], {}
    with ThreadPoolExecutor(max_workers=len(FETCHERS)) as pool:
        futures = {name: pool.submit(fn) for name, fn in FETCHERS.items()}
        for name, future in futures.items():
            try:
                events.extend(future.result())
            except Exception as e:
                errors[name] = str(e)
                print(f"[{name}] Fetch failed: {e}")
    return events, errors
