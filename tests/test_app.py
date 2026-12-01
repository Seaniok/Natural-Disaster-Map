"""Tests run offline: the API payloads below are trimmed copies of real responses."""

import pytest

from app import create_app
from modules import database
from modules.natural_disaster import NaturalDisaster
from modules.sources import parse_eonet, parse_noaa_tsunamis, parse_noaa_volcanoes, parse_usgs

USGS = {"features": [{
    "id": "us6000ueu4",
    "properties": {"mag": 6.3, "place": "Rat Islands, Aleutian Islands, Alaska",
                   "time": 1796140781743, "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us6000ueu4"},
    "geometry": {"type": "Point", "coordinates": [177.437, 51.9876, 9.2]},
}, {
    "id": "no-mag", "properties": {"mag": None, "time": 1796140781743},
    "geometry": {"type": "Point", "coordinates": [0, 0, 0]},
}]}

NOAA_TSUNAMIS = {"items": [
    {"id": 6197, "year": 2026, "month": 11, "day": 18, "latitude": -39.0, "longitude": 179.0,
     "locationName": "OFF E. COAST OF NORTH ISLAND", "country": "NEW ZEALAND", "maxWaterHeight": 1.2,
     "deathsTotal": 2},
    {"id": 6086, "year": 2026, "month": 1, "day": 12, "locationName": "BUENOS AIRES", "country": "ARGENTINA"},
]}

NOAA_VOLCANOES = {"items": [
    {"id": 7588, "year": 2026, "month": 5, "day": 7, "name": "Dukono", "country": "Indonesia",
     "latitude": 1.699, "longitude": 127.878, "deathsTotal": 3},
]}

EONET = {"events": [{
    "id": "EONET_26814", "title": "Wildfire in China 1034177",
    "link": "https://eonet.gsfc.nasa.gov/api/v3/events/EONET_26814",
    "sources": [{"id": "GDACS", "url": "https://www.gdacs.org/report.aspx?eventtype=WF&eventid=1034177"}],
    "geometry": [
        {"magnitudeValue": 100.0, "magnitudeUnit": "hectare", "date": "2026-11-20T19:00:00Z",
         "type": "Point", "coordinates": [125.0, 44.0]},
        {"magnitudeValue": 5287.0, "magnitudeUnit": "hectare", "date": "2026-11-29T19:00:00Z",
         "type": "Point", "coordinates": [126.05935, 44.60589]},
    ],
}, {"id": "EONET_1", "title": "No geometry", "geometry": []},
   {"id": "EONET_2", "title": "Prescribed Fire RX Chippewa", "geometry": [
       {"date": "2026-11-20T19:00:00Z", "type": "Point", "coordinates": [-90.0, 45.0]}]}]}


def test_usgs_earthquake():
    [quake] = parse_usgs(USGS)          # the one without a magnitude is skipped
    assert quake.type == "Earthquake"
    assert quake.magnitude_label == "M 6.3"
    assert (quake.lat, quake.lon) == (51.9876, 177.437)
    assert quake.date.endswith("Z") and quake.date.startswith("2026-")


def test_noaa_tsunami_skips_events_without_coordinates():
    [tsunami] = parse_noaa_tsunamis(NOAA_TSUNAMIS)
    assert tsunami.title == "Off E. Coast Of North Island, New Zealand"
    assert tsunami.date == "2026-11-18T00:00:00Z"
    assert tsunami.magnitude_label == "Wave 1.2 m"
    assert tsunami.deaths == 2
    assert tsunami.external_id == "tsunami-6197"


def test_noaa_volcano():
    [volcano] = parse_noaa_volcanoes(NOAA_VOLCANOES)
    assert volcano.type == "Volcano"
    assert volcano.title == "Dukono, Indonesia"
    assert volcano.magnitude_label == "VEI unknown"


def test_eonet_wildfire_uses_latest_position():
    [fire] = parse_eonet(EONET)
    assert fire.title == "Wildfire in China"      # trailing GDACS id removed
    assert fire.lon == pytest.approx(126.05935)
    assert fire.date == "2026-11-29T19:00:00Z"
    assert fire.magnitude_label == "5,287 ha burned"
    assert fire.url.startswith("https://www.gdacs.org/")


def test_severity_is_comparable_across_types():
    events = parse_usgs(USGS) + parse_noaa_tsunamis(NOAA_TSUNAMIS) + parse_eonet(EONET)
    assert all(0 <= e.severity <= 1 for e in events)


def test_dates_sort_correctly_across_sources():
    """The old app stored '8-3-2026', which sorted above '7-6-2026'."""
    events = parse_usgs(USGS) + parse_noaa_tsunamis(NOAA_TSUNAMIS) + parse_noaa_volcanoes(NOAA_VOLCANOES)
    dates = sorted(e.date for e in events)
    assert dates == ["2026-05-07T00:00:00Z", "2026-11-18T00:00:00Z", dates[2]]


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "test.db")
    database.init_db(path)
    return path


def make(external_id="a", magnitude=5.0, date="2026-11-01T00:00:00Z"):
    return NaturalDisaster(source="USGS", external_id=external_id, type="Earthquake", title="Somewhere",
                           lat=1.0, lon=2.0, date=date, magnitude=magnitude, magnitude_label=f"M {magnitude}")


def test_save_skips_duplicates_and_updates_revisions(db_path):
    assert database.save_events([make("a"), make("b")], db_path) == 2
    assert database.save_events([make("a", magnitude=5.4)], db_path) == 0
    rows = {r["external_id"]: r for r in database.get_events(db_path)}
    assert len(rows) == 2
    assert rows["a"]["magnitude"] == 5.4
    assert database.get_updated_at(db_path) is not None


def test_get_events_newest_first_and_since(db_path):
    database.save_events([make("old", date="2025-01-01T00:00:00Z"), make("new", date="2026-11-01T00:00:00Z")], db_path)
    assert [r["external_id"] for r in database.get_events(db_path)] == ["new", "old"]
    assert [r["external_id"] for r in database.get_events(db_path, since="2026-01-01")] == ["new"]


def test_api_refresh_and_events(tmp_path):
    def fake_fetch_all():
        return [make("x", date="2099-01-01T00:00:00Z")], {"NASA EONET": "timed out"}

    app = create_app(str(tmp_path / "api.db"), fetch_all=fake_fetch_all)
    client = app.test_client()

    assert client.get("/").status_code == 200
    assert client.get("/api/events").json["updated_at"] is None
    assert client.get("/api/refresh").status_code == 405      # changing data needs POST

    result = client.post("/api/refresh").json
    assert result == {"fetched": 1, "added": 1, "errors": {"NASA EONET": "timed out"}}

    data = client.get("/api/events").json
    assert [e["external_id"] for e in data["events"]] == ["x"]
    assert data["updated_at"]
