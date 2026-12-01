# 🌍 Natural Disaster Tracker

A web app that collects earthquakes, tsunamis, volcanic eruptions and wildfires from the past year from **USGS**, **NOAA** and **NASA**, stores them in a local SQLite database, and shows them on an interactive 3D globe.

![Python](https://img.shields.io/badge/Python-3.10+-blue?style=flat-square)
![Flask](https://img.shields.io/badge/Flask-3.x-lightgrey?style=flat-square)
![MapLibre](https://img.shields.io/badge/Map-MapLibre%20GL-2a6?style=flat-square)
![SQLite](https://img.shields.io/badge/Database-SQLite-orange?style=flat-square)

![Natural Disaster Tracker: a globe with the past year's earthquakes, tsunamis and wildfires, next to a panel with filters, a weekly chart and the event list](docs/screenshot.png)

---

## What it does

- Fetches events from three public APIs in parallel and saves them to SQLite without duplicates
- Shows them on a globe you can spin and zoom, coloured by type and sized by how severe they were
- Filters by type, time range (7 days to a year) and place name, with no page reloads
- Lists events newest first or strongest first; clicking one flies the map to it and opens its details
- A small chart shows how many events happened each week
- On load, the past year plays forward so events appear in the order they happened

---

## Data sources

| Source | Data |
|---|---|
| [USGS Earthquake Catalog](https://earthquake.usgs.gov/fdsnws/event/1/) | Earthquakes of magnitude 5.0 and above, past 365 days |
| [NOAA NCEI Hazard Service](https://www.ngdc.noaa.gov/hazel/) | Tsunamis and volcanic eruptions, this year and last |
| [NASA EONET v3](https://eonet.gsfc.nasa.gov/docs/v3) | Wildfires active in the past 180 days (prescribed burns excluded) |

---

## Project structure

```
project/
├── app.py                    # Flask app: page + JSON API
├── modules/
│   ├── natural_disaster.py   # NaturalDisaster dataclass (one shape for every source)
│   ├── sources.py            # fetching + converting USGS, NOAA and NASA data
│   └── database.py           # SQLite schema, saving, reading
├── templates/index.html      # page layout
├── static/
│   ├── app.js                # map, filters, chart, list, updating
│   └── style.css             # styles
├── tests/test_app.py         # offline tests (no network needed)
├── docs/screenshot.png       # image used in this README
├── instance/disasters.db     # created automatically, not in git
├── requirements.txt
└── requirements-dev.txt
```

---

## Getting started

```bash
git clone https://github.com/Seaniok/Natural-Disasters-Web-App.git
cd Natural-Disasters-Web-App
python3 -m venv .venv               # needs Python 3.10 or newer
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5001. (The app uses port 5001 because on macOS the AirPlay Receiver already takes 5000; set `PORT` to change it.) On the first run the app downloads data by itself (about 30 seconds, NASA is slow). After that, select **Update data** whenever you want fresh events.

### Tests

```bash
pip install -r requirements-dev.txt
pytest
```

---

## How it works

1. `POST /api/refresh` calls `sources.fetch_all()`, which queries USGS, NOAA and NASA at the same time (with timeouts).
2. Each `parse_*` function turns the raw JSON into `NaturalDisaster` objects with:
   - an ISO date (`2026-03-08T14:02:00Z`) so events from every source sort correctly
   - a readable strength (`M 6.3`, `VEI 2`, `Wave 1.2 m`, `5,287 ha burned`)
   - a `severity` from 0 to 1 that makes different event types comparable on the map; events with deaths are never shown as minor
3. `database.save_events()` inserts new events and updates existing ones (matched by source + id), and returns how many were new.
4. `GET /api/events` returns the past year as JSON. All filtering happens in the browser, so it's instant.
5. If one source fails, the others still update and the page says which one didn't respond.
