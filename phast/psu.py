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

This module only *reads*. Merge/transfer (writing) is a separate concern.
"""
from __future__ import annotations
import io
import os
import json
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
}

# Array attributes to keep in full (Node.arrays) rather than just the first
# element — moleAmount for composition, Notes for user notes on objects.
KEEP_ARRAYS = {"moleAmount", "Notes"}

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
    "leak": (lambda m: m / 0.0254, "in"),
    "height": (lambda m: m / 0.3048, "ft"),
    "rate": (lambda r: r / 0.45359237, "lb/s"),
    "velocity": (lambda v: v / 0.3048, "ft/s"),
    "wind": (lambda v: v * 2.236936, "mph"),
    "time": (lambda s: s, "s"),
}
# Insertion order = dropdown order; first is the default.
UNIT_SYSTEMS = {
    "Default (barg, C, kg, m3, mm, m, kg/s, m/s, s)": _DEFAULT_UNITS,
    "FACET (psig, F, lb, USgal, in, ft, lb/s, ft/s, s)": _FACET_UNITS,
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


def parse(path: str) -> Workspace:
    """Single streaming pass -> lightweight structural index (no attr values).

    Consumes iter_lines(), so peak memory is just the node index (~one small
    Node per object) plus one 16 MB chunk, independent of file size. This is
    what lets it scale past 2 GB without the ~2x-file-size peak of read-all.
    """
    nodes: dict[int, Node] = {}
    cur_cls = ""
    it = enumerate(iter_lines(path))
    next(it), next(it), next(it)  # three header lines
    nextline = lambda: next(it)[1]   # noqa: E731
    for line0, s in it:
        if s.startswith("-XT "):
            # Label is the type discriminator (Vessel, Weather, ...).
            cur_cls = s[4:].split(":", 1)[0]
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
            line1, a = next(it)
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
                elif attr in KEEP_ATTRS:
                    kept[attr] = val
                    kflags[attr] = flags
            elif typ in ARRAY:
                flags = nextline()          # per-attr state code
                cnt = int(nextline())
                if attr in KEEP_ARRAYS or (name == "molecularWeight" and attr == "equationCoefficients"):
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
                          kept, kflags, karrays)

    root = next(nid for nid, nd in nodes.items() if nd.parent is None)
    ws = Workspace(path, nodes, root)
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
    out: set[str] = set()
    for n in ws.nodes.values():
        if n.cls != "component":
            continue
        cf = ws.nodes.get(n.parent)
        pk = ws.nodes.get(cf.parent) if cf else None
        if cf and cf.cls == "ComponentFolder" and pk and pk.cls == "package":
            if any(ws.nodes[k].cls == "DataItem" for k in ws.child_ids(n.id)):
                out.add(n.name)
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

    wf = first("WeatherFolder")
    if wf is not None:
        nweather = sum(1 for c in ws.child_ids(wf.id) if ws.nodes[c].cls == "Weather")
        out.append(View(wf.name or "Global Weathers", "weather", [wf.id], real_id=wf.id,
                        count=nweather))

    ps = next((ws.nodes[c] for c in root_kids if ws.nodes[c].cls == "ParameterSet"), None)
    if ps is not None:
        out.append(View(ps.name or "Parameters", "params", [ps.id], real_id=ps.id))

    return out


def study_models(ws: "Workspace", project_id: int) -> list["Node"]:
    """A Study's models (Vessels/Sources) sorted A-Z. Omits the per-study
    Local Parameters (ParameterSet), which the GUI doesn't show."""
    kids = [ws.nodes[c] for c in ws.child_ids(project_id)
            if ws.nodes[c].cls != "ParameterSet"]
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


def model_material(ws: "Workspace", node: "Node") -> tuple[str, list[tuple]]:
    """(material label, composition rows A-Z + Note) for a Vessel/Source.

    Resolved via ModelMaterial.StreamGuid -> the stream's streamType. The label is
    the mixture (or, for a pure, chemical) name plus the detected composition basis,
    e.g. "005-051 (mass %)". Rows are dual + normalized (name, mole %, mass %)
    triples — what the model effectively uses (a summation miss is renormalised;
    the flag stays on the label). Returns ("-", []) if the material can't be
    resolved.
    """
    if node.cls not in ("Vessel", "Source"):
        return ("-", [])
    mm = _child(ws, node.id, "ModelMaterial")
    st = ws.stream_by_guid.get(mm.attrs.get("StreamGuid")) if mm else None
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
    rows.append(Field("State", enum(disc if is_vessel else disp,
                                    "PhaseCode" if is_vessel else "PhaseCodes",
                                    RELEASE_STATES) or "-"))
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
    rows.append(Field("Note", _note(ws, node) or "-"))   # user note, last item
    return rows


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


def model_discharge(ws: "Workspace", node: "Node", units=None) -> list[Field]:
    """Discharge (release) results for a Vessel/Source. Missing values show '-'.

    Vessels only carry these if the file was run and results saved; Sources have
    them the majority of the time (they define the release directly). `units` is
    a UNIT_SYSTEMS entry (default metric).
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
        if val is None:
            rows.append(Field(label, "-"))
        elif quantity is None:
            rows.append(Field(label, f"{val:.4g}"))
        else:
            conv, unit = units[quantity]
            rows.append(Field(label, f"{conv(val):.4g} {unit}"))
    return rows


def read_block(path: str, node: Node) -> list[str]:
    """Return the exact source lines of one object's block (for display/round-trip).

    Streams and stops at the block's end, so it never loads the whole file.
    """
    out = []
    for i, s in enumerate(iter_lines(path)):
        if i < node.line0:
            continue
        if i > node.line1:
            break
        out.append(s)
    return out


def _self_check():
    import sys, time, glob, os.path as osp
    # ground-truth asserts are pinned to this file (node ids, mixture names)
    big = "examples/MPC Garyville Rev20-DetailedFire.PSU"
    files = sys.argv[1:] or ([big] if osp.exists(big) else glob.glob("examples/*.PSU"))
    assert files, "no PSU file given and none in examples/"
    path = files[0]
    t = time.time()
    ws = parse(path)
    dt = time.time() - t
    print(f"parsed {len(ws.nodes)} nodes from {path} in {dt:.1f}s")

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
    assert "Global Weathers" in labels and "Parameters" in labels, labels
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
    facet = {f.label: f.value for f in model_inputs(ws, v, UNIT_SYSTEMS[
        "FACET (psig, F, lb, USgal, in, ft, lb/s, ft/s, s)"])}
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
        print("  saturated-liquid / ambient-pressure annotations match sample")

    # notes: last Input field on a Vessel/Source, and last Material row on a mixture
    nt = os.path.join(d, "Sample_Notes.PSU")
    if os.path.exists(nt):
        w = parse(nt)
        m = next(n for n in w.nodes.values() if n.cls in ("Vessel", "Source"))
        inp = model_inputs(w, m)
        assert inp[-1].label == "Note" and inp[-1].value == "This is a Vessel/Source style note", inp[-1]
        matrows = model_material(w, m)[1]
        assert matrows[-1] == ("Note", "Mixture note"), matrows[-1]
        print("  notes: Vessel/Source note (last Input) + mixture note (last Material row)")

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
            w for w in ws.nodes.values() if w.cls == "Weather"),
            UNIT_SYSTEMS["FACET (psig, F, lb, USgal, in, ft, lb/s, ft/s, s)"])}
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
        assert is_linked_source(w, next(n for n in w.nodes.values() if n.cls == "Source"))
        print("  discharge results resolve for linked Vessel + Source")
    sm = os.path.join(d, "Sample_Source.PSU")
    if os.path.exists(sm):
        w = parse(sm)
        assert not is_linked_source(w, next(n for n in w.nodes.values() if n.cls == "Source"))
        print("  manual Source not flagged as vessel-generated")
    # a big-file vessel with no saved results shows dashes
    dg = {f.label: f.value for f in model_discharge(ws, ws.nodes[8895])}
    assert all(v == "-" for v in dg.values()), dg
    print("  discharge results show '-' when not run/saved")

    print("\nself-check OK")


if __name__ == "__main__":
    _self_check()
