"""Reader for PHAST 6.7 workspace files (*.PSU).

Format (reverse-engineered from a v6.7 sample; UTF-16LE, line-oriented):

    XobjectApplication 10 <name>      # header line 1
    <n>                               # header line 2
    NodeCount <N>                     # header line 3
    -XT <Label>:<Class> <count>       # opens a class group (count is a reserve
                                      #   count, NOT the number of objects)
    -XO <name>                        # an object instance
    Node <id> <flags> <key>           # its integer id + lookup key
    -A <TYPE> <AttrName>              # an attribute
    <subtype>                         #   flags/subtype code
    <value>                           #   scalar: one value line
    ...                               #   array types add a count line + N values
    *                                 # closes the object (nesting is flat)
    *                                 # extra * closes the XT group

Attribute TYPE codes: IS/DS/SS/PS scalars (int/double/string/pointer),
IA/DA/SA arrays. PS = pointer to another node's id -> these are the cross
references ("hidden references"). Every node except the root (id 1) has a
`Parent` PS attribute, so the containment tree is defined entirely by Parent
pointers, not by nesting.

This module reads (streaming parser + curated field views + the edit layer)
and writes (write_psu: transfer staged content to a new file, with edits,
renames and stale-result stripping applied). gui.py is the tkinter front end.
"""
from __future__ import annotations
import io
import math
import os
import json
import re
from dataclasses import dataclass, field
from typing import NamedTuple

SCALAR = {"IS", "DS", "SS", "PS"}
ARRAY = {"IA", "DA", "SA", "SU"}  # SU = string(unicode) array, e.g. History

# Scalar attributes worth keeping on the Node during the parse pass (kept in
# Node.attrs as raw strings). Everything else is skipped for memory; read a
# node's full block with read_block() when you need the rest. Add names here as
# the tool needs them.
KEEP_ATTRS = {
    "PureComponent",
    # Vessel/Source input conditions, read by model_inputs(). These live on the
    # model's Discharge / DischargeParameters / Building / Dispersion children.
    # For array attributes (PhaseCodes) only the first element is kept.
    "EventCode", "PhaseCode", "PhaseCodes", "Pressure", "Temperature",
    "HoleDiameter", "Inventory", "VolumeInventory", "InventoryByVolume",
    "Elevation", "Direction", "VesselCode",
    # model -> material link (model_material): ModelMaterial.StreamGuid resolves to
    # the streamType via the stream's guidHandle.
    "StreamGuid", "guidHandle",
    # Weather fields (weather_fields): on the Weather node + its WeatherParameters.
    "WindSpeed", "PasqIndex", "SolarFlux", "Humidity", "AtmosTemp",
    "SurfaceTemp", "BundTemp",
    # Discharge (release) results, read by model_discharge(). Vessel values are
    # on a DischargeResults node (only if run+saved); Source values on Dispersion.
    "AvgMassFlows", "AvgFinalVelocities", "AvgLiquidFractions", "AvgReleaseDurations",
    "ReleaseRates", "Velocities", "LiquidFractions", "Durations", "Temperatures",
    # marks a Source that was generated from a Vessel (is_linked_source)
    "UseBurstPressure", "BurstPressure",
    # model bund (model_bund): LocationData.Dike = yes/no, .DikeArea = m²
    # (attr only present once set); model's PoolVapnParameters.BundHeight = m
    "Dike", "DikeArea", "BundHeight",
    # material equality (material_signature): a DataItem's correlation name and
    # a Method's selected calculation method
    "equationString", "SelectedMethod",
}

# Array attributes to keep in full (Node.arrays) rather than just the first
# element — moleAmount for composition, Notes for user notes on objects, and
# a Source's per-segment discharge arrays (one element per discharge segment,
# usually 1-2 but uncapped; see source_segments).
KEEP_ARRAYS = {"moleAmount", "Notes",
               "ReleaseRates", "Velocities", "LiquidFractions", "Durations",
               "Temperatures", "PhaseCodes",
               # a model's map position (model_location): Geometry.Xcoords /
               # .Ycoords (East / North, single-element; pinned by Sample_Location)
               "Xcoords", "Ycoords"}

# Enum decodings for the input fields. Confirmed against the sample files noted;
# unknown codes fall back to "code <n>".
SCENARIO_TYPES = {      # Discharge.EventCode — from Sample_ScenarioTypes.PSU
    0: "Catastrophic Rupture", 1: "Line Rupture", 4: "Leak",
    5: "Fixed Duration", 7: "Long Pipeline",
}
RELEASE_STATES = {0: "Vapor", 1: "Liquid", 2: "2-Phase"}  # PhaseCode/PhaseCodes
# — from Sample_States-Phases.PSU (Vessel: Discharge.PhaseCode; Source: Dispersion.PhaseCodes)
RELEASE_DIRECTIONS = {0: "Horizontal", 4: "Horizontal Impingement"}  # Building.Direction
# — from Sample_Direction.PSU
PASQUILL = {1: "A", 2: "A/B", 3: "B", 4: "B/C", 5: "C", 6: "C/D", 7: "D",
            8: "E", 9: "F", 10: "G"}  # Weather.PasqIndex — from Sample_PasquillStability.PSU

# Unit presets. Values are stored SI; each entry converts SI -> display and gives
# the label. "leak" is the small length (Leak Size), "height" the large length.
# Pressure is stored *gauge* in the PSU (verified: result FluidPressure = input
# Pressure + 101325 Pa), matching the PHAST GUI — so no atm offset is applied.
_DEFAULT_UNITS = {
    "pressure": (lambda p: p / 1e5, "barg"),
    "temperature": (lambda k: k - 273.15, "°C"),
    "mass": (lambda m: m, "kg"),
    "volume": (lambda v: v, "m³"),
    "area": (lambda a: a, "m²"),
    "leak": (lambda m: m * 1000, "mm"),
    "height": (lambda m: m, "m"),
    "rate": (lambda r: r, "kg/s"),
    "velocity": (lambda v: v, "m/s"),
    "wind": (lambda v: v, "m/s"),
    "time": (lambda s: s, "s"),
}
_FACET_UNITS = {
    "pressure": (lambda p: p / 6894.757, "psig"),
    "temperature": (lambda k: (k - 273.15) * 9 / 5 + 32, "°F"),
    "mass": (lambda m: m / 0.45359237, "lb"),
    "volume": (lambda v: v * 264.1720524, "USgal"),
    "area": (lambda a: a / 0.09290304, "ft²"),
    "leak": (lambda m: m / 0.0254, "in"),
    "height": (lambda m: m / 0.3048, "ft"),
    "rate": (lambda r: r / 0.45359237, "lb/s"),
    "velocity": (lambda v: v / 0.3048, "ft/s"),
    "wind": (lambda v: v * 2.236936, "mph"),
    "time": (lambda s: s, "s"),
}
# Insertion order = dropdown order; first is the default.
UNIT_SYSTEMS = {
    "Default (barg, C, kg, m3, m2, mm, m, kg/s, m/s, s)": _DEFAULT_UNITS,
    "FACET (psig, F, lb, USgal, ft2, in, ft, lb/s, ft/s, s)": _FACET_UNITS,
}
DEFAULT_UNITS = _DEFAULT_UNITS


def iter_lines(path: str):
    """Yield decoded lines (no trailing newline) by streaming, never loading the
    whole file. Peak memory stays flat (~10 MB) regardless of file size, which
    is what lets this handle files well past 2 GB — reading the whole file would
    peak at ~2x its size (~4 GB for a 2 GB file). Costs ~3x the parse time of a
    read-all; acceptable for a one-time open. (If open latency ever hurts on
    sub-GB files, add a read-all fast path gated on os.path.getsize.)
    """
    with io.open(path, "r", encoding="utf-16") as f:
        for line in f:
            yield line[:-1] if line.endswith("\n") else line


def _iter_off(path: str):
    """(byte offset of the line's start, line) pairs — iter_lines plus the
    arithmetic that lets read_block seek straight to a node's block. Offsets
    assume UTF-16LE (2 bytes per code unit; non-ASCII lines are re-encoded so
    surrogate pairs count exactly). A big-endian file (never seen in practice)
    yields offset -1 throughout — read_block then falls back to streaming."""
    with open(path, "rb") as f:
        head = f.read(4096)
    le = not head.startswith(b"\xfe\xff")
    sep = 4 if b"\r\x00\n\x00" in head else 2   # \r\n vs \n, in bytes
    pos = 2 if head.startswith((b"\xff\xfe", b"\xfe\xff")) else 0
    for line in iter_lines(path):
        yield (pos if le else -1), line
        pos += (2 * len(line) if line.isascii()
                else len(line.encode("utf-16-le"))) + sep


@dataclass(slots=True)
class Node:
    id: int
    cls: str            # class from the enclosing -XT group
    name: str           # -XO name
    key: str            # third token of the Node line
    parent: int | None
    refs: list[tuple[str, int]]  # (attr_name, target_id) for every PS attr
    line0: int          # first line index of the object's block (the -XO line)
    line1: int          # last line index (the closing *), inclusive
    attrs: dict[str, str] = field(default_factory=dict)  # kept scalars (KEEP_ATTRS)
    aflags: dict[str, str] = field(default_factory=dict)  # per-attr state code
    arrays: dict[str, list[str]] = field(default_factory=dict)  # full arrays (KEEP_ARRAYS)
    off0: int = -1      # byte offset of the -XO line (read_block's seek fast path)
    # ^ the line after each -A header: 6 = PHAST default (stored value ignored),
    #   7 = user-specified. (Other codes like 1/3 appear on always-set internals.)


@dataclass(slots=True)
class Workspace:
    path: str
    nodes: dict[int, Node]
    root: int
    children: dict[int, list[int]] = field(default_factory=dict)
    stream_by_guid: dict = field(default_factory=dict)  # stream guidHandle -> streamType node
    mw_by_component: dict = field(default_factory=dict)  # component name -> molecular weight (frozen only)
    xt_base: dict = field(default_factory=dict)  # -XT class label -> base class (for the writer)
    res_cache: dict = field(default_factory=dict)  # model id -> [(is_discharge, weather)] per wrapper (results icons)

    def child_ids(self, nid: int) -> list[int]:
        return self.children.get(nid, [])

    def subtree(self, nid: int) -> set[int]:
        """All descendants of nid via Parent pointers, including nid."""
        out, stack = set(), [nid]
        while stack:
            n = stack.pop()
            if n in out:
                continue
            out.add(n)
            stack.extend(self.children.get(n, []))
        return out

    def closure(self, ids) -> set[int]:
        """subtree(ids) plus the transitive closure of every PS reference.

        This is what "pick up the hidden references" means: to move a Model you
        need its whole subtree *and* the Materials/Weathers/parameter sets it
        points at (and whatever those point at).
        """
        out, stack = set(), list(ids)
        while stack:
            n = stack.pop()
            if n in out or n not in self.nodes:
                continue
            out.add(n)
            stack.extend(self.children.get(n, []))
            for _, tgt in self.nodes[n].refs:
                stack.append(tgt)
        return out

    def by_class(self, cls: str) -> list[Node]:
        return [n for n in self.nodes.values() if n.cls == cls]


def parse(path: str, progress=None) -> Workspace:
    """Single streaming pass -> lightweight structural index (no attr values).

    Consumes iter_lines(), so peak memory is just the node index (~one small
    Node per object) plus one 16 MB chunk, independent of file size. This is
    what lets it scale past 2 GB without the ~2x-file-size peak of read-all.

    `progress(nodes_done, nodes_total)` is called every couple thousand nodes
    (total = the header's NodeCount; 0 if unreadable) — the GUI's load bar.
    """
    nodes: dict[int, Node] = {}
    cur_cls = ""
    xt_base: dict[str, str] = {}
    it = enumerate(_iter_off(path))
    next(it), next(it)            # header lines 1-2
    try:                          # header line 3: "NodeCount <N>"
        total = int(next(it)[1][1].split()[1])
    except (ValueError, IndexError):
        total = 0
    nextline = lambda: next(it)[1][1]   # noqa: E731
    for line0, (off0, s) in it:
        if s.startswith("-XT "):
            # Label is the type discriminator (Vessel, Weather, ...).
            head = s[4:]
            cur_cls = head.split(":", 1)[0]
            if ":" in head:   # "Label:Base <count>" -> remember Base for the writer
                xt_base[cur_cls] = head.split(":", 1)[1].rsplit(" ", 1)[0]
            continue
        if not s.startswith("-XO "):
            continue
        name = s[4:]
        parts = nextline().split(" ")  # Node <id> <flags> <key>
        nid = int(parts[1])
        key = parts[3] if len(parts) > 3 else ""
        parent = None
        refs: list[tuple[str, int]] = []
        kept: dict[str, str] = {}
        kflags: dict[str, str] = {}
        karrays: dict[str, list[str]] = {}
        while True:
            line1, (_, a) = next(it)
            if a == "*":
                break
            _, typ, attr = a.split(" ", 2)  # "-A", TYPE, AttrName
            if typ in SCALAR:
                flags = nextline()          # per-attr state code (6=default, 7=set)
                val = nextline()            # the one value line
                if typ == "PS":
                    tgt = int(val)
                    if attr == "Parent":
                        parent = tgt
                    else:
                        refs.append((attr, tgt))
                elif attr in KEEP_ATTRS or cur_cls.endswith("RefData"):
                    # *RefData = a parameter category (global Parameters or a
                    # study's Local Parameters): keep every scalar so the GUI
                    # can show default-vs-modified per parameter (state 6/7;
                    # pinned by the Sample_EmptyStudy* parameter samples).
                    # Only ~20 such nodes even in the 532 MB file — free.
                    kept[attr] = val
                    kflags[attr] = flags
            elif typ in ARRAY:
                flags = nextline()          # per-attr state code
                cnt = int(nextline())
                # kept in full for material_signature: equationCoefficients
                # (frozen DataItem correlations) and Property.Result (the
                # mixture-level values PHAST calculates and saves per phase)
                if attr in KEEP_ARRAYS or attr == "equationCoefficients" \
                        or (attr == "Result" and cur_cls == "Property"):
                    vals = [nextline() for _ in range(cnt)]
                    karrays[attr] = vals
                    first = vals[0] if vals else None
                else:
                    first = None
                    for k in range(cnt):    # skip values, keeping the first
                        v = nextline()
                        if k == 0:
                            first = v
                if attr in KEEP_ATTRS and first is not None:
                    kept[attr] = first
                    kflags[attr] = flags
            else:
                raise ValueError(f"unknown attr type {typ!r} at line {line1}")
        nodes[nid] = Node(nid, cur_cls, name, key, parent, refs, line0, line1,
                          kept, kflags, karrays, off0)
        if progress is not None and len(nodes) % 2048 == 0:
            progress(len(nodes), total)

    root = next(nid for nid, nd in nodes.items() if nd.parent is None)
    ws = Workspace(path, nodes, root, xt_base=xt_base)
    for nd in nodes.values():
        if nd.parent is not None:
            ws.children.setdefault(nd.parent, []).append(nd.id)
        if nd.cls == "stream" and nd.parent in nodes:
            g = nd.attrs.get("guidHandle")
            if g:
                ws.stream_by_guid[g] = nodes[nd.parent]  # -> the streamType (material)
        if nd.cls == "DataItem" and nd.name == "molecularWeight" and nd.parent in nodes:
            comp, coeff = nodes[nd.parent], nd.arrays.get("equationCoefficients")
            if comp.cls == "component" and coeff:
                try:
                    ws.mw_by_component[comp.name] = float(coeff[0])
                except ValueError:
                    pass
    return ws


@dataclass(slots=True)
class View:
    """A row in the curated GUI outline (not the raw containment tree).

    - `ids`: real node ids this row stands for, used to compute the transfer set.
    - `real_id` + `children is None`: expand by lazily reading this real node's
      children (used for Studies, materials, the weather folder, parameters).
    - `children is not None`: an explicit synthetic grouping (Studies / Pures /
      Mixtures / Materials) whose children are given here.
    """
    label: str
    kind: str                       # group | study | pure | mixture | weather | params
    ids: list[int]
    real_id: int | None = None
    children: list["View"] | None = None
    frozen: bool | None = None      # for pure rows: chemical properties saved to file?
    count: int | None = None        # item count shown as "label (n)"; label stays pure
                                    # because it doubles as the compare/match key


def frozen_chemicals(ws: "Workspace") -> set[str]:
    """Names of chemicals whose properties are *frozen* (saved) in this file.

    A chemical is frozen iff its registry component
    (system -> package -> ComponentFolder -> component) carries `DataItem`
    property nodes (the saved DIPPR-style correlations). An unfrozen chemical
    stores none, so PHAST fills its properties from the opening install's
    database on load — meaning two files' same-named unfrozen chemicals are not
    guaranteed identical. Confirmed against examples/Sample_Frozen/Unfrozen.PSU.
    """
    return {name for name, n in _registry_components(ws).items()
            if any(ws.nodes[k].cls == "DataItem" for k in ws.child_ids(n.id))}


def _registry_components(ws: "Workspace") -> dict[str, "Node"]:
    """Chemical name -> its registry component (system -> package ->
    ComponentFolder -> component) — where frozen DataItems live."""
    out: dict[str, "Node"] = {}
    for n in ws.by_class("component"):
        cf = ws.nodes.get(n.parent)
        pk = ws.nodes.get(cf.parent) if cf else None
        if cf and cf.cls == "ComponentFolder" and pk and pk.cls == "package":
            out[n.name] = n
    return out


def material_signature(ws: "Workspace", st: "Node") -> dict:
    """The content PHAST uses for a material, for cross-file *equality* (a name
    match is only identity):

        {"composition": {chemical: mole amount},
         "chemicals":   {chemical: {DataItem: (equationString, (coeffs...))}
                         or None if unfrozen},
         "methods":     {Method name: SelectedMethod},
         "properties":  {Property name: (Result values...)}}

    Frozen values live in the *registry* component's DataItems — confirmed by
    Sample_Frozen vs Sample_FrozenModified: an edited laminar burning velocity
    changes only that DataItem's equationCoefficients; the streamType's own
    component copies carry no DataItems, and its Method nodes only name the
    selected calculation method (compared via "methods"). An unfrozen chemical
    has nothing saved (None) -> "verify in destination", not comparable.

    "properties" are the ~20 phase-level Property values every material stores
    frozen or not (criticalPressure etc., RunState 5 = calculated by PHAST from
    install data + composition at save time). Comparable even when chemicals
    are unfrozen — a diff is evidence the sources differed (e.g. different
    installs) — but the destination may recompute them at load, so they are
    reported as notes, not hard conflicts.
    """
    comps = components(ws, st)
    stream = _child(ws, st.id, "stream")
    total = next((ws.nodes[p] for p in ws.child_ids(stream.id)
                  if ws.nodes[p].cls == "phase" and ws.nodes[p].name == "total"),
                 None) if stream else None
    moles = [float(a) for a in total.arrays.get("moleAmount", [])] if total else []
    reg = _registry_components(ws)
    chems: dict[str, dict | None] = {}
    for c in comps:
        n = reg.get(c)
        items = {}
        for k in (ws.child_ids(n.id) if n else []):
            d = ws.nodes[k]
            if d.cls == "DataItem":
                items[d.name] = (d.attrs.get("equationString", ""),
                                 tuple(float(v) for v in
                                       d.arrays.get("equationCoefficients", [])))
        chems[c] = items or None
    sub = ws.subtree(st.id)
    return {"composition": dict(zip(comps, moles)) if len(moles) == len(comps)
                           else dict.fromkeys(comps, 0.0),
            "chemicals": chems,
            "methods": {ws.nodes[i].name: ws.nodes[i].attrs.get("SelectedMethod", "")
                        for i in sub if ws.nodes[i].cls == "Method"},
            "properties": {ws.nodes[i].name:
                               tuple(float(v) for v in
                                     ws.nodes[i].arrays.get("Result", []))
                           for i in sub if ws.nodes[i].cls == "Property"}}


def _all_unfrozen(sig: dict) -> bool:
    """True when a material_signature carries no frozen data — every chemical
    is unfrozen (None). Such a material resolves entirely to the destination
    install's database at load, so its method/property differences are not
    output-relevant (see signature_diff)."""
    chems = sig["chemicals"]
    return bool(chems) and all(v is None for v in chems.values())


def signature_diff(sa: dict, sb: dict) -> tuple[list[str], list[str], list[str]]:
    """(conflicts, verifies, notes) between two material_signature() results.

    conflicts = stored *input* content differs (real merge conflict). verifies
    = nothing stored to compare — a chemical unfrozen on either side resolves
    to that install's defaults, so equality is undecidable ("verify in the
    destination"). notes = stored *calculated* Property values differ —
    evidence the sources differed (e.g. different installs) even when nothing
    is frozen, but the destination may recompute them at load (only checkable
    in PHAST). All three empty = same content, safe to dedup.

    **Method `SelectedMethod` differences are conflicts ONLY when the material
    carries frozen data on both sides.** When both materials are fully
    unfrozen the chemical resolves entirely to the destination install's
    database, so method (and property) differences are install/version
    artifacts — they land in `notes`, not `conflicts`. (Verified against the
    two large MPC files: their unfrozen Ethanes differ only by which
    housekeeping Method/Property nodes each PHAST save recorded — every method
    they share agrees exactly.) Composition and frozen-coefficient differences
    stay conflicts regardless.
    """
    from math import isclose
    eq = lambda x, y: isclose(x, y, rel_tol=1e-9, abs_tol=1e-12)
    conflicts, verifies, notes = [], [], []
    both_unfrozen = _all_unfrozen(sa) and _all_unfrozen(sb)
    ca, cb = sa["composition"], sb["composition"]
    for n in sorted(set(ca) | set(cb), key=str.lower):
        if n not in ca or n not in cb:
            conflicts.append(f"component {n}: only in one file")
        elif not eq(ca[n], cb[n]):
            conflicts.append(f"component {n}: amount {ca[n]:g} vs {cb[n]:g}")
    for n in sorted(set(sa["chemicals"]) & set(sb["chemicals"]), key=str.lower):
        da, db = sa["chemicals"][n], sb["chemicals"][n]
        if da is None and db is None:
            verifies.append(f"{n}: unfrozen in both files (each uses its "
                            "install's defaults)")
            continue
        if da is None or db is None:
            verifies.append(f"{n}: frozen in one file, unfrozen in the other")
            continue
        for di in sorted(set(da) | set(db), key=str.lower):
            if di not in da or di not in db:
                conflicts.append(f"{n} · {di}: only in one file")
            elif da[di][0] != db[di][0]:
                conflicts.append(f"{n} · {di}: correlation {da[di][0]!r} vs {db[di][0]!r}")
            elif len(da[di][1]) != len(db[di][1]) or \
                    not all(eq(x, y) for x, y in zip(da[di][1], db[di][1])):
                conflicts.append(f"{n} · {di}: coefficients differ")
    ma, mb = sa["methods"], sb["methods"]
    mtier = notes if both_unfrozen else conflicts   # unfrozen -> install artifact
    for m in sorted(set(ma) | set(mb), key=str.lower):
        if ma.get(m) != mb.get(m):
            mtier.append(f"method {m}: {ma.get(m, '(absent)')} vs {mb.get(m, '(absent)')}")
    pa, pb = sa["properties"], sb["properties"]
    for p in sorted(set(pa) | set(pb), key=str.lower):
        fmt = lambda t: ", ".join(f"{v:g}" for v in t) or "(empty)"
        if p not in pa or p not in pb:
            notes.append(f"property {p}: only in one file")
        elif len(pa[p]) != len(pb[p]) or \
                not all(eq(x, y) for x, y in zip(pa[p], pb[p])):
            notes.append(f"property {p}: {fmt(pa[p])} vs {fmt(pb[p])}")
    return conflicts, verifies, notes


def signature_rows(sa: dict, sb: dict) -> list[tuple[str, str, str]]:
    """(label, side-a display, side-b display) for every signature difference —
    the material-conflict dialog's tree rows. Same comparisons as
    signature_diff, but per-side values so each file gets its own column;
    identical entries are omitted ('—' = absent on that side)."""
    eq = lambda x, y: math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-12)
    veq = lambda a, b: len(a) == len(b) and all(eq(x, y) for x, y in zip(a, b))
    fmt = lambda t: ", ".join(f"{v:g}" for v in t) or "(empty)"
    out = []
    ca, cb = sa["composition"], sb["composition"]
    for n in sorted(set(ca) | set(cb), key=str.lower):
        if not (n in ca and n in cb and eq(ca[n], cb[n])):
            out.append((f"Component · {n}",
                        f"{ca[n]:g}" if n in ca else "—",
                        f"{cb[n]:g}" if n in cb else "—"))
    for n in sorted(set(sa["chemicals"]) & set(sb["chemicals"]), key=str.lower):
        da, db = sa["chemicals"][n], sb["chemicals"][n]
        if da is None and db is None:
            continue   # both unfrozen: nothing stored, nothing to show
        if da is None or db is None:
            frz = lambda d: (f"frozen ({len(d)} correlations)" if d
                             else "unfrozen (uses defaults)")
            out.append((f"Chemical · {n}", frz(da), frz(db)))
            continue
        for di in sorted(set(da) | set(db), key=str.lower):
            xa, xb = da.get(di), db.get(di)
            if xa is not None and xb is not None and xa[0] == xb[0] and veq(xa[1], xb[1]):
                continue
            disp = lambda x: f"{x[0]} [{fmt(x[1])}]" if x is not None else "—"
            out.append((f"{n} · {di}", disp(xa), disp(xb)))
    ma, mb = sa["methods"], sb["methods"]
    for m in sorted(set(ma) | set(mb), key=str.lower):
        if ma.get(m) != mb.get(m):
            out.append((f"Method · {m}", ma.get(m, "—"), mb.get(m, "—")))
    pa, pb = sa["properties"], sb["properties"]
    for p in sorted(set(pa) | set(pb), key=str.lower):
        if not (p in pa and p in pb and veq(pa[p], pb[p])):
            out.append((f"Property · {p}",
                        fmt(pa[p]) if p in pa else "—",
                        fmt(pb[p]) if p in pb else "—"))
    return out


# --------------------------------------------------------------------------
# Deep Model/Weather equality: a full-subtree content signature read from the
# ON-DISK blocks (read_block seeks via Node.off0; the parse keeps only a
# curated attr subset in memory). Same duel contract as the material engine:
# equal signatures -> silent dedup, any difference -> deep_rows feeds the
# red rows of the pick-a-winner dialog.

DEEP_SKIP_ATTRS = {"RunState", "ChildIndex", "Expanded"}   # bookkeeping only:
# RunState proven not meaningful (identical with and without saved results),
# ChildIndex is sibling position, Expanded is the PHAST GUI's tree state.


def _block_attrs(lines):
    """Iterate one block's attribute entries as (type, attr, state, values).
    `lines` is read_block output: the -XO and Node header lines, then -A
    entries (scalar: state + one value line; array: state + count + values),
    closed by '*'."""
    i = 2
    while i < len(lines):
        s = lines[i]
        if not s.startswith("-A "):
            break
        _, typ, attr = s.split(" ", 2)
        state = lines[i + 1]
        if typ in SCALAR:
            yield typ, attr, state, (lines[i + 2],)
            i += 3
        else:
            cnt = int(lines[i + 2])
            yield typ, attr, state, tuple(lines[i + 3:i + 3 + cnt])
            i += 3 + cnt


block_attrs = _block_attrs   # public: the GUI's raw Results browser


def deep_signature(ws: "Workspace", node: "Node") -> dict:
    """{row label: (state code, stored value strings)} for everything a
    Vessel/Source/Weather subtree stores on disk — deep *equality*, where a
    name match is only identity (the curated field views cover a fraction of
    the ~19 parameter-tab children a model carries).

    Read from the file via read_block, so it reflects the SOURCE content —
    staged edits live on the staged item, not here. Excluded as cross-file
    noise: node ids and every PS pointer (renumbered/remapped between files)
    and the DEEP_SKIP_ATTRS bookkeeping. A state-6 entry drops its stored
    value (a placeholder, not data — the parameters doctrine). Saved-result
    wrappers are not walked: their presence is one "Saved results" entry
    listing the sorted wrapper names (calc × weather; payload values
    deliberately not compared). Everything else compares by its exact
    on-disk string at ANY state — real input data sits at state 1 too
    (StreamGuid, a Weather's PasqIndex, a Source's segment Temperatures),
    and model-subtree state-1 values are stable across PHAST saves (the
    SaveStripCheck comparison: only the material stream's cache refreshed).
    """
    sig: dict[str, tuple] = {}
    wraps: list[str] = []

    def walk(n, prefix):
        for typ, attr, state, vals in _block_attrs(read_block(ws.path, n)):
            if typ == "PS" or attr in DEEP_SKIP_ATTRS:
                continue
            sig[prefix + attr] = ("6", ()) if state == "6" else (state, vals)
        seen: dict[str, int] = {}
        for c in sorted((ws.nodes[k] for k in ws.child_ids(n.id)),
                        key=lambda k: (k.cls, k.name, k.id)):
            if c.cls in RESULT_WRAPPERS:
                wraps.append(c.name)
                continue
            label = c.name
            seen[label] = seen.get(label, 0) + 1
            if seen[label] > 1:
                label = f"{label} #{seen[label]}"
            walk(c, f"{prefix}{label} · ")

    walk(node, "")
    sig["Saved results"] = ("", tuple(sorted(wraps)))
    return sig


def deep_rows(sa: dict, sb: dict) -> list[tuple[str, str, str]]:
    """(label, side-a display, side-b display) for every deep_signature
    difference — the model/weather duel's red rows. Empty = same content,
    safe to dedup silently. '—' marks an attr absent on that side,
    '(default)' a state-6 entry; the state code is appended only when it is
    what differs (same stored value, different state)."""
    def disp(e, other):
        if e is None:
            return "—"
        st, vals = e
        if st == "6":
            return "(default)"
        v = ", ".join(vals) if vals else "(empty)"
        if other is not None and other[0] != st and other[1] == vals:
            return f"{v} [state {st}]"
        return v
    out = []
    for k in sorted(set(sa) | set(sb), key=str.lower):
        ea, eb = sa.get(k), sb.get(k)
        if ea != eb:
            out.append((k, disp(ea, eb), disp(eb, ea)))
    return out


def is_pure(node: "Node") -> bool:
    """A material is Pure iff its streamType carries PureComponent == 1.

    Component count is NOT a reliable test: a mixture may be defined with a
    single component (e.g. to align a composition to a model name), and PHAST
    still flags it PureComponent == 0.
    """
    return node.attrs.get("PureComponent") == "1"


def outline(ws: "Workspace") -> list[View]:
    """Curated top-level presentation of a workspace, in display order:

        Studies (all Projects, A-Z)
        Materials (= the DNV Physical Properties System), split into Pures / Mixtures
        Global Weathers
        Parameters

    Graph/GIS/raster preference nodes are intentionally omitted. Deeper levels
    (inside a Study or a material) fall back to the raw containment tree.
    """
    out: list[View] = []
    root_kids = ws.child_ids(ws.root)

    def first(cls: str) -> Node | None:
        return next((n for n in ws.nodes.values() if n.cls == cls), None)

    projects = sorted((ws.nodes[c] for c in root_kids if ws.nodes[c].cls == "Project"),
                      key=lambda n: n.name.lower())
    if projects:
        out.append(View("Studies", "group", [p.id for p in projects], children=[
            View(p.name, "study", [p.id], real_id=p.id,
                 count=len(study_models(ws, p.id))) for p in projects],
            count=len(projects)))

    sysn = first("system")
    if sysn is not None:
        sts = [n for n in ws.nodes.values() if n.cls == "streamType"]
        pures = sorted((st for st in sts if is_pure(st)), key=lambda n: n.name.lower())
        mixes = sorted((st for st in sts if not is_pure(st)), key=lambda n: n.name.lower())
        frozen = frozen_chemicals(ws)
        # For a pure, the material name is the chemical name (verified 1:1).
        pure_rows = [View(st.name, "pure", [st.id], real_id=st.id, frozen=st.name in frozen)
                     for st in pures]
        mix_rows = [View(st.name, "mixture", [st.id], real_id=st.id,
                         count=len(components(ws, st))) for st in mixes]
        out.append(View("Materials", "group", [sysn.id], real_id=sysn.id, children=[
            View("Pures", "group", [st.id for st in pures], children=pure_rows,
                 count=len(pures)),
            View("Mixtures", "group", [st.id for st in mixes], children=mix_rows,
                 count=len(mixes)),
        ]))

    # the GLOBAL weather folder is the root-parented one — a study can carry
    # its own WeatherFolder (local weathers, like Local Parameters), which
    # must not be picked up here
    wf = next((n for n in ws.nodes.values()
               if n.cls == "WeatherFolder" and n.parent == ws.root), None)
    if wf is not None:
        nweather = sum(1 for c in ws.child_ids(wf.id) if ws.nodes[c].cls == "Weather")
        out.append(View(wf.name or "Global Weathers", "weather", [wf.id], real_id=wf.id,
                        count=nweather))

    ps = next((ws.nodes[c] for c in root_kids if ws.nodes[c].cls == "ParameterSet"), None)
    if ps is not None:
        # labelled "Global Parameters" (file says just "Parameters") to
        # distinguish it from the studies' Local Parameters (user call)
        out.append(View("Global Parameters", "params", [ps.id], real_id=ps.id))

    return out


def study_models(ws: "Workspace", project_id: int) -> list["Node"]:
    """A Study's models (Vessels/Sources) sorted A-Z. Omits the per-study
    Local Parameters (ParameterSet) and local Weather nodes (direct Project
    children, pinned by Sample_LocalWeathers) — the GUI shows those as
    their own rows, not as models."""
    kids = [ws.nodes[c] for c in ws.child_ids(project_id)
            if ws.nodes[c].cls not in ("ParameterSet", "WeatherFolder",
                                       "Weather")]
    return sorted(kids, key=lambda n: n.name.lower())


def _child(ws: "Workspace", nid: int, cls: str) -> "Node | None":
    for c in ws.child_ids(nid):
        if ws.nodes[c].cls == cls:
            return ws.nodes[c]
    return None


def _f(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _note(ws: "Workspace", node: "Node") -> str:
    """The user note on a node (its child `Notes` object's SA text), or '' if none."""
    n = _child(ws, node.id, "Notes")
    return " ".join(n.arrays.get("Notes", [])).strip() if n else ""


note = _note   # public: the GUI shows a Pure's note as its only child row


def _clean(v):  # a plausible hand-entered value: within PHAST's float artifact of a
    return abs(v - round(v, 2)) < 2e-3   # <=2-decimal number (users rarely exceed 2;
    # >4 decimals means the wrong basis or a conversion artifact). Absorbs the
    # sporadic x.99999 / x.10001 artifacts (~1e-3) but rejects converted values (~3e-3+).


class Field(NamedTuple):
    label: str
    value: str
    # "" normal | "default" = left at PHAST default (green) | "input" = the
    # user-entered value of the Mass/Volume pair (bold).
    state: str = ""


_BUNDLED_MW = None            # name -> MW, snapshot extracted from a PHAST material DB
_EXTRA_MW: dict = {}         # merged from user-loaded material databases


def _bundled_mw() -> dict:
    global _BUNDLED_MW
    if _BUNDLED_MW is None:
        try:
            with open(os.path.join(os.path.dirname(__file__), "mw_table.json"), encoding="utf-8") as f:
                _BUNDLED_MW = json.load(f)
        except OSError:
            _BUNDLED_MW = {}
    return _BUNDLED_MW


def load_material_db(path: str) -> int:
    """Merge molecular weights from a PHAST material database (.xpu/.psu) so a
    site's custom/pseudo-components are covered. Overrides the bundled snapshot
    (but not a study file's own frozen MWs). Returns how many chemicals it added.
    """
    _EXTRA_MW.update(parse(path).mw_by_component)
    return len(_EXTRA_MW)


def mw_lookup(ws: "Workspace") -> dict:
    """Name -> MW for composition-basis detection. Precedence: this file's frozen
    MWs > user-loaded material DB > bundled snapshot."""
    return {**_bundled_mw(), **_EXTRA_MW, **ws.mw_by_component}


def components(ws: "Workspace", st: "Node") -> list[str]:
    """Component (chemical) names under a streamType's ComponentFolder."""
    return [ws.nodes[c].name
            for cf in ws.child_ids(st.id) if ws.nodes[cf].cls == "ComponentFolder"
            for c in ws.child_ids(cf) if ws.nodes[c].cls == "component"]


def _composition(ws: "Workspace", st: "Node", dual: bool = False,
                 normalize: bool = False) -> tuple[str, list[tuple[str, str]]]:
    """(basis, [(component, %)] A-Z) for a streamType.

    Basis is decided by molecular-weight weighting: whichever of the mole-amount
    sum or the mass (mole*MW) sum is nearer normalised (~1/~100) is the entered
    basis (the other lands wildly off), and those percentages are shown. Truly
    normalised compositions sum to 100/1 within ~0.001% (float artifacts). If the
    detected basis's sum is off by >0.1% *and* a majority of its raw values look
    hand-entered (near a 2-decimal number, per _clean), that's a
    correct-basis-but-not-normalised entry (a real summation miss) — the basis
    carries a "sums to N%" data-check flag, e.g. "mass %, sums to 99.5%".
    'basis uncertain' when the sum is off and the values don't look hand-entered
    either, or a component's MW is unknown.

    `dual=True` (top-level Mixtures view): rows are (component, mole %, mass %)
    column triples for a table display, entered basis always filled. The opposite
    basis is only derivable when the composition is complete: a summation miss
    means the missing fraction's MW is unknown, so the opposite basis of the
    *whole* mixture is undefined — flagged/uncertain mixtures show "-" there
    (the header flag explains).

    `normalize=True` (model Input/Material view — what the model effectively
    uses): a summation miss is renormalised to 100 over the entered components
    (the missing fraction deliberately discarded), which makes the opposite
    basis well-defined again — both columns filled, the "sums to N%" flag kept
    on the basis label as the audit trail. The true entered values remain in
    the (non-normalized) Mixtures view. 'basis uncertain' rows are unaffected.
    """
    comps = components(ws, st)
    stream = _child(ws, st.id, "stream")
    total = next((ws.nodes[p] for p in ws.child_ids(stream.id)
                  if ws.nodes[p].cls == "phase" and ws.nodes[p].name == "total"), None) if stream else None
    moles = [float(a) for a in total.arrays.get("moleAmount", [])] if total else []

    def dev(s):  # relative deviation from the nearer of 1 / 100
        return min(abs(s - 1.0) / 1.0, abs(s - 100.0) / 100.0)

    basis, values = "basis uncertain", [None] * len(comps)
    alt, unit = None, "mole"   # opposite-basis values (when derivable) + which basis `values` is
    if len(comps) == 1:
        basis, values, alt = "mole %", [100.0], [100.0]
    elif len(moles) == len(comps) and comps:
        mole_sum = sum(moles)
        mws = [mw_lookup(ws).get(c) for c in comps]
        if all(m is not None for m in mws):
            masses = [a * m for a, m in zip(moles, mws)]
            # basis = whichever sum is nearer normalised (the other is wildly off)
            who, raw, s = (("mole %", moles, mole_sum) if dev(mole_sum) <= dev(sum(masses))
                           else ("mass %", masses, sum(masses)))
            unit = who.split()[0]
            scale = 100 if abs(s - 1) <= abs(s - 100) else 1   # fraction vs % basis
            if dev(s) <= 0.001:               # sums to 100/1 -> normalise for display
                basis = who
                if s:
                    values = [v / s * 100 for v in raw]
                    other = masses if who == "mole %" else moles
                    if sum(other):
                        alt = [v / sum(other) * 100 for v in other]
            elif dev(s) <= 0.5 and sum(_clean(v * scale) for v in raw) * 2 >= len(raw):
                basis = f"{who}, sums to {s * scale:.4g}%"   # a real summation miss
                if normalize:   # what the model uses: renormalise + convert
                    values = [v / s * 100 for v in raw]
                    other = masses if who == "mole %" else moles
                    if sum(other):
                        alt = [v / sum(other) * 100 for v in other]
                else:           # what the user entered: the true values
                    values = [v * scale for v in raw]
                    # no alt: the missing fraction's MW is unknown, so the
                    # opposite basis of the whole mixture is undefined
            elif s:                           # basis uncertain -> normalised best guess
                values = [v / s * 100 for v in raw]
        elif mole_sum:  # some MW unknown -> can't weigh; show mole %, mark uncertain
            values = [a / mole_sum * 100 for a in moles]

    def fmt(v):
        return f"{v:.2f}%" if v is not None else "-"
    if dual:   # (component, mole %, mass %) — entered basis filled, opposite when derivable
        rows = [(c, *((fmt(v), fmt(alt[i] if alt else None)) if unit == "mole"
                      else (fmt(alt[i] if alt else None), fmt(v))))
                for i, (c, v) in enumerate(zip(comps, values))]
    else:
        rows = [(c, fmt(v)) for c, v in zip(comps, values)]
    rows.sort(key=lambda r: r[0].lower())
    return (basis, rows)


def weather_fields(ws: "Workspace", node: "Node", units=None) -> list[Field]:
    """Ordered display fields for a Weather node. Wind speed + Pasquill are on the
    Weather node; the rest on its WeatherParameters child. `-` where absent."""
    if node.cls != "Weather":
        return []
    units = units or DEFAULT_UNITS
    wp = _child(ws, node.id, "WeatherParameters")

    def q(n, attr, quantity):
        v = _f(n.attrs.get(attr)) if n else None
        if v is None:
            return "-"
        conv, label = units[quantity]
        return f"{conv(v):.4g} {label}"

    pi = node.attrs.get("PasqIndex")
    hum = _f(wp.attrs.get("Humidity")) if wp else None
    sf = _f(wp.attrs.get("SolarFlux")) if wp else None      # stored W/m² -> kW/m²
    return [
        Field("Wind Speed", q(node, "WindSpeed", "wind")),
        Field("Atmospheric Temperature", q(wp, "AtmosTemp", "temperature")),
        Field("Relative Humidity", f"{hum * 100:.1f}%" if hum is not None else "-"),
        Field("Solar Radiation Flux", f"{sf / 1000:.4g} kW/m²" if sf is not None else "-"),
        Field("Pasquill Stability", PASQUILL.get(int(pi), f"index {pi}") if pi else "-"),
        Field("Surface Temp. Dispersion", q(wp, "SurfaceTemp", "temperature")),
        Field("Surface Temp. Pool", q(wp, "BundTemp", "temperature")),
        Field("Note", _note(ws, node) or "-"),   # user note, last
    ]


def material_rows(ws: "Workspace", st: "Node", dual: bool = False,
                  normalize: bool = False) -> tuple[str, list[tuple]]:
    """(basis, component rows A-Z + trailing Note) for a streamType. Shared by the
    model's Material node (dual + normalized) and the top-level Materials/Mixtures
    list (dual, true entered values). With dual=True component rows are
    (name, mole %, mass %) triples for a table display; the Note row stays a
    (label, text) pair in either mode."""
    basis, rows = _composition(ws, st, dual, normalize)
    return basis, rows + [("Note", _note(ws, st) or "-")]


def material_of(ws: "Workspace", node: "Node") -> "Node | None":
    """The streamType (material) a Vessel/Source uses, resolved via
    ModelMaterial.StreamGuid -> the stream's guidHandle. None if unresolvable."""
    if node.cls not in ("Vessel", "Source"):
        return None
    mm = _child(ws, node.id, "ModelMaterial")
    return ws.stream_by_guid.get(mm.attrs.get("StreamGuid")) if mm else None


def model_material(ws: "Workspace", node: "Node") -> tuple[str, list[tuple]]:
    """(material label, composition rows A-Z + Note) for a Vessel/Source.

    Resolved via material_of(). The label is the mixture (or, for a pure,
    chemical) name plus the detected composition basis, e.g. "005-051 (mass %)".
    Rows are dual + normalized (name, mole %, mass %) triples — what the model
    effectively uses (a summation miss is renormalised; the flag stays on the
    label). Returns ("-", []) if the material can't be resolved.
    """
    st = material_of(ws, node)
    if st is None:
        return ("-", [])
    basis, rows = material_rows(ws, st, dual=True, normalize=True)
    return (f"{st.name} ({basis})", rows)


def study_of(ws: "Workspace", node: "Node") -> str:
    """Name of the Project (Study) a model sits under, '' if none."""
    n = node
    while n is not None and n.cls != "Project":
        n = ws.nodes.get(n.parent)
    return n.name if n is not None else ""


def find_material(ws: "Workspace", name: str) -> "Node | None":
    """The streamType with this name (case-insensitive) — cross-file identity
    match for comparison. Materials link by name/GUID, not pointers, so name is
    the natural key. Identity, not equality: same-named materials can differ."""
    low = name.lower()
    return next((n for n in ws.by_class("streamType") if n.name.lower() == low), None)


def find_weather(ws: "Workspace", name: str) -> "Node | None":
    """The Weather node with this name (case-insensitive) — cross-file identity
    match for comparison."""
    low = name.lower()
    return next((n for n in ws.by_class("Weather") if n.name.lower() == low), None)


def find_model(ws: "Workspace", name: str, study: str = "") -> "Node | None":
    """The Vessel/Source with this name (case-insensitive) — cross-file identity
    match. Model names can repeat across Studies, so a match inside the
    same-named Study wins; otherwise the first name match."""
    low = name.lower()
    cands = [n for n in ws.by_class("Vessel") + ws.by_class("Source")
             if n.name.lower() == low]
    same = [n for n in cands if study_of(ws, n).lower() == study.lower()]
    return (same or cands or [None])[0]


def model_inputs(ws: "Workspace", node: "Node", units=None) -> list[Field]:
    """Ordered release-condition Fields for a Vessel/Source, for display.

    Both types show the same field list; a value absent for that type shows '-'.
    A Vessel reads vessel conditions from its Discharge child; a user-defined
    Source has no Discharge (Pressure/Volume/Leak Size don't apply) and reads
    Temperature/State/Mass from its Dispersion object. Stored values are SI;
    `units` (a UNIT_SYSTEMS entry, default metric) sets the display units.
    Mass/Volume: PHAST stores both but only one is the user's input (attr flags 7,
    shown bold); the other it computes (flags 1). Returns [] for non-model nodes.
    """
    if node.cls not in ("Vessel", "Source"):
        return []
    units = units or DEFAULT_UNITS
    disc = _child(ws, node.id, "Discharge")
    dp = _child(ws, node.id, "DischargeParameters")
    bld = _child(ws, node.id, "Building")
    disp = _child(ws, node.id, "Dispersion")
    is_vessel = node.cls == "Vessel"

    def enum(n, attr, mp):
        if n and attr in n.attrs:
            return mp.get(int(n.attrs[attr]), f"code {int(n.attrs[attr])}")
        return None

    def q(n, attr, quantity):  # convert a stored SI value into the chosen units
        v = _f(n.attrs.get(attr)) if n and attr in n.attrs else None
        if v is None:
            return "-"
        if v <= NULL_SENTINEL:   # PHAST's null/stale marker — not a real value
            return "Unknown"
        conv, label = units[quantity]
        return f"{conv(v):.4g} {label}"

    def inv_state(attr):  # bold the user-entered inventory basis; green a default
        fl = disc.aflags.get(attr) if disc else None
        return "input" if fl == "7" else "default" if fl == "6" else ""

    def saturated(attr):  # a Pressure/Temperature PHAST computed (flag 1) is the
        return is_vessel and disc and disc.aflags.get(attr) == "1"  # saturated one

    rows = [Field("Type", (enum(disc, "EventCode", SCENARIO_TYPES) or "-") if is_vessel
                  else "User-defined source")]
    rows.append(Field("Material", model_material(ws, node)[0]))  # expandable in the GUI
    # Pressure: "Ambient" when VesselCode 0; "(saturated)" when computed (flag 1).
    if is_vessel and disc and disc.attrs.get("VesselCode") == "0":
        rows.append(Field("Pressure", "Ambient"))
    else:
        pv = q(disc, "Pressure", "pressure")
        rows.append(Field("Pressure", pv + " (saturated)" if saturated("Pressure")
                          and pv != "-" else pv))
    tv = q(disc if is_vessel else disp, "Temperature" if is_vessel else "Temperatures",
           "temperature")
    rows.append(Field("Temperature", tv + " (saturated)" if saturated("Temperature")
                      and tv != "-" else tv))
    # State: flag 1 = a placeholder/stale phase, not real data — every real
    # model stores it at 7 (big-file scan); the null sample's never-run Source
    # is the state-1 shape. Our writer stales a Vessel's PhaseCode the same
    # way when its P/T are edited.
    st_holder = disc if is_vessel else disp
    st_attr = "PhaseCode" if is_vessel else "PhaseCodes"
    sv = enum(st_holder, st_attr, RELEASE_STATES)
    if sv is not None and st_holder.aflags.get(st_attr) == "1":
        sv = "Unknown"
    # "Saturated Liquid" material state (Discharge.VesselCode == 2, pinned by
    # Sample_PressureAndTemperatureOptions) IS a saturated liquid by definition,
    # so the phase is Liquid regardless of the stored PhaseCode — which PHAST may
    # leave at 0/Vapor (5 of the big file's 10 VesselCode-2 vessels do).
    if is_vessel and disc and disc.attrs.get("VesselCode") == "2":
        sv = "Liquid"
    rows.append(Field("State", sv or "-"))
    rows.append(Field("Mass", q(disc if is_vessel else disp, "Inventory", "mass"),
                      inv_state("Inventory") if is_vessel else ""))
    rows.append(Field("Volume", q(disc, "VolumeInventory", "volume"),
                      inv_state("VolumeInventory") if is_vessel else ""))
    rows.append(Field("Leak Size", q(disc, "HoleDiameter", "leak")))
    # Height: flags 6 = PHAST default (1 m, green); 7 = user-set; else '-'.
    if dp and dp.aflags.get("Elevation") == "6":
        conv, label = units["height"]
        rows.append(Field("Height", f"{conv(1.0):.4g} {label} (default)", "default"))
    else:
        rows.append(Field("Height", q(dp, "Elevation", "height")))
    rows.append(Field("Direction", enum(bld, "Direction", RELEASE_DIRECTIONS) or "-"))
    return rows   # the user note is its own row after Bund (note()), not here


# Parameter-category attrs that are bookkeeping, not parameters ("Expanded"
# = the PHAST GUI's remembered tree-expansion state; it sits at state 7 on
# the global DispersionRefData in every file, incl. untouched ones)
PARAM_INTERNAL = {"RunState", "ChildIndex", "Expanded"}


def _split_camel(name: str) -> str:
    """'MaxReleaseDuration' -> 'Max Release Duration'; runs of capitals stay
    together ('LFLFracToFinish' -> 'LFL Frac To Finish')."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)


def param_categories(ws: "Workspace", ps_node: "Node") -> list["Node"]:
    """The *RefData parameter-category nodes under a ParameterSet, file order
    (the global root set has all 14; a study's Local Parameters holds only the
    categories locally overridden — empty by default). Pinned by
    Sample_EmptyStudy / ...GlobalParamChange / ...AddLocalParam."""
    return [ws.nodes[c] for c in ws.child_ids(ps_node.id)
            if ws.nodes[c].cls.endswith("RefData")]


def param_rows(ws: "Workspace", refdata: "Node") -> list[Field]:
    """Display Fields for one parameter category. State 7 = user-modified
    (value shown, bold); state 6 = left at PHAST default — the STORED value is
    a placeholder (0), NOT the real default (PHAST substitutes its own at
    load), so it renders as the word "default" (green), never as the bogus 0.
    Values are raw SI numbers (no per-parameter unit table exists here)."""
    out = []
    for attr, val in refdata.attrs.items():
        if attr in PARAM_INTERNAL or refdata.aflags.get(attr) == "1":
            continue
        if refdata.aflags.get(attr) == "7":
            try:
                shown = f"{float(val):.6g}"
            except ValueError:
                shown = val
            out.append(Field(_split_camel(attr), shown, "input"))
        else:
            out.append(Field(_split_camel(attr), "default", "default"))
    return out


def local_params(ws: "Workspace", project_id: int) -> "Node | None":
    """A study's 'Local Parameters' ParameterSet child (None if absent).
    Its categories (param_categories) are empty unless the study carries
    local overrides."""
    return next((ws.nodes[c] for c in ws.child_ids(project_id)
                 if ws.nodes[c].cls == "ParameterSet"), None)


def modified_params(ws: "Workspace", ps_node: "Node") -> int:
    """How many parameters under a ParameterSet are user-modified (state 7)."""
    return sum(1 for cat in param_categories(ws, ps_node)
               for f in param_rows(ws, cat) if f.state == "input")


def modified_param_attrs(ws: "Workspace", refdata: "Node") -> list[tuple]:
    """[(attr, display label, display value)] for a category's user-modified
    (state-7) parameters, in file order — the copyable/transferable content
    (defaults are placeholders, never transferred individually)."""
    out = []
    for f in param_rows(ws, refdata):
        if f.state != "input":
            continue
        attr = next(a for a in refdata.attrs if _split_camel(a) == f.label)
        out.append((attr, f.label, f.value))
    return out


def local_weathers(ws: "Workspace", project_id: int) -> list["Node"]:
    """A study's own local Weather nodes — DIRECT children of the Project,
    no folder wrapper (pinned by Sample_LocalWeathers.PSU: two studies,
    'New Weather'/'New Weather 2' each Project-parented). They render/edit
    like Global Weathers and travel inside the Project subtree on both
    writer paths."""
    return [ws.nodes[c] for c in ws.child_ids(project_id)
            if ws.nodes[c].cls == "Weather"]


def model_location(ws: "Workspace", node: "Node") -> tuple[bool, float, float]:
    """(has_location, East, North) for a Vessel/Source, coords in SI metres.

    The map position lives on the model's Geometry child as single-element
    Xcoords/Ycoords arrays (East/North). has_location = either coordinate is
    non-zero. Pinned by Sample_Location.PSU: 'VesselLocation' = 45.72 / 76.2 m
    (150 / 250 ft), 'VesselNoLocation' = 0 / 0. Clearing a location writes 0
    into both (arrays stay, state kept) — the VesselNoLocation shape."""
    if node.cls not in ("Vessel", "Source"):
        return False, 0.0, 0.0
    geom = _child(ws, node.id, "Geometry")
    if geom is None:
        return False, 0.0, 0.0
    east = _f(geom.arrays["Xcoords"][0]) if geom.arrays.get("Xcoords") else 0.0
    north = _f(geom.arrays["Ycoords"][0]) if geom.arrays.get("Ycoords") else 0.0
    east, north = east or 0.0, north or 0.0
    return (east != 0.0 or north != 0.0), east, north


def model_bund(ws: "Workspace", node: "Node", units=None) -> tuple[bool, list[Field]]:
    """(has_bund, [Bund Area, Bund Height, Eq. Bund Rad.]) for a Vessel/Source.

    Bund yes/no = LocationData.Dike == 1. The area is LocationData.DikeArea
    (m² — the attribute only exists once a bund is set) and the height the
    model's PoolVapnParameters.BundHeight (m). Eq. Bund Rad. is NOT stored: it
    is the radius of the circle with the bund's area, sqrt(area/pi), derived
    here for display. No bund -> all three fields '-'. Confirmed against
    Sample_Bund.PSU (vessel 'Bund': 123 m² / 0.5 m; vessel 'NoBund').
    """
    if node.cls not in ("Vessel", "Source"):
        return False, []
    units = units or DEFAULT_UNITS
    loc = _child(ws, node.id, "LocationData")
    if not (loc and loc.attrs.get("Dike") == "1"):
        return False, [Field("Bund Area", "-"), Field("Bund Height", "-"),
                       Field("Eq. Bund Rad.", "-")]
    pvp = _child(ws, node.id, "PoolVapnParameters")

    def q(v, quantity):
        if v is None:
            return "-"
        conv, label = units[quantity]
        return f"{conv(v):.4g} {label}"

    def st(n, attr):   # bold user-set, green left-at-default (as elsewhere)
        return {"7": "input", "6": "default"}.get(n.aflags.get(attr, "") if n else "", "")

    area = _f(loc.attrs.get("DikeArea"))
    height = _f(pvp.attrs.get("BundHeight")) if pvp else None
    rad = math.sqrt(area / math.pi) if area is not None and area >= 0 else None
    rv = q(rad, "height")
    return True, [Field("Bund Area", q(area, "area")),   # not bolded (user call)
                  Field("Bund Height", q(height, "height"), st(pvp, "BundHeight")),
                  Field("Eq. Bund Rad.", rv + (" (derived)" if rv != "-" else ""))]


# label, Vessel attr (DischargeResults), Source attr (Dispersion), unit quantity
# (None = dimensionless, e.g. Liquid Fraction). Vessel values live on a
# DischargeResults node (present only if run + saved); Source values on the
# Dispersion object. Confirmed equal via Sample_LinkedSource.PSU (Discharge
# Velocity = final velocity, not orifice).
_DISCHARGE_FIELDS = [
    ("Release Rate", "AvgMassFlows", "ReleaseRates", "rate"),
    ("Discharge Velocity", "AvgFinalVelocities", "Velocities", "velocity"),
    ("Liquid Fraction", "AvgLiquidFractions", "LiquidFractions", None),
    ("Duration of Discharge", "AvgReleaseDurations", "Durations", "time"),
]


# A model's saved results live ONLY under wrapper children of these classes
# (one wrapper per calculation x weather, e.g. "Jet Fire Summer Day Results";
# payload classes all end in *Results). Verified across all 537 big-file
# models: nothing result-like exists anywhere else. Wrappers carry PS
# pointers to the Weather/ParameterSet/MaterialSet they were computed under.
RESULT_WRAPPERS = ("Success", "NoResult")


def result_wrappers(ws: "Workspace", node: "Node") -> list["Node"]:
    """A Vessel/Source's result wrapper children (its entire saved results).
    PHAST deletes these outright when an input changes without a re-run — it
    never writes stale results (pinned by Sample_SavedResults, run+saved 8
    wrappers, vs Sample_NoSavedResults, same file changed + saved without
    re-running: zero wrappers, model RunState identical in both — RunState is
    NOT the staleness signal, wrapper presence is)."""
    return [ws.nodes[c] for c in ws.child_ids(node.id)
            if ws.nodes[c].cls in RESULT_WRAPPERS]


NON_DISCHARGE = "\x00non-discharge"   # strip-spec marker (see write_psu): drop
                                      # every result wrapper EXCEPT the
                                      # discharge ones — a Vessel's discharge
                                      # calc depends only on P/T/inventory/
                                      # leak size, so Height/Direction/Bund
                                      # edits leave those results valid


def is_discharge_wrapper(ws: "Workspace", wrapper: "Node") -> bool:
    """True if a result wrapper holds the discharge calculation's results
    (a DischargeResults payload, e.g. 'Pipe/Orifice <weather> Results')."""
    return any(ws.nodes[i].cls == "DischargeResults"
               for i in ws.subtree(wrapper.id))


def wrapper_weather(ws: "Workspace", wrapper: "Node") -> str | None:
    """The name of the Weather a result wrapper was computed under (its
    `Weather` PS pointer -> that node's name), for per-weather result removal.
    The wrapper's display name also embeds it ("Jet Fire Summer Day Results"),
    but the pointer is the reliable key."""
    wid = next((t for a, t in wrapper.refs if a == "Weather"), None)
    n = ws.nodes.get(wid) if wid is not None else None
    return n.name if n is not None else None


def _wrapper_dropped(is_disch: bool, wname: str | None, spec) -> bool:
    """Whether one result wrapper is dropped by a strip spec (True = all;
    a set = weather names and/or NON_DISCHARGE). The single predicate behind
    write_psu's stripping AND the GUI's post-save results-icon preview."""
    if spec is True:
        return True
    if not spec:
        return False
    return (NON_DISCHARGE in spec and not is_disch) or wname in spec


def results_summary(ws: "Workspace", node: "Node", spec=None, present=None):
    """(has discharge results, {weather names with non-discharge results})
    for a Vessel/Source — the results glyphs' data. `spec` optionally
    applies a write_psu strip spec first, giving what a save would KEEP.
    `present` = lower-cased weather names that exist at the destination: a
    wrapper computed under a weather NOT in it counts as absent (its case
    won't exist in the output, so the result is unusable there); None = no
    filter. Per-wrapper facts are cached on the workspace (loaded files are
    immutable)."""
    info = ws.res_cache.get(node.id)
    if info is None:
        info = ws.res_cache[node.id] = [
            (is_discharge_wrapper(ws, x), wrapper_weather(ws, x))
            for x in result_wrappers(ws, node)]
    disch, wx = False, set()
    for is_disch, wname in info:
        if _wrapper_dropped(is_disch, wname, spec):
            continue
        if present is not None and wname is not None \
                and wname.lower() not in present:
            continue
        if is_disch:
            disch = True
        elif wname:
            wx.add(wname)
    return disch, wx


def model_weather_names(ws: "Workspace", node: "Node") -> set[str]:
    """The weather cases applicable to a model: the global folder's weathers
    plus its study's local weathers — the denominator for 'complete weather
    results' in the results icons."""
    wf = next((ws.nodes[c] for c in ws.child_ids(ws.root)
               if ws.nodes[c].cls == "WeatherFolder"), None)
    names = {ws.nodes[c].name for c in ws.child_ids(wf.id)
             if ws.nodes[c].cls == "Weather"} if wf is not None else set()
    p = node
    while p is not None and p.cls != "Project":
        p = ws.nodes.get(p.parent)
    if p is not None:
        names |= {x.name for x in local_weathers(ws, p.id)}
    return names


def is_linked_source(ws: "Workspace", node: "Node") -> bool:
    """True if a Source was generated from a Vessel (vs. created manually).

    Keyed on Dispersion.UseBurstPressure == 1 with a stored BurstPressure: a
    vessel-generated source captures the origin vessel's release pressure, a
    manual one does not. There is no explicit pointer to the origin vessel in the
    file, so this identifies *that* it came from a vessel, not which one.
    Confirmed against Sample_LinkedSource.PSU vs Sample_Source.PSU.
    """
    if node.cls != "Source":
        return False
    disp = _child(ws, node.id, "Dispersion")
    return bool(disp and disp.attrs.get("UseBurstPressure") == "1"
                and "BurstPressure" in disp.attrs)


def _fmt_field(val, quantity, units) -> str:
    if val is None:
        return "-"
    if val <= NULL_SENTINEL:   # PHAST's null/stale marker — a stale Discharge
        return "-"             # value renders like an absent one (user call;
                               # Input-side staleness says "Unknown" instead)
    if quantity is None:
        return f"{val:.4g}"
    conv, unit = units[quantity]
    return f"{conv(val):.4g} {unit}"


def model_discharge(ws: "Workspace", node: "Node", units=None) -> list[Field]:
    """Discharge (release) results for a Vessel/Source. Missing values show '-'.

    Vessels only carry these if the file was run and results saved; Sources have
    them the majority of the time (they define the release directly). For a
    Source this is its FIRST discharge segment — the full per-segment view is
    source_segments(). `units` is a UNIT_SYSTEMS entry (default metric).
    """
    if node.cls not in ("Vessel", "Source"):
        return []
    units = units or DEFAULT_UNITS
    is_vessel = node.cls == "Vessel"
    if is_vessel:
        holder = next((ws.nodes[n] for n in ws.subtree(node.id)
                       if ws.nodes[n].cls == "DischargeResults"), None)
    else:
        holder = _child(ws, node.id, "Dispersion")
    rows = []
    for label, v_attr, s_attr, quantity in _DISCHARGE_FIELDS:
        val = _f(holder.attrs.get(v_attr if is_vessel else s_attr)) if holder else None
        rows.append(Field(label, _fmt_field(val, quantity, units)))
    return rows


def source_segments(ws: "Workspace", node: "Node", units=None) -> list[list[Field]]:
    """Per-segment discharge Fields for a user-defined Source, one list per
    discharge segment. A Source's Dispersion arrays are index-aligned, one
    element per segment — usually one or two, uncapped (pinned by big-file
    Source '010-009\\PCA' under '1-Horizontal Impingement': ReleaseRates
    [44.66, 20.0]). Fields and their order come from SEGMENT_EDITS (mirrors
    PHAST's segment table): State, Release Rate, Discharge Velocity,
    Temperature (Dispersion.Temperatures — PHAST's "Final Temperature"),
    Liquid Fraction, Duration. The Input section's Temperature/State mirror
    segment 1. Vessels average their release into DischargeResults
    (model_discharge) and return [] here.
    """
    if node.cls != "Source":
        return []
    units = units or DEFAULT_UNITS
    disp = _child(ws, node.id, "Dispersion")
    arrs = disp.arrays if disp else {}
    n = max((len(arrs.get(a, ())) for a, _ in SEGMENT_EDITS.values()), default=0)

    def el(attr, k):
        v = arrs.get(attr, ())
        return v[k] if k < len(v) else None
    out = []
    for k in range(n):
        seg = []
        for label, (attr, kind) in SEGMENT_EDITS.items():
            raw = el(attr, k)
            if kind == "state":
                sv = (RELEASE_STATES.get(int(raw), f"code {raw}")
                      if raw is not None else "-")
                if raw is not None and disp.aflags.get(attr) == "1":
                    sv = "Unknown"   # placeholder/stale phase (see model_inputs)
                seg.append(Field(label, sv))
            else:
                seg.append(Field(label, _fmt_field(_f(raw), kind, units)))
        out.append(seg)
    return out


# --------------------------------------------------------------------------
# Staged-object edits (the GUI's right-click "Edit…" in the New File column).
# Materials are deliberately not editable. Display label -> (holder child
# class or None = the node itself, attribute, kind); kind is a UNIT_SYSTEMS
# quantity or one of: "direction"/"pasquill" (enum), "percent" (stored
# fraction), "kw" (stored W/m², shown kW/m²), "note" (child Notes SA array).

EDIT_ENUMS = {"direction": RELEASE_DIRECTIONS, "pasquill": PASQUILL,
              "state": RELEASE_STATES}
MODEL_EDITS = {
    "Pressure":    ("Discharge", "Pressure", "pressure"),
    "Temperature": ("Discharge", "Temperature", "temperature"),  # Vessel only:
    # a Source's Temperature/State live per segment (SEGMENT_EDITS); its Input
    # rows mirror segment 1 and are not directly editable.
    "Leak Size":   ("Discharge", "HoleDiameter", "leak"),
    # Mass/Volume (Vessel only — a Source has no Discharge child, so the
    # lookup gates itself): editing one makes it the user-entered basis
    # (state 7, bold); the GUI stales the other + the derived discharge
    # Duration on save (see save_new's dependent handling).
    "Mass":        ("Discharge", "Inventory", "mass"),
    "Volume":      ("Discharge", "VolumeInventory", "volume"),
    "Height":      ("DischargeParameters", "Elevation", "height"),
    "Direction":   ("Building", "Direction", "direction"),
    "Bund Area":   ("LocationData", "DikeArea", "area"),
    "Bund Height": ("PoolVapnParameters", "BundHeight", "height"),
    "Note":        (None, "Notes", "note"),
}
# One discharge segment of a Source (addressed "Segment N · <label>"): the
# Dispersion arrays ARE the release definition, so all six are editable.
# kind None = dimensionless (plain number). Insertion order = the segment's
# display order, mirroring PHAST's own segment table.
SEGMENT_EDITS = {
    "State":                 ("PhaseCodes", "state"),
    "Release Rate":          ("ReleaseRates", "rate"),
    "Discharge Velocity":    ("Velocities", "velocity"),
    "Temperature":           ("Temperatures", "temperature"),
    "Liquid Fraction":       ("LiquidFractions", None),
    "Duration of Discharge": ("Durations", "time"),
}
WEATHER_EDITS = {
    "Wind Speed":               (None, "WindSpeed", "wind"),
    "Atmospheric Temperature":  ("WeatherParameters", "AtmosTemp", "temperature"),
    "Relative Humidity":        ("WeatherParameters", "Humidity", "percent"),
    "Solar Radiation Flux":     ("WeatherParameters", "SolarFlux", "kw"),
    "Pasquill Stability":       (None, "PasqIndex", "pasquill"),
    "Surface Temp. Dispersion": ("WeatherParameters", "SurfaceTemp", "temperature"),
    "Surface Temp. Pool":       ("WeatherParameters", "BundTemp", "temperature"),
    "Note":                     (None, "Notes", "note"),
}


def edit_spec(ws: "Workspace", node: "Node", label: str):
    """Where an editable display field lives: (target node, attr, kind, elem)
    or None when the field isn't editable on this node (not in the tables, or
    its backing attribute doesn't exist — e.g. Bund fields on a model without
    a bund; v1 edits values, it doesn't add features/segments). For a Note the
    target is the child Notes node, or None when the object has none yet —
    still editable; the writer synthesizes the child (block shape pinned by
    Sample_Notes.PSU). `elem` addresses one element of an array attribute:
    a composite label "Segment N · <field>" on a Source resolves to element
    N-1 of the Dispersion array (SEGMENT_EDITS); scalar fields get None."""
    if node.cls == "Source" and label.startswith("Segment "):
        num, _, rest = label[len("Segment "):].partition(" · ")
        spec = SEGMENT_EDITS.get(rest)
        disp = _child(ws, node.id, "Dispersion")
        if spec and num.isdigit() and disp is not None:
            attr, kind = spec
            k = int(num) - 1
            if 0 <= k < len(disp.arrays.get(attr, ())):
                return (disp, attr, kind, k)
        return None
    table = (MODEL_EDITS if node.cls in ("Vessel", "Source")
             else WEATHER_EDITS if node.cls == "Weather" else None)
    if table is None or label not in table:
        return None
    child, attr, kind = table[label]
    if kind == "note":
        return (_child(ws, node.id, "Notes"), "Notes", "note", None)
    t = _child(ws, node.id, child) if child else node
    if label == "Bund Area":
        # editable even when the source has NO bund: DikeArea doesn't exist on
        # a bund-less LocationData (pinned by Sample_Bund's NoBund vessel) —
        # the writer inserts the attribute and the GUI flips Dike -> 1
        return (t, attr, kind, None) if t is not None else None
    if t is None or attr not in t.attrs:
        return None
    return (t, attr, kind, None)


def edit_entry(value, kind, units) -> tuple[str, str]:
    """(numeric text, unit suffix) prefilling the edit dialog for a numeric
    kind. kind None = dimensionless (e.g. Liquid Fraction)."""
    if kind is None:
        return (f"{value:.6g}", "")
    if kind == "percent":
        return (f"{value * 100:.6g}", "%")
    if kind == "kw":
        return (f"{value / 1000:.6g}", "kW/m²")
    conv, label = units[kind]
    return (f"{conv(value):.6g}", label)


def edit_to_si(text: str, kind, units):
    """Dialog text -> the stored value (SI float, enum int code, or note str).
    Raises ValueError on bad input. Unit conversions are inverted numerically —
    every UNIT_SYSTEMS conversion is affine."""
    if kind in EDIT_ENUMS:
        inv = {v: k for k, v in EDIT_ENUMS[kind].items()}
        if text not in inv:
            raise ValueError(f"unknown {kind} {text!r}")
        return inv[text]
    if kind == "note":
        return str(text)
    x = float(text)
    if kind is None:
        return x
    if kind == "percent":
        return x / 100
    if kind == "kw":
        return x * 1000
    conv, _ = units[kind]
    b = conv(0.0)
    return (x - b) / (conv(1.0) - b)


def edit_display(value, kind, units) -> str:
    """A stored edit rendered the way the field views would show it."""
    if kind in EDIT_ENUMS:
        return EDIT_ENUMS[kind].get(int(value), f"code {int(value)}")
    if kind == "note":
        return " ".join(str(value).splitlines()).strip() or "-"
    if kind is None:
        return f"{value:.4g}"
    if kind == "percent":
        return f"{value * 100:.1f}%"
    if kind == "kw":
        return f"{value / 1000:.4g} kW/m²"
    conv, label = units[kind]
    return f"{conv(value):.4g} {label}"


def read_block(path: str, node: Node) -> list[str]:
    """Return the exact source lines of one object's block (for display/round-trip).

    Seeks straight to the block when the parse recorded its byte offset
    (Node.off0) — what makes deep_signature instant on a 532 MB file — and
    falls back to a streaming scan otherwise (offset -1, or the sanity guard:
    the seeked-to line must be the block's own "-XO " line)."""
    n = node.line1 - node.line0 + 1
    if node.off0 >= 0:
        with open(path, "rb") as f:
            f.seek(node.off0)
            t = io.TextIOWrapper(f, encoding="utf-16-le")
            out = [t.readline() for _ in range(n)]
        out = [s[:-1] if s.endswith("\n") else s for s in out]
        if out and out[0].startswith("-XO "):
            return out
    out = []
    for i, s in enumerate(iter_lines(path)):
        if i < node.line0:
            continue
        if i > node.line1:
            break
        out.append(s)
    return out


# --------------------------------------------------------------------------
# Writer: assemble a new PSU from staged content (the "transfer to new file"
# milestone). Byte-conservative: kept blocks are copied verbatim from their
# source files; only grafted blocks get their Node id / PS pointer lines
# rewritten. Only truly validatable by opening the output in PHAST.

def _sniff_sep(path: str) -> str:
    """The template's line separator (PSU files are UTF-16LE)."""
    with open(path, "rb") as f:
        return "\r\n" if b"\r\x00\n\x00" in f.read(4096) else "\n"


def _collect_blocks(ws: "Workspace", ids, tick=None) -> dict[int, list[str]]:
    """Exact source lines of many blocks in one streaming pass of ws.path.
    `tick()` is called once per block collected (write_psu's progress)."""
    spans = sorted((ws.nodes[i].line0, ws.nodes[i].line1, i) for i in set(ids))
    out: dict[int, list[str]] = {}
    k, cur = 0, None
    for idx, s in enumerate(iter_lines(ws.path)):
        if cur is None:
            if k >= len(spans):
                break
            if idx < spans[k][0]:
                continue
            cur = out[spans[k][2]] = []
        cur.append(s)
        if idx >= spans[k][1]:
            cur = None
            k += 1
            if tick is not None:
                tick()
    return out


def _transform_block(lines, new_id, resolve, parent_override=None, rename=None):
    """A grafted block: same source lines with the Node id renumbered and every
    PS pointer value remapped (Parent of the graft root overridden). Walks the
    block structurally so array values that merely look like attr lines are
    never touched."""
    out = list(lines)
    if rename is not None:
        out[0] = f"-XO {rename}"
    parts = out[1].split(" ")          # "Node <id> <flags> <key>"
    parts[1] = str(new_id)
    out[1] = " ".join(parts)
    k = 2
    while k < len(out) and out[k] != "*":
        _, typ, attr = out[k].split(" ", 2)
        if typ in SCALAR:
            if typ == "PS":
                if attr == "Parent" and parent_override is not None:
                    out[k + 2] = str(parent_override)
                else:
                    out[k + 2] = str(resolve(int(out[k + 2])))
            k += 3
        else:                          # header + state + count + values
            k += 3 + int(out[k + 2])
    return out


def _fmt_val(typ: str, v) -> str:
    """A value in the file's own notation: doubles as %.15e with a 3-digit
    exponent (the MSVC style every PSU uses, e.g. 8.963184360000000e+005),
    ints plain, strings as-is."""
    if typ in ("DS", "DA"):
        m, e = f"{float(v):.15e}".split("e")
        return f"{m}e{e[0]}{int(e[1:]):03d}"
    if typ in ("IS", "IA"):
        return str(int(v))
    return str(v)


NULL_SENTINEL = -9.95e36   # PHAST's null/unpopulated stored-value marker
                           # (pinned by Sample_NullVesselSource's Dispersion)
STALE = object()           # edit value: mark the attr null/stale instead of
                           # setting it — state -> 1 (computed, recomputed on
                           # use); a DS value becomes NULL_SENTINEL, an IS
                           # (enum) keeps its value (the null sample's own
                           # placeholder shape: PhaseCodes state 1)
DEFAULT = object()         # edit value: revert the attr to left-at-default —
                           # state -> 6, value the 0 placeholder (the shape
                           # every untouched local-parameter attr has, pinned
                           # by Sample_EmptyStudyAddLocalParam)


def _apply_edits(lines, ed: dict) -> list:
    """Substitute staged edits into one block: the state code flips to 7
    (user-specified, per the format's state-code semantics) and the value line
    is replaced in the file's own number notation. A list value replaces an SA
    array wholesale (Notes — its state code is kept, Sample_Notes shows 0);
    a {element index: value} dict replaces those elements of a numeric array,
    state kept (the array IS the stored data either way, e.g. a Source's
    per-segment Dispersion arrays). A scalar edit whose attribute is NOT in
    the block is appended before the closing '*' (int -> IS, float -> DS,
    str -> SS): adding a bund inserts DikeArea, which a bund-less
    LocationData doesn't carry (pinned by Sample_Bund; attribute order is
    demonstrably free — Sample_Notes' own blocks vary it). A STALE value
    marks a dependent attr null/stale (see STALE above) — an absent one is
    left absent (absence already means unset, per the null sample)."""
    out = list(lines[:2])
    seen = set()
    k = 2
    while k < len(lines) and lines[k] != "*":
        _, typ, attr = lines[k].split(" ", 2)
        seen.add(attr)
        if typ in SCALAR:
            seg = lines[k:k + 3]
            v = ed.get(attr)
            if v is STALE and typ != "PS":
                seg = [seg[0], "1",
                       _fmt_val(typ, NULL_SENTINEL) if typ == "DS" else seg[2]]
            elif v is DEFAULT and typ != "PS":
                seg = [seg[0], "6", _fmt_val(typ, 0)]
            elif v is not None and typ != "PS":
                seg = [seg[0], "7", _fmt_val(typ, v)]
            k += 3
        else:
            cnt = int(lines[k + 2])
            seg = lines[k:k + 3 + cnt]
            v = ed.get(attr)
            if v is STALE and typ == "DA":   # null a derived array (e.g. a
                # DischargeResults' AvgReleaseDurations after a Mass/Volume
                # edit): state -> 1, every element the null sentinel
                seg = [seg[0], "1", seg[2]] + \
                      [_fmt_val(typ, NULL_SENTINEL)] * cnt
            elif isinstance(v, dict):                 # {element index: value}
                seg = list(seg)
                for kk, vv in v.items():
                    if 0 <= kk < cnt:
                        seg[3 + kk] = _fmt_val(typ, vv)
            elif isinstance(v, list):                 # wholesale (Notes)
                seg = list(seg[:2]) + [str(len(v))] + [str(x) for x in v]
            k += 3 + cnt
        out += seg
    for attr, v in ed.items():                        # insert missing scalars
        if attr not in seen and v is not STALE and v is not DEFAULT \
                and not isinstance(v, (list, dict)):
            typ = "IS" if isinstance(v, int) else \
                  "DS" if isinstance(v, float) else "SS"
            out += [f"-A {typ} {attr}", "7", _fmt_val(typ, v)]
    out += lines[k:]
    return out


def write_psu(out_path: str, name: str, template: "Workspace",
              studies, materials, weathers, params=None,
              edits=None, new_notes=None, renames=None,
              strip_results=None, unfreeze=None, progress=None,
              local_params=None, local_weathers=None) -> list[str]:
    """Write a new workspace assembled from staged content.

    `template` supplies the scaffolding (global parameter sets, system/package,
    weather folder, header): its own Projects, streamTypes, Weathers and
    registry components are stripped and replaced by the staged ones. Items
    whose source IS the template keep their original blocks verbatim (ids
    untouched); items from other files are grafted with fresh ids, internal PS
    pointers remapped, the graft root's Parent re-anchored, and pointers out of
    the graft matched into the kept template by (class, name) — unresolved ones
    are warned and left dangling. Materials link by GUID/CAS *strings*, copied
    as-is. Each staged material also carries one registry component per
    chemical name (frozen preferred — that is where the DataItems live).

    studies:   [(label, src_ws | None, src_project_id | None,
                 [(model_ws, model_id), ...])]   (None = generated New Study:
               its scaffolding is cloned from the template's first Project)
    materials: [(ws, streamType_id)]
    weathers:  [(ws, weather_id)]
    params:    (ws, id) or None — v1 keeps the template's parameters either
               way; a foreign source only warns.
    edits:     {(id(ws), node_id): {attr: value}} — staged-object edits applied
               to that node's block wherever it lands (kept verbatim OR
               grafted): state code -> 7, value rewritten (see _apply_edits;
               a {element: value} dict edits array elements — per-segment
               Source fields; a list replaces an SA array — Notes). A node
               staged twice (kept + grafted copy) gets the edit in both.
    new_notes: [(ws, owner_node_id, [text lines])] — synthesized child Notes
               blocks for objects that have none (shape pinned by
               Sample_Notes.PSU; ChildIndex = the owner's child count).
    renames:   {(id(ws), node_id): new name} — rewrites that node's `-XO` line
               wherever its block lands (kept verbatim OR grafted). Used for
               staged Vessel/Source and Weather renames; a renamed *study*
               needs no entry here — its container label flows in via
               `studies` and routes through the graft rename (same as the
               generated New Study). A **weather** rename is automatically
               carried into the result-wrapper names that embed it (their
               Weather PS pointer already follows the renamed node).
    strip_results: which staged models lose saved-result wrappers
               (Success/NoResult subtrees), exactly what PHAST does when
               inputs change without a re-run (pinned by Sample_SavedResults
               vs Sample_NoSavedResults). Either an iterable of
               (id(ws), model_node_id) keys (drop ALL of that model's
               wrappers), or a dict {key: spec} where spec is True (all) or
               a set holding Weather NAMES (drop wrappers computed under
               those weathers — the GUI's per-weather "Remove Results" and
               value-edited staged weathers) and/or NON_DISCHARGE (drop all
               wrappers EXCEPT the discharge ones — a Vessel whose
               Height/Direction/Bund changed keeps its still-valid discharge
               results). The GUI full-strips models whose discharge inputs
               (P/T/Leak Size) were edited, any explicitly flagged via
               "Remove Results", and Sources with any non-Note edit.
    unfreeze:  chemical names forced to Unfrozen — their registry component's
               DataItem children are dropped so PHAST fills the properties
               from its install database at load (the exact shape of a
               natively-unfrozen chemical; pinned by Sample_Frozen vs
               Sample_Unfrozen, whose sole difference is those DataItems). A
               chemical's registry data is shared by name, so this unfreezes
               it for every material that uses it.
    progress:  callback(done, total) fired every couple hundred blocks —
               units are blocks collected from graft sources + blocks written
               (the GUI's save bar).
    local_params: {study label: [(src_ws, category_node_id, keep_attrs)]} —
               parameter categories staged as that study's LOCAL parameters.
               Each category node (a *RefData) is grafted under the output
               study's Local Parameters ParameterSet (replacing a same-class
               category already there), on the kept AND graft study paths.
               keep_attrs = None transfers the category's modified values
               as-is; a set keeps only those attrs modified and reverts the
               category's other modified attrs to left-at-default (state 6 +
               the 0 placeholder — the untouched-attr shape pinned by
               Sample_EmptyStudyAddLocalParam).
    local_weathers: {study label: [(src_ws, weather_node_id)]} — weathers
               staged as that study's LOCAL weathers. A local weather is a
               DIRECT child of the Project (no folder — pinned by
               Sample_LocalWeathers), so each is grafted with the study's
               Project as parent, replacing a same-named local weather the
               study already carried; kept and graft study paths alike.

    Returns a list of warnings. Only PHAST itself can prove the output valid.
    """
    warn: list[str] = []
    edits = dict(edits or {})                 # copied: local_params adds to it
    new_notes = new_notes or []
    renames = dict(renames or {})             # copied: we augment it below
    unfreeze = set(unfreeze or ())            # chemical names forced Unfrozen
    if not isinstance(strip_results, dict):        # iterable of keys = strip all
        strip_results = {k: True for k in (strip_results or ())}

    # A weather rename carries through to the result-wrapper NAMES that embed
    # it ("Jet Fire <weather> Results"). The wrappers' Weather PS pointer
    # already follows the renamed node; only the display name would go stale.
    staged_models = [(mws, mid) for _, _, _, ms in studies for (mws, mid) in ms]
    for wws, wid in weathers:
        new = renames.get((id(wws), wid))
        old = wws.nodes[wid].name
        if new is None or new == old:
            continue
        suffix = f"{old} Results"
        for mws, mid in staged_models:
            for wr in result_wrappers(mws, mws.nodes[mid]):
                if wrapper_weather(mws, wr) == old:
                    renames.setdefault(
                        (id(mws), wr.id),
                        wr.name[:len(wr.name) - len(suffix)] + f"{new} Results"
                        if wr.name.endswith(suffix)
                        else wr.name.replace(old, new))

    def dropped_wrappers(ws, mid) -> set[int]:
        """Result-wrapper root ids to drop from a model per its strip spec:
        True = all; a set = weather names (only those weathers' wrappers)
        and/or NON_DISCHARGE (every wrapper except the discharge ones)."""
        spec = strip_results.get((id(ws), mid))
        if not spec:
            return set()
        out = set()
        for c in ws.child_ids(mid):
            n = ws.nodes[c]
            if n.cls in RESULT_WRAPPERS and _wrapper_dropped(
                    is_discharge_wrapper(ws, n), wrapper_weather(ws, n), spec):
                out.add(c)
        return out

    def model_ids(ws, mid):
        """A staged model's subtree, minus the result wrappers being dropped."""
        ids = ws.subtree(mid)
        for c in dropped_wrappers(ws, mid):
            ids -= ws.subtree(c)
        return ids
    tn = template.nodes

    def tfirst(cls, parent=None):
        return next((n for n in tn.values() if n.cls == cls and
                     (parent is None or n.parent == parent)), None)

    sysn = tfirst("system")
    pkg = tfirst("package", sysn.id) if sysn else None
    reg = next((tn[c] for c in template.child_ids(pkg.id)
                if tn[c].cls == "ComponentFolder"), None) if pkg else None
    wf = tfirst("WeatherFolder", template.root)   # the GLOBAL folder only —
    # a study's local WeatherFolder travels inside its Project subtree

    # -- 1. strip the template of its own content -------------------------
    exclude: set[int] = set()
    for n in tn.values():
        if n.cls in ("Project", "streamType"):
            exclude |= template.subtree(n.id)
        elif n.cls == "Weather" and wf is not None and n.parent == wf.id:
            exclude |= template.subtree(n.id)
    if reg is not None:
        for c in template.child_ids(reg.id):
            exclude |= template.subtree(c)

    # -- 2. re-include in-place items; plan grafts for everything else ----
    keep_back: set[int] = set()
    grafts: list[dict] = []
    per_ws_map: dict[int, dict[int, int]] = {}   # id(ws) -> {old id: new id}
    next_id = max(tn) + 1

    def dfs(ws, root_id, skip_cls=(), skip_ids=frozenset()):
        out, stack = [], [root_id]
        while stack:
            i = stack.pop()
            if i != root_id and (ws.nodes[i].cls in skip_cls or i in skip_ids):
                continue          # skipping a node drops its whole subtree
            out.append(i)
            stack.extend(reversed(ws.child_ids(i)))
        return out

    def add_graft(ws, root_id, parent_new, skip_cls=(), rename=None,
                  skip_ids=frozenset()) -> int:
        nonlocal next_id
        ids = dfs(ws, root_id, skip_cls, skip_ids)
        # Each graft gets its OWN id map — the same source subtree can be
        # grafted twice (two generated studies both clone the template's donor
        # Project) and a shared map would let the second overwrite the first,
        # emitting duplicate node ids and orphaning the first study's models.
        # The shared per-ws map keeps the FIRST mapping, for pointers from
        # other grafts of the same source file.
        shared = per_ws_map.setdefault(id(ws), {})
        m = {}
        for i in ids:
            m[i] = next_id
            shared.setdefault(i, next_id)
            next_id += 1
        grafts.append({"ws": ws, "ids": ids, "root": root_id,
                       "parent": parent_new, "rename": rename, "map": m})
        return m[root_id]

    donor = tfirst("Project")
    lp_specs = local_params or {}   # (both kwargs shadow their module-level
    lw_specs = local_weathers or {}  # helper namesakes in here)

    def _lp_of(ws_, pid_):
        return next((ws_.nodes[c] for c in ws_.child_ids(pid_)
                     if ws_.nodes[c].cls == "ParameterSet"), None)
    anchors: list[int | None] = []
    claimed: set[int] = set()
    for label, sws, pid, models in studies:
        entries = lp_specs.get(label, ())
        wentries = lw_specs.get(label, ())
        if sws is template and pid in tn and pid not in claimed \
                and tn[pid].name == label:
            claimed.add(pid)      # the project stays in place, minus its models
            ids = template.subtree(pid)
            for c in template.child_ids(pid):
                if tn[c].cls in ("Vessel", "Source"):
                    ids -= template.subtree(c)
            keep_back |= ids
            anchors.append(pid)
            # staged local parameters: graft each category under the kept
            # study's Local Parameters set, replacing a same-class one
            lp = _lp_of(template, pid)
            for e_ws, e_cid, _keep in entries:
                if lp is None:
                    warn.append(f"study {label!r}: no Local Parameters node "
                                "— local parameter skipped")
                    break
                for c in template.child_ids(lp.id):
                    if tn[c].cls == e_ws.nodes[e_cid].cls:
                        keep_back -= template.subtree(c)
                add_graft(e_ws, e_cid, lp.id)
            # staged local weathers: direct Project children (the pinned
            # shape) — graft under the kept study, replacing a same name
            for e_ws, e_wid in wentries:
                nm = e_ws.nodes[e_wid].name.lower()
                for c in template.child_ids(pid):
                    if tn[c].cls == "Weather" and tn[c].name.lower() == nm:
                        keep_back -= template.subtree(c)
                add_graft(e_ws, e_wid, pid)
            continue
        dws, dpid = (sws, pid) if sws is not None and pid is not None else (None, None)
        if dws is None:           # generated study: clone a donor's scaffolding
            if donor is not None:
                dws, dpid = template, donor.id
            else:
                for mws, _ in models:
                    p = next((n for n in mws.nodes.values()
                              if n.cls == "Project"), None)
                    if p is not None:
                        dws, dpid = mws, p.id
                        break
        if dws is None:
            warn.append(f"study {label!r}: no donor Project in any source — skipped")
            anchors.append(None)
            continue
        # staged local parameters/weathers replace their same-class /
        # same-named counterparts the donor study already carries: drop
        # those from the study graft, then graft the staged ones under the
        # (remapped) Local Parameters set / Project
        dlp = _lp_of(dws, dpid)
        skip = set()
        if entries and dlp is not None:
            ecls = {e_ws.nodes[e_cid].cls for e_ws, e_cid, _ in entries}
            for c in dws.child_ids(dlp.id):
                if dws.nodes[c].cls in ecls:
                    skip |= dws.subtree(c)
        if wentries:
            wnames = {e_ws.nodes[e_wid].name.lower() for e_ws, e_wid in wentries}
            for c in dws.child_ids(dpid):
                if dws.nodes[c].cls == "Weather" \
                        and dws.nodes[c].name.lower() in wnames:
                    skip |= dws.subtree(c)
        anchor = add_graft(dws, dpid, template.root,
                           skip_cls=("Vessel", "Source"), rename=label,
                           skip_ids=frozenset(skip))
        anchors.append(anchor)
        if entries:
            g = grafts[-1]
            if dlp is None or dlp.id not in g["map"]:
                warn.append(f"study {label!r}: no Local Parameters node — "
                            "local parameters skipped")
            else:
                for e_ws, e_cid, _keep in entries:
                    add_graft(e_ws, e_cid, g["map"][dlp.id])
        for e_ws, e_wid in wentries:
            add_graft(e_ws, e_wid, anchor)
    # a keep_attrs subset reverts the source category's OTHER modified attrs
    # to left-at-default (state 6 + 0). Subsets of the same source category
    # are unioned first (ponytail: edits are keyed by SOURCE node, shared by
    # every graft of it — per-study different subsets would need per-graft
    # edit maps).
    keeps: dict[tuple, list] = {}
    for entries in lp_specs.values():
        for e_ws, e_cid, e_keep in entries:
            k = (id(e_ws), e_cid)
            cur = keeps.get(k)
            if cur is None:
                keeps[k] = [e_ws, set(e_keep) if e_keep is not None else None]
            elif cur[1] is not None:
                cur[1] = None if e_keep is None else cur[1] | set(e_keep)
    for (kid, cid), (e_ws, keep) in keeps.items():
        if keep is None:
            continue
        for attr, _, _ in modified_param_attrs(e_ws, e_ws.nodes[cid]):
            if attr not in keep:
                edits.setdefault((kid, cid), {}).setdefault(attr, DEFAULT)
    for (label, sws, pid, models), anchor in zip(studies, anchors):
        if anchor is None:
            continue
        for mws, mid in models:
            if mws is template and mws.nodes[mid].parent == anchor:
                keep_back |= model_ids(template, mid)   # stays in its own study
            else:
                add_graft(mws, mid, anchor,
                          skip_ids=dropped_wrappers(mws, mid))

    reg_pick: dict[str, tuple] = {}   # chemical -> (ws, comp id, frozen)
    for mws, sid in materials:
        if mws is template:
            keep_back |= template.subtree(sid)
        elif pkg is not None:
            add_graft(mws, sid, pkg.id)
        else:
            warn.append(f"material {mws.nodes[sid].name!r}: template has no "
                        "system/package — skipped")
            continue
        regs = _registry_components(mws)
        for cname in components(mws, mws.nodes[sid]):
            cn = regs.get(cname)
            if cn is None:
                continue
            frozen = any(mws.nodes[k].cls == "DataItem"
                         for k in mws.child_ids(cn.id))
            cur = reg_pick.get(cname)
            if cur is None or (frozen and not cur[2]):
                reg_pick[cname] = (mws, cn.id, frozen)
            elif frozen and cur[2] and cur[0] is not mws:
                warn.append(f"chemical {cname!r} is frozen in more than one "
                            "source; the first one's data was kept")
    for cname, (cws, cid, _f) in reg_pick.items():
        # "force to Unfrozen": drop the registry component's DataItem children
        # so PHAST fills the chemical from its install database at load — the
        # exact shape of a natively-unfrozen chemical (pinned by Sample_Frozen
        # vs Sample_Unfrozen: their sole difference is those DataItems).
        drop = {c for c in cws.child_ids(cid)
                if cws.nodes[c].cls == "DataItem"} if cname in unfreeze else set()
        if cws is template:
            ids = template.subtree(cid)
            for dd in drop:
                ids -= template.subtree(dd)
            keep_back |= ids
        elif reg is not None:
            add_graft(cws, cid, reg.id, skip_ids=drop)
        else:
            warn.append(f"chemical {cname!r}: template has no registry "
                        "ComponentFolder — its data was not carried")

    for wws, wid in weathers:
        if wws is template and wf is not None \
                and wws.nodes[wid].parent == wf.id:
            keep_back |= template.subtree(wid)   # already a global weather
        elif wf is not None:
            # foreign weathers AND a template-sourced LOCAL weather staged
            # globally (its verbatim block would keep its excluded source
            # Project as parent — dangling): graft re-anchors to the folder
            add_graft(wws, wid, wf.id)
        else:
            warn.append(f"weather {wws.nodes[wid].name!r}: template has no "
                        "WeatherFolder — skipped")
    if params is not None and params[0] is not template:
        # transfer foreign global Parameters: drop the template's root
        # ParameterSet and graft the staged one in its place. Grafted models'
        # result-wrapper ParameterSet pointers resolve to it via the extern
        # (class,name) index; a KEPT model's verbatim pointer to the dropped
        # set would dangle — but results computed under the replaced set are
        # stale anyway, so the GUI strips all staged models' results on a
        # foreign-params save. Warn if any survive here regardless.
        pws, ppid = params
        gset = next((n for n in tn.values() if n.cls == "ParameterSet"
                     and n.parent == template.root), None)
        if gset is not None:
            exclude |= template.subtree(gset.id)
        add_graft(pws, ppid, template.root)
        if any(set(w_.id for w_ in result_wrappers(mws, mws.nodes[mid]))
               - set(dropped_wrappers(mws, mid))
               for _, _, _, models in studies for mws, mid in models):
            warn.append("saved results were computed under the replaced "
                        "Parameters — remove them or re-run in PHAST")

    keep = (set(tn) - exclude) | keep_back
    total = len(keep) + sum(len(g["ids"]) for g in grafts) + len(new_notes)
    # progress units: graft blocks collected from their sources + blocks written
    work = total + sum(len(g["ids"]) for g in grafts)
    done_ct = [0]

    def tick():
        done_ct[0] += 1
        if progress is not None and done_ct[0] % 256 == 0:
            progress(done_ct[0], work)

    # (class, name) index for pointers that leave a graft. Kept template nodes
    # first (they win a name tie), then grafted nodes by their NEW id — so a
    # pointer resolves by name to a staged node whether it was kept or grafted,
    # from any source file. Without the grafted half, a grafted model's
    # wrapper -> Weather pointer would go unresolved whenever its weather was
    # staged from a *different* file than the model (hence grafted, not kept) —
    # which is what made the warnings depend on copy order (order flips the
    # template, and with it whether the weather is kept or grafted).
    extern: dict[tuple, int] = {}
    for i in keep:
        extern.setdefault((tn[i].cls, tn[i].name), i)
    for g in grafts:
        gmap = g["map"]
        for i in g["ids"]:
            n = g["ws"].nodes[i]
            extern.setdefault((n.cls, n.name), gmap[i])

    def resolver(ws, gmap={}):
        # gmap = the emitting graft's own ids (internal pointers stay inside
        # THIS copy); the shared per-ws map covers pointers into other grafts
        # from the same source file (first grafted copy wins).
        m = per_ws_map.get(id(ws), {})

        def res(tgt):
            if tgt in gmap:
                return gmap[tgt]
            if tgt in m:
                return m[tgt]
            if ws is template and tgt in keep:
                return tgt
            n = ws.nodes.get(tgt)
            hit = extern.get((n.cls, n.name)) if n is not None else None
            if hit is not None:
                return hit
            warn.append(f"unresolved pointer to "
                        f"{n.cls if n else '?'} {n.name if n else tgt!r} — left as-is")
            return tgt
        return res

    blocks_by_ws: dict[int, dict[int, list[str]]] = {}
    for g in grafts:
        blocks_by_ws.setdefault(id(g["ws"]), {})
    for wsid in blocks_by_ws:
        ws = next(g["ws"] for g in grafts if id(g["ws"]) == wsid)
        want = [i for g in grafts if g["ws"] is ws for i in g["ids"]]
        blocks_by_ws[wsid] = _collect_blocks(ws, want, tick)

    # -- 3. stream the template through, then append the grafts -----------
    sep = _sniff_sep(template.path)
    by_line0 = {n.line0: n for n in tn.values()}
    it = enumerate(iter_lines(template.path))
    next(it)                    # original header line 1 (name) — rewritten
    _, keepline = next(it)      # header line 2, copied verbatim
    next(it)                    # original NodeCount — rewritten
    with io.open(out_path, "w", encoding="utf-16", newline="") as f:
        w = lambda s: f.write(s + sep)   # noqa: E731
        w(f"XobjectApplication 10 {name}")
        w(keepline)
        w(f"NodeCount {total}")
        for idx, s in it:
            if not s.startswith("-XT "):
                continue        # stray line between groups (defensive)
            head = s[4:].rsplit(" ", 1)[0]
            blocks = []
            while True:
                idx2, ln = next(it)
                if not ln.startswith("-XO "):
                    break       # the group's closing "*"
                node = by_line0[idx2]
                blk = [ln] + [next(it)[1]
                              for _ in range(node.line1 - node.line0)]
                if node.id in keep:
                    blocks.append((node, blk))
            if not blocks:
                continue
            w(f"-XT {head} {len(blocks)}")
            for node, blk in blocks:
                if node.id == template.root:   # workspace name + node count
                    blk[0] = f"-XO {name}"
                    for k, bl in enumerate(blk):
                        if bl.startswith("-A IS NodeCount"):
                            blk[k + 2] = str(total)
                            break
                ed = edits.get((id(template), node.id))
                if ed:
                    blk = _apply_edits(blk, ed)
                rn = renames.get((id(template), node.id))
                if rn is not None:
                    blk[0] = f"-XO {rn}"
                for bl in blk:
                    w(bl)
                tick()
            w("*")
        for g in grafts:
            ws = g["ws"]
            m = g["map"]
            res = resolver(ws, m)
            blocks = blocks_by_ws[id(ws)]
            run_cls, run = None, []
            for i in g["ids"] + [None]:      # None flushes the last run
                cls = ws.nodes[i].cls if i is not None else None
                if cls != run_cls:
                    if run:
                        base = ws.xt_base.get(run_cls) \
                            or template.xt_base.get(run_cls, "PhastNode")
                        w(f"-XT {run_cls}:{base} {len(run)}")
                        for blk in run:
                            for bl in blk:
                                w(bl)
                        w("*")
                    run_cls, run = cls, []
                if i is None:
                    break
                blk = _transform_block(
                    blocks[i], m[i], res,
                    parent_override=g["parent"] if i == g["root"] else None,
                    rename=g["rename"] if i == g["root"] else None)
                ed = edits.get((id(ws), i))
                if ed:
                    blk = _apply_edits(blk, ed)
                rn = renames.get((id(ws), i))
                if rn is not None:
                    blk[0] = f"-XO {rn}"
                run.append(blk)
                tick()
        if new_notes:   # notes added to objects that had none: synthesized
            w(f"-XT Notes:{template.xt_base.get('Notes', 'PhastNode')} "
              f"{len(new_notes)}")
            for nws, owner, txt in new_notes:
                res = resolver(nws)
                # block shape + state codes pinned by Sample_Notes.PSU;
                # ChildIndex is the 0-based sibling position = child count
                for bl in (["-XO Notes", f"Node {next_id} 0 NoKey ",
                            "-A PS Parent", "1", str(res(owner)),
                            "-A SA Notes", "0", str(len(txt))] + list(txt) +
                           ["-A IS RunState", "1", "5", "-A IS ChildIndex",
                            "1", str(len(nws.child_ids(owner))), "*"]):
                    w(bl)
                next_id += 1
                tick()
            w("*")
    return warn


def _self_check():
    import sys, time, glob, os.path as osp
    # ground-truth asserts are pinned to this file (node ids, mixture names)
    big = "examples/MPC Garyville Rev20-DetailedFire.PSU"
    files = sys.argv[1:] or ([big] if osp.exists(big) else glob.glob("examples/*.PSU"))
    assert files, "no PSU file given and none in examples/"
    path = files[0]
    t = time.time()
    ticks = []
    ws = parse(path, progress=lambda n, tot: ticks.append((n, tot)))
    dt = time.time() - t
    print(f"parsed {len(ws.nodes)} nodes from {path} in {dt:.1f}s")
    if len(ws.nodes) >= 4096:   # progress callback fired with a sane total
        assert ticks and ticks[-1][0] <= len(ws.nodes), ticks[-1:]
        assert ticks[0][1] == 0 or ticks[0][1] >= len(ws.nodes) * 0.9, ticks[0]

    # tree integrity: every parent resolves, exactly one root, no cycles reachable
    assert ws.root == 1, ws.root
    bad = [n.id for n in ws.nodes.values() if n.parent is not None and n.parent not in ws.nodes]
    assert not bad, f"{len(bad)} unresolved parents e.g. {bad[:5]}"
    reached = ws.subtree(ws.root)
    assert len(reached) == len(ws.nodes), f"{len(ws.nodes) - len(reached)} nodes not reachable from root"

    # every non-Parent PS reference resolves to a real node
    dangling = [(n.id, a, t) for n in ws.nodes.values() for a, t in n.refs if t not in ws.nodes]
    print(f"references (non-Parent PS): {sum(len(n.refs) for n in ws.nodes.values())}, "
          f"dangling: {len(dangling)}")

    # inventory of the classes the tool cares about
    from collections import Counter
    cc = Counter(n.cls for n in ws.nodes.values())
    print("\nclass inventory (top 25):")
    for cls, c in cc.most_common(25):
        print(f"  {c:6d}  {cls}")

    # demo closure: take one Vessel model and show how many nodes travel with it
    vessels = ws.by_class("Vessel")
    if vessels:
        v = vessels[0]
        sub = ws.subtree(v.id)
        clo = ws.closure([v.id])
        print(f"\nexample Model {v.name!r} (id {v.id}): subtree={len(sub)} nodes, "
              f"closure with references={len(clo)} nodes "
              f"(+{len(clo) - len(sub)} pulled in by hidden refs)")
    # curated outline
    ol = outline(ws)
    labels = [v.label for v in ol]
    print(f"\noutline: {labels}")
    assert labels[:2] == ["Studies", "Materials"], labels
    assert "Global Weathers" in labels and "Global Parameters" in labels, labels
    studies = ol[0]
    assert len(studies.children) == len(ws.by_class("Project")), "studies count"
    materials = ol[1]
    pures, mixes = materials.children
    assert (pures.label, mixes.label) == ("Pures", "Mixtures")
    assert len(pures.children) + len(mixes.children) == len(ws.by_class("streamType"))
    assert all(is_pure(ws.nodes[v.real_id]) for v in pures.children)
    assert all(not is_pure(ws.nodes[v.real_id]) for v in mixes.children)

    # item counts: groups count their children; studies count models; mixtures components
    assert studies.count == len(studies.children)
    assert (pures.count, mixes.count) == (len(pures.children), len(mixes.children))
    assert all(s.count == len(study_models(ws, s.real_id)) for s in studies.children)
    assert all(m.count == len(components(ws, ws.nodes[m.real_id])) for m in mixes.children)
    gw = next(o for o in ol if o.kind == "weather")
    assert gw.count == sum(1 for n in ws.by_class("Weather")
                           if n.parent == gw.real_id), gw.count

    # single-component "mixtures" must NOT be listed as Pures
    def ncomp(stid):
        return sum(1 for cf in ws.child_ids(stid) if ws.nodes[cf].cls == "ComponentFolder"
                   for c in ws.child_ids(cf) if ws.nodes[c].cls == "component")
    single_comp_mixes = [v for v in mixes.children if ncomp(v.real_id) == 1]
    nfrozen = sum(1 for v in pures.children if v.frozen)
    print(f"  Studies: {len(studies.children)}, Pures: {len(pures.children)} "
          f"({nfrozen} frozen / {len(pures.children) - nfrozen} unfrozen), "
          f"Mixtures: {len(mixes.children)} "
          f"(incl. {len(single_comp_mixes)} single-component mixtures kept out of Pures)")

    # ground-truth frozen detection against the paired sample files, if present
    import os.path
    d = os.path.dirname(path)
    fz, uf = os.path.join(d, "Sample_Frozen.PSU"), os.path.join(d, "Sample_Unfrozen.PSU")
    if os.path.exists(fz) and os.path.exists(uf):
        assert "PROPANE" in frozen_chemicals(parse(fz)), "frozen sample should be frozen"
        assert "PROPANE" not in frozen_chemicals(parse(uf)), "unfrozen sample should not be"
        print("  frozen-detection matches Sample_Frozen/Unfrozen.PSU ground truth")

        # force-to-Unfrozen: write the frozen sample with unfreeze={PROPANE};
        # the result must match the natively-unfrozen shape (0 registry
        # DataItems) while keeping the streamType/composition intact
        import tempfile
        wfz = parse(fz)
        prj = next(n for n in wfz.nodes.values() if n.cls == "Project")
        st = wfz.by_class("streamType")[0]
        tmp = os.path.join(tempfile.gettempdir(), "psu_selfcheck_unfreeze.PSU")
        warns = write_psu(
            tmp, "Unfrozen", wfz,
            [(prj.name, wfz, prj.id, [(wfz, m.id) for m in study_models(wfz, prj.id)])],
            [(wfz, st.id)], [], unfreeze={"PROPANE"})
        assert not warns, warns
        w2 = parse(tmp)
        assert frozen_chemicals(w2) == set(), "forced chemical must read Unfrozen"
        reg2 = _registry_components(w2)["PROPANE"]
        assert not any(w2.nodes[c].cls == "DataItem" for c in w2.child_ids(reg2.id))
        # composition + streamType survive (only the DataItems were dropped)
        st2 = find_material(w2, st.name)
        assert st2 is not None and components(w2, st2) == components(wfz, st)
        # not passing unfreeze keeps it frozen
        write_psu(tmp, "StillFrozen", wfz,
                  [(prj.name, wfz, prj.id, [(wfz, m.id) for m in study_models(wfz, prj.id)])],
                  [(wfz, st.id)], [])
        assert "PROPANE" in frozen_chemicals(parse(tmp))
        os.remove(tmp)
        print("  force-to-Unfrozen drops registry DataItems (matches "
              "Sample_Unfrozen shape); composition preserved")

    # material equality: Sample_FrozenModified = Sample_Frozen with only the
    # laminar burning velocity edited (0.464 -> 0.6) — the one pinned diff
    fm = os.path.join(d, "Sample_FrozenModified.PSU")
    if os.path.exists(fz) and os.path.exists(fm):
        wa, wb = parse(fz), parse(fm)
        sa = material_signature(wa, find_material(wa, "PROPANE"))
        sb = material_signature(wb, find_material(wb, "PROPANE"))
        assert signature_diff(sa, sa) == ([], [], []), "signature must be self-equal"
        conflicts, verifies, notes = signature_diff(sa, sb)
        assert conflicts == ["PROPANE · laminarBurningVelocity: coefficients differ"], \
            (conflicts, verifies, notes)
        assert not verifies and not notes, (verifies, notes)
        assert abs(sa["chemicals"]["PROPANE"]["laminarBurningVelocity"][1][0] - 0.464) < 1e-9
        assert abs(sb["chemicals"]["PROPANE"]["laminarBurningVelocity"][1][0] - 0.6) < 1e-9
        print("  equality engine: laminarBurningVelocity is the only PROPANE diff "
              "(Sample_Frozen vs Sample_FrozenModified)")

    # unfrozen-both classification: method/property differences are install
    # artifacts (notes), NOT conflicts — but composition still conflicts, and a
    # frozen material's method difference stays a conflict. (Synthetic, so the
    # rule is pinned without needing the two large files.)
    ua = {"composition": {"X": 1.0}, "chemicals": {"X": None},
          "methods": {"m1": "a", "m2": "b"}, "properties": {"p1": (1.0,)}}
    ub = {"composition": {"X": 1.0}, "chemicals": {"X": None},
          "methods": {"m1": "a"}, "properties": {}}          # fewer methods, no props
    c, v, n = signature_diff(ua, ub)
    assert c == [], c                                        # no hard conflict
    assert any("m2" in x for x in n) and any("p1" in x for x in n), n
    assert _all_unfrozen(ua) and not _all_unfrozen(
        {"chemicals": {"X": {"d": ("e", (1.0,))}}})
    # composition difference is a conflict even when both are unfrozen
    c2, _, _ = signature_diff(ua, {**ub, "composition": {"X": 2.0}})
    assert any(x.startswith("component ") for x in c2), c2
    # frozen on both sides -> a method difference IS a conflict
    fa = {"composition": {"X": 1.0}, "chemicals": {"X": {"d": ("eq", (1.0,))}},
          "methods": {"m1": "a", "m2": "b"}, "properties": {}}
    fb = {**fa, "methods": {"m1": "a"}}
    cf, _, _ = signature_diff(fa, fb)
    assert any(x.startswith("method ") for x in cf), cf
    print("  equality engine: unfrozen-both method/property diffs are notes, "
          "not conflicts (composition + frozen coeffs stay conflicts)")

    # stored Property values (calculated, saved frozen or not) -> the notes tier
    mb = os.path.join(d, "Sample_MoleMassBasis.PSU")
    if os.path.exists(mb):
        w = parse(mb)
        s1 = material_signature(w, find_material(w, "Molar Basis"))
        s2 = material_signature(w, find_material(w, "Mass Basis"))
        assert len(s1["properties"]) == 22, len(s1["properties"])
        c, v, n = signature_diff(s1, s2)
        assert any(x.startswith("component ") for x in c), c    # compositions differ
        assert any(x.startswith("property criticalTemperature") for x in n), n
        d1, _, n1 = signature_diff(s1, s1)
        assert d1 == [] and n1 == []   # self-equal (verifies = unfrozen, allowed)
        print("  Property values compared (notes tier): Molar vs Mass Basis differ "
              "on criticalTemperature etc.")

    # scenario-type and direction decoding against named-vessel samples
    st = os.path.join(d, "Sample_ScenarioTypes.PSU")
    if os.path.exists(st):
        w = parse(st)
        for v in w.nodes.values():
            if v.cls == "Vessel":
                typ = {f.label: f.value for f in model_inputs(w, v)}.get("Type")
                assert typ == v.name, f"{v.name!r} decoded as Type={typ!r}"
        print("  scenario Type decoding matches Sample_ScenarioTypes.PSU vessel names")
    dr = os.path.join(d, "Sample_Direction.PSU")
    if os.path.exists(dr):
        w = parse(dr)
        for v in w.nodes.values():
            if v.cls == "Vessel":
                assert {f.label: f.value for f in model_inputs(w, v)}.get("Direction") == v.name
        print("  Direction decoding matches Sample_Direction.PSU vessel names")
    sp = os.path.join(d, "Sample_States-Phases.PSU")
    if os.path.exists(sp):
        w = parse(sp)
        for m in w.nodes.values():
            if m.cls in ("Vessel", "Source"):
                expect = ("2-Phase" if "2-Phase" in m.name else "Liquid"
                          if "Liquid" in m.name else "Vapor"
                          if ("Vapor" in m.name or "Gas" in m.name) else None)
                assert {f.label: f.value for f in model_inputs(w, m)}.get("State") == expect, m.name
        print("  State decoding matches Sample_States-Phases.PSU (Vessel + Source)")
    hp = os.path.join(d, "Sample_Heights.PSU")
    if os.path.exists(hp):
        w = parse(hp)
        got = {m.name: {f.label: f.value for f in model_inputs(w, m)}.get("Height")
               for m in w.nodes.values() if m.cls in ("Vessel", "Source")}
        get = {m.name: {f.label: f for f in model_inputs(w, m)}
               for m in w.nodes.values() if m.cls in ("Vessel", "Source")}
        assert got["Default Height"] == "1 m (default)"
        assert get["Default Height"]["Height"].state == "default"      # green
        assert got["Fixed Height (1-m)"] == "1 m"
        assert get["Fixed Height (1-m)"]["Height"].state == ""         # normal
        assert got["Fixed Height (0-m)"] == "0 m"
        print("  Height default(green)/specified matches Sample_Heights.PSU")

    # both Mass and Volume shown; the user-entered one is bold ("input")
    v = ws.nodes[8895]  # big-file vessel 005-051 (by volume)
    inv = {f.label: f for f in model_inputs(ws, v)}
    assert "Mass" in inv and "Volume" in inv, "both mass and volume shown"
    assert inv["Volume"].state == "input" and inv["Mass"].state == "", "volume is the input"
    print("  Mass+Volume both shown, user-entered one bold")

    # unit presets convert correctly (FACET: bar->psi, C->F, mm->in, m->ft, m3->USgal)
    v = ws.nodes[8895]  # Pressure 16.89 bar, Leak Size 50.8 mm, Height 0.9144 m
    facet = {f.label: f.value for f in model_inputs(ws, v, _FACET_UNITS)}
    assert facet["Pressure"].endswith("psig") and abs(float(facet["Pressure"].split()[0]) - 245) < 5, facet
    assert facet["Leak Size"] == "2 in", facet          # 50.8 mm = 2 in
    assert facet["Height"].endswith("ft") and abs(float(facet["Height"].split()[0]) - 3.0) < 0.1, facet
    metric = {f.label: f.value for f in model_inputs(ws, v)}
    assert metric["Pressure"].endswith("barg") and metric["Leak Size"] == "50.8 mm"
    print("  unit presets convert (Default metric / FACET imperial)")

    # model -> material: normalized dual table (what the model effectively uses);
    # the 99.5% miss stays flagged on the label but both columns renormalise to 100
    name, allrows = model_material(ws, v)
    assert allrows[-1][0] == "Note"                 # note is the last row
    comps = [c for c in allrows if c[0] != "Note"]
    names = [c[0] for c in comps]
    assert name == "005-051 (mass %, sums to 99.5%)" and metric["Material"] == name
    assert names == sorted(names, key=str.lower) and len(comps) == 6
    assert all(len(r) == 3 for r in comps), comps
    assert abs(sum(float(r[1].rstrip('%')) for r in comps) - 100) < 0.01, comps
    assert abs(sum(float(r[2].rstrip('%')) for r in comps) - 100) < 0.01, comps
    # a well-normalised mixture displays normalised to exactly 100
    ok = next(n for n in ws.nodes.values() if n.cls == "streamType" and n.name == "007-012")
    assert abs(sum(float(p.rstrip('%')) for _, p in _composition(ws, ok)[1]) - 100) < 0.01
    print(f"  model material resolves: {name!r} -> {comps}")

    # cross-file identity matching (by name; models prefer the same-named study)
    assert find_material(ws, "005-051").name == "005-051"
    assert find_material(ws, "005-051".lower()).name == "005-051"   # case-insensitive
    assert find_model(ws, v.name, study_of(ws, v)).id == v.id
    assert study_of(ws, v), "vessel should sit under a Study"
    print(f"  identity match: {v.name!r} in study {study_of(ws, v)!r}, material by name")

    # dual table: complete mixture -> (name, mole %, mass %) with both columns
    # summing to 100; summation miss -> entered column only (opposite is
    # undefined without the missing fraction's MW)
    drows = _composition(ws, ok, dual=True)[1]
    assert all(len(r) == 3 for r in drows), drows
    assert abs(sum(float(r[1].rstrip("%")) for r in drows) - 100) < 0.01, drows
    assert abs(sum(float(r[2].rstrip("%")) for r in drows) - 100) < 0.01, drows
    miss = next(n for n in ws.nodes.values() if n.cls == "streamType" and n.name == "005-051")
    mrows = _composition(ws, miss, dual=True)[1]   # mass-basis miss: mole column empty
    assert all(r[1] == "-" and r[2].endswith("%") for r in mrows), mrows
    assert abs(sum(float(r[2].rstrip("%")) for r in mrows) - 99.5) < 0.01, mrows  # TRUE values
    nrows = _composition(ws, miss, dual=True, normalize=True)[1]  # model view: renormalised
    assert abs(sum(float(r[1].rstrip("%")) for r in nrows) - 100) < 0.01, nrows
    assert abs(sum(float(r[2].rstrip("%")) for r in nrows) - 100) < 0.01, nrows
    print("  dual mole/mass table: true values in Mixtures, renormalised in Input/Material")

    # MW-weighted mole/mass detection matches ground truth (bundled mw_table.json)
    truth = {"005-051": "mass %", "063-106": "mass %", "055-039": "mass %",
             "005-054": "mole %", "222-003": "mole %", "005-055": "mole %"}
    for nm, exp in truth.items():
        stn = next((n for n in ws.nodes.values() if n.cls == "streamType" and n.name == nm), None)
        if stn:  # basis is exp; may also carry a "sums to N%" flag
            assert _composition(ws, stn)[0].startswith(exp), (nm, _composition(ws, stn)[0])
    print("  composition basis (MW-weighted) matches 6 ground-truth mixtures")

    # summation misses carry a "sums to N%" flag (clean values that don't total 100)
    for nm, expect in [("009-017", "mole %, sums to 78%"), ("005-051", "mass %, sums to 99.5%")]:
        o = next((n for n in ws.nodes.values() if n.cls == "streamType" and n.name == nm), None)
        if o:
            assert _composition(ws, o)[0] == expect, (nm, _composition(ws, o)[0])
    print("  summation-miss flag: 009-017 -> 78%, 005-051 -> 99.5%")

    mb = os.path.join(d, "Sample_MoleMassBasis.PSU")
    if os.path.exists(mb):
        w = parse(mb)
        lab = {m.name: model_material(w, m)[0] for m in w.nodes.values() if m.cls == "Vessel"}
        assert lab["MoleBasis"].endswith("(mole %)"), lab
        assert lab["MassBasis"].endswith("(mass %)"), lab
        print("  Sample_MoleMassBasis: mole/mass basis detected via MW")
    ff = os.path.join(d, "Sample_Frozen.PSU")
    if os.path.exists(ff):
        assert abs(parse(ff).mw_by_component.get("PROPANE", 0) - 44.0965) < 0.01
        print("  molecular weight captured for frozen chemical (PROPANE = 44.10)")

    # null/unset display: the -9.95e+36 sentinel and a placeholder (state 1)
    # phase render "Unknown"; absent scalars stay "-"
    nv = os.path.join(d, "Sample_NullVesselSource.PSU")
    if os.path.exists(nv):
        wn = parse(nv)
        src = next(n for n in wn.nodes.values() if n.cls == "Source")
        ves = next(n for n in wn.nodes.values() if n.cls == "Vessel")
        mi = {f.label: f.value for f in model_inputs(wn, src)}
        assert mi["State"] == "Unknown" and mi["Temperature"] == "Unknown", mi
        seg = {f.label: f.value for f in source_segments(wn, src)[0]}
        # Discharge-tree staleness reads "-" (user call); State keeps "Unknown"
        assert seg["Release Rate"] == "-" and seg["State"] == "Unknown", seg
        mi = {f.label: f.value for f in model_inputs(wn, ves)}
        assert mi["Pressure"] == "-" and mi["Temperature"] == "-", mi
        assert mi["State"] == "Liquid", mi   # fresh vessel: PhaseCode 7/1
        print("  null/unset display: sentinel + placeholder state -> Unknown "
              "(Sample_NullVesselSource)")

    # bund decoding: vessel 'Bund' (123 m², 0.5 m) vs 'NoBund'
    bnd = os.path.join(d, "Sample_Bund.PSU")
    if os.path.exists(bnd):
        w = parse(bnd)
        vs = {v.name: v for v in w.by_class("Vessel")}
        yes, f = model_bund(w, vs["Bund"])
        assert yes and [x.value for x in f[:2]] == ["123 m²", "0.5 m"], f
        assert f[2].value == f"{math.sqrt(123 / math.pi):.4g} m (derived)", f[2]
        # Bund Area deliberately not bolded (user call); Bund Height still is
        assert f[0].state == "" and f[1].state == "input", f
        no, f0 = model_bund(w, vs["NoBund"])
        assert not no and all(x.value == "-" for x in f0), f0
        ff = {x.label: x.value for x in model_bund(w, vs["Bund"], _FACET_UNITS)[1]}
        assert ff["Bund Area"] == "1324 ft²", ff   # 123 m² in ft²
        print("  bund decoding matches Sample_Bund.PSU (Dike/DikeArea + BundHeight; "
              "Eq. radius derived; 123 m² = 1324 ft²)")

        # edit layer: spec resolution + gating (bund fields need a bund;
        # materials and derived fields are never editable)
        t, attr, kind, elem = edit_spec(w, vs["Bund"], "Bund Area")
        assert (t.cls, attr, kind, elem) == ("LocationData", "DikeArea", "area", None)
        # a bund-less model IS editable — that's how a bund gets added
        # (the GUI gates Bund Height on the area being staged first)
        assert edit_spec(w, vs["NoBund"], "Bund Area")[1] == "DikeArea"
        assert edit_spec(w, vs["NoBund"], "Bund Height")[1] == "BundHeight"
        assert edit_spec(w, vs["Bund"], "Pressure")[1] == "Pressure"
        assert edit_spec(w, vs["Bund"], "Material") is None
        assert edit_spec(w, vs["Bund"], "Eq. Bund Rad.") is None
        assert edit_spec(w, vs["Bund"], "Note")[1] == "Notes"
        wxn = next((n for n in w.nodes.values() if n.cls == "Weather"), None)
        if wxn is not None:
            assert edit_spec(w, wxn, "Pasquill Stability")[0] is wxn
            assert edit_spec(w, wxn, "Atmospheric Temperature")[0].cls == \
                "WeatherParameters"
        print("  edit specs resolve (bund addable, materials excluded)")

        # adding a bund to a bund-less model (write round-trip): Dike -> 1,
        # DikeArea INSERTED (absent on NoBund — pinned above), BundHeight set
        import tempfile
        prjb = next(n for n in w.nodes.values() if n.cls == "Project")
        loc = _child(w, vs["NoBund"].id, "LocationData")
        pvp = _child(w, vs["NoBund"].id, "PoolVapnParameters")
        assert "DikeArea" not in loc.attrs, "NoBund must lack DikeArea"
        tmpb = os.path.join(tempfile.gettempdir(), "psu_selfcheck_bund.PSU")
        warns = write_psu(
            tmpb, "BundAdd", w,
            [(prjb.name, w, prjb.id,
              [(w, m.id) for m in study_models(w, prjb.id)])],
            [(w, st.id) for st in w.by_class("streamType")],
            [(w, x.id) for x in w.by_class("Weather")
             if w.nodes[x.parent].cls == "WeatherFolder"],
            edits={(id(w), loc.id): {"Dike": 1, "DikeArea": 200.0},
                   (id(w), pvp.id): {"BundHeight": 0.7}})
        assert not warns, warns
        w2 = parse(tmpb)
        nb2 = find_model(w2, "NoBund", prjb.name)
        yes2, f2 = model_bund(w2, nb2)
        assert yes2 and [x.value for x in f2[:2]] == ["200 m²", "0.7 m"], f2
        l2 = _child(w2, nb2.id, "LocationData")
        assert l2.aflags["DikeArea"] == "7" and l2.attrs["Dike"] == "1"
        yes3, f3 = model_bund(w2, find_model(w2, "Bund", prjb.name))
        assert yes3 and f3[0].value == "123 m²", "existing bund untouched"
        os.remove(tmpb)
        print("  bund added to a bund-less model (Dike=1, DikeArea inserted, "
              "height set) — round-trips")

    # map location: Geometry Xcoords/Ycoords decode + clearing (-> 0/0)
    lo = os.path.join(d, "Sample_Location.PSU")
    if os.path.exists(lo):
        import tempfile
        wl = parse(lo)
        vsl = {v.name: v for v in wl.by_class("Vessel")}
        has, e, n = model_location(wl, vsl["VesselLocation"])
        assert has and abs(e - 150 * 0.3048) < 1e-6 \
            and abs(n - 250 * 0.3048) < 1e-6, (has, e, n)
        assert not model_location(wl, vsl["VesselNoLocation"])[0], "0/0 = no location"
        vl = vsl["VesselLocation"]
        prjl = next(x for x in wl.nodes.values() if x.cls == "Project"
                    and study_of(wl, vl) == x.name)
        geom = _child(wl, vl.id, "Geometry")
        stl = material_of(wl, vl)
        tmpl = os.path.join(tempfile.gettempdir(), "psu_selfcheck_loc.PSU")
        warns = write_psu(
            tmpl, "LocClear", wl, [(prjl.name, wl, prjl.id, [(wl, vl.id)])],
            [(wl, stl.id)] if stl is not None else [], [],
            edits={(id(wl), geom.id): {"Xcoords": {0: 0.0}, "Ycoords": {0: 0.0}}})
        assert not warns, warns
        wl2 = parse(tmpl)
        vl2 = next(v for v in wl2.by_class("Vessel") if v.name == vl.name)
        assert not model_location(wl2, vl2)[0], "location not cleared"
        g2 = _child(wl2, vl2.id, "Geometry")
        assert g2.arrays["Xcoords"] == ["0.000000000000000e+000"] \
            and g2.arrays["Ycoords"] == ["0.000000000000000e+000"], g2.arrays
        os.remove(tmpl)
        print("  location decode + clear match Sample_Location.PSU "
              "(150/250 ft -> 0/0, VesselNoLocation shape)")

    # parameters: default-vs-modified decode (global + local) and the
    # foreign-global-Parameters transfer / local-params-travel round-trips
    es_p = os.path.join(d, "Sample_EmptyStudy.PSU")
    pg = os.path.join(d, "Sample_EmptyStudyGlobalParamChange.PSU")
    pl = os.path.join(d, "Sample_EmptyStudyAddLocalParam.PSU")
    if all(os.path.exists(f) for f in (es_p, pg, pl)):
        import tempfile
        w0, wg, wloc = parse(es_p), parse(pg), parse(pl)
        gset = lambda w: next(n for n in w.nodes.values()
                              if n.cls == "ParameterSet" and n.parent == w.root)
        # global: 14 categories; the 600-s change is the only modified param
        cats = param_categories(wg, gset(wg))
        assert len(cats) == 14, len(cats)
        gen = next(c for c in cats if c.name == "General Parameters")
        rows = {f.label: f for f in param_rows(wg, gen)}
        assert rows["Max Release Duration"] == \
            ("Max Release Duration", "600", "input"), rows["Max Release Duration"]
        assert modified_params(wg, gset(wg)) == 1
        assert modified_param_attrs(wg, gen) == \
            [("MaxReleaseDuration", "Max Release Duration", "600")]
        # base: same parameter left at default — the stored 0 is a placeholder,
        # NEVER shown as a value
        gen0 = next(c for c in param_categories(w0, gset(w0))
                    if c.name == "General Parameters")
        r0 = {f.label: f for f in param_rows(w0, gen0)}
        assert r0["Max Release Duration"] == \
            ("Max Release Duration", "default", "default")
        assert modified_params(w0, gset(w0)) == 0
        # local: empty by default; the added category carries the one change
        prj0 = next(n for n in w0.nodes.values() if n.cls == "Project")
        assert param_categories(w0, local_params(w0, prj0.id)) == []
        prjl = next(n for n in wloc.nodes.values() if n.cls == "Project")
        lp = local_params(wloc, prjl.id)
        lcats = param_categories(wloc, lp)
        assert [c.name for c in lcats] == ["Flammable Parameters"], lcats
        lr = {f.label: f for f in param_rows(wloc, lcats[0])}
        assert lr["LFL Frac To Finish"] == \
            ("LFL Frac To Finish", "0.4", "input"), lr["LFL Frac To Finish"]
        assert modified_params(wloc, lp) == 1
        # transfer: foreign global Parameters replace the template's set
        tmpp = os.path.join(tempfile.gettempdir(), "psu_selfcheck_params.PSU")
        warns = write_psu(tmpp, "ParamXfer", w0,
                          [(prj0.name, w0, prj0.id, [])], [], [],
                          params=(wg, gset(wg).id))
        assert not warns, warns
        w2 = parse(tmpp)
        roots2 = [n for n in w2.nodes.values()
                  if n.cls == "ParameterSet" and n.parent == w2.root]
        assert len(roots2) == 1, "exactly one global set after transfer"
        g2 = next(c for c in param_categories(w2, roots2[0])
                  if c.name == "General Parameters")
        assert {f.label: f for f in param_rows(w2, g2)}["Max Release Duration"] \
            == ("Max Release Duration", "600", "input")
        # a grafted study carries its Local Parameters (LFL override intact)
        warns = write_psu(tmpp, "LocalXfer", w0,
                          [(prjl.name, wloc, prjl.id, [])], [], [])
        assert not warns, warns
        w3 = parse(tmpp)
        prj3 = next(n for n in w3.nodes.values() if n.cls == "Project")
        l3 = param_categories(w3, local_params(w3, prj3.id))
        assert [c.name for c in l3] == ["Flammable Parameters"]
        assert {f.label: f for f in param_rows(w3, l3[0])}["LFL Frac To Finish"] \
            == ("LFL Frac To Finish", "0.4", "input")
        # per-study LOCAL parameter targeting (write_psu local_params=):
        # kept path — a category grafted under the template study's set
        warns = write_psu(tmpp, "LocalTarget", w0,
                          [(prj0.name, w0, prj0.id, [])], [], [],
                          local_params={prj0.name: [(wg, gen.id, None)]})
        assert not warns, warns
        w4 = parse(tmpp)
        prj4 = next(n for n in w4.nodes.values() if n.cls == "Project")
        l4 = param_categories(w4, local_params(w4, prj4.id))
        assert [c.name for c in l4] == ["General Parameters"], l4
        assert {f.label: f for f in param_rows(w4, l4[0])}["Max Release Duration"] \
            == ("Max Release Duration", "600", "input")
        # graft path — a foreign study gains the category alongside its own
        # local one; an empty keep-subset reverts the modified attr to default
        warns = write_psu(tmpp, "LocalTarget2", w0,
                          [(prjl.name, wloc, prjl.id, [])], [], [],
                          local_params={prjl.name: [(wg, gen.id, set())]})
        assert not warns, warns
        w5 = parse(tmpp)
        prj5 = next(n for n in w5.nodes.values() if n.cls == "Project")
        l5 = param_categories(w5, local_params(w5, prj5.id))
        assert sorted(c.name for c in l5) == \
            ["Flammable Parameters", "General Parameters"], l5
        g5 = next(c for c in l5 if c.name == "General Parameters")
        assert {f.label: f for f in param_rows(w5, g5)}["Max Release Duration"] \
            == ("Max Release Duration", "default", "default")
        # replacing a same-class local category the study already carries
        warns = write_psu(tmpp, "LocalTarget3", w0,
                          [(prjl.name, wloc, prjl.id, [])], [], [],
                          local_params={prjl.name: [(wloc, lcats[0].id, None)]})
        assert not warns, warns
        w6 = parse(tmpp)
        prj6 = next(n for n in w6.nodes.values() if n.cls == "Project")
        l6 = param_categories(w6, local_params(w6, prj6.id))
        assert [c.name for c in l6] == ["Flammable Parameters"], l6
        assert {f.label: f for f in param_rows(w6, l6[0])}["LFL Frac To Finish"] \
            == ("LFL Frac To Finish", "0.4", "input")
        os.remove(tmpp)
        print("  parameters: global 600-s change + local LFL 0.4 decode "
              "(default = placeholder, never shown); foreign global set "
              "transfers; local params travel with their study; per-study "
              "local targeting (kept/graft/subset/replace) round-trips")

    # local weathers: DIRECT Project children, no folder (pinned by the
    # user-supplied Sample_LocalWeathers.PSU); travel + targeting round-trip
    lwf = os.path.join(d, "Sample_LocalWeathers.PSU")
    if os.path.exists(lwf) and os.path.exists(es_p):
        import tempfile
        wlw = parse(lwf)
        prjs = {n.name: n for n in wlw.nodes.values() if n.cls == "Project"}
        assert {p: [x.name for x in local_weathers(wlw, prjs[p].id)]
                for p in prjs} == {"Study": ["New Weather"],
                                   "Study(1)": ["New Weather 2"]}
        assert [m.name for m in study_models(wlw, prjs["Study"].id)] == \
            ["000-000"], "local weathers/params must not list as models"
        gw = next(v for v in outline(wlw) if v.kind == "weather")
        assert gw.count == 1, "a local weather must not count as global"
        assert {f.label for f in weather_fields(
            wlw, local_weathers(wlw, prjs["Study"].id)[0])} >= {"Wind Speed"}
        # a grafted study carries its local weather
        w0l = parse(es_p)
        prj0l = next(n for n in w0l.nodes.values() if n.cls == "Project")
        tmpw = os.path.join(tempfile.gettempdir(), "psu_selfcheck_lw.PSU")
        warns = write_psu(tmpw, "LwXfer", w0l,
                          [("Study", wlw, prjs["Study"].id, [])], [], [])
        assert not warns, warns
        w7 = parse(tmpw)
        prj7 = next(n for n in w7.nodes.values() if n.cls == "Project")
        assert [x.name for x in local_weathers(w7, prj7.id)] == ["New Weather"]
        # local_weathers= targeting: graft a weather under the kept study
        warns = write_psu(tmpw, "LwTarget", w0l,
                          [(prj0l.name, w0l, prj0l.id, [])], [], [],
                          local_weathers={prj0l.name: [
                              (wlw, local_weathers(wlw,
                                                   prjs["Study(1)"].id)[0].id)]})
        assert not warns, warns
        w8 = parse(tmpw)
        prj8 = next(n for n in w8.nodes.values() if n.cls == "Project")
        assert [x.name for x in local_weathers(w8, prj8.id)] == ["New Weather 2"]
        # same-name replacement on the graft path (self-replace: no duplicate)
        warns = write_psu(tmpw, "LwReplace", w0l,
                          [("Study", wlw, prjs["Study"].id, [])], [], [],
                          local_weathers={"Study": [
                              (wlw, local_weathers(wlw,
                                                   prjs["Study"].id)[0].id)]})
        assert not warns, warns
        w9 = parse(tmpw)
        prj9 = next(n for n in w9.nodes.values() if n.cls == "Project")
        assert [x.name for x in local_weathers(w9, prj9.id)] == ["New Weather"]
        os.remove(tmpw)
        print("  local weathers: direct Project children decode "
              "(Sample_LocalWeathers); study transfer carries them; "
              "local_weathers= targeting grafts + same-name replace")

    # edit conversions: every numeric quantity round-trips through both unit
    # systems (affine inversion); enums map name <-> code; file number style
    for u in UNIT_SYSTEMS.values():
        for q in ("pressure", "temperature", "leak", "height", "area", "wind"):
            disp = u[q][0](123.45)
            assert abs(edit_to_si(f"{disp:.10g}", q, u) - 123.45) < 1e-6, (q, disp)
    assert edit_to_si("Horizontal Impingement", "direction", DEFAULT_UNITS) == 4
    assert edit_display(4, "direction", DEFAULT_UNITS) == "Horizontal Impingement"
    assert edit_to_si("F", "pasquill", DEFAULT_UNITS) == 9
    assert edit_to_si("64", "percent", DEFAULT_UNITS) == 0.64
    assert edit_display(0.64, "percent", DEFAULT_UNITS) == "64.0%"
    assert edit_to_si("0.5", "kw", DEFAULT_UNITS) == 500.0
    assert edit_display(500.0, "kw", DEFAULT_UNITS) == "0.5 kW/m²"
    assert edit_entry(500000.0, "pressure", DEFAULT_UNITS) == ("5", "barg")
    assert edit_to_si("Vapor", "state", DEFAULT_UNITS) == 0
    assert edit_display(2, "state", DEFAULT_UNITS) == "2-Phase"
    assert edit_to_si("0.42", None, DEFAULT_UNITS) == 0.42     # dimensionless
    assert edit_display(0.42, None, DEFAULT_UNITS) == "0.42"
    assert edit_entry(0.42, None, DEFAULT_UNITS) == ("0.42", "")
    assert _fmt_val("DS", 896318.436) == "8.963184360000000e+005"
    assert _fmt_val("DS", 1e-5) == "1.000000000000000e-005"
    assert _fmt_val("IS", 4) == "4"
    try:
        edit_to_si("sideways", "direction", DEFAULT_UNITS)
        raise AssertionError("bad enum text must raise")
    except ValueError:
        pass
    print("  edit conversions round-trip (units, enums, %.15e file style)")

    # writer round-trip: strip + re-include everything from one sample, write,
    # reparse, and compare the curated outline (PHAST is the real validator)
    if os.path.exists(mb):
        import tempfile
        w = parse(mb)
        prj = next(n for n in w.nodes.values() if n.cls == "Project")
        plan_studies = [(prj.name, w, prj.id,
                         [(w, m.id) for m in study_models(w, prj.id)])]
        plan_mats = [(w, st.id) for st in w.by_class("streamType")]
        plan_wx = [(w, x.id) for x in w.by_class("Weather")
                   if w.nodes[x.parent].cls == "WeatherFolder"]
        tmp = os.path.join(tempfile.gettempdir(), "psu_selfcheck_out.PSU")
        wticks = []
        warns = write_psu(tmp, "SelfCheckOut", w, plan_studies, plan_mats,
                          plan_wx, progress=lambda n, t: wticks.append((n, t)))
        assert not warns, warns
        if len(w.nodes) >= 512:   # write progress fired, done never exceeds total
            assert wticks and all(n <= t for n, t in wticks), wticks[-3:]
        w2 = parse(tmp)
        assert all(n.parent in w2.nodes for n in w2.nodes.values()
                   if n.parent is not None), "dangling Parent after write"
        o1 = {(v.label, v.kind, v.count) for v in outline(w)}
        o2 = {(v.label, v.kind, v.count) for v in outline(w2)}
        assert o1 == o2, (o1 ^ o2)
        for st in w.by_class("streamType"):
            st2 = find_material(w2, st.name)
            assert st2 is not None and components(w2, st2) == components(w, st)
        assert frozen_chemicals(w2) == frozen_chemicals(w)
        for m in study_models(w, prj.id):
            m2 = find_model(w2, m.name, prj.name)
            assert m2 is not None
            assert [f.value for f in model_inputs(w2, m2)] == \
                   [f.value for f in model_inputs(w, m)]
        os.remove(tmp)
        print("  writer round-trip: outline, materials, frozen set and model "
              "inputs survive write+reparse")

        # regression: TWO generated studies both clone the template's donor
        # Project — a shared graft id map let the second clone overwrite the
        # first's new ids, emitting duplicate node ids and orphaning the first
        # study's models (found via a real save: renamed New Study "00" +
        # Add Study "01")
        mg = study_models(w, prj.id)[0]
        plan2 = [("Gen A", None, None, [(w, mg.id)]),
                 ("Gen B", None, None, [(w, mg.id)])]
        warns = write_psu(tmp, "TwoGen", w, plan2, plan_mats, plan_wx)
        assert not warns, warns
        w2 = parse(tmp)
        for sname in ("Gen A", "Gen B"):
            p2 = next((n for n in w2.nodes.values()
                       if n.cls == "Project" and n.name == sname), None)
            assert p2 is not None, f"study {sname} missing after write"
            assert [x.name for x in study_models(w2, p2.id)] == [mg.name], sname
        os.remove(tmp)
        print("  two generated studies keep distinct ids and their models "
              "(per-graft id maps)")

        # staged edits on the KEPT (verbatim) path: values rewritten in file
        # notation, state -> 7, and a Notes child synthesized where none was
        m0 = study_models(w, prj.id)[0]
        disc0 = _child(w, m0.id, "Discharge")
        dp0 = _child(w, m0.id, "DischargeParameters")
        assert _child(w, m0.id, "Notes") is None, "sample model should have no note"
        # a P/T edit stales the dependents (what the GUI stages): PhaseCode
        # keeps its value at state 1; the computed inventory basis gets the
        # null sentinel; the user-entered basis is untouched
        ed = {(id(w), disc0.id): {"Pressure": 250000.0,
                                  "PhaseCode": STALE,
                                  "VolumeInventory": STALE},
              (id(w), dp0.id): {"Elevation": 2.5}}
        nn = [(w, m0.id, ["added by self-check"])]
        rn = {(id(w), m0.id): "Renamed Kept"}
        wx0 = next((x for x in w.by_class("Weather")
                    if w.nodes[x.parent].cls == "WeatherFolder"), None)
        if wx0 is not None:
            rn[(id(w), wx0.id)] = "Renamed Weather"
        warns = write_psu(tmp, "EditOut", w, plan_studies, plan_mats, plan_wx,
                          edits=ed, new_notes=nn, renames=rn)
        assert not warns, warns
        w2 = parse(tmp)
        if wx0 is not None:   # weather renamed on the kept path
            names2 = [x.name for x in w2.by_class("Weather")]
            assert "Renamed Weather" in names2 and wx0.name not in names2, names2
        assert find_model(w2, m0.name, prj.name) is None, "old name must be gone"
        m2 = find_model(w2, "Renamed Kept", prj.name)
        d2, p2 = _child(w2, m2.id, "Discharge"), _child(w2, m2.id, "DischargeParameters")
        assert abs(float(d2.attrs["Pressure"]) - 250000.0) < 1e-6
        assert d2.aflags["Pressure"] == "7"
        assert abs(float(p2.attrs["Elevation"]) - 2.5) < 1e-12
        assert p2.aflags["Elevation"] == "7"
        assert _note(w2, m2) == "added by self-check"
        # staled dependents: PhaseCode kept its value at state 1 (-> State
        # "Unknown"); the computed inventory basis is the null sentinel
        # (-> "Unknown"); the user-entered basis untouched
        assert d2.aflags["PhaseCode"] == "1"
        assert d2.attrs["PhaseCode"] == disc0.attrs["PhaseCode"]
        assert d2.aflags["VolumeInventory"] == "1"
        assert float(d2.attrs["VolumeInventory"]) <= NULL_SENTINEL
        assert d2.attrs["Inventory"] == disc0.attrs["Inventory"]
        assert d2.aflags["Inventory"] == "7"
        mi2 = {f.label: f for f in model_inputs(w2, m2)}
        assert mi2["State"].value == "Unknown", mi2["State"]
        assert mi2["Volume"].value == "Unknown", mi2["Volume"]
        assert mi2["Mass"].value != "Unknown" and mi2["Mass"].state == "input"
        # untouched siblings keep their values
        others = [m for m in study_models(w, prj.id) if m.id != m0.id]
        for m in others:
            m2b = find_model(w2, m.name, prj.name)
            assert [f.value for f in model_inputs(w2, m2b)] == \
                   [f.value for f in model_inputs(w, m)]
        os.remove(tmp)
        print("  staged edits survive the kept path (state 7, %.15e, note added)")

    # staged edits on the GRAFT path + array element 0 (a Source's
    # Dispersion.Temperatures) — graft the source model into the empty skeleton
    sm0 = os.path.join(d, "Sample_Source.PSU")
    es0 = os.path.join(d, "Sample_EmptyStudy.PSU")
    if os.path.exists(sm0) and os.path.exists(es0):
        import tempfile
        w = parse(sm0)
        we = parse(es0)
        src = next(n for n in w.nodes.values() if n.cls == "Source")
        prj = next(n for n in w.nodes.values() if n.cls == "Project")
        # a Source's Input Temperature/State mirror segment 1 — not directly
        # editable; the per-segment composite labels are
        assert edit_spec(w, src, "Temperature") is None
        assert edit_spec(w, src, "State") is None
        t, attr, kind, elem = edit_spec(w, src, "Segment 1 · Temperature")
        assert (t.cls, attr, kind, elem) == \
            ("Dispersion", "Temperatures", "temperature", 0)
        assert edit_spec(w, src, "Segment 2 · Temperature") is None, \
            "only 1 segment — elements can't be added"
        assert edit_spec(w, src, "Segment 1 · State")[2] == "state"
        assert edit_spec(w, src, "Segment 1 · Liquid Fraction")[2] is None
        st = material_of(w, src)
        tmp = os.path.join(tempfile.gettempdir(), "psu_selfcheck_edit.PSU")
        warns = write_psu(
            tmp, "GraftEdit", we,
            [(prj.name, w, prj.id, [(w, src.id)])],
            [(w, st.id)] if st is not None else [], [],
            edits={(id(w), t.id): {attr: {0: 300.0}, "PhaseCodes": {0: 0}}},
            new_notes=[(w, src.id, ["graft note"])],
            renames={(id(w), src.id): "Renamed Source"})
        assert not warns, warns
        w2 = parse(tmp)
        assert find_model(w2, src.name, prj.name) is None, "old name must be gone"
        s2 = find_model(w2, "Renamed Source", prj.name)
        disp2 = _child(w2, s2.id, "Dispersion")
        assert abs(float(disp2.attrs["Temperatures"]) - 300.0) < 1e-12
        assert disp2.arrays["PhaseCodes"][0] == "0"
        # the Input rows inherit the edited segment-1 values
        inp2 = {f.label: f.value for f in model_inputs(w2, s2)}
        assert inp2["Temperature"] == "26.85 °C" and inp2["State"] == "Vapor", inp2
        assert _note(w2, s2) == "graft note"
        n2 = _child(w2, s2.id, "Notes")
        assert n2 is not None and n2.parent == s2.id
        os.remove(tmp)
        print("  staged edits survive the graft path (array element 0, "
              "synthesized note re-anchored)")

    # writer, hardest case: every staged item is a cross-file graft into the
    # empty default skeleton (Sample_EmptyStudy = fresh PHAST file)
    es = os.path.join(d, "Sample_EmptyStudy.PSU")
    if os.path.exists(es) and os.path.exists(mb):
        import tempfile
        we = parse(es)
        prj0 = next(n for n in we.nodes.values() if n.cls == "Project")
        assert [we.nodes[c].cls for c in we.child_ids(prj0.id)] == ["ParameterSet"], \
            "empty study = Project + Local Parameters only"
        assert not we.by_class("streamType") and not _registry_components(we)
        w = parse(mb)
        prj = next(n for n in w.nodes.values() if n.cls == "Project")
        tmp = os.path.join(tempfile.gettempdir(), "psu_selfcheck_graft.PSU")
        warns = write_psu(
            tmp, "GraftOut", we,
            [(prj.name, w, prj.id, [(w, m.id) for m in study_models(w, prj.id)])],
            [(w, st.id) for st in w.by_class("streamType")], [])
        assert not warns, warns
        w2 = parse(tmp)
        assert all(n.parent in w2.nodes for n in w2.nodes.values()
                   if n.parent is not None), "dangling Parent after graft"
        for st in w.by_class("streamType"):
            st2 = find_material(w2, st.name)
            assert st2 is not None and components(w2, st2) == components(w, st)
        for m in study_models(w, prj.id):
            m2 = find_model(w2, m.name, prj.name)
            assert m2 is not None
            assert [f.value for f in model_inputs(w2, m2)] == \
                   [f.value for f in model_inputs(w, m)]
        wf2 = next(n for n in w2.nodes.values() if n.cls == "WeatherFolder")
        assert not [c for c in w2.child_ids(wf2.id)
                    if w2.nodes[c].cls == "Weather"], "no weathers staged"
        os.remove(tmp)
        print("  cross-file graft into the Sample_EmptyStudy skeleton reparses "
              "cleanly (materials, models, inputs intact)")

    # a weather-less WeatherFolder is legitimate (= the writer's output shape
    # when no weathers are staged) — pinned by a PHAST-saved file
    en = os.path.join(d, "Sample_EmptyStudyNoWeather.PSU")
    if os.path.exists(en):
        wn = parse(en)
        wfn = next(n for n in wn.nodes.values() if n.cls == "WeatherFolder")
        assert not wn.child_ids(wfn.id), "expected an empty WeatherFolder"
        print("  Sample_EmptyStudyNoWeather: an empty WeatherFolder is valid")

    # saturated-liquid / ambient-pressure annotations
    po = os.path.join(d, "Sample_PressureAndTemperatureOptions.PSU")
    if os.path.exists(po):
        w = parse(po)
        fields = {m.name: {f.label: f.value for f in model_inputs(w, m)}
                  for m in w.nodes.values() if m.cls == "Vessel"}
        sp = fields["Saturated Liquid-Pressure"]
        assert sp["Pressure"].endswith("(saturated)") and "saturated" not in sp["Temperature"], sp
        st = fields["Saturated Liquid-Temperature"]
        assert st["Temperature"].endswith("(saturated)") and "saturated" not in st["Pressure"], st
        amb = next(f for n, f in fields.items() if "Atmosphere" in n)
        assert amb["Pressure"] == "Ambient", amb
        # Saturated Liquid (VesselCode 2) always reports State = Liquid
        assert sp["State"] == "Liquid" and st["State"] == "Liquid", (sp, st)
        print("  saturated-liquid / ambient-pressure annotations match sample")

    # Saturated Liquid (VesselCode 2) reports State Liquid even where PHAST left
    # the stored PhaseCode at 0/Vapor (exercised by the big file's VC-2 vessels)
    for m in ws.nodes.values():
        if m.cls == "Vessel":
            disc = _child(ws, m.id, "Discharge")
            if disc and disc.attrs.get("VesselCode") == "2":
                sv = {f.label: f.value for f in model_inputs(ws, m)}["State"]
                assert sv == "Liquid", (m.name, sv)

    # notes: a Vessel/Source note is its own row (after Bund in the GUI, via
    # note()), and the mixture note is the last Material row
    nt = os.path.join(d, "Sample_Notes.PSU")
    if os.path.exists(nt):
        w = parse(nt)
        m = next(n for n in w.nodes.values() if n.cls in ("Vessel", "Source"))
        assert note(w, m) == "This is a Vessel/Source style note"
        assert all(f.label != "Note" for f in model_inputs(w, m)), \
            "the note is not an Input field anymore"
        matrows = model_material(w, m)[1]
        assert matrows[-1] == ("Note", "Mixture note"), matrows[-1]
        print("  notes: Vessel/Source note (own row) + mixture note (last Material row)")

    # weather fields: order (Note last), units, and decodings
    wx = {w.name: {f.label: f.value for f in weather_fields(ws, w)}
          for w in ws.nodes.values() if w.cls == "Weather"}
    if wx:
        labels = [f.label for f in weather_fields(ws, next(w for w in ws.nodes.values()
                                                           if w.cls == "Weather"))]
        assert labels == ["Wind Speed", "Atmospheric Temperature", "Relative Humidity",
                          "Solar Radiation Flux", "Pasquill Stability",
                          "Surface Temp. Dispersion", "Surface Temp. Pool", "Note"], labels
        assert wx["Summer Day"]["Pasquill Stability"] == "B/C", wx["Summer Day"]  # index 4
        assert wx["Summer Night"]["Pasquill Stability"] == "D", wx["Summer Night"]  # index 7
        assert wx["Summer Day"]["Relative Humidity"] == "64.0%", wx["Summer Day"]
        assert wx["Summer Day"]["Solar Radiation Flux"] == "0.5 kW/m²", wx["Summer Day"]
        facet = {f.label: f.value for f in weather_fields(ws, next(
            w for w in ws.nodes.values() if w.cls == "Weather"), _FACET_UNITS)}
        assert facet["Wind Speed"].endswith("mph"), facet["Wind Speed"]
        print("  weather fields: order + units (m/s | mph, kW/m², 64.0%)")

    # Pasquill classes + weather note against the full-class sample
    ps = os.path.join(d, "Sample_PasquillStability.PSU")
    if os.path.exists(ps):
        w = parse(ps)
        got = {n.name: {f.label: f.value for f in weather_fields(w, n)}
               for n in w.nodes.values() if n.cls == "Weather"}
        assert got["Pasquill B/C"]["Pasquill Stability"] == "B/C", got["Pasquill B/C"]
        assert got["Pasquill G"]["Pasquill Stability"] == "G", got["Pasquill G"]
        assert got["Pasquill A"]["Note"] == "Weather note", got["Pasquill A"]
        print("  Pasquill classes A..G + weather note match Sample_PasquillStability.PSU")

    # pressure is stored gauge: result FluidPressure == input Pressure + 1 atm
    for vv in ws.nodes.values():
        if vv.cls != "Vessel":
            continue
        dr = next((ws.nodes[n] for n in ws.subtree(vv.id)
                   if ws.nodes[n].cls == "DischargeResults"), None)
        disc = _child(ws, vv.id, "Discharge")
        if not (dr and disc and "Pressure" in disc.attrs):
            continue
        blk = read_block(ws.path, dr)
        fp = _f(blk[blk.index("-A DS FluidPressure") + 2])
        assert abs((fp - _f(disc.attrs["Pressure"])) - 101325) < 1, (vv.name, fp)
        print("  pressure stored gauge (FluidPressure = Pressure + 1 atm)")
        break

    # discharge results: present -> value, absent -> "-"
    ls = os.path.join(d, "Sample_LinkedSource.PSU")
    if os.path.exists(ls):
        w = parse(ls)
        for cls in ("Vessel", "Source"):
            m = next(n for n in w.nodes.values() if n.cls == cls)
            dg = {f.label: f.value for f in model_discharge(w, m)}
            assert dg["Release Rate"].endswith("kg/s") and dg["Release Rate"] != "-", (cls, dg)
        src1 = next(n for n in w.nodes.values() if n.cls == "Source")
        assert is_linked_source(w, src1)
        # a single-segment Source: one segment; the four discharge fields
        # equal the flat view, plus its own Temperature/State (= Input's);
        # field order = SEGMENT_EDITS (mirrors PHAST's segment table)
        segs1 = source_segments(w, src1)
        assert len(segs1) == 1, len(segs1)
        assert [f.label for f in segs1[0]] == list(SEGMENT_EDITS), segs1[0]
        sd1 = {f.label: f.value for f in segs1[0]}
        for f in model_discharge(w, src1):
            assert sd1[f.label] == f.value, (f.label, sd1[f.label], f.value)
        inp1 = {f.label: f.value for f in model_inputs(w, src1)}
        assert sd1["Temperature"] == inp1["Temperature"]
        assert sd1["State"] == inp1["State"]
        assert source_segments(w, next(n for n in w.nodes.values()
                                       if n.cls == "Vessel")) == []
        print("  discharge results resolve for linked Vessel + Source "
              "(Source = 1 segment incl. Temperature/State)")
    sm = os.path.join(d, "Sample_Source.PSU")
    if os.path.exists(sm):
        w = parse(sm)
        assert not is_linked_source(w, next(n for n in w.nodes.values() if n.cls == "Source"))
        print("  manual Source not flagged as vessel-generated")
    # a big-file vessel with no saved results shows dashes
    dg = {f.label: f.value for f in model_discharge(ws, ws.nodes[8895])}
    assert all(v == "-" for v in dg.values()), dg
    print("  discharge results show '-' when not run/saved")

    # multi-segment Source (big-file ground truth, user-pinned 2026-07-10):
    # '010-009\PCA' under '1-Horizontal Impingement' has two discharge
    # segments, release rates 44.66 and 20.0
    ms = find_model(ws, "010-009\\PCA", "1-Horizontal Impingement")
    if ms is not None:
        segs = source_segments(ws, ms)
        assert len(segs) == 2, len(segs)
        assert all([f.label for f in s] == list(SEGMENT_EDITS) for s in segs)
        sd = [{f.label: f.value for f in s} for s in segs]
        r1, r2 = (float(d["Release Rate"].split()[0]) for d in sd)
        assert abs(r1 - 44.66) < 0.01 and abs(r2 - 20.0) < 0.01, (r1, r2)
        for f in model_discharge(ws, ms):   # flat view = segment 1
            assert sd[0][f.label] == f.value, (f.label, sd[0][f.label], f.value)
        # per-segment Temperature/State (both segments 2-Phase at the same T)
        assert sd[0]["Temperature"] == sd[1]["Temperature"] != "-"
        assert sd[0]["State"] == sd[1]["State"] == "2-Phase", sd[0]["State"]
        print(f"  multi-segment Source: {ms.name!r} -> 2 segments "
              f"({r1} / {r2} kg/s, own Temperature/State)")
        # the segments survive a cross-file graft, and a per-segment edit
        # lands only in its element (material left behind on purpose — GUID
        # links are strings, and skipping the system subtree keeps the block
        # collection pass short)
        if os.path.exists(es):
            import tempfile
            we = parse(es)
            prj = next(n for n in ws.by_class("Project")
                       if n.name == "1-Horizontal Impingement")
            disp_ms = _child(ws, ms.id, "Dispersion")
            tmp = os.path.join(tempfile.gettempdir(), "psu_selfcheck_seg.PSU")
            write_psu(tmp, "SegOut", we,
                      [(prj.name, ws, prj.id, [(ws, ms.id)])], [], [],
                      edits={(id(ws), disp_ms.id): {"ReleaseRates": {1: 25.0}}})
            w2 = parse(tmp)
            ms2 = find_model(w2, ms.name, prj.name)
            assert ms2 is not None
            segs2 = source_segments(w2, ms2)
            sd2 = [{f.label: f.value for f in s} for s in segs2]
            assert abs(float(sd2[1]["Release Rate"].split()[0]) - 25.0) < 0.01
            assert segs2[0] == segs[0], "segment 1 untouched"
            assert {k: v for k, v in sd2[1].items() if k != "Release Rate"} == \
                   {k: v for k, v in sd[1].items() if k != "Release Rate"}, \
                   "other segment-2 fields untouched"
            os.remove(tmp)
            print("  multi-segment Source survives write_psu graft; "
                  "segment-2 edit lands in element 1 only")

    # saved results: they live ONLY under Success/NoResult wrapper children;
    # PHAST deletes them when inputs change without a re-run — pinned by the
    # sample pair; write_psu(strip_results=) mimics that on both paths
    sr = os.path.join(d, "Sample_SavedResults.PSU")
    nrf = os.path.join(d, "Sample_NoSavedResults.PSU")
    if os.path.exists(sr) and os.path.exists(nrf):
        import tempfile
        w = parse(sr)
        wn = parse(nrf)
        v = next(n for n in w.nodes.values() if n.cls == "Vessel")
        vn = next(n for n in wn.nodes.values() if n.cls == "Vessel")
        wraps = result_wrappers(w, v)
        assert len(wraps) == 8 and all(x.cls == "Success" for x in wraps), wraps
        assert result_wrappers(wn, vn) == [], \
            "modified + saved without re-run -> PHAST deleted the results"
        in_wraps = set()
        for x in wraps:
            in_wraps |= w.subtree(x.id)
        assert all(n.id in in_wraps or n.cls in RESULT_WRAPPERS
                   for n in w.nodes.values()
                   if "Results" in n.cls or "History" in n.cls), \
            "every result node sits inside a wrapper subtree"

        def runstate(ww, m):
            blk = read_block(ww.path, m)
            return next((blk[i + 2] for i, l in enumerate(blk)
                         if l == "-A IS RunState"), None)
        assert runstate(w, v) == runstate(wn, vn), \
            "RunState is NOT the staleness signal (wrapper presence is)"

        prj = next(n for n in w.nodes.values() if n.cls == "Project")
        plan = [(prj.name, w, prj.id,
                 [(w, m.id) for m in study_models(w, prj.id)])]
        mats = [(w, st.id) for st in w.by_class("streamType")]
        wx = [(w, x.id) for x in w.by_class("Weather")
              if w.nodes[x.parent].cls == "WeatherFolder"]
        tmp = os.path.join(tempfile.gettempdir(), "psu_selfcheck_res.PSU")
        # kept path, unedited: results survive verbatim
        warns = write_psu(tmp, "KeepRes", w, plan, mats, wx)
        assert not warns, warns
        w2 = parse(tmp)
        v2 = find_model(w2, v.name, prj.name)
        assert len(result_wrappers(w2, v2)) == 8
        assert [f.value for f in model_discharge(w2, v2)] == \
               [f.value for f in model_discharge(w, v)]
        # kept path, stripped: wrappers gone, every input child intact
        disc_r = _child(w, v.id, "Discharge")
        warns = write_psu(tmp, "StripRes", w, plan, mats, wx,
                          edits={(id(w), disc_r.id): {"Pressure": 7e5}},
                          strip_results={(id(w), v.id)})
        assert not warns, warns
        w2 = parse(tmp)
        v2 = find_model(w2, v.name, prj.name)
        assert result_wrappers(w2, v2) == []
        assert sorted(w2.nodes[c].cls for c in w2.child_ids(v2.id)) == \
            sorted(w.nodes[c].cls for c in w.child_ids(v.id)
                   if w.nodes[c].cls not in RESULT_WRAPPERS)
        assert abs(float(_child(w2, v2.id, "Discharge").attrs["Pressure"])
                   - 7e5) < 1e-6
        # per-weather strip: drop only wrappers computed under a named weather
        wnames = {wrapper_weather(w, x) for x in wraps}
        assert None not in wnames and wnames, wnames
        wn_one = next(iter(wnames))

        # results_summary / model_weather_names (the results icons' data):
        # the run+saved vessel has discharge results and non-discharge results
        # for every weather; the never-rerun copy has neither. A spec previews
        # what a save keeps, mirroring write_psu's own drop predicate.
        disch, cov = results_summary(w, v)
        assert disch and cov == wnames, (disch, cov, wnames)
        assert cov <= model_weather_names(w, v), "coverage within applicable"
        assert results_summary(wn, vn) == (False, set())
        assert results_summary(w, v, True) == (False, set()), "full strip"
        d2, c2 = results_summary(w, v, {NON_DISCHARGE})
        assert d2 and c2 == set(), "NON_DISCHARGE keeps only discharge"
        d3, c3 = results_summary(w, v, {wn_one})
        assert c3 == wnames - {wn_one}, "named weather case dropped"
        assert results_summary(w, v, present=set()) == (False, set()), \
            "no weather cases at the destination -> nothing usable"
        d4, c4 = results_summary(w, v, present={wn_one.lower()})
        assert c4 == {wn_one}, "present keeps only that case's results"

        # a weather rename carries through to the wrapper names (+ the pointer
        # already follows the renamed node)
        wxr = next(x for x in w.by_class("Weather")
                   if w.nodes[x.parent].cls == "WeatherFolder"
                   and x.name == wn_one)
        write_psu(tmp, "WxName", w, plan, mats, wx,
                  renames={(id(w), wxr.id): "Renamed Wx"})
        w2 = parse(tmp)
        wxr2 = next(x for x in w2.by_class("Weather")
                    if w2.nodes[x.parent].cls == "WeatherFolder")
        assert wxr2.name == "Renamed Wx"
        v2 = find_model(w2, v.name, prj.name)
        for x in result_wrappers(w2, v2):
            assert wn_one not in x.name and "Renamed Wx Results" in x.name, x.name
            assert wrapper_weather(w2, x) == "Renamed Wx"   # pointer follows too

        write_psu(tmp, "StripWx", w, plan, mats, wx,
                  strip_results={(id(w), v.id): {wn_one}})
        w2 = parse(tmp)
        v2 = find_model(w2, v.name, prj.name)
        kept = result_wrappers(w2, v2)
        assert all(wrapper_weather(w2, x) != wn_one for x in kept), \
            "the named weather's wrappers must be gone"
        assert len(kept) == sum(1 for x in wraps
                                if wrapper_weather(w, x) != wn_one)
        # an unrelated weather name strips nothing
        write_psu(tmp, "StripNone", w, plan, mats, wx,
                  strip_results={(id(w), v.id): {"NoSuchWeather"}})
        assert len(result_wrappers(parse(tmp),
                   find_model(parse(tmp), v.name, prj.name))) == 8
        # NON_DISCHARGE: everything but the discharge wrappers goes (a
        # Height/Direction/Bund edit leaves the discharge calc valid)
        n_disch = sum(1 for x in wraps if is_discharge_wrapper(w, x))
        assert 0 < n_disch < len(wraps), n_disch
        write_psu(tmp, "StripNonDis", w, plan, mats, wx,
                  strip_results={(id(w), v.id): {NON_DISCHARGE}})
        w2 = parse(tmp)
        v2 = find_model(w2, v.name, prj.name)
        kept = result_wrappers(w2, v2)
        assert len(kept) == n_disch and \
            all(is_discharge_wrapper(w2, x) for x in kept), \
            [x.name for x in kept]
        assert [f.value for f in model_discharge(w2, v2)] == \
               [f.value for f in model_discharge(w, v)], \
            "discharge data must survive a NON_DISCHARGE strip"
        # graft path (into the empty skeleton): stripped vs kept
        if os.path.exists(es):
            we = parse(es)
            write_psu(tmp, "StripGraft", we, plan, mats, [],
                      strip_results={(id(w), v.id)})
            w2 = parse(tmp)
            v2 = find_model(w2, v.name, prj.name)
            assert v2 is not None and result_wrappers(w2, v2) == []
            write_psu(tmp, "KeepGraft", we, plan, mats, wx)
            w2 = parse(tmp)
            v2 = find_model(w2, v.name, prj.name)
            assert len(result_wrappers(w2, v2)) == 8, \
                "unstripped graft carries the results"
            # weather rename carries into wrapper names on the graft path too
            write_psu(tmp, "GraftWxName", we, plan, mats, wx,
                      renames={(id(w), wxr.id): "Renamed Wx"})
            w2 = parse(tmp)
            v2 = find_model(w2, v.name, prj.name)
            for x in result_wrappers(w2, v2):
                assert "Renamed Wx Results" in x.name \
                    and wrapper_weather(w2, x) == "Renamed Wx", x.name
        os.remove(tmp)
        print("  saved results: 8 wrappers in Sample_SavedResults, 0 after "
              "modify-without-rerun; strip_results mimics PHAST on both paths")

        # regression: a grafted model's wrapper -> Weather pointer must resolve
        # even when the weather was staged from a DIFFERENT workspace than the
        # model (so it's grafted, not kept). Two parses of the same file give
        # two workspaces sharing the weather name; template = w, model grafted
        # into New Study, weather grafted from w2. Before extern indexed grafts
        # this produced "unresolved pointer to Weather" warnings (copy-order
        # dependent, since order flipped which file became the template).
        w2 = parse(sr)
        wf2 = next(n for n in w2.nodes.values() if n.cls == "WeatherFolder")
        wx2 = [w2.nodes[c] for c in w2.child_ids(wf2.id)
               if w2.nodes[c].cls == "Weather"]
        mat = material_of(w, v)
        warns = write_psu(tmp, "WxGraft", w,
                          [("New Study", None, None, [(w, v.id)])],
                          [(w, mat.id)] if mat else [],
                          [(w2, x.id) for x in wx2])
        assert not warns, warns[:3]
        w3 = parse(tmp)
        v3 = find_model(w3, v.name, "New Study")
        assert v3 is not None and all(
            wrapper_weather(w3, x) is not None for x in result_wrappers(w3, v3)), \
            "a cross-ws-staged weather must resolve the grafted model's results"
        os.remove(tmp)
        print("  cross-ws staged weather resolves a grafted model's result "
              "pointers (extern indexes grafts, not just kept nodes)")

        # deep Model/Weather equality (deep_signature / deep_rows) + the seek
        # fast path that makes it instant (read_block via Node.off0)
        for n in list(w.nodes.values())[::7]:   # every 7th node: seek == stream
            fast = read_block(w.path, n)
            keep, n.off0 = n.off0, -1
            assert fast == read_block(w.path, n), (n.id, n.cls)
            n.off0 = keep
        sa = deep_signature(w, v)
        assert len(sa["Saved results"][1]) == 8
        v2 = next(n for n in w2.nodes.values() if n.cls == "Vessel")
        assert sa == deep_signature(w2, v2), \
            "two parses of one file must be deep-equal"
        assert not deep_rows(sa, sa)
        wxa = next(n for n in w.nodes.values() if n.cls == "Weather")
        wxb = next(n for n in w2.nodes.values() if n.cls == "Weather")
        assert deep_signature(w, wxa) == deep_signature(w2, wxb)
        # NoSavedResults = the same vessel, inputs byte-identical, wrappers
        # deleted -> exactly one diff row (Saved results); SaveStripCheck =
        # our Temperature-edit save -> that input diff + the wrappers
        rows = deep_rows(sa, deep_signature(wn, vn))
        assert [r[0] for r in rows] == ["Saved results"], rows
        ssc = os.path.join(d, "SaveStripCheck.PSU")
        if os.path.exists(ssc):
            wc = parse(ssc)
            vc = next(n for n in wc.nodes.values() if n.cls == "Vessel")
            rows = deep_rows(sa, deep_signature(wc, vc))
            assert [r[0] for r in rows] == ["Discharge · Temperature",
                                            "Saved results"], rows
        print("  deep equality: two parses equal; NoSavedResults = wrapper-only"
              " diff; SaveStripCheck = Temperature + wrappers; read_block seek"
              " path byte-identical to the stream")

    print("\nself-check OK")


if __name__ == "__main__":
    _self_check()
