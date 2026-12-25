"""Recompute a historical science story, without fetching or displaying external media."""

from datetime import datetime, timezone
from importlib.resources import files
import hashlib
import json
import astronomy as ae
import numpy as np
from skyfield.api import load, load_file, wgs84

# Observer = Dallas city centre. Spherical mean radii, no limb profile.
point = (32.7767, -96.7970, 130)
event = ae.SearchLocalSolarEclipse(
    ae.Time.Make(2024, 4, 7, 0, 0, 0), ae.Observer(*point)
)
assert event.kind == ae.EclipseKind.Total
duration = (event.total_end.time.ut - event.total_begin.time.ut) * 86400
kernel = files("skyfield_data") / "data" / "de421.bsp"
planets = load_file(str(kernel))
ts = load.timescale(builtin=True)


def disks(lat, lon, height):
    # 1-second sampling around totality. Contact timing is approximate.
    times = ts.utc(2024, 4, 8, 18, 38, np.arange(600))
    here = (planets["earth"] + wgs84.latlon(lat, lon, elevation_m=height)).at(times)
    sun, moon = [here.observe(planets[name]).apparent() for name in ["sun", "moon"]]
    sep = sun.separation_from(moon).radians
    rs, rm = (
        np.arcsin(695700 / sun.distance().km),
        np.arcsin(1737.4 / moon.distance().km),
    )
    return dict(
        seconds=int((sep <= rm - rs).sum()),
        partial=bool((sep < rm + rs).any()),
        sun_moon_distance_ratio=round(
            float((sun.distance().km / moon.distance().km)[277]), 2
        ),
        altitude_deg=round(float(sun.altaz()[0].degrees[277]), 1),
    )


dallas = disks(*point)
west = disks(32.7767, -99.0, 130)
assert str(event.peak.time).startswith("2024-04-08") and 225 < duration < 240
assert abs(dallas["seconds"] - duration) < 6 and dallas["altitude_deg"] > 0
assert west["partial"] and not west["seconds"]
assert 375 < dallas["sun_moon_distance_ratio"] < 430
print(
    json.dumps(
        dict(
            story="Dallas total solar eclipse • 8 April 2024",
            location=point,
            computed_at=datetime.now(timezone.utc).isoformat(),
            peak_utc=str(event.peak.time),
            astronomy_engine_seconds=round(duration, 2),
            de421_dallas=dallas,
            de421_west_control=west,
            kernel_sha256=hashlib.sha256(kernel.read_bytes()).hexdigest(),
            diameter_ratio=round(695700 / 1737.4, 2),
            scope="Historical geometric reconstruction. No weather or footage claim. Models share astronomical inputs. Not independent human review.",
            references=[
                "https://pypi.org/project/astronomy-engine/2.1.19/",
                "https://pypi.org/project/skyfield/1.55/",
                "https://pypi.org/project/skyfield-data/7.0.0/",
                "https://ssd.jpl.nasa.gov/planets/eph_export.html",
                "https://iau-a3.gitlab.io/NSFA/NSFA_cbe.html",
            ],
        ),
        indent=2,
    )
)
