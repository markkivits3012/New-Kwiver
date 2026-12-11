"""Read a golf scorecard from photos with Claude (Anthropic API), for the
course admin site's Scorecard tab.

Needs, on the PC only: the Anthropic SDK (python -m pip install anthropic) and
an API key in the ANTHROPIC_API_KEY environment variable. Without them the
site works as before and says what's missing. Each read sends the photos to
Anthropic and is billed to that key's account.

The result only fills the scorecard grid on the page; a person checks it
against the photo and saves (builder.clean_scorecard validates it then).
"""
import base64
import io
import json
import os

MODEL = "claude-opus-5-5"
MAX_PHOTOS = 6
MAX_SIDE = 2000   # px: plenty for card print, keeps each image well under the API's size limit

_INT = {"anyOf": [{"type": "integer"}, {"type": "null"}]}
_NUM = {"anyOf": [{"type": "number"}, {"type": "null"}]}
_ROW = {"type": "array", "items": _INT}
_ROW_OR_NULL = {"anyOf": [_ROW, {"type": "null"}]}
SCHEMA = {
    "type": "object",
    "properties": {
        "holes_on_card": {"type": "integer"},
        "tees": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "color": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                "rating": _NUM,
                "slope": _INT,
                "yards": _ROW,
                "par": _ROW_OR_NULL,
                "hcp": _ROW_OR_NULL,
            },
            "required": ["name", "color", "rating", "slope", "yards", "par", "hcp"],
            "additionalProperties": False,
        }},
        "par": _ROW_OR_NULL,
        "hcp": _ROW_OR_NULL,
        "notes": {"type": "string"},
    },
    "required": ["holes_on_card", "tees", "par", "hcp", "notes"],
    "additionalProperties": False,
}

PROMPT = """These photos show the scorecard of a golf course (front and back may be separate photos).
Read it and return the card's data. The course has {n} holes in our map, numbered 1 to {n}.

- tees: one entry per set of tees printed on the card (e.g. Black, Blue, White, Red), from the
  longest (back) to the shortest (forward). name: as printed. color: the tee colour as #rrggbb
  if the name or the card makes it clear, else null. rating and slope: the course rating and
  slope for that tee if printed; if men's and women's are both printed, use the men's (or the
  only one given for that tee) and say so in notes. yards: the yardage of each hole, hole 1
  first; do not include Out/In/Total columns.
- par: the par of each hole, if the card has one par row for all tees.
- hcp: the handicap (stroke index) of each hole, if the card has one handicap row. If it has
  a men's and a women's handicap row, put the men's here and put the women's in the hcp of the
  tees it applies to (usually the forward tees), and say so in notes.
- A tee's own par or hcp: only when the card prints a separate par or handicap row for that
  tee. Otherwise null.
- Every per-hole list must have exactly {n} entries. Use null for any number you cannot read
  with confidence; never guess. If the card has a different number of holes than {n}, set
  holes_on_card to what the card shows, fill the first {n}, and say so in notes.
- notes: one or two short sentences for the person checking your work: anything unclear,
  smudged or ambiguous, or that you assumed. Empty string if all is clear."""


def available():
    """(True, None), or (False, what's missing)."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False, "set the ANTHROPIC_API_KEY environment variable and restart the site"
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False, "install the Anthropic SDK (python -m pip install anthropic) and restart the site"
    return True, None


def _image(path):
    """A photo as a JPEG content block: upright, at most MAX_SIDE px."""
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(buf.getvalue()).decode()}}


def _row(v, n, lo, hi):
    """Per-hole list of n ints in range; anything else becomes None."""
    if not isinstance(v, list):
        return None
    out = [x if isinstance(x, int) and not isinstance(x, bool) and lo <= x <= hi else None for x in v[:n]]
    out += [None] * (n - len(out))
    return out if any(x is not None for x in out) else None


def _tidy(raw, n):
    """Keep the model's answer to the shapes and ranges the scorecard allows."""
    hmax = max(n, 18)
    tees = []
    for t in raw.get("tees") or []:
        if not isinstance(t, dict) or not str(t.get("name") or "").strip():
            continue
        color = t.get("color") if isinstance(t.get("color"), str) else None
        rating, slope = t.get("rating"), t.get("slope")
        tees.append({
            "name": str(t["name"]).strip()[:20],
            "color": color.lower() if color and len(color) == 7 and color.startswith("#") else None,
            "rating": round(float(rating), 1) if isinstance(rating, (int, float)) and 20 <= rating <= 90 else None,
            "slope": slope if isinstance(slope, int) and 55 <= slope <= 155 else None,
            "yards": _row(t.get("yards"), n, 30, 999) or [None] * n,
            "par": _row(t.get("par"), n, 3, 6),
            "hcp": _row(t.get("hcp"), n, 1, hmax),
        })
    return {"tees": tees[:10], "par": _row(raw.get("par"), n, 3, 6), "hcp": _row(raw.get("hcp"), n, 1, hmax),
            "holes_on_card": raw.get("holes_on_card"), "notes": str(raw.get("notes") or "")[:600]}


def read(paths, n):
    """Read the card in the photos at paths for a course of n holes.
    Returns (True, card) or (False, error message)."""
    ok, why = available()
    if not ok:
        return False, why
    import anthropic
    try:
        content = [_image(p) for p in paths[-MAX_PHOTOS:]]
    except (OSError, ValueError) as e:  # PIL.UnidentifiedImageError is an OSError
        return False, f"a photo couldn't be opened ({e.__class__.__name__}): delete it and upload it again"
    content.append({"type": "text", "text": PROMPT.format(n=n)})
    client = anthropic.Anthropic()
    try:
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            # reading small print in a table: worth more care than the default
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
            # if a safety classifier declines, retry on Anthropic's recommended model
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": content}],
        )
    except anthropic.AuthenticationError:
        return False, "the Anthropic API key was refused: check ANTHROPIC_API_KEY"
    except anthropic.PermissionDeniedError:
        return False, "the Anthropic API key isn't allowed to use this model"
    except anthropic.RateLimitError:
        return False, "the Anthropic API is busy or the account's limit is reached: try again in a minute"
    except anthropic.BadRequestError as e:
        return False, f"the Anthropic API refused the request: {e.message}"
    except anthropic.APIStatusError as e:
        return False, f"the Anthropic API failed ({e.status_code}): try again later"
    except anthropic.APIConnectionError:
        return False, "couldn't reach the Anthropic API: check this PC's internet connection"
    if resp.stop_reason == "refusal":
        return False, "the model declined to read these photos"
    if resp.stop_reason == "max_tokens":
        return False, "the answer was cut off: try fewer photos"
    text = next((b.text for b in resp.content if b.type == "text"), None)
    try:
        raw = json.loads(text or "")
    except ValueError:
        return False, "the answer wasn't readable: try again"
    card = _tidy(raw, n)
    if not card["tees"] and not card["par"] and not card["hcp"]:
        return False, "no scorecard found in these photos" + (f" ({card['notes']})" if card["notes"] else "")
    card["model"] = resp.model
    return True, card
