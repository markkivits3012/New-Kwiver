"""Where a course's files live.

Tashua Knolls (the default) keeps the original layout at the project root.
Any other course mirrors that layout under courses/<id>/:

    courses/<id>/app/course.js, scorecard.json, aerial/, terrain3d/, flyovers/, review/keepout.png
    courses/<id>/server/terrain.json, routes.json
    courses/<id>/data/osm_map.json, terrain_check.png, routes/gpx/

The app, the review page and all shared code stay in app/ and server/; the
server swaps in only the course's own files (COURSE_FILES) for --course.

GOLFMAP_COURSES_DIR moves the courses/ folder elsewhere, so the course builder
(builder/) can run the tools/ scripts in a scratch folder, not the repo.

On the cart, courses downloaded with "Check for updates" (updates.py) live in
the state folder (<log-dir>/courses/<id>/, the only place the service can
write). use_downloads() adds that folder; a course there wins over the same
id installed by USB. Tashua Knolls is never replaced.
"""
import json
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
DEFAULT = "tashua"
COURSES = os.environ.get("GOLFMAP_COURSES_DIR") or os.path.join(ROOT, "courses")
# URL paths under app/ that belong to a course, not to the app
_dl = {"dir": None}  # downloaded courses, if use_downloads() was called
COURSE_FILES = ("course.js", "scorecard.json", "aerial/", "terrain3d/", "flyovers/", "review/keepout.png")


def use_downloads(folder):
    _dl["dir"] = os.path.abspath(folder)


def downloaded(course):
    d = _dl["dir"]
    return bool(d) and os.path.isfile(os.path.join(d, course, "app", "course.js"))


def base(course=DEFAULT):
    if course in (None, DEFAULT):
        return ROOT
    if not re.fullmatch(r"[a-z0-9_-]+", course):
        raise ValueError(f"bad course id {course!r}")
    if downloaded(course):
        return os.path.join(_dl["dir"], course)
    return os.path.join(COURSES, course)


def path(course, *parts):
    return os.path.join(base(course), *parts)


def load_course(course=DEFAULT):
    with open(path(course, "app", "course.js"), encoding="utf-8") as f:
        text = f.read()
    return json.loads(text[text.index("{"):text.rindex("}") + 1])


def ids():
    """Every installed course: tashua, then each courses/<id>/ that has a course.js."""
    found = [DEFAULT] if os.path.isfile(path(DEFAULT, "app", "course.js")) else []
    names = set()
    for d in (COURSES, _dl["dir"]):
        names.update(os.listdir(d) if d and os.path.isdir(d) else [])
    for c in sorted(names):
        if re.fullmatch(r"[a-z0-9_-]+", c) and c != DEFAULT and os.path.isfile(path(c, "app", "course.js")):
            found.append(c)
    return found


def summary(course):
    """What the course menu and course detection need: name, size and a
    lat/lon box [south, west, north, east] around the course's holes (not its
    outline: courses at one site, like Fairchild Wheeler Red and Black, share
    an outline but not their holes)."""
    c = load_course(course)
    pts = [p for h in c["holes"] for p in h["line"] + h.get("tees", [])] or c["outline"]
    lats, lons = [p[0] for p in pts], [p[1] for p in pts]
    return {"id": course, "name": c["name"], "holes": len(c["holes"]),
            "par": sum(h.get("par") or 0 for h in c["holes"]),
            "bbox": [min(lats), min(lons), max(lats), max(lons)]}


def add_arg(ap):
    ap.add_argument("--course", default=DEFAULT,
                    help=f"course id: {DEFAULT} (default, project root) or a folder in courses/")
