# PHAST File Operations

GUI tool to inspect PHAST 6.7 workspace files (`*.PSU`) and transfer/merge
objects (Studies, Models, Folders, Materials, Mixtures, Weathers) between them,
carrying their hidden references along.

`*.PSU` files are git-ignored (they are large; the sample is 532 MB).

> **Status:** the read/inspect side is complete. The merge/create **writer** is
> the next milestone — see [`HANDOFF.md`](HANDOFF.md) for orientation and the
> ordered next steps.

## Run

```
python phast/psu.py [file.PSU]   # parser self-check + inventory (defaults to examples/)
python gui.py [file.PSU ...]     # browse workspaces, preview a transfer set
```

Stdlib only — no dependencies, no install. Python 3.10+.

## File format (reverse-engineered from the v6.7 sample)

UTF-16LE, line-oriented. A workspace is a flat sequence of objects grouped by
class; the containment tree is defined by `Parent` pointers, not by nesting.

```
XobjectApplication 10 <name>     header line 1
<n>                              header line 2
NodeCount <N>                    header line 3
-XT <Label>:<BaseClass> <count>  opens a class group (Label = e.g. Vessel, Weather)
-XO <name>                       an object instance
Node <id> <flags> <key>          integer id + lookup key
-A <TYPE> <AttrName>             an attribute
<state>                            per-attribute state code (see below)
<value>                            scalar: one value line; arrays add a count + N values
*                                closes the object (nesting is flat, depth 1)
*                                extra * closes the -XT group
```

Attribute TYPEs: `IS/DS/SS/PS` scalars (int/double/string/**pointer**),
`IA/DA/SA/SU` arrays (`SU` = string/unicode array, e.g. edit history — appears in
`.xpu` material databases, which use the same format). **`PS` = a pointer to
another node's id** — these are the cross references. Every node except root
(id 1) has a `Parent` PS attribute, so `Parent` pointers fully define the tree.

**The state code** (the line between the `-A` header and the value) tells you
whether the stored value is real: **`7` = user-specified**, **`6` = left at
PHAST's default** (the stored value is a placeholder — PHAST substitutes its own
default at load; e.g. release height defaults to 1 m), **`1` = computed/derived
or an always-present internal** (e.g. the mass PHAST computes from a user-entered
volume). The parser keeps this per kept attribute in `Node.aflags`; the GUI uses
it to green defaults and bold user-entered values. Confirmed against
`Sample_Heights.PSU`.

Tree shape a Phast user recognizes:
`Workspace → Project (Study/Folder) → Vessel/Source (Model) → parameter/result
sub-nodes`; plus `WeatherFolder` (weathers) and `system` (the shared
component/phase/stream material + thermo-property database — the bulk of the
file: ~23k `Method`, ~5k `Property`, ~1.3k `component`).

## Status

- [x] Streaming parser → node index, tree, references (`phast/psu.py`, ~20-30s /
      532 MB, **flat ~10-30 MB peak RAM regardless of file size** — handles >2 GB)
- [x] Reference **closure** (`subtree ∪ transitive PS refs`) — "pick up hidden references"
- [x] Read-only GUI (`gui.py`): multi-file columns; curated outline (Studies /
      Materials → Pures + Mixtures / Global Weathers / Parameters); pures badged
      frozen (red) / unfrozen (green); models show **Input** + **Discharge** field
      views; sources labelled from-vessel vs manual; transfer-set preview
- [x] **Reader/inspector complete** — all decodings sample-verified by the self-check
- [ ] **Writer** (merge into existing / transfer to new file) — next milestone,
      fresh session; see [`HANDOFF.md`](HANDOFF.md)

### Model fields: Vessel vs Source

Under a Study, a **Vessel** is a true model — it owns a `Discharge` child object
and PHAST computes the release from vessel conditions. A **Source** is a
user-defined discharge object — no `Discharge` child; the release is defined
directly as `Dispersion` rate arrays. In the GUI each model expands to an
**Input** node and a **Discharge** node; `model_inputs()` / `model_discharge()`
build these. Both types show the same field list, with `-` where a field doesn't
apply (Sources have no Pressure / Volume / Leak Size).

| Field | Vessel source | Source source |
|---|---|---|
| Type | `Discharge.EventCode` (enum) | "User-defined source" |
| Pressure | `Discharge.Pressure` | — |
| Temperature | `Discharge.Temperature` | `Dispersion.Temperatures[0]` |
| State | `Discharge.PhaseCode` (enum) | `Dispersion.PhaseCodes[0]` (enum) |
| Mass | `Discharge.Inventory` | `Dispersion.Inventory` |
| Volume | `Discharge.VolumeInventory` | — |
| Leak Size | `Discharge.HoleDiameter` | — |
| Height | `DischargeParameters.Elevation` | same |
| Direction | `Building.Direction` (enum) | same |
| Note | child `Notes` object's `SA` text (`-` if none) | same |

A user note lives in a child `Notes` node (`-A SA Notes` string array); `_note()`
reads it. It's the last Input field on a Vessel/Source, and the mixture's own note
is appended as the last row of the Material node (after the last component).

`Mass` and `Volume` are **both stored**, but only one is the user's input (state
`7`, shown **bold**); PHAST computes the other from it (state `1`). `Building`
backs PHAST's Indoor/Outdoor tab despite the name.

Values are stored SI; a **units dropdown** picks the display system (`UNIT_SYSTEMS`
in `psu.py`) — **Default** (barg, °C, kg, m³, mm, m, kg/s, m/s, s) or **FACET**
(psig, °F, lb, USgal, in, ft, lb/s, ft/s, s). Leak Size uses the small length
unit, Height the large one. Changing it re-renders open field views in place.

**Pressure is stored gauge**, not absolute — verified: a vessel's result
`FluidPressure` equals its input `Pressure` + 101325 Pa (1 atm). So the displayed
value is gauge with no offset applied (matching the PHAST GUI), labelled
`barg`/`psig`.

Discharge (release) results — `-` unless present (Vessels: only if run + saved;
Sources: usually present):

| Field | Vessel (`DischargeResults`) | Source (`Dispersion`) |
|---|---|---|
| Release Rate | `AvgMassFlows` | `ReleaseRates[0]` |
| Discharge Velocity | `AvgFinalVelocities` | `Velocities[0]` |
| Liquid Fraction | `AvgLiquidFractions` | `LiquidFractions[0]` |
| Duration of Discharge | `AvgReleaseDurations` | `Durations[0]` |

Enum decodings (unknown codes shown as `code <n>`):

- **EventCode** (Type): `0` Catastrophic Rupture, `1` Line Rupture, `4` Leak,
  `5` Fixed Duration, `7` Long Pipeline
- **PhaseCode/PhaseCodes** (State): `0` Vapor, `1` Liquid, `2` 2-Phase
- **Direction**: `0` Horizontal, `4` Horizontal Impingement
- **PasqIndex** (Pasquill Stability): `1`=A, `2`=A/B, `3`=B, `4`=B/C, `5`=C,
  `6`=C/D, `7`=D, `8`=E, `9`=F, `10`=G (half-classes A–D; from
  `Sample_PasquillStability.PSU`)

Under **Global Weathers**, each weather expands (`weather_fields()`) to a curated
set instead of its raw `WeatherParameters` child: Wind Speed (`Weather.WindSpeed`
— m/s default, **mph** in FACET, its own `wind` unit quantity), Atmospheric
Temperature (`AtmosTemp`), Relative Humidity (`Humidity`, fraction→% to 1 dp),
Solar Radiation Flux (`SolarFlux`, stored W/m² → **kW/m²** both systems), Pasquill
Stability (`PasqIndex`), Surface Temp. Dispersion (`SurfaceTemp`), Surface Temp.
Pool (`BundTemp`), then the weather **Note** last. Temperatures/wind honour the
units dropdown.

**Vessel-generated vs manual Source** (`is_linked_source()`): a source generated
from a vessel has `Dispersion.UseBurstPressure == 1` with a stored `BurstPressure`
(= the origin vessel's release pressure); a manual source has neither. There is
**no explicit pointer to the origin vessel** — you can tell *that* it came from a
vessel, not *which*, and it may be a static snapshot rather than a live link.

### Sample files (ground-truth fixtures)

Small `examples/Sample_*.PSU` files each pin down one decoding; `psu.py`'s
self-check asserts against them when present:

| File | Confirms |
|---|---|
| `Sample_Frozen` / `Sample_Unfrozen` | frozen ⇔ registry component has `DataItem`s |
| `Sample_ScenarioTypes` | EventCode → Type names |
| `Sample_Direction` | Building.Direction → Horizontal / Horizontal Impingement |
| `Sample_States-Phases` | PhaseCode(s) → Vapor / Liquid / 2-Phase (Vessel + Source) |
| `Sample_Heights` | Elevation state 6 = default (1 m) vs 7 = user-set |
| `Sample_LinkedSource` / `Sample_Source` | vessel-generated vs manual source |
| `Sample_PressureAndTemperatureOptions` | Saturated Liquid (P/T) + Ambient Pressure |
| `Sample_MoleMassBasis` | a mole- and a mass-based mixture (no basis flag on disk) |
| `Sample_Notes` | note on a Vessel/Source and on a mixture |
| `Sample_PasquillStability` | PasqIndex → A..G (with half-classes) + weather note |

Molecular weights come from `phast/mw_table.json`, a snapshot of the PHAST
material database export `matls.xpu` (git-ignored). The self-check also asserts
the six ground-truth mixtures above and the `009-017` "sums to 78%" flag.

### Material / mixture / weather linkage (matters for merge)

Materials, mixtures, phases, and weathers are **not** linked by `PS` node-id
pointers — they carry none. They link by **string identity**: `guidHandle`
(GUID), `MaterialCasId` (CAS), and `StreamGuid`. A Model's `ModelMaterial` node
points at its mixture via `ModelMaterial.StreamGuid == streamType/stream
.guidHandle`. Material-DB layout:

```
system → package
  ├ streamType (one per mixture)
  │   ├ stream               conditions + guidHandle
  │   │   └ phase → Property   frozen physical properties (per phase)
  │   ├ ComponentFolder → component   the chemicals (name + GUID + CAS)
  │   └ StreamPropertyFolder → Method  frozen property/calc coefficients
  └ ComponentFolder (global component registry)
```

Each mixture (`streamType` subtree) carries its **own** frozen copy of every
chemical's properties. "Sharing" is logical (by name/GUID/CAS), not physical.

A model resolves to its material via `ModelMaterial.StreamGuid` → the stream's
`guidHandle` → its `streamType` (`model_material()`; the GUI shows this as an
expandable **Material** node under Input, listing components A-Z with %). The
Material label carries the composition basis, e.g. `005-051 (mass %)`.

`material_rows(ws, streamType)` builds that composition view — components A-Z with
%, then the mixture Note — and is shared: the same view drives the **top-level
Materials → Mixtures** entries (each mixture expands to its composition instead of
the raw stream/component/property sub-nodes), with the basis in the value column
and the amber summation-miss flag applied to the mixture row.

**Composition basis (mole vs mass).** Composition is always stored mole-based as
`phase.moleAmount` (per-component array on the `total` phase, index-aligned with
ComponentFolder order); the file records **no mole-vs-mass input flag** — a mass
entry is pre-converted to mole amounts on save (verified with
`Sample_MoleMassBasis.PSU`). `_composition()` recovers it in two stages:

1. **Basis — molecular-weight weighting (definitive).** Compute the mole-amount
   sum and the mass sum (`Σ moleAmount·MW`). Whichever normalises to ~1/~100 is
   the entered basis; the other lands wildly off (a mole mixture weighted by MW
   sums to *thousands*), so it's a clean decision, not a tolerance guess. The
   detected basis's percentages are shown, and the label reads `(mole %)` or
   `(mass %)`. Confirmed against six ground-truth mixtures (`005-051`, `063-*`,
   `055-039` = mass; `005-054`, `222-003`, `005-055` = mole). Across the big
   file, ~96% of mixtures normalise within 1% once the right basis is chosen.

2. **Quality flag — summation miss.** Truly normalised compositions sum to 100/1
   to within **~0.001%** (float artifacts only — measured: 171 of 215 big-file
   mixtures land there exactly). If the detected basis's sum is off by **>0.1%**
   *and a majority of its raw values look hand-entered*, that's a real summation
   miss — the label gains a `sums to N%` data-check flag (amber in the GUI), e.g.
   `005-051 (mass %, sums to 99.5%)`: clean mass values `[2.5, 1, 3, 5, 44, 44]`
   that total 99.5, so 0.5 is missing. `009-017 (mole %, sums to 78%)` is a
   clean whole-number mole entry 22 points short (a component was likely dropped).
   A flagged mixture shows its components' **true** values (which don't total
   100), so the miss is visible per-component; a normalised mixture is scaled to
   exactly 100 for a consistent `x.xx%` display.
   "Hand-entered" (`_clean()`) = within PHAST's float artifact (`2e-3`) of a
   **2-decimal** number (values are scaled to the % basis first): this accepts
   real entries like `12.34` and absorbs the sporadic `x.99999`/`x.10001`
   artifacts, while rejecting converted values (which carry genuine >4-decimal
   content). A 2-decimal grid is deliberate — the converted values here sit within
   ~1e-5 of a 4-decimal number, so only a coarser grid separates them; a
   legitimate 3-4 decimal entry would show `(basis uncertain)`, never a wrong
   basis.

Falls back to `(basis uncertain)` when the sum is off *and* the values don't look
hand-entered, or when a component's MW is unknown. The two tunable constants live
in `_composition`: the `0.001` flag threshold and the `2e-3` artifact tolerance.

**Molecular weights** — the file carries per-component MW **only for frozen
chemicals** (`molecularWeight` DataItem → `ws.mw_by_component`); unfrozen ones
resolve against PHAST's material database at load, and the file has **no real CAS
numbers** (only names + internal `MaterialCasId`/`CasID`). So MW is sourced
hybrid (`mw_lookup()`): this file's frozen MWs > a user-loaded material DB
(`load_material_db()`, the GUI's "Material DB…" button) > a bundled snapshot
`phast/mw_table.json` (399 chemicals extracted from a PHAST material database
export `matls.xpu`; those `.xpu` files parse with the same reader and are
git-ignored — only the extracted table is committed).

### "Frozen" and identity vs. equality

- **Frozen** is not one boolean on disk. A frozen chemical stores its saved
  property correlations as `DataItem` nodes under its **registry component**
  (`system → package → ComponentFolder → component`); an unfrozen chemical has
  **zero** DataItems there and PHAST fills its properties from the opening
  install's database at load. Detection is implemented in
  `frozen_chemicals(ws)`, confirmed against `examples/Sample_Frozen.PSU` /
  `Sample_Unfrozen.PSU`. (Note: `Property`/`Method` nodes and `RunState` are
  *not* the freeze signal — that was a wrong early guess. `RunState` is a
  separate calc-state enum: 5=calculated, 6/9/10/13=modified/not-run/etc.)
- So an unfrozen material with a matching name is *not* safe to assume identical
  — it resolves to whatever the target install's defaults are. The GUI now flags
  each pure as frozen / unfrozen for this reason.
- A name/CAS/GUID match is **identity**, not **equality**. Before merging
  same-named Materials, Models, or Weathers, compare the *content* PHAST would
  use — for a material, its frozen `DataItem` correlations (names + coefficients
  within tolerance); for a Model/Weather, its attributes + sub-node values. Three
  outcomes per match: identical → reuse target's; different → **conflict**, ask
  the user (keep target / keep source / import-and-rename); missing → import.
  An unfrozen material has no values to compare, so it's inherently a "verify in
  the destination" case.

### Writer mechanics (next milestone)

- Round-trip must be byte-faithful enough that PHAST re-opens the file; only
  validatable by opening the output in PHAST (not automatable here).
- Node `id`s are global; transferring into an existing file needs id
  renumbering with every `PS` pointer (incl. `Parent`) remapped consistently,
  **and** GUID/CAS references kept consistent (or deduped to the target's).
- **`closure()` gap:** it currently follows only `PS` pointers, so it misses the
  GUID/CAS-linked material/mixture graph. The transfer-set must also resolve
  `StreamGuid`/`MaterialCasId`/`guidHandle` via a GUID→node index. Defined task.
- Results nodes (`*Results`, `Success`, history) are excluded from input-only
  transfers; results transfer is a later task.
