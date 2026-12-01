from dataclasses import dataclass, asdict

TYPES = ("Earthquake", "Tsunami", "Volcano", "Wildfire")


@dataclass
class NaturalDisaster:
    """One event, normalised so every source looks the same to the rest of the app."""

    source: str            # "USGS", "NOAA" or "NASA EONET"
    external_id: str       # id from the source, used to avoid duplicates
    type: str              # one of TYPES
    title: str
    lat: float
    lon: float
    date: str              # ISO 8601 in UTC, e.g. "2026-03-08T14:02:00Z" (sorts correctly as text)
    magnitude: float | None = None
    magnitude_label: str = ""   # human readable, e.g. "M 6.3", "VEI 2", "Wave 1.2 m"
    severity: float = 0.2       # 0..1, comparable across types; drives marker size
    deaths: int | None = None
    url: str = ""

    def to_dict(self) -> dict:
        return asdict(self)
