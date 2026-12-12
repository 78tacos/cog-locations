#!/usr/bin/env python3
"""Rebuild the Church of God directory from churchofgod.org.

Defaults to Florida. Pass one or more USPS state codes to download those
states. The locator is paged. Pages are fetched about three seconds apart.
Street addresses are geocoded with the US Census batch geocoder. A batch
response that is not a Match/No_Match CSV is retried. If it still is not, those
addresses are left for the fallback geocoders instead of failing the run. A ZIP
that does not match falls back to that ZIP's center point and is marked
approximate. An address that is already in churches.json keeps its saved exact
coordinates.

Addresses the batch geocoder misses (and saved approximate pins) go through a
fallback chain: the address is cleaned (suite stripped, city spelling fixed,
address2 tried when address1 is a PO box or a name), then the single-address
Census geocoder, then Nominatim (1 request/second), then the ArcGIS World
Geocoder (findAddressCandidates, forStorage=false). A result is accepted only
when it is a street-level match in the same ZIP or city. An address with no
leading house number — a PO box, an ordinal street (1st Street), a route
number (US 62), or an intersection — stays approximate at that ZIP's center
when a centroid is available. Otherwise a saved pin is kept, or the record
stays unpinned.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import defaultdict
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCATOR_URL = "https://churchofgod.org/church_locator/churches.php"
CENSUS_ONELINE_URL = "https://geocoding.geo.census.gov/geocoder/geographies/onelineaddress"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
ARCGIS_URL = (
    "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates"
)
ARCGIS_STREET_TYPES = frozenset(
    {"PointAddress", "StreetAddress", "StreetAddressExt", "Subaddress", "StreetInt"}
)
CENSUS_BATCH_URL = "https://geocoding.geo.census.gov/geocoder/geographies/addressbatch"
CENSUS_BATCH_ATTEMPTS = 5
CENSUS_BATCH_BACKOFF_SECONDS = 5
CENSUS_BATCH_BACKOFF_CAP_SECONDS = 60
CENSUS_BATCH_LOG_CHARS = 300
# Stop retrying once this much time has gone into failed Census batch attempts.
CENSUS_BATCH_RETRY_BUDGET_SECONDS = 15 * 60
HELD_STATES_PATH = ROOT / "held-states.json"
HELD_STATES: list[dict[str, int | str]] = []
# The current Census vintage replaced Connecticut's eight counties with
# planning regions. The 2020 vintage still returns Fairfield, Hartford, and
# the other legacy names already stored on the Connecticut rows.
CONNECTICUT_FIPS = "09"
GEONAMES_URL = "https://download.geonames.org/export/zip/US.zip"
USER_AGENT = "cog-locations-refresh/1.0 (+https://78tacos.github.io/cog-locations/)"
REQUEST_INTERVAL_SECONDS = 3
MIN_STATEWIDE = 100
# Under this count, a never-published state with at least one church is
# published. A published state keeps its saved rows only when the fresh count
# is 0 or smaller than the saved count. The combined floor (MIN_STATEWIDE)
# still refuses a bad run. 15 matches Iowa, the smallest previously published
# state.
MIN_PER_STATE = 15
DEFAULT_STATES = ("FL",)
NATIONAL_COUNTY_PATH = Path(__file__).with_name("national_county.txt")

CONTACT_KEYS = (
    "name",
    "pastor",
    "address1",
    "address2",
    "city",
    "state",
    "zip",
    "phone",
    "website",
    "email",
)
SCHEMA_KEYS = CONTACT_KEYS + ("lat", "lng", "approx", "county", "city_group")


def _strip_county(name: str) -> str:
    """Bare county or parish name, matching the directory's existing values.

    Florida stays Hillsborough, not Hillsborough County. Louisiana stays
    Orleans, not Orleans Parish. The directory adds County or Parish itself.
    """
    return re.sub(r"\s+(?:County|Parish)$", "", (name or "").strip())


def parse_national_county(text: str) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """Parse Census national_county.txt into state and county FIPS tables.

    Names drop a trailing " County" or " Parish" so Florida stays Alachua,
    Hillsborough, Miami-Dade, St. Johns, and Louisiana stays Orleans.
    Source: https://www2.census.gov/geo/docs/reference/codes/files/national_county.txt
    """
    state_fips: dict[str, str] = {}
    counties: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 4:
            continue
        postal, sfips, cfips, name = parts[0], parts[1], parts[2], parts[3]
        if len(postal) != 2 or len(sfips) != 2 or not sfips.isdigit():
            continue
        if len(cfips) != 3 or not cfips.isdigit():
            continue
        state_fips[postal.upper()] = sfips
        counties.setdefault(sfips, {})[cfips] = _strip_county(name)
    return state_fips, counties


def load_national_counties(
    path: Path = NATIONAL_COUNTY_PATH,
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    return parse_national_county(path.read_text(encoding="utf-8"))


US_STATE_FIPS, COUNTY_FIPS_BY_STATE = load_national_counties()
FL_COUNTY_FIPS = COUNTY_FIPS_BY_STATE["12"]


def county_from_fips(state_fips: str, county_fips: str) -> str:
    state = str(state_fips or "").strip().zfill(2)
    county = str(county_fips or "").strip().zfill(3)
    return COUNTY_FIPS_BY_STATE.get(state, {}).get(county, "")


def state_fips_for(states: list[str]) -> set[str]:
    return {US_STATE_FIPS[code] for code in states}


# Historical Census filter: a Florida-only run keeps state FIPS 12 and drops the rest.
FLORIDA_STATE_FIPS = frozenset({"12"})


def normalize_state_fips(state_fips: set[str] | frozenset[str]) -> frozenset[str]:
    """Normalize an explicit state-FIPS allow-list.

    None is rejected. Callers pass the states they mean, including {"12"} for
    a Florida-only run. There is no keep-every-state default.
    """
    if state_fips is None:
        raise TypeError("allowed state FIPS set is required")
    return frozenset(str(code).strip().zfill(2) for code in state_fips)


def allowed_fips_for_church(church: dict) -> frozenset[str]:
    """Census state FIPS whose county name may be stored on this church.

    Florida addresses still accept only FIPS 12. Another state's address accepts
    that state's FIPS. An unknown state keeps the Florida filter.
    """
    code = str(church.get("state") or "").strip().upper()
    fips = US_STATE_FIPS.get(code)
    if fips:
        return frozenset({fips})
    return FLORIDA_STATE_FIPS


def census_county_name(
    state_fips: str,
    county_fips: str,
    allowed_state_fips: set[str] | frozenset[str],
) -> str:
    allowed = normalize_state_fips(allowed_state_fips)
    state = str(state_fips or "").strip().zfill(2)
    if state not in allowed:
        return ""
    return county_from_fips(state, county_fips)


_CITY_GROUPS = {
    "st petersburg": "Saint Petersburg",
    "st. petersburg": "Saint Petersburg",
    "brandenton": "Bradenton",
}

_COMMENT_RE = re.compile(r"(?is)<!--.*?-->")
_BREAK_RE = re.compile(r"(?is)<br\s*/?>")
_PARAGRAPH_RE = re.compile(r"(?is)<p\b[^>]*>(.*?)</p>")
_BOLD_RE = re.compile(r"(?is)<b\b[^>]*>(.*?)</b>")
_TAG_RE = re.compile(r"(?is)<[^>]+>")
# ZIP+4 on the locator is sometimes shorter than four digits (38025-152).
# A locator typo can also leave a four-digit ZIP (Rolling Meadows, IL, 6007).
_CITY_RE = re.compile(r"^(.*?),\s*([A-Za-z]{2}),\s*(\d{5}|\d{4})(?:-?\d{1,4})?$")
_RESULTS_RE = re.compile(
    r"Results\s+([\d,]+)\s+to\s+([\d,]+)\s+of\s+([\d,]+)",
    re.IGNORECASE,
)


def clean_text(raw: str) -> str:
    text = unescape(raw).replace("\xa0", " ")
    return " ".join(text.split())


def _blank_none(value: str) -> str:
    cleaned = " ".join(value.split())
    if cleaned.lower() == "none":
        return ""
    return cleaned


def _norm(value: str) -> str:
    return " ".join((value or "").split()).casefold()


def city_group_for(city: str) -> str:
    cleaned = " ".join(city.split())
    mapped = _CITY_GROUPS.get(cleaned.casefold())
    if mapped:
        return mapped
    return cleaned


def address_key(church: dict) -> tuple[str, str, str, str, str]:
    return (
        _norm(church.get("address1", "")),
        _norm(church.get("address2", "")),
        _norm(church.get("city", "")),
        _norm(church.get("state", "")),
        _norm(church.get("zip", ""))[:5],
    )


def order_key(church: dict) -> tuple[str, str, str, str, str]:
    return (
        _norm(church.get("name", "")),
        _norm(church.get("address1", "")),
        _norm(church.get("address2", "")),
        _norm(church.get("city", "")),
        _norm(church.get("zip", ""))[:5],
    )


def paragraphs(html: str) -> list[tuple[str, str | None]]:
    without_comments = _COMMENT_RE.sub(" ", html)
    with_breaks = _BREAK_RE.sub(" ", without_comments)
    found: list[tuple[str, str | None]] = []
    for body in _PARAGRAPH_RE.findall(with_breaks):
        bolds = [clean_text(_TAG_RE.sub(" ", bold)) for bold in _BOLD_RE.findall(body)]
        text = clean_text(_TAG_RE.sub(" ", body))
        if not text:
            continue
        bold = bolds[0] if len(bolds) == 1 else None
        found.append((text, bold))
    return found


def _is_church_name(text: str, bold: str | None) -> bool:
    return bool(bold) and text == bold


def _parse_block(
    name: str, rows: list[tuple[str, str | None]], index: int
) -> tuple[dict | None, int]:
    pastor = ""
    phone = ""
    website = ""
    email = ""
    address_lines: list[str] = []
    city = ""
    state = ""
    zip_code = ""
    saw_city = False
    while index < len(rows):
        text, bold = rows[index]
        if _is_church_name(text, bold):
            break
        lower = text.lower()
        if lower.startswith("pastor:"):
            pastor = _blank_none(text.split(":", 1)[1])
        elif lower.startswith("phone:"):
            phone = _blank_none(text.split(":", 1)[1])
        elif lower.startswith("church web site:"):
            website = _blank_none(text.split(":", 1)[1])
        elif lower.startswith("church email"):
            _, sep, value = text.partition(":")
            if sep:
                email = _blank_none(value)
        else:
            city_match = _CITY_RE.match(text)
            if city_match and not saw_city:
                city = clean_text(city_match.group(1))
                state = city_match.group(2).upper()
                zip_code = city_match.group(3)
                saw_city = True
            elif not saw_city:
                address_lines.append(text)
        index += 1
    if not zip_code and not (address_lines or pastor or phone or email or website):
        return None, index
    return (
        {
            "name": name,
            "pastor": pastor,
            "address1": address_lines[0] if address_lines else "",
            "address2": ", ".join(address_lines[1:]) if len(address_lines) > 1 else "",
            "city": city,
            "state": state,
            "zip": zip_code,
            "phone": phone,
            "website": website,
            "email": email,
        },
        index,
    )


def parse_churches(html: str) -> list[dict]:
    """Parse one locator page into contact records, without coordinates."""
    rows = paragraphs(html)
    churches: list[dict] = []
    index = 0
    while index < len(rows):
        text, bold = rows[index]
        if not _is_church_name(text, bold):
            index += 1
            continue
        church, index = _parse_block(text, rows, index + 1)
        if church:
            churches.append(church)
    return churches


def page_counts(html: str) -> tuple[int, int, int] | None:
    match = _RESULTS_RE.search(html)
    if not match:
        return None
    start, end, total = (int(part.replace(",", "")) for part in match.groups())
    return start, end, total


def has_pin(church: dict) -> bool:
    return isinstance(church.get("lat"), (int, float)) and isinstance(church.get("lng"), (int, float))


CENSUS_COORDS_URL = "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"


def census_benchmark(state_fips: set[str] | frozenset[str] | None) -> tuple[str, str]:
    """Return the Census benchmark and vintage for a state-FIPS allow-list.

    Connecticut uses the 2020 county geography. Every other state stays on the
    current vintage.
    """
    codes = {str(code).strip().zfill(2) for code in state_fips} if state_fips else set()
    if codes == {CONNECTICUT_FIPS}:
        return "Public_AR_Census2020", "Census2020_Census2020"
    return "Public_AR_Current", "Current_Current"


def county_for_point(
    lat: float,
    lng: float,
    allowed_state_fips: set[str] | frozenset[str] | None = None,
) -> str:
    """County containing a point, from the Census geographies endpoint.

    The default allow-list is Florida (FIPS 12). Pass the church's state FIPS
    to resolve a county in another requested state.
    """
    if allowed_state_fips is None:
        allowed_state_fips = FLORIDA_STATE_FIPS
    benchmark, vintage = census_benchmark(allowed_state_fips)
    params = urllib.parse.urlencode(
        {
            "x": lng,
            "y": lat,
            "benchmark": benchmark,
            "vintage": vintage,
            "layers": "Counties",
            "format": "json",
        }
    )
    data = json.loads(request_bytes(f"{CENSUS_COORDS_URL}?{params}", timeout=60))
    for county in data.get("result", {}).get("geographies", {}).get("Counties", []):
        name = census_county_name(county.get("STATE", ""), county.get("COUNTY", ""), allowed_state_fips)
        if name:
            return name
    return ""


def fill_missing_counties(churches: list[dict], lookup=county_for_point, sleep=time.sleep) -> None:
    for church in churches:
        if church.get("county") or not has_pin(church):
            continue
        try:
            church["county"] = lookup(church["lat"], church["lng"], allowed_fips_for_church(church)) or ""
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as error:
            print(f"  county lookup failed for {church['name']}: {error}", file=sys.stderr)
        sleep(1.0)


def make_record(church: dict, lat: float, lng: float, approx: bool, county: str) -> dict:
    values = {key: church[key] for key in CONTACT_KEYS}
    values.update(
        {
            "lat": lat,
            "lng": lng,
            "approx": approx,
            "county": county,
            "city_group": city_group_for(church["city"]),
        }
    )
    return {key: values[key] for key in SCHEMA_KEYS}


_PO_BOX_RE = re.compile(r"^\s*(p\.?\s*o\.?\s*box|post\s+office\s+box|box)\b", re.I)
_SUITE_RE = re.compile(r"[\s,]+(suite|ste\.?|unit|apt\.?|bldg\.?|building|#)\s*[\w-]+\s*$", re.I)


def is_po_box(text: str) -> bool:
    return bool(_PO_BOX_RE.match(text or ""))


def _looks_like_street(text: str) -> bool:
    return bool(text) and not is_po_box(text) and bool(re.search(r"\d", text))


def street_candidates(church: dict) -> list[str]:
    """Cleaned street lines worth geocoding, best first. Empty for PO-box-only.

    A line with any digit is kept, including an ordinal street or a route
    number. Callers that need a real house number use has_house_number.
    """
    found: list[str] = []
    for raw in (church.get("address1", ""), church.get("address2", "")):
        for part in re.split(r"\s*,\s*", raw or ""):
            if not _looks_like_street(part):
                continue
            for variant in (part, _SUITE_RE.sub("", part).strip()):
                if variant and variant not in found:
                    found.append(variant)
    return found


# Leading digits, then the letters glued to them (if any), then the rest.
# "21st" keeps the "21" together so the suffix can be rejected as an ordinal.
_HOUSE_NUMBER_RE = re.compile(r"\s*(\d+)([A-Za-z]*)(.*)", re.IGNORECASE)
_ORDINAL_SUFFIXES = frozenset({"st", "nd", "rd", "th"})
_BARE_INTERSECTION_RE = re.compile(r"\s*(?:and\b|&)", re.IGNORECASE)


def _line_has_house_number(text: str) -> bool:
    """True when one street line starts with a real house number.

    Accepts ``123 Main``, ``123A Main``, and a number glued to the street
    word (``1501Trent Boulevard``). Rejects ordinals (``1st``, ``21st``,
    ``4th``) and a bare intersection (``80 and Elm``, ``4 & Pine``).
    """
    match = _HOUSE_NUMBER_RE.match(text or "")
    if not match:
        return False
    letters, tail = match.group(2), match.group(3)
    if letters.lower() in _ORDINAL_SUFFIXES:
        return False
    if not letters and _BARE_INTERSECTION_RE.match(tail):
        return False
    return True


def has_house_number(church: dict) -> bool:
    """True when a street line starts with a house number, such as ``123 Main``.

    Numeric street names are not house numbers. ``1st Street``, ``4th and Pine``,
    ``80 and Elm``, and ``US 62`` stay on the ZIP-center path. A number glued
    to the street word (``1501Trent``) still counts. ``street_candidates`` is
    unchanged and still supplies geocoder query strings.
    """
    return any(_line_has_house_number(candidate) for candidate in street_candidates(church))


def clean_city(city: str) -> str:
    return city_group_for(city)


_FIPS_TO_STATE = {fips: code for code, fips in US_STATE_FIPS.items()}
_STATE_NAMES = {
    "alabama": "AL",
    "alaska": "AK",
    "american samoa": "AS",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "guam": "GU",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "northern mariana islands": "MP",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "puerto rico": "PR",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "u.s. minor outlying islands": "UM",
    "united states minor outlying islands": "UM",
    "utah": "UT",
    "vermont": "VT",
    "virgin islands": "VI",
    "u.s. virgin islands": "VI",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
}


def _state_fips_from_value(value: str) -> str:
    """Resolve a USPS code, ISO 3166-2 code (US-FL), FIPS code, or state name to 2-digit FIPS."""
    text = str(value or "").strip()
    if not text:
        return ""
    upper = text.upper()
    if upper.startswith("US-") and len(upper) == 5:
        upper = upper[3:]
    if upper in US_STATE_FIPS:
        return US_STATE_FIPS[upper]
    if text.isdigit() and len(text) <= 2:
        padded = text.zfill(2)
        if padded in _FIPS_TO_STATE:
            return padded
    code = _STATE_NAMES.get(_norm(text))
    if code:
        return US_STATE_FIPS.get(code, "")
    return ""


def _same_state(church: dict, *values: str) -> bool:
    """True when at least one non-empty state value is present and all match the church's state."""
    allowed = allowed_fips_for_church(church)
    seen = False
    for raw in values:
        text = str(raw or "").strip()
        if not text:
            continue
        fips = _state_fips_from_value(text)
        if not fips or fips not in allowed:
            return False
        seen = True
    return seen


def _valid_county_for_church(church: dict, raw_county: str) -> str:
    """Keep a geocoder county name only when it belongs to the church's own state."""
    county = _strip_county(raw_county)
    if not county:
        return ""
    for fips in allowed_fips_for_church(church):
        if county in COUNTY_FIPS_BY_STATE.get(fips, {}).values():
            return county
    return ""


# south, north, west, east — padded past state lines to match test_southeast.BOXES.
STATE_BOUNDS: dict[str, tuple[float, float, float, float]] = {
    "FL": (24.3, 31.2, -87.9, -79.7),
    "GA": (30.2, 35.2, -85.9, -80.5),
    "AL": (30.0, 35.2, -88.7, -84.7),
    "SC": (31.9, 35.4, -83.6, -78.4),
    "NC": (33.6, 36.8, -84.5, -75.3),
    "TN": (34.8, 36.8, -90.5, -81.5),
    "MS": (30.0, 35.2, -91.9, -87.9),
    "LA": (28.5, 33.4, -94.5, -88.4),
    "AR": (32.6, 36.9, -95.0, -89.2),
    "OK": (33.2, 37.4, -103.4, -94.0),
    "TX": (25.4, 37.0, -107.2, -93.0),
    "VA": (36.2, 39.8, -84.1, -74.9),
    "WV": (36.9, 40.9, -83.0, -77.4),
    "KY": (36.2, 39.4, -89.9, -81.6),
    "OH": (38.2, 42.2, -85.1, -80.3),
    "IN": (37.5, 42.0, -88.4, -84.6),
    "IL": (36.8, 42.7, -91.8, -86.8),
    "MI": (41.5, 48.5, -90.7, -82.2),
    "WI": (42.4, 47.2, -93.0, -86.7),
    "MN": (43.4, 49.5, -97.3, -89.4),
    "IA": (40.3, 43.6, -96.7, -90.0),
    "MO": (35.9, 40.7, -95.9, -89.0),
    "PA": (39.6, 42.4, -80.7, -74.5),
    "MD": (37.8, 39.9, -79.6, -74.9),
    "DE": (38.3, 40.0, -75.9, -74.8),
    "NJ": (38.8, 41.5, -75.7, -73.7),
    "NY": (40.3, 45.2, -79.9, -71.7),
    "CT": (40.8, 42.2, -73.9, -71.6),
    "RI": (41.0, 42.2, -72.0, -71.0),
    "MA": (41.1, 43.0, -73.6, -69.8),
    "VT": (42.6, 45.2, -73.6, -71.3),
    "NH": (42.6, 45.4, -72.7, -70.5),
    "ME": (42.8, 47.6, -71.2, -66.8),
    "ND": (45.8, 49.1, -104.2, -96.4),
    "SD": (42.3, 46.1, -104.2, -96.3),
    "NE": (39.8, 43.2, -104.2, -95.1),
    "KS": (36.8, 40.2, -102.2, -94.4),
    "MT": (44.2, 49.1, -116.2, -103.9),
    "WY": (40.8, 45.2, -111.2, -103.9),
    "CO": (36.8, 41.2, -109.2, -101.9),
    "ID": (41.8, 49.1, -117.4, -110.9),
    "UT": (36.8, 42.2, -114.2, -108.9),
    "AZ": (31.2, 37.2, -115.0, -108.9),
    "NM": (31.2, 37.2, -109.2, -102.9),
    "NV": (34.8, 42.2, -120.2, -113.9),
    "CA": (32.3, 42.2, -124.6, -114.0),
    "OR": (41.8, 46.4, -124.7, -116.3),
    "WA": (45.4, 49.1, -124.9, -116.8),
    "AK": (51.0, 71.6, -180.0, -129.7),
    "HI": (18.7, 22.4, -160.4, -154.6),
    "DC": (38.7, 39.1, -77.2, -76.8),
}


def in_state_bounds(state: str, lat: float, lng: float) -> bool:
    """True when (lat, lng) lies inside the state's padded bounding box."""
    box = STATE_BOUNDS.get((state or "").strip().upper())
    if box is None:
        return True
    south, north, west, east = box
    return south <= lat <= north and west <= lng <= east


def saved_pin_valid(church: dict) -> bool:
    """True when a saved record has a pin inside its own state and a valid county."""
    if not has_pin(church):
        return False
    if not in_state_bounds(church.get("state", ""), church["lat"], church["lng"]):
        return False
    county = (church.get("county") or "").strip()
    if county and not _valid_county_for_church(church, county):
        return False
    return True


def _same_place(church: dict, zip_code: str, city: str, state: str | None = None) -> bool:
    if state is not None and not _same_state(church, state):
        return False
    if zip_code and zip_code[:5] == church.get("zip", "")[:5]:
        return True
    return bool(city) and _norm(city_group_for(city)) == _norm(clean_city(church.get("city", "")))


AMBIGUOUS_METERS = 150
NEIGHBORHOOD_METERS = 1500


def _distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


class Ambiguous(Exception):
    """Several different street-level matches; the address alone cannot pick one."""

    def __init__(self, points: list[tuple[float, float, str]]):
        super().__init__(f"{len(points)} different matches")
        self.points = points


def _pick(points: list[tuple[float, float, str]]) -> tuple[float, float, str] | None:
    if not points:
        return None
    first = points[0]
    if any(_distance_m(first[:2], other[:2]) > AMBIGUOUS_METERS for other in points[1:]):
        raise Ambiguous(points)
    return first


def census_oneline(church: dict, street: str) -> tuple[float, float, str] | None:
    query = f"{street}, {clean_city(church['city'])}, {church['state']} {church['zip']}"
    allowed = allowed_fips_for_church(church)
    benchmark, vintage = census_benchmark(allowed)
    params = urllib.parse.urlencode(
        {
            "address": query,
            "benchmark": benchmark,
            "vintage": vintage,
            "format": "json",
        }
    )
    data = json.loads(request_bytes(f"{CENSUS_ONELINE_URL}?{params}", timeout=60))
    points: list[tuple[float, float, str]] = []
    for match in data.get("result", {}).get("addressMatches", []):
        parts = match.get("addressComponents", {})
        counties = match.get("geographies", {}).get("Counties", [])
        county_state = counties[0].get("STATE", "") if counties else ""
        if not _same_state(church, parts.get("state", ""), county_state):
            continue
        if not _same_place(church, parts.get("zip", ""), parts.get("city", "")):
            continue
        county = ""
        if counties:
            county = census_county_name(
                county_state,
                counties[0].get("COUNTY", ""),
                allowed,
            )
        coords = match["coordinates"]
        points.append((float(coords["y"]), float(coords["x"]), county))
    return _pick(points)


def nominatim(church: dict, street: str) -> tuple[float, float, str] | None:
    params = urllib.parse.urlencode(
        {
            "street": street,
            "city": clean_city(church["city"]),
            "state": church["state"],
            "postalcode": church["zip"],
            "country": "us",
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": 3,
        }
    )
    results = json.loads(request_bytes(f"{NOMINATIM_URL}?{params}", timeout=60))
    points: list[tuple[float, float, str]] = []
    for item in results:
        address = item.get("address", {})
        if not address.get("house_number"):
            continue
        if not _same_state(
            church,
            address.get("ISO3166-2-lvl4", ""),
            address.get("state_code", ""),
            address.get("state", ""),
        ):
            continue
        city = address.get("city") or address.get("town") or address.get("village") or address.get("hamlet") or ""
        if not _same_place(church, address.get("postcode", ""), city):
            continue
        county = _valid_county_for_church(church, address.get("county", ""))
        points.append((float(item["lat"]), float(item["lon"]), county))
    return _pick(points)


def arcgis(church: dict, street: str) -> tuple[float, float, str] | None:
    params = urllib.parse.urlencode(
        {
            "address": street,
            "city": clean_city(church["city"]),
            "region": church["state"],
            "postal": church["zip"],
            "countryCode": "USA",
            "outFields": "Addr_type,Postal,City,Region,RegionAbbr,Subregion",
            "forStorage": "false",
            "maxLocations": 3,
            "f": "json",
        }
    )
    data = json.loads(request_bytes(f"{ARCGIS_URL}?{params}", timeout=60))
    points: list[tuple[float, float, str]] = []
    best = None
    for item in data.get("candidates", []):
        attrs = item.get("attributes", {})
        if attrs.get("Addr_type") not in ARCGIS_STREET_TYPES or item.get("score", 0) < 90:
            continue
        if not _same_state(church, attrs.get("RegionAbbr", ""), attrs.get("Region", "")):
            continue
        if not _same_place(church, attrs.get("Postal", ""), attrs.get("City", "")):
            continue
        if best is None:
            best = item.get("score", 0)
        if item.get("score", 0) < best - 3:
            continue
        loc = item["location"]
        county = _valid_county_for_church(church, attrs.get("Subregion", ""))
        points.append((float(loc["y"]), float(loc["x"]), county))
    return _pick(points)


GEOCODER_CHAIN = (("census", census_oneline, 1.0), ("nominatim", nominatim, 1.1), ("arcgis", arcgis, 1.0))


def fallback_geocode(church: dict, sleep=time.sleep) -> tuple[float, float, str, str, bool] | None:
    """Try harder on one address. Returns (lat, lng, county, source, approx) or None.

    A geocoder that finds several different street matches (for example
    204 2nd St NW, NE and SE) is not trusted; the next one is tried. If every
    geocoder is ambiguous and the candidates all sit within about 1.5 km, the
    pin goes at their middle and stays marked approximate.
    """
    ambiguous: list[tuple[float, float, str]] = []
    for street in street_candidates(church):
        for source, geocoder, pause in GEOCODER_CHAIN:
            try:
                hit = geocoder(church, street)
            except Ambiguous as error:
                print(f"  {source}: ambiguous for {church['name']} ({error})", file=sys.stderr)
                ambiguous.extend(error.points)
                hit = None
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as error:
                print(f"  {source} failed for {church['name']}: {error}", file=sys.stderr)
                hit = None
            sleep(pause)
            if hit is not None:
                lat, lng, county = hit
                return lat, lng, _fallback_county(church, lat, lng, county), source, False
    if ambiguous:
        spread = max(_distance_m(a[:2], b[:2]) for a in ambiguous for b in ambiguous)
        if spread <= NEIGHBORHOOD_METERS:
            lat = sum(point[0] for point in ambiguous) / len(ambiguous)
            lng = sum(point[1] for point in ambiguous) / len(ambiguous)
            county = next((point[2] for point in ambiguous if point[2]), "")
            return lat, lng, _fallback_county(church, lat, lng, county), "ambiguous-street", True
    return None


def _fallback_county(church: dict, lat: float, lng: float, county: str) -> str:
    """Keep a fallback pin, but take Connecticut's county from the 2020 vintage.

    Nominatim and ArcGIS can name a Connecticut planning region. county_for_point
    already asks Census for the legacy county.
    """
    if allowed_fips_for_church(church) != frozenset({CONNECTICUT_FIPS}):
        return county
    try:
        return county_for_point(lat, lng, allowed_fips_for_church(church)) or ""
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as error:
        print(f"  county lookup failed for {church['name']}: {error}", file=sys.stderr)
        return ""


def resolve_locations(
    churches: list[dict],
    existing: list[dict],
    census_by_key: dict[tuple[str, str, str, str, str], tuple],
    centroids: dict[str, tuple[float, float]],
) -> list[dict]:
    """Place each church on an exact pin, a ZIP center, or a saved pin.

    A line with a leading house number uses a Census or fallback match from
    this run, then a saved pin. A PO box, ordinal street, route number, or
    intersection has no leading house number. That record is approximate at
    the ZIP center when this run has a centroid. With no centroid, a saved
    pin is kept. With neither, the church stays in the directory unpinned.
    """
    cache: dict[tuple[str, str, str, str, str], dict] = {}
    for old in existing:
        if saved_pin_valid(old):
            cache.setdefault(address_key(old), old)
    resolved: list[dict] = []
    for church in churches:
        key = address_key(church)
        # No leading house number (PO box, "1st Street", "US 62", or an
        # intersection). A Census or StreetInt hit on that text is not a
        # rooftop. Use the ZIP center when this run has one; otherwise keep
        # the saved pin.
        numbered = has_house_number(church)
        old = cache.get(key)
        center = centroids.get(church["zip"])
        if center is not None and not in_state_bounds(church.get("state", ""), center[0], center[1]):
            center = None
        if old is not None and not numbered and center is not None:
            old = None
        if old is not None and numbered and old.get("approx") and key in census_by_key:
            old = None
        if old is not None:
            resolved.append(
                make_record(
                    church,
                    old["lat"],
                    old["lng"],
                    bool(old.get("approx")),
                    old.get("county") or "",
                )
            )
            continue
        hit = census_by_key.get(key) if numbered else None
        if hit is not None:
            lat, lng, county = hit[:3]
            approx = bool(hit[3]) if len(hit) > 3 else False
            if in_state_bounds(church.get("state", ""), lat, lng):
                resolved.append(make_record(church, lat, lng, approx, county))
                continue
        if center is None:
            # Still listed in the directory, just without a map pin.
            resolved.append(make_record(church, None, None, False, ""))
            continue
        lat, lng = center
        resolved.append(make_record(church, lat, lng, True, ""))
    return resolved


def order_churches(churches: list[dict], existing: list[dict]) -> list[dict]:
    """Keep churches that are already listed in their current order.

    Churches the locator added are appended, sorted by name and address.
    """
    buckets: dict[tuple[str, str, str, str, str], list[dict]] = defaultdict(list)
    for church in churches:
        buckets[order_key(church)].append(church)
    ordered: list[dict] = []
    used: dict[tuple[str, str, str, str, str], int] = defaultdict(int)
    for old in existing:
        key = order_key(old)
        index = used[key]
        group = buckets.get(key, [])
        if index < len(group):
            ordered.append(group[index])
            used[key] = index + 1
    extras: list[dict] = []
    for key, group in buckets.items():
        extras.extend(group[used[key] :])
    extras.sort(key=order_key)
    return ordered + extras


def render_json(churches: list[dict]) -> str:
    return json.dumps(churches, indent=1)


def render_js(churches: list[dict]) -> str:
    return "const CHURCHES=" + json.dumps(churches) + ";"


def parse_census_batch(
    text: str,
    state_fips: set[str] | frozenset[str],
) -> dict[str, tuple[float, float, str]]:
    """Map a Census batch id to (lat, lng, county).

    state_fips is required. A Florida-only run passes {"12"} and drops every
    other state. There is no default that keeps matches from all states.

    Columns, when a row matches, are: id, input address, status, match type,
    matched address, lon,lat, tiger line id, side, state FIPS, county FIPS.
    """
    if not census_batch_is_csv(text):
        raise RuntimeError("Census geocoder returned an unexpected response")
    allowed = normalize_state_fips(state_fips)
    hits: dict[str, tuple[float, float, str]] = {}
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    for row in reader:
        if len(row) < 10 or row[2].strip() != "Match":
            continue
        row_state = row[8].strip().zfill(2)
        if row_state not in allowed:
            continue
        lon_text, lat_text = row[5].split(",")
        county = county_from_fips(row_state, row[9])
        hits[row[0].strip()] = (float(lat_text), float(lon_text), county)
    return hits


def census_csv(churches: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for index, church in enumerate(churches, start=1):
        street = church["address1"]
        if church["address2"]:
            street = f"{street} {church['address2']}"
        writer.writerow([index, street, church["city"], church["state"], church["zip"]])
    return buffer.getvalue().encode("utf-8")


def parse_gazetteer(text: str) -> dict[str, tuple[float, float]]:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return {}
    delimiter = "|" if "|" in lines[0] else "\t"
    columns = [column.strip() for column in lines[0].split(delimiter)]
    id_index = columns.index("GEOID")
    lat_index = columns.index("INTPTLAT")
    lng_index = columns.index("INTPTLONG")
    needed = max(id_index, lat_index, lng_index)
    centroids: dict[str, tuple[float, float]] = {}
    for line in lines[1:]:
        parts = [part.strip() for part in line.split(delimiter)]
        if len(parts) <= needed:
            continue
        zip_code = parts[id_index]
        if not (len(zip_code) == 5 and zip_code.isdigit()):
            tail = zip_code[-5:]
            zip_code = tail if len(tail) == 5 and tail.isdigit() else ""
        if not zip_code:
            continue
        centroids[zip_code] = (float(parts[lat_index]), float(parts[lng_index]))
    return centroids


def parse_gazetteer_zip(blob: bytes) -> dict[str, tuple[float, float]]:
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        name = next(item for item in archive.namelist() if item.lower().endswith(".txt"))
        text = archive.read(name).decode("utf-8", "replace")
    return parse_gazetteer(text)


def parse_geonames(text: str) -> dict[str, tuple[float, float]]:
    centroids: dict[str, tuple[float, float]] = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 11:
            continue
        postal = parts[1].strip()
        if len(postal) != 5 or not postal.isdigit() or postal in centroids:
            continue
        try:
            centroids[postal] = (float(parts[9]), float(parts[10]))
        except ValueError:
            continue
    return centroids


def parse_geonames_zip(blob: bytes) -> dict[str, tuple[float, float]]:
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        name = next(
            item
            for item in archive.namelist()
            if item.lower().endswith(".txt") and "readme" not in item.lower()
        )
        text = archive.read(name).decode("utf-8", "replace")
    return parse_geonames(text)


def census_batch_is_csv(text: str) -> bool:
    """True when a Census batch body looks like Match/No_Match rows."""
    return "Match" in text or "No_Match" in text


def census_batch_backoff(retry_index: int) -> int:
    """Seconds to wait after a failed batch attempt. retry_index starts at 0."""
    delay = CENSUS_BATCH_BACKOFF_SECONDS * (2**retry_index)
    return min(delay, CENSUS_BATCH_BACKOFF_CAP_SECONDS)


class CensusBatchBudget:
    """Stop Census batch calls after one exhausted chunk or about 15 minutes of retries."""

    def __init__(self, limit: float = CENSUS_BATCH_RETRY_BUDGET_SECONDS):
        self.limit = limit
        self.spent = 0.0
        self.stopped = False
        self.reason = ""

    def open_for_batch(self) -> bool:
        return not self.stopped and self.spent < self.limit

    def charge(self, seconds: float) -> None:
        if seconds > 0:
            self.spent += seconds
        if self.spent >= self.limit:
            self.trip("budget")

    def trip(self, reason: str) -> None:
        self.stopped = True
        if not self.reason:
            self.reason = reason


def _open_request(
    url: str,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 60,
) -> tuple[int, str, bytes]:
    """GET or POST, retrying HTTP and network errors. Returns status, type, body."""
    extra = {"User-Agent": USER_AGENT}
    if headers:
        extra.update(headers)
    last_error: Exception | None = None
    for attempt in range(4):
        try:
            request = urllib.request.Request(url, data=data, headers=extra)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", None)
                if status is None:
                    status = response.getcode()
                status = int(status)
                content_type = response.headers.get("Content-Type", "") or ""
                return status, content_type, response.read()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise
            last_error = error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last_error = error
        if attempt < 3:
            time.sleep(2**attempt)
    if last_error is None:
        raise RuntimeError(f"Request failed for {url}")
    raise last_error


def request_bytes(
    url: str,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 60,
) -> bytes:
    _status, _content_type, body = _open_request(url, data=data, headers=headers, timeout=timeout)
    return body


def decode_html(raw: bytes) -> str:
    head = raw[:1000].decode("ascii", "ignore")
    match = re.search(r"charset=([\w-]+)", head, re.IGNORECASE)
    encoding = match.group(1) if match else "iso-8859-1"
    return raw.decode(encoding, "replace")


def locator_page_url(state: str, offset: int) -> str:
    query = urllib.parse.urlencode(
        {
            "state": state,
            "int_cur_position": offset,
            "mode": "citystate_search",
            "searchtext": "",
        }
    )
    return f"{LOCATOR_URL}?{query}"


def backfill_blank_state(churches: list[dict], state: str) -> list[dict]:
    """Tag a stateless row with the state this locator request asked for.

    A city line that misses _CITY_RE leaves state empty. The row would then
    miss that state's count, and dedupe would keep it beside the saved copy.
    """
    code = state.strip().upper()
    filled = 0
    for church in churches:
        if _state_code(church):
            continue
        church["state"] = code
        filled += 1
    if filled:
        print(
            f"Backfilled {filled} blank-state {code} rows",
            file=sys.stderr,
            flush=True,
        )
    return churches


def fetch_churches(delay: float, state: str = "FL") -> list[dict]:
    offset = 0
    churches: list[dict] = []
    seen_offsets: set[int] = set()
    for _ in range(200):
        if offset in seen_offsets:
            break
        seen_offsets.add(offset)
        url = locator_page_url(state, offset)
        print(f"Fetching offset {offset}", flush=True)
        html = decode_html(request_bytes(url, timeout=60))
        churches.extend(parse_churches(html))
        counts = page_counts(html)
        if counts is None:
            raise RuntimeError("Locator page did not include a result count")
        start, end, total = counts
        print(f"  results {start}–{end} of {total}", flush=True)
        if end >= total:
            return backfill_blank_state(churches, state)
        offset = end
        time.sleep(delay)
    raise RuntimeError("Stopped after too many locator pages")


def fetch_states(delay: float, states: list[str], sleep=time.sleep) -> list[dict]:
    """Download each requested state with the same paging and pause as today."""
    churches: list[dict] = []
    for index, state in enumerate(states):
        if index:
            sleep(delay)
        if len(states) > 1:
            print(f"Fetching {state}", flush=True)
        churches.extend(fetch_churches(delay, state))
    return churches


def dedupe(churches: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    unique: list[dict] = []
    for church in churches:
        key = (_norm(church["name"]),) + address_key(church)
        if key in seen:
            continue
        seen.add(key)
        unique.append(church)
    return unique


def _post_census(
    churches: list[dict],
    benchmark: str = "Public_AR_Current",
    vintage: str = "Current_Current",
) -> str:
    boundary = "----tampaChurchesBoundary7f3a"
    payload = census_csv(churches)
    body = b"".join(
        [
            (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="benchmark"\r\n\r\n'
                f"{benchmark}\r\n"
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="vintage"\r\n\r\n'
                f"{vintage}\r\n"
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="addressFile"; filename="addresses.csv"\r\n'
                "Content-Type: text/csv\r\n\r\n"
            ).encode(),
            payload,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    _post_census.last_status = "unknown"
    _post_census.last_content_type = ""
    status, content_type, raw = _open_request(
        CENSUS_BATCH_URL,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=180,
    )
    _post_census.last_status = status
    _post_census.last_content_type = content_type
    return raw.decode("utf-8", "replace")


def _census_batch_text(
    churches: list[dict],
    benchmark: str,
    vintage: str,
    sleep,
    budget: CensusBatchBudget,
) -> str | None:
    """POST one batch, retrying a non-CSV body. None means this chunk was given up."""
    for attempt in range(CENSUS_BATCH_ATTEMPTS):
        if not budget.open_for_batch():
            return None
        started = time.monotonic()
        try:
            text = _post_census(churches, benchmark, vintage)
        except (urllib.error.URLError, TimeoutError, OSError):
            budget.charge(time.monotonic() - started)
            raise
        elapsed = time.monotonic() - started
        if census_batch_is_csv(text):
            if attempt:
                budget.charge(elapsed)
            return text
        budget.charge(elapsed)
        status = getattr(_post_census, "last_status", "unknown")
        content_type = getattr(_post_census, "last_content_type", "") or "unknown"
        snippet = " ".join(text[:CENSUS_BATCH_LOG_CHARS].split())
        print(
            f"Census batch unexpected body (attempt {attempt + 1}/{CENSUS_BATCH_ATTEMPTS}) "
            f"HTTP {status} content-type={content_type}: {snippet}",
            file=sys.stderr,
            flush=True,
        )
        if not budget.open_for_batch():
            budget.trip("budget")
            return None
        if attempt + 1 == CENSUS_BATCH_ATTEMPTS:
            budget.trip("exhausted")
            return None
        delay = census_batch_backoff(attempt)
        if budget.spent + delay >= budget.limit:
            budget.trip("budget")
            return None
        sleep(delay)
        budget.charge(delay)
    budget.trip("exhausted")
    return None


def geocode_addresses(
    churches: list[dict],
    state_fips: set[str] | frozenset[str],
    sleep=time.sleep,
) -> dict[tuple[str, str, str, str, str], tuple[float, float, str]]:
    """Batch-geocode addresses, keeping a hit only for the church's own state.

    state_fips is the set of states this run requested. A church still accepts
    a match only when that match is in allowed_fips_for_church(church). On
    FL GA, a Florida address that Census places in Georgia is dropped, the
    same as an FL-only run. Churches are geocoded per state so the batch
    filter is never the union of every requested state.

    A non-CSV batch body is retried. If one chunk uses up those retries, or
    the retries have already taken about 15 minutes, later chunks skip the
    Census batch. Missed chunks are left out of the hits. The caller then runs
    fallback_geocode, and resolve_locations still applies saved pins and ZIP
    centroids.
    """
    requested = normalize_state_fips(state_fips)
    unique: list[dict] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for church in churches:
        key = address_key(church)
        if key in seen:
            continue
        seen.add(key)
        unique.append(church)
    groups: dict[frozenset[str], list[dict]] = defaultdict(list)
    for church in unique:
        own = allowed_fips_for_church(church) & requested
        if own:
            groups[own].append(church)
    hits: dict[tuple[str, str, str, str, str], tuple[float, float, str]] = {}
    budget = CensusBatchBudget()
    chunk_size = 5000
    for group_index, (own, group) in enumerate(groups.items()):
        if group_index:
            sleep(REQUEST_INTERVAL_SECONDS)
        for start in range(0, len(group), chunk_size):
            if start:
                sleep(REQUEST_INTERVAL_SECONDS)
            chunk = group[start : start + chunk_size]
            if not budget.open_for_batch():
                print(
                    f"Census batch skipped for {len(chunk)} addresses ({budget.reason}); "
                    "leaving them for the fallback geocoders",
                    file=sys.stderr,
                    flush=True,
                )
                continue
            benchmark, vintage = census_benchmark(own)
            try:
                text = _census_batch_text(chunk, benchmark, vintage, sleep, budget)
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                print(
                    f"Census batch request failed ({error}); "
                    f"leaving {len(chunk)} addresses for the fallback geocoders",
                    file=sys.stderr,
                    flush=True,
                )
                continue
            if text is None:
                if budget.reason == "budget":
                    print(
                        "Census batch retry budget reached; "
                        f"leaving {len(chunk)} addresses for the fallback geocoders",
                        file=sys.stderr,
                        flush=True,
                    )
                else:
                    print(
                        f"Census batch still unexpected after {CENSUS_BATCH_ATTEMPTS} attempts; "
                        f"leaving {len(chunk)} addresses for the fallback geocoders",
                        file=sys.stderr,
                        flush=True,
                    )
                continue
            parsed = parse_census_batch(text, own)
            for index, church in enumerate(chunk, start=1):
                hit = parsed.get(str(index))
                if hit is not None:
                    hits[address_key(church)] = hit
    return hits


def gazetteer_urls() -> list[str]:
    year = time.gmtime().tm_year
    return [
        "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
        f"{candidate}_Gazetteer/{candidate}_Gaz_zcta_national.zip"
        for candidate in range(year, 2023, -1)
    ]


def load_zcta_centroids() -> dict[str, tuple[float, float]]:
    errors: list[str] = []
    for url in gazetteer_urls():
        try:
            blob = request_bytes(url, timeout=120)
        except urllib.error.HTTPError as error:
            errors.append(f"{url} ({error.code})")
            continue
        except urllib.error.URLError as error:
            errors.append(f"{url} ({error.reason})")
            continue
        centroids = parse_gazetteer_zip(blob)
        if centroids:
            print(f"Loaded {len(centroids)} ZIP centers from the Census gazetteer", flush=True)
            return centroids
    detail = "; ".join(errors) or "no gazetteer responded"
    raise RuntimeError(f"Could not download a Census ZIP gazetteer: {detail}")


def load_postal_centroids(needed: set[str]) -> dict[str, tuple[float, float]]:
    centroids = load_zcta_centroids()
    missing = sorted(zip_code for zip_code in needed if zip_code not in centroids)
    if not missing:
        return centroids
    try:
        extra = parse_geonames_zip(request_bytes(GEONAMES_URL, timeout=120))
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        print(
            f"GeoNames ZIP centers unavailable ({error}). {len(missing)} ZIPs have no center.",
            file=sys.stderr,
        )
        return centroids
    filled = 0
    for zip_code in missing:
        center = extra.get(zip_code)
        if center is None:
            continue
        centroids[zip_code] = center
        filled += 1
    print(f"Filled {filled} of {len(missing)} non-ZCTA ZIPs from GeoNames", flush=True)
    return centroids


def load_existing(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise SystemExit("churches.json is not a list")
    return data


def atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def write_outputs(json_path: Path, js_path: Path, churches: list[dict]) -> None:
    atomic_write(json_path, render_json(churches))
    atomic_write(js_path, render_js(churches))


def region_label(states: list[str]) -> str:
    if list(states) == ["FL"]:
        return "Florida"
    if len(states) == 1:
        return states[0]
    return f"{', '.join(states[:-1])} and {states[-1]}"


def min_expected_count(states: list[str]) -> int:
    """Combined floor for the whole download.

    The floor is 100 churches total for whatever states were requested. It does
    not grow with how many states were requested. FL alone still requires 100.
    """
    return MIN_STATEWIDE


def _state_code(church: dict) -> str:
    return str(church.get("state") or "").strip().upper()


def keep_published_rows(states: list[str], churches: list[dict], existing: list[dict]) -> list[dict]:
    """Keep saved rows only when a short scrape is empty or smaller than the saved set.

    A state at or above MIN_PER_STATE keeps the fresh rows. Under that count:

    - No saved rows and at least one fresh row: publish the fresh rows.
    - No saved rows and a fresh count of 0: log it and contribute nothing.
    - Saved rows, and the fresh count is 0 or lower than the saved count: keep
      the saved rows. The log names the state, the fresh count, and the kept count.
    - Saved rows, and the fresh count is at least 1 and at least the saved count:
      publish the fresh rows.

    There is no ratio check. A shorter non-empty scrape does not replace a
    larger published set, and a longer one does.
    """
    fresh_counts: dict[str, int] = defaultdict(int)
    for church in churches:
        code = _state_code(church)
        if code:
            fresh_counts[code] += 1
    saved: dict[str, list[dict]] = defaultdict(list)
    for church in existing:
        code = _state_code(church)
        if code:
            saved[code].append(church)
    hold: list[str] = []
    held_rows = []
    for state in states:
        fresh_count = fresh_counts.get(state, 0)
        if fresh_count >= MIN_PER_STATE:
            continue
        prior = saved.get(state, [])
        if prior:
            if fresh_count < len(prior):
                hold.append(state)
                held_rows.append({"state": state, "saved": len(prior), "fresh": fresh_count})
            continue
        if fresh_count == 0:
            hold.append(state)
    # Replaced on every call so a later scrape that holds nothing does not
    # keep the previous report.
    global HELD_STATES
    HELD_STATES = held_rows
    if not hold:
        return churches
    for state in hold:
        prior = saved.get(state, [])
        print(
            f"Keeping published {state} rows: fresh {fresh_counts.get(state, 0)}, kept {len(prior)}",
            file=sys.stderr,
            flush=True,
        )
    held = set(hold)
    kept = [church for church in churches if _state_code(church) not in held]
    for state in hold:
        kept.extend(saved.get(state, []))
    return kept


def require_complete_download(states: list[str], churches: list[dict]) -> None:
    """Stop before any directory write when the combined download is under the floor.

    The blocking check is the combined total (MIN_STATEWIDE). A short state is
    handled by keep_published_rows before this runs.
    """
    if len(churches) < min_expected_count(states):
        raise SystemExit(
            f"Parsed only {len(churches)} churches; leaving the directory files unchanged"
        )


def parse_states(argv: list[str] | None = None) -> list[str]:
    parser = argparse.ArgumentParser(
        prog="scripts/refresh.py",
        description="Rebuild the Church of God directory from churchofgod.org. Defaults to Florida.",
    )
    parser.add_argument(
        "states",
        nargs="*",
        default=list(DEFAULT_STATES),
        metavar="STATE",
        help="USPS state codes to download (default: FL)",
    )
    args = parser.parse_args(argv)
    states: list[str] = []
    seen: set[str] = set()
    for raw in args.states:
        code = raw.strip().upper()
        if code not in US_STATE_FIPS:
            parser.error(f"unknown US state code: {raw}")
        if code not in seen:
            seen.add(code)
            states.append(code)
    return states or list(DEFAULT_STATES)


def main(argv: list[str] | None = None) -> None:
    states = parse_states(argv)
    label = region_label(states)
    json_path = ROOT / "churches.json"
    js_path = ROOT / "churches.js"
    existing = load_existing(json_path)
    print(f"Downloading {label} churches from churchofgod.org", flush=True)
    parsed = dedupe(fetch_states(REQUEST_INTERVAL_SECONDS, states))
    print(f"Parsed {len(parsed)} {label} churches", flush=True)
    parsed = keep_published_rows(states, parsed, existing)
    if HELD_STATES:
        HELD_STATES_PATH.write_text(json.dumps(HELD_STATES), encoding="utf-8")
    elif HELD_STATES_PATH.exists():
        HELD_STATES_PATH.unlink()
    require_complete_download(states, parsed)

    cached = {
        address_key(church)
        for church in existing
        if saved_pin_valid(church) and not church.get("approx") and has_house_number(church)
    }
    needs_geocode = [
        church
        for church in parsed
        if has_house_number(church) and address_key(church) not in cached
    ]
    print(
        f"Geocoding {len({address_key(church) for church in needs_geocode})} new or changed addresses; "
        f"reusing saved locations for the rest",
        flush=True,
    )
    allowed_fips = state_fips_for(states)
    census_hits = geocode_addresses(needs_geocode, allowed_fips) if needs_geocode else {}
    retried: set[tuple[str, str, str, str, str]] = set()
    for church in needs_geocode:
        key = address_key(church)
        if key in census_hits or key in retried:
            continue
        retried.add(key)
        hit = fallback_geocode(church)
        if hit is not None:
            lat, lng, county, source, approx = hit
            census_hits[key] = (lat, lng, county, approx)
            print(f"  {source} placed {church['name']} ({church['city']})", flush=True)
    for church in parsed:
        if not has_house_number(church):
            census_hits.pop(address_key(church), None)
    unresolved: set[str] = set()
    for church in parsed:
        zip_code = church.get("zip")
        if not zip_code:
            continue
        key = address_key(church)
        # Numberless lines always prefer a ZIP center over a saved rooftop pin.
        # Numbered misses need a center only when this run did not place them.
        if not has_house_number(church) or (key not in census_hits and key not in cached):
            unresolved.add(zip_code)
    centroids = load_postal_centroids(unresolved) if unresolved else {}
    located = resolve_locations(parsed, existing, census_hits, centroids)
    fill_missing_counties(located)
    # Every record is kept; the county field is informational.
    selected = order_churches(located, existing)
    unlocated = [church for church in selected if not has_pin(church)]
    approx = sum(1 for church in selected if church["approx"])
    print(
        f"Keeping {len(selected)} {label} churches ({approx} approximate, "
        f"{len(unlocated)} without a map pin)",
        flush=True,
    )
    for church in unlocated[:15]:
        print(f"  no location: {church['name']} ({church['city']} {church['zip']})", flush=True)
    if not selected:
        raise SystemExit("Refusing to write an empty directory")
    write_outputs(json_path, js_path, selected)
    print(f"Wrote {json_path.name} and {js_path.name}", flush=True)


if __name__ == "__main__":
    main()
