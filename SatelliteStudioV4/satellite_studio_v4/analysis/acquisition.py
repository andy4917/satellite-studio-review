"""Public catalogue discovery and explicit, non-submitting V3 acquisition plans.

ASC and DESC are separate processing stacks. Search results are raw SLC bursts,
not interferograms. Constructing a plan does not submit, charge or download.
Authentication belongs to the caller's official Earthdata/ASF browser session;
credentials are neither discovered nor persisted by this module.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from urllib.parse import urlencode, urlsplit

ASF_SEARCH = "https://api.daac.asf.alaska.edu/services/search/param"
ASF_VERTEX = "https://search.asf.alaska.edu/"
HYP3_API = "https://hyp3-api.asf.alaska.edu"
HYP3_CREDITS = "https://hyp3-docs.asf.alaska.edu/using/credits/"
CMR_GRANULES = "https://cmr.earthdata.nasa.gov/search/granules.json"
ASTER_COLLECTION = "C1711961296-LPCLOUD"
ASTER_DOI = "https://doi.org/10.5067/ASTER/ASTGTM.003"
ASTER_SEARCH = "https://search.earthdata.nasa.gov/search/granules?p=" + ASTER_COLLECTION


def bounds(values):
    """Validate W,S,E,N; antimeridian-crossing areas need separate searches."""
    if isinstance(values, str):
        values = values.split(",")
    try:
        values = tuple(float(value) for value in values)
    except (TypeError, ValueError):
        raise ValueError("AOI must be west, south, east, north in degrees.") from None
    if len(values) != 4 or not all(math.isfinite(value) for value in values):
        raise ValueError("AOI must contain four finite coordinates.")
    w, s, e, n = values
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError("AOI must be an ordered WGS84 west, south, east, north box.")
    return values


def _day(value):
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ValueError("Use an actual calendar date in YYYY-MM-DD form.") from None


def _get_json(url, params=None, session=None):
    import requests
    if session is None:
        # Public catalogue calls must not implicitly load unrelated .netrc files.
        with requests.Session() as public:
            public.trust_env = False
            response = public.get(url, params=params, timeout=(15, 60))
    else:
        response = session.get(url, params=params, timeout=(15, 60))
    response.raise_for_status()
    return response.json()


def search_sentinel1(bbox, start, end, direction="", *, polarization="VV",
                     session=None, max_results=5000):
    """Find public burst metadata. No job submission and no raw SLC download."""
    bbox = bounds(bbox)
    start, end = _day(start), _day(end)
    if start > end:
        raise ValueError("Start date is later than end date.")
    if direction not in ("", "ASCENDING", "DESCENDING"):
        raise ValueError("Direction must be ASCENDING or DESCENDING.")
    if polarization not in ("VV", "HH"):
        raise ValueError("HyP3 InSAR requires co-polarized VV or HH data.")
    if isinstance(max_results, bool) or not isinstance(max_results, int) or max_results < 1:
        raise ValueError("Catalogue result limit must be a positive integer.")
    params = dict(dataset="SLC-BURST", bbox=",".join(map(str, bbox)),
                  start=start + "T00:00:00Z", end=end + "T23:59:59Z",
                  polarization=polarization, output="geojson", maxResults=max_results)
    if direction:
        params["flightDirection"] = direction
    data = _get_json(ASF_SEARCH, params, session)
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
        raise ValueError("ASF did not return a GeoJSON FeatureCollection.")
    for feature in data["features"]:
        p = feature.get("properties", {})
        if p.get("processingLevel") != "BURST" or p.get("polarization") != polarization:
            raise ValueError("ASF returned a product outside the requested burst selection.")
        if direction and p.get("flightDirection") != direction:
            raise ValueError("ASF returned a different flight direction.")
        acquired = str(p.get("startTime", ""))[:10]
        if not start <= acquired <= end:
            raise ValueError("ASF returned an acquisition outside the requested date range.")
    return {**data, "query": params, "source": ASF_SEARCH,
            "retrieved_utc": datetime.now(timezone.utc).isoformat(),
            "possibly_truncated": len(data["features"]) >= max_results,
            "product_state": "raw_slc_burst_metadata_only"}


search_bursts = search_sentinel1


def _stack_key(feature):
    p = feature.get("properties", {})
    burst = p.get("burst") or {}
    key = (p.get("flightDirection"), p.get("pathNumber"),
           burst.get("fullBurstID"), p.get("polarization"))
    if key[0] not in ("ASCENDING", "DESCENDING") or any(value is None or value == "" for value in key[1:]):
        raise ValueError("Burst direction, relative track, full burst ID and polarization are required.")
    if p.get("processingLevel") != "BURST":
        raise ValueError("Select Sentinel-1 SLC bursts, not processed or full-scene products.")
    return key


def _acquired(feature):
    try:
        value = datetime.fromisoformat(feature["properties"]["startTime"].replace("Z", "+00:00"))
        if value.tzinfo is None:
            raise ValueError()
        return value.astimezone(timezone.utc)
    except (KeyError, AttributeError, TypeError, ValueError):
        raise ValueError("Burst acquisition time is missing or invalid.") from None


def group_burst_stacks(features):
    """Return compatible stacks; never combine relative tracks or burst frames."""
    groups = defaultdict(list)
    for feature in features:
        groups[_stack_key(feature)].append(feature)
    result = []
    for key, members in sorted(groups.items(), key=lambda item: str(item[0])):
        members.sort(key=_acquired)
        dates = [_acquired(feature).date().isoformat() for feature in members]
        duplicates = sorted(day for day in set(dates) if dates.count(day) > 1)
        result.append(dict(direction=key[0], track=key[1], full_burst_id=key[2],
                           polarization=key[3], count=len(members), first=dates[0], last=dates[-1],
                           duplicate_dates=duplicates, features=members,
                           footprint_note="Catalogue intersection does not guarantee full AOI coverage."))
    return result


def plan_pairs(features, *, neighbour_count, looks, max_temporal_days=None,
               apply_water_mask=False):
    """Make one stack's chronological next-k pair network from explicit settings.

    No baseline threshold is invented; perpendicular baselines require a separate
    ASF baseline-stack query. Gaps and disconnected dates are reported, not hidden.
    """
    groups = group_burst_stacks(features)
    if len(groups) != 1:
        raise ValueError("Choose exactly one direction, track, burst frame and polarization per plan.")
    stack = groups[0]
    if len(features) < 2:
        raise ValueError("At least two acquisitions are required for an interferogram.")
    if stack["duplicate_dates"]:
        raise ValueError("Multiple burst products share an acquisition date; choose one product per date explicitly.")
    if isinstance(neighbour_count, bool) or not isinstance(neighbour_count, int) or neighbour_count < 1:
        raise ValueError("Choose a positive integer number of forward neighbours.")
    if looks not in ("20x4", "10x2", "5x1"):
        raise ValueError("Choose supported HyP3 burst looks: 20x4, 10x2 or 5x1.")
    if max_temporal_days is not None and (not math.isfinite(float(max_temporal_days)) or float(max_temporal_days) <= 0):
        raise ValueError("Temporal limit must be positive, or left unset.")
    if not isinstance(apply_water_mask, bool):
        raise ValueError("Water masking must be selected explicitly as a boolean.")
    members = stack["features"]
    names = [f["properties"].get("sceneName") for f in members]
    if not all(isinstance(name, str) and name and name.endswith("-BURST") for name in names) or len(set(names)) != len(names):
        raise ValueError("Burst scene identifiers are missing or duplicated.")
    jobs, pairs, adjacency = [], [], {i: set() for i in range(len(members))}
    for i in range(len(members)):
        for j in range(i + 1, min(len(members), i + neighbour_count + 1)):
            days = (_acquired(members[j]).date() - _acquired(members[i]).date()).days
            if max_temporal_days is not None and days > float(max_temporal_days):
                continue
            jobs.append(dict(job_type="INSAR_ISCE_BURST", job_parameters=dict(
                granules=[names[i], names[j]], looks=looks, apply_water_mask=apply_water_mask)))
            pairs.append(dict(reference=names[i], secondary=names[j], temporal_days=days))
            adjacency[i].add(j); adjacency[j].add(i)
    remaining, components = set(adjacency), []
    while remaining:
        pending, visited = [min(remaining)], set()
        while pending:
            item = pending.pop()
            if item in visited:
                continue
            visited.add(item); pending.extend(adjacency[item] - visited)
        remaining -= visited
        components.append([names[item] for item in sorted(visited)])
    result = dict(schema_version=1, status="PLAN_ONLY_NOT_SUBMITTED", jobs=jobs, pairs=pairs,
                  stack={k: v for k, v in stack.items() if k != "features"},
                  settings=dict(neighbour_count=neighbour_count, looks=looks,
                                max_temporal_days=max_temporal_days, apply_water_mask=apply_water_mask),
                  network_components=components, connected=len(components) == 1,
                  credit_estimate=None, credit_note="Fetch current provider costs before submission.",
                  validation_note="Catalogue compatibility is not a guarantee of phase coherence or inversion success.")
    result["plan_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


def estimate_credits(plan, *, costs=None, session=None):
    """Read current official costs; does not authenticate or submit jobs."""
    if costs is None:
        costs = _get_json(HYP3_API + "/costs", session=session)
    total = 0.0
    for job in plan["jobs"]:
        try:
            definition = costs[job["job_type"]]
            value = definition.get("cost")
            if value is None:
                value = definition["cost_table"]
                for parameter in definition["cost_parameters"]:
                    selected = job["job_parameters"][parameter]
                    value = value[str(selected)]
            cost = float(value)
            if not math.isfinite(cost) or cost < 0:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise ValueError("Provider cost schema requires an unselected parameter; estimate is unavailable.") from None
        total += cost
    return dict(credits=total, jobs=len(plan["jobs"]), source=HYP3_API + "/costs",
                retrieved_utc=datetime.now(timezone.utc).isoformat(),
                plan_sha256=plan["plan_sha256"], submitted=False)


def earthdata_browser_url(bbox=None):
    if bbox is None:
        return ASTER_SEARCH
    return "https://search.earthdata.nasa.gov/search/granules?" + urlencode(
        {"p": ASTER_COLLECTION, "sb": ",".join(map(str, bounds(bbox)))})


def asf_browser_url(bbox=None):
    # Native search carries the AOI. Do not invent undocumented Vertex URL state.
    if bbox is not None:
        bounds(bbox)
    return ASF_VERTEX


def search_aster(bbox, *, session=None):
    """Official ASTGTM V003 tile metadata and protected DEM links; no download."""
    bbox = bounds(bbox)
    params = dict(collection_concept_id=ASTER_COLLECTION, bounding_box=",".join(map(str, bbox)), page_size=100)
    entries, page = [], 1
    while True:
        params["page_num"] = page
        data = _get_json(CMR_GRANULES, params, session)
        try:
            batch = data["feed"]["entry"]
        except (TypeError, KeyError):
            raise ValueError("CMR did not return a granule list.") from None
        if not isinstance(batch, list):
            raise ValueError("CMR did not return a granule list.")
        entries.extend(batch)
        if len(batch) < 100:
            break
        page += 1
        if page > 1000:
            raise ValueError("ASTER area exceeds this interactive search; choose a smaller area.")
    tiles = []
    seen = set()
    for item in entries:
        name = item.get("producer_granule_id", "")
        if not name.startswith("ASTGTMV003_") or item.get("id") in seen:
            raise ValueError("CMR returned an unexpected or repeated ASTER tile.")
        seen.add(item.get("id"))
        links = {}
        for link in item.get("links", []):
            url = link.get("href", "")
            parsed = urlsplit(url)
            if parsed.scheme != "https" or parsed.hostname != "data.lpdaac.earthdatacloud.nasa.gov":
                continue
            if parsed.path.endswith("_dem.tif"):
                links["dem"] = url
            elif parsed.path.endswith("_num.tif"):
                links["source_count"] = url
        tiles.append(dict(name=name, concept_id=item.get("id"), links=links,
                          size_mb=item.get("granule_size"), bounding_boxes=item.get("boxes", [])))
    return dict(product="ASTER GDEM V003", collection_id=ASTER_COLLECTION, tiles=tiles,
                bbox=list(bbox), horizontal_crs="EPSG:4326", vertical_datum="EGM96 orthometric height",
                units="m", posting="1 arc-second (not a native 20 m DEM)",
                time_role="Static multi-date terrain composite; not a 2025 elevation observation.",
                doi=ASTER_DOI, source=CMR_GRANULES, browser_url=earthdata_browser_url(bbox),
                retrieved_utc=datetime.now(timezone.utc).isoformat(),
                authentication="Earthdata sign-in required for protected DEM files.", downloaded=False)


def write_manifest(path, data):
    """Write caller-owned public plan/metadata; never accept authentication fields."""
    def check(value):
        if isinstance(value, dict):
            if any(str(k).lower() in {"password", "cookie", "cookies", "token", "authorization", "access_token", "refresh_token"} for k in value):
                raise ValueError("Authentication data must not be stored in an acquisition manifest.")
            for item in value.values():
                check(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                check(item)
    check(data)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return target
