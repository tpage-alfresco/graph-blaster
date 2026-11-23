"""Loading ship submissions (zip files or plain directories) and their appearance."""

import base64
import json
import os
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

MAX_FILES = 40
MAX_FILE_BYTES = 200_000
MAX_TOTAL_BYTES = 1_000_000
MAX_SVG_BYTES = 20_000
SHAPES = ("dart", "saucer", "rocket", "wing")
DEFAULT_COLOURS = ("#4cc9f0", "#f72585", "#b5e48c", "#ffb703", "#9d4edd", "#ff7f51",
                   "#2ec4b6", "#e9c46a", "#8ecae6", "#ef476f")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.!'&-]{0,23}$")
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MODULE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*\.py$")


class PackageError(Exception):
    pass


@dataclass
class ShipPackage:
    name: str
    sources: dict                       # module name -> source text
    appearance: dict
    origin: str
    warnings: list = field(default_factory=list)
    team: str = ""                      # the team folder the ship came from ("" for a ship on its own)
    team_colour: str = ""               # the colour set in the team's team.json, if any


def read_zip(path):
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise PackageError(f"not a valid zip file ({exc})") from None
    files, total = {}, 0
    with archive:
        infos = [i for i in archive.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES:
            raise PackageError(f"zip has more than {MAX_FILES} files")
        for info in infos:
            name = info.filename
            if name.startswith("/") or "\\" in name or ".." in name.split("/"):
                raise PackageError(f"unsafe path in zip: {name}")
            if info.file_size > MAX_FILE_BYTES:
                raise PackageError(f"{name} is larger than {MAX_FILE_BYTES} bytes")
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise PackageError("zip is too large when unpacked")
            if "__MACOSX" in name.split("/") or posixpath.basename(name).startswith("."):
                continue
            with archive.open(info) as handle:
                data = handle.read(MAX_FILE_BYTES + 1)
            if len(data) > MAX_FILE_BYTES:
                raise PackageError(f"{name} is larger than {MAX_FILE_BYTES} bytes")
            files[name] = data
    return files


def read_directory(path):
    files = {}
    for entry in sorted(os.listdir(path)):
        full = os.path.join(path, entry)
        if entry.startswith(".") or not os.path.isfile(full):
            continue
        if os.path.getsize(full) > MAX_FILE_BYTES:
            raise PackageError(f"{entry} is larger than {MAX_FILE_BYTES} bytes")
        with open(full, "rb") as handle:
            files[entry] = handle.read()
    return files


def build_package(files, origin, index=0):
    """Turn raw ``{path: bytes}`` into a ShipPackage, or raise PackageError."""
    entries = [p for p in files if posixpath.basename(p) == "ship.py"]
    if not entries:
        raise PackageError("no ship.py found (it must be at the top of the zip, or inside one folder)")
    entry = min(entries, key=lambda p: p.count("/"))
    if entry.count("/") > 1:
        raise PackageError("ship.py is nested too deeply - put it at the top of the zip")
    prefix = entry[: -len("ship.py")]
    local = {p[len(prefix):]: data for p, data in files.items()
             if p.startswith(prefix) and "/" not in p[len(prefix):]}

    warnings = [f"ignored {p}" for p in files if p not in {prefix + n for n in local}]
    sources = {}
    for name, data in local.items():
        if MODULE_RE.match(name):
            try:
                sources[name[:-3]] = data.decode("utf-8")
            except UnicodeDecodeError:
                raise PackageError(f"{name} is not valid UTF-8 text") from None
    manifest = _read_manifest(local)
    name = manifest.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name.strip()):
        raise PackageError("ship.json needs a \"name\" (1-24 letters, digits, spaces or . _ ! ' & -)")
    appearance = _appearance(manifest, local, index)
    return ShipPackage(name.strip(), sources, appearance, origin, warnings)


def _read_manifest(local):
    if "ship.json" not in local:
        raise PackageError("missing ship.json (it must contain at least {\"name\": \"Your Ship\"})")
    try:
        manifest = json.loads(local["ship.json"].decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise PackageError(f"ship.json is not valid JSON ({exc})") from None
    if not isinstance(manifest, dict):
        raise PackageError("ship.json must contain a JSON object")
    return manifest


def _appearance(manifest, local, index):
    colour = manifest.get("colour", DEFAULT_COLOURS[index % len(DEFAULT_COLOURS)])
    accent = manifest.get("accent", "#ffffff")
    auto = [k for k in ("colour", "shape") if k not in manifest]
    for label, value in (("colour", colour), ("accent", accent)):
        if not isinstance(value, str) or not COLOUR_RE.match(value):
            raise PackageError(f"ship.json \"{label}\" must look like \"#ff8800\"")
    shape = manifest.get("shape", SHAPES[index % len(SHAPES)])
    if shape not in SHAPES:
        raise PackageError(f"ship.json \"shape\" must be one of {', '.join(SHAPES)}")
    image = None
    svg_name = manifest.get("svg")
    if svg_name is not None:
        if not isinstance(svg_name, str) or svg_name not in local:
            raise PackageError(f"ship.json \"svg\" names a file that is not in the zip: {svg_name}")
        try:
            clean = sanitize_svg(local[svg_name].decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise PackageError(f"{svg_name}: {exc}") from None
        image = "data:image/svg+xml;base64," + base64.b64encode(clean.encode()).decode()
    design = _design(manifest.get("design"))
    if design and "colour" not in manifest:
        colour = design[0]["fill"]
        auto = [k for k in auto if k != "colour"]       # scoreboard swatch follows the design
    return {"colour": colour, "accent": accent, "shape": shape, "image": image, "design": design, "auto": auto}


# ------------------------------------------------------------- composed designs
DESIGN_SHAPES = ("circle", "ellipse", "rect", "triangle", "polygon")
DESIGN_HALF = 20          # parts must fit in a 40x40 box centred on the ship, like the built-in shapes
MAX_PARTS = 8


def _design(raw):
    """Validate ship.json "design": a short list of coloured shapes, nose pointing up (-y)."""
    if raw is None:
        return None
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PARTS:
        raise PackageError(f"ship.json \"design\" must be a list of 1 to {MAX_PARTS} shapes")
    return [_part(i, part) for i, part in enumerate(raw, 1)]


def _number(label, part, key, default=None, low=-DESIGN_HALF, high=DESIGN_HALF):
    value = part.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PackageError(f"{label}: \"{key}\" must be a number")
    if not low <= value <= high:
        raise PackageError(f"{label}: \"{key}\" must be between {low} and {high}")
    return float(value)


def _part(index, part):
    if not isinstance(part, dict) or part.get("shape") not in DESIGN_SHAPES:
        raise PackageError(f"design part {index}: \"shape\" must be one of {', '.join(DESIGN_SHAPES)}")
    shape = part["shape"]
    label = f"design part {index} ({shape})"
    fill = part.get("fill", "#ffffff")
    stroke = part.get("stroke")
    for name, value in (("fill", fill), ("stroke", stroke)):
        if value is not None and (not isinstance(value, str) or not COLOUR_RE.match(value)):
            raise PackageError(f"{label}: \"{name}\" must look like \"#ff8800\"")
    out = {"shape": shape, "x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0, "points": None,
           "fill": fill, "stroke": stroke}
    if shape == "polygon":
        points = part.get("points")
        if not isinstance(points, list) or not 3 <= len(points) <= 8:
            raise PackageError(f"{label}: \"points\" must be a list of 3 to 8 [x, y] pairs")
        out["points"] = []
        for pair in points:
            if not isinstance(pair, list) or len(pair) != 2:
                raise PackageError(f"{label}: each point must be an [x, y] pair")
            out["points"].append([_number(label, {"point": pair[0]}, "point"),
                                  _number(label, {"point": pair[1]}, "point")])
        return out
    out["x"], out["y"] = _number(label, part, "x", 0), _number(label, part, "y", 0)
    out["w"] = _number(label, part, "w", low=1, high=2 * DESIGN_HALF)
    out["h"] = out["w"] if shape == "circle" else _number(label, part, "h", low=1, high=2 * DESIGN_HALF)
    if abs(out["x"]) + out["w"] / 2 > DESIGN_HALF or abs(out["y"]) + out["h"] / 2 > DESIGN_HALF:
        raise PackageError(f"{label} sticks out of the {2 * DESIGN_HALF}x{2 * DESIGN_HALF} ship box "
                           f"(keep |x| + w/2 and |y| + h/2 within {DESIGN_HALF})")
    return out


# ---------------------------------------------------------------------- SVG
SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
SVG_ELEMENTS = {"svg", "g", "path", "circle", "ellipse", "rect", "polygon", "polyline", "line",
                "defs", "linearGradient", "radialGradient", "stop"}
SVG_ATTRIBUTES = {
    "d", "points", "cx", "cy", "r", "rx", "ry", "x", "y", "x1", "y1", "x2", "y2", "fx", "fy",
    "width", "height", "viewBox", "fill", "stroke", "stroke-width", "stroke-linecap",
    "stroke-linejoin", "opacity", "fill-opacity", "stroke-opacity", "fill-rule", "transform",
    "id", "offset", "stop-color", "stop-opacity", "gradientUnits", "gradientTransform",
}
SAFE_VALUE = re.compile(r"^[A-Za-z0-9 #.,%()\-+_]*$")
URL_REF = re.compile(r"url\(#[A-Za-z0-9_-]+\)")


def sanitize_svg(text):
    """Return a re-serialised copy of ``text`` containing only simple, inert SVG shapes."""
    if len(text.encode()) > MAX_SVG_BYTES:
        raise ValueError(f"SVG is larger than {MAX_SVG_BYTES} bytes")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I):
        raise ValueError("DOCTYPE/ENTITY declarations are not allowed in SVG")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"not valid SVG/XML ({exc})") from None
    if _local_name(root.tag) != "svg":
        raise ValueError("the root element must be <svg>")
    for element in root.iter():
        tag = _local_name(element.tag)
        if tag not in SVG_ELEMENTS or (element.tag.startswith("{") and not element.tag.startswith("{" + SVG_NS + "}")):
            raise ValueError(f"<{tag}> is not allowed (allowed: {', '.join(sorted(SVG_ELEMENTS))})")
        element.text = element.tail = None
        element.tag = "{" + SVG_NS + "}" + tag
        for key, value in list(element.attrib.items()):
            if key not in SVG_ATTRIBUTES:
                raise ValueError(f"attribute '{key}' is not allowed on <{tag}>")
            if not SAFE_VALUE.match(value) or len(value) > 2000:
                raise ValueError(f"attribute {key}=\"{value[:30]}\" contains disallowed characters")
            if "url(" in value and not URL_REF.fullmatch(value.strip()):
                raise ValueError(f"attribute {key} may only reference local gradients, e.g. url(#grad)")
    root.attrib.setdefault("viewBox", "0 0 100 100")
    return ET.tostring(root, encoding="unicode")


def _local_name(tag):
    return tag.rsplit("}", 1)[-1]


# ----------------------------------------------------------------- directory
def load_directory(directory):
    """Load every ship in ``directory``: ``*.zip`` files and sub-folders with a ship.py.

    A sub-folder without a ship.py is a team: it holds that team's ships (see load_team). So is the
    directory itself when it has a team.json.
    """
    if not os.path.isdir(directory):
        return [], [f"{directory}: not a directory"]
    if os.path.isfile(os.path.join(directory, "team.json")):
        return load_team(directory)
    packages, problems = [], []
    for entry in sorted(os.listdir(directory)):
        full = os.path.join(directory, entry)
        if entry.startswith("."):
            continue
        if os.path.isdir(full) and not os.path.isfile(os.path.join(full, "ship.py")):
            found, bad = load_team(full)
            packages.extend(found)
            problems.extend(bad)
            continue
        try:
            package = _load_entry(full, len(packages))
        except PackageError as exc:
            problems.append(f"{entry}: {exc}")
            continue
        if package:
            packages.append(package)
    return packages, problems


def load_team(directory):
    """Load a team: a folder of ship folders and zips, with an optional ``team.json``.

    The folder's name is the team's name. ``team.json`` may give the team's ``colour``, the
    primary colour of every ship in it; without one, the host picks a colour for the team.
    """
    packages, problems = [], []
    team = os.path.basename(os.path.abspath(directory))
    try:
        colour = _team_colour(directory)
    except PackageError as exc:
        return packages, [f"{team}/team.json: {exc}"]
    for entry in sorted(os.listdir(directory)):
        full = os.path.join(directory, entry)
        if entry.startswith("."):
            continue
        try:
            package = _load_entry(full, len(packages))
        except PackageError as exc:
            problems.append(f"{team}/{entry}: {exc}")
            continue
        if package:
            package.team, package.team_colour = team, colour
            packages.append(package)
    if (packages or problems) and not NAME_RE.match(team):      # stray folders with no ships are ignored
        return [], [f"{team}: a team folder's name must be 1-24 letters, digits, spaces or . _ ! ' & -"]
    return packages, problems


def _load_entry(full, index):
    """The ShipPackage in a ship folder or a zip, or None for anything else."""
    if os.path.isdir(full):
        files = read_directory(full)
        if "ship.py" not in files:
            return None
    elif full.lower().endswith(".zip"):
        files = read_zip(full)
    else:
        return None
    return build_package(files, full, index)


def _team_colour(directory):
    path = os.path.join(directory, "team.json")
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (ValueError, OSError) as exc:
        raise PackageError(f"not valid JSON ({exc})") from None
    colour = manifest.get("colour", "") if isinstance(manifest, dict) else None
    if colour is None or (colour and (not isinstance(colour, str) or not COLOUR_RE.match(colour))):
        raise PackageError("must be a JSON object, with an optional \"colour\" like \"#ff8800\"")
    return colour
