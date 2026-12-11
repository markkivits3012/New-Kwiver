"""Downloads for the course build tools, retried: the public map and image
services (OpenStreetMap Overpass, USGS NAIP and 3DEP) time out now and then
(HTTP 502/503/504), especially for a big area. PC only."""
import time
import urllib.error
import urllib.request

TRIES = 4


def get(req, timeout=180):
    """The body of urllib request req; retries server errors and timeouts,
    waiting 20, 40, 60 s. Client errors (4xx) fail at once."""
    for attempt in range(TRIES):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
            if attempt == TRIES - 1 or (isinstance(e, urllib.error.HTTPError) and e.code < 500):
                raise
            wait = 20 * (attempt + 1)
            print(f"  {e}; trying again in {wait} s", flush=True)
            time.sleep(wait)
