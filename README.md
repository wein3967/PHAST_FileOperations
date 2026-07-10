# PHAST File Operations

GUI tool to inspect PHAST 6.7 workspace files (`*.PSU`) and transfer/merge
objects (Studies, Models, Folders, Materials, Mixtures, Weathers) between them,
carrying their hidden references along.

`*.PSU` files are git-ignored (they are large; the sample is 532 MB).

> **Status:** read/inspect, cross-file compare, the material equality engine,
> New File staging (with conflict duels + drag-and-drop), and the
> **transfer-to-new-file writer are complete and PHAST-validated** (models
> transferred from both MPC PSUs ran with results matching their sources).
> Next: editing staged objects + Excel export, then merge-into-existing-file —
> see [`HANDOFF.md`](HANDOFF.md).

## Run

```
python phast/psu.py [file.PSU]   # parser self-check + inventory (defaults to examples/)
python check_gui.py              # headless GUI regression (staging, duels, drag-drop, save)
python gui.py [file.PSU ...]     # browse workspaces, stage + save a New File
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
- [x] Cross-file **Compare**: right-click a Vessel/Source or Pure/Mixture row
      → "Compare across files" → side-by-side window across all loaded files,
      differing rows red, `— no match` where a file lacks the node. Identity
      match by name (`find_material` / `find_model`, models prefer the
      same-named Study). Compare semantics mirror the two views: a Mixture
      compares on the **true user-entered values** in each file's own basis
      (the Basis row flags a basis mismatch), with Basis / Frozen / Note rows;
      a model compare includes its material's composition as **normalized
      mole %** (`Material · <component>` rows — chemicals combined across the
      compared files, deduplicated, A-Z, above `Material · Note`), matching
      what the model uses. Identity only — the deep frozen-property equality
      engine is still the writer milestone.
- [x] Read-only GUI (`gui.py`): multi-file columns (multi-select Open dialog;
      ◀ ▶ reorder, ✕ close per column); curated outline (Studies /
      Materials → Pures + Mixtures / Global Weathers / Parameters) with **item
      counts** on Studies (+each study's model count), Pures, Mixtures (+each
      mixture's component count), Global Weathers, and the model's Material
      node; pures badged frozen (red) / unfrozen (green); models show
      **Input** + **Discharge** field views; sources labelled from-vessel vs
      manual; transfer-set preview; hovering any cell **or column heading**
      whose column truncates its text pops a tooltip with the full value
      (`CellTip`, attached to every tree incl. the Compare/duel dialogs)
- [x] **Reader/inspector complete** — all decodings sample-verified by the self-check
- [x] **New File staging** (`gui.py`): toolbar "New File" → a column pinned far
      right with fixed top-level nodes (Studies / Materials → Pures + Mixtures /
      Global Weathers / Parameters). Right-click a Study, Vessel/Source, Pure,
      Mixture, Weather, or Parameters row in any loaded file → "Copy to new
      file"; the whole **Materials** group and **Global Weathers** folder are
      also copyable (bulk-stages every child, same per-item dedup/conflict
      handling). Copyable rows can also be **dragged onto the New File column**
      (`DragCopy`: arms after 6 px so click/select/expand/context-menu are
      untouched; multi-selection drags together; a ghost label follows the
      cursor; drops anywhere else are no-ops — loaded PSUs are read-only, the
      New File column is the only target). Staged rows keep themselves A-Z
      under Studies (incl. the generated New Study), each study's models, and
      Pures / Mixtures. Staged items render exactly like their source column (same lazy
      subtrees: Input/Discharge fields, compositions, weather fields — read
      from the source workspace; iids namespaced `k|…` so several sources
      coexist in one tree, see `TreeColumn`). **Staged Studies are
      containers**: copying a Study creates a named container row and stages
      each of its models into it individually (same-named studies merge;
      removing a container removes its staged models). Individually copied
      models land in the generated **New Study** container by default, or —
      via drag-and-drop — in **a specific study container** by dropping on it
      (or anything inside it). **Linked materials travel automatically**
      (name/GUID identity, not PS pointers): a model stages its
      `material_of()` streamType, a mixture its component pures, a study every
      model's material. Dedup by name per group / per study container;
      right-click a staged row to remove (an emptied New Study disappears).
      `NewFileColumn.staged` (group / label / source ws / ids) plus
      `NewFileColumn.containers` (study containers: label / source ws / ids)
      are the writer's input — nothing is written to disk yet.
- [x] **Material equality engine** (`material_signature` / `signature_diff` in
      `phast/psu.py`; see "Frozen and identity vs. equality" below). Wired into
      New File staging: a same-named material from a *different* file is
      compared on content — identical → silent dedup; different → the **modal
      duel dialog** (the Compare-window tree: the user-facing material rows
      plus one red row per signature difference via `signature_rows()`, with
      "Keep staged" / "Use new" buttons — same pattern as Vessel/Source name
      clashes). Same-file collisions are the same node (PHAST enforces unique
      material names). Import-and-rename arrives with the writer. Pures also
      display-simplified: they expand to only a Note row.
- [x] **Model name-clash duel**: copying a Vessel/Source whose name is already
      staged under New Study opens a **modal** compare window (same format as
      Compare: Study, Input/Discharge fields, material as normalized mole %,
      differing rows red) with a *Keep staged* / *Use new* button per column.
      The winner (and its linked material) stays; the loser is discarded. A
      replaced model's old material remains staged (remove it by hand).
      Model names can legitimately repeat across Studies, so the clash check
      applies per study container.
- [x] **Writer v1 — transfer to new file** (`psu.write_psu` + the New File
      column's **Save…** button → save dialog). The *template* (the most
      common source workspace among staged items) supplies scaffolding —
      header, global parameter sets, system/package, weather folder — with its
      own Projects/streamTypes/Weathers/registry components stripped and the
      staged ones put in. Byte-conservative: items sourced from the template
      keep their original blocks verbatim (ids untouched); items from other
      files are grafted with fresh ids (allocated past the template's max),
      internal `PS` pointers remapped, graft roots re-anchored (model → its
      study container's Project, streamType → `package`, registry component →
      the registry `ComponentFolder`, Weather → `WeatherFolder`), and pointers
      leaving a graft matched into the kept template by (class, name) — 
      unresolved ones warn. A generated New Study clones the template's first
      Project scaffolding (minus models) and renames it. Each staged material
      carries one registry component per chemical (frozen preferred). GUID/CAS
      strings are copied as-is (that is how materials link). Self-check
      round-trips a sample (write → reparse → outline/materials/frozen-set/
      model-inputs equal). **PHAST-validated 2026-07-10**, both paths: (a) 4
      models copied from one file, and (b) a **cross-file mix** — several
      Vessels/Sources from each of the two MPC PSUs into one new file — both
      opened in PHAST without error (the cross-file case exercises fresh-id
      grafting, PS remap, extern matching, and dual-source materials/registry
      components). **Functionally verified in PHAST too**: transferred models
      from both sources *ran*, and rerun results matched the originating
      files; a forced material name conflict resolved through the duel dialog
      persisted correctly in the saved PSU. v1 limits: foreign-file Parameters
      are not transferred (warned); results nodes travel only when part of a
      staged subtree.
- [ ] **Edit staged objects** (next session): manually modify the New File's
      objects before saving — needs a per-staged-item value-override layer that
      `write_psu` applies when rewriting blocks (see HANDOFF)
- [ ] **Excel export of the New File** (next session): stdlib-only constraint
      applies — CSV is free; real `.xlsx` means hand-rolled zip+xml (doable) or
      relaxing the no-dependency rule (decision pending)
- [ ] **Writer — merge into existing file**; then import-and-rename (fresh
      name + `guidHandle`) and results transfer — see [`HANDOFF.md`](HANDOFF.md)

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

Each model also expands to a **Bund** section (`model_bund()`): the section row
resolves **Yes**/**No** in the Type column from `LocationData.Dike`; expanding
shows Bund Area (`LocationData.DikeArea`, stored m² — the attribute only exists
once a bund is set), Bund Height (the model's `PoolVapnParameters.BundHeight`),
and **Eq. Bund Rad.** — *not stored*: the radius of the circle with the bund's
area, √(area/π), labelled "(derived)". All three show `-` when No. Area honours
the units dropdown (m² / ft²); heights use the large length unit. Confirmed
against `Sample_Bund.PSU`.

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
| `Sample_FrozenModified` | equality: an edited property (laminar burning velocity 0.464→0.6) lands **only** in the registry component's `DataItem.equationCoefficients` |
| `Sample_ScenarioTypes` | EventCode → Type names |
| `Sample_Direction` | Building.Direction → Horizontal / Horizontal Impingement |
| `Sample_States-Phases` | PhaseCode(s) → Vapor / Liquid / 2-Phase (Vessel + Source) |
| `Sample_Heights` | Elevation state 6 = default (1 m) vs 7 = user-set |
| `Sample_LinkedSource` / `Sample_Source` | vessel-generated vs manual source |
| `Sample_PressureAndTemperatureOptions` | Saturated Liquid (P/T) + Ambient Pressure |
| `Sample_MoleMassBasis` | a mole- and a mass-based mixture (no basis flag on disk) |
| `Sample_Notes` | note on a Vessel/Source and on a mixture |
| `Sample_PasquillStability` | PasqIndex → A..G (with half-classes) + weather note |
| `Sample_Bund` | bund = `LocationData.Dike`; area `LocationData.DikeArea` (only present once set); height model's `PoolVapnParameters.BundHeight` (vessels 'Bund' 123 m²/0.5 m vs 'NoBund') |
| `Sample_EmptyStudy` | a fresh PHAST file: empty study = `Project` + `Local Parameters` only; **zero** streamTypes/registry components (a material-less file is legitimate); 3 default weathers. Writer self-check grafts a full study + materials into it cross-file |
| `Sample_EmptyStudyNoWeather` | a PHAST-saved file with an **empty `WeatherFolder`** — a zero-weather file is legitimate, matching the writer's output when no weathers are staged |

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

What a `streamType` subtree actually stores (measured across all 276 big-file
materials): the composition (`moleAmount`), ~20 **phase-level `Property`
values** under the `total` phase (criticalPressure etc. — stored numbers,
`RunState 5` = calculated by PHAST from install data + composition at save
time; every mixture has them, 32 of 59 pures too), and 95 **`Method`** nodes
recording each property's `SelectedMethod`. It does **not** carry per-chemical
correlations — zero `DataItem`s exist inside any streamType subtree; those
live only under the *registry* component, and only when frozen. "Sharing"
between materials is logical (by name/GUID/CAS), not physical.

A model resolves to its material via `ModelMaterial.StreamGuid` → the stream's
`guidHandle` → its `streamType` (`model_material()`; the GUI shows this as an
expandable **Material** node under Input, components A-Z in the same Mole %/
Mass % table with Basis/Calc. labels). The Material label carries the
composition basis, e.g. `005-051 (mass %)`. Unlike the Mixtures view, this one
is **normalized** (`normalize=True`): it shows what the model *effectively
uses* — a summation miss is renormalised to 100 over the entered components
and the opposite basis converted from that, so both columns are always filled
("Calc." even on a miss); the `sums to N%` flag stays on the label as the
audit trail, and the true entered values remain in Materials → Mixtures.

`material_rows(ws, streamType)` builds that composition view — components A-Z with
%, then the mixture Note — and is shared: the same view drives the **top-level
Materials → Mixtures** entries (each mixture expands to its composition instead of
the raw stream/component/property sub-nodes), with the basis in the value column
and the amber summation-miss flag applied to the mixture row. The top-level view
passes `dual=True`: component rows come back as (name, mole %, mass %) triples
filling dedicated **Mole % / Mass %** tree columns — an embedded table, entered
basis always filled. The mixture row itself labels the columns: **"Basis"**
under the entered basis, **"Calc."** under the derived one (blank on a miss). The opposite basis is only derivable when the composition
is complete: on a summation miss the missing fraction's MW is unknown, so the
opposite basis of the whole mixture is undefined — flagged (and basis-uncertain)
mixtures show `-` there and the header flag explains why.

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
- **PHAST enforces unique names for pure chemicals and mixtures** (per user,
  2026-07-07). So within a file, name is a true key for materials, and a
  cross-file name match is *the* candidate pair — no fuzzy matching needed.
  It also means import-and-rename must generate a fresh unique name (and a
  fresh `guidHandle`) or PHAST will reject the file.
- A name/CAS/GUID match is **identity**, not **equality**. Before merging
  same-named Materials, Models, or Weathers, compare the *content* PHAST would
  use — for a material, its frozen `DataItem` correlations (names + coefficients
  within tolerance); for a Model/Weather, its attributes + sub-node values. Three
  outcomes per match: identical → reuse target's; different → **conflict**, ask
  the user (keep target / keep source / import-and-rename); missing → import.
  An unfrozen material has no values to compare, so it's inherently a "verify in
  the destination" case.
- **The material equality engine is `material_signature(ws, st)` +
  `signature_diff(a, b)`** in `phast/psu.py`. The signature is the content
  PHAST uses: composition (raw `moleAmount` per component), each component
  chemical's **registry** `DataItem` correlations (`equationString` +
  `equationCoefficients`, floats compared with `math.isclose`), and the
  streamType's `Method` → `SelectedMethod` choices. Where the values live was
  pinned by `Sample_Frozen` vs `Sample_FrozenModified`: the edit changes only
  the registry component's DataItem coefficients — the streamType's own
  component copies carry **no** DataItems, and its Method nodes only name the
  selected method — plus the stored phase-level `Property` values (see the
  linkage section above). `signature_diff` returns `(conflicts, verifies,
  notes)`: `conflicts` = stored *input* content differs; `verifies` = a
  chemical is unfrozen on either side (nothing stored — equality undecidable;
  "unfrozen in both" is benign for the output file, since both copies resolve
  to the destination install's defaults, and the staging dedup treats it so);
  `notes` = the stored *calculated* `Property` values differ — evidence the
  sources differed (e.g. different installs) even with nothing frozen, but the
  destination may recompute them at load, so they're softer than conflicts.
  The self-check asserts the sample pair's only diff is
  `PROPANE · laminarBurningVelocity`, and that Molar vs Mass Basis mixtures
  produce `property criticalTemperature` notes.

### Writer mechanics (v1 shipped; merge-into-existing still open)

- Round-trip proved byte-faithful enough: PHAST re-opens `write_psu` output,
  runs the transferred models, and reproduces their source-file results
  (validated 2026-07-10). Still not automatable — every writer change needs a
  fresh PHAST open-test.
- Node `id`s are global; `write_psu` keeps template-sourced blocks verbatim
  (ids untouched) and grafts cross-file blocks with fresh ids + full `PS`
  remap. GUID/CAS strings are copied as-is. **Merge into an existing file**
  reuses this machinery with the target as an unstripped template plus a
  staged-vs-target dedup pass — still open.
- **`closure()` gap** (display/preview only): it follows only `PS` pointers,
  missing the GUID/CAS material graph — the transfer-set *preview* undercounts.
  The writer itself is unaffected: staging carries materials and registry
  components explicitly.
- Results nodes (`*Results`, `Success`, history) travel only inside staged
  subtrees; deliberate results transfer is a later task.
