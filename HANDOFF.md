# Handoff — reader/inspector complete, merge/create is next

The **read/inspect** side is done: `gui.py` opens one or more `*.PSU` files and
shows a curated, read-only view; `phast/psu.py` holds the parser + all domain
logic. Every decoding is pinned by a named sample and checked by the self-check:

```
python phast/psu.py     # parser self-check + inventory (asserts against examples/Sample_*.PSU)
python gui.py [file …]  # the viewer
```

`README.md` is the format reference and per-feature detail. This file is the
short orientation for the next session (context was tight when we paused).

## What the viewer covers (all closed out, self-check green)

- Streaming parser (handles >2 GB, flat memory), tree, references, closure.
- Curated outline: **Studies** (models A-Z, no Local Parameters) / **Materials** →
  **Pures** (frozen=red / unfrozen=green badge) + **Mixtures** (composition with
  mole/mass basis via MW-weighting, summation-miss flag, note) / **Global
  Weathers** (7 curated fields + note) / **Parameters** (still raw — intentionally).
- Vessel/Source expand to **Input** + **Discharge** field views; units dropdown
  (Default metric / FACET imperial); saturated-liquid / ambient-pressure
  annotations; Material sub-node (components + %, note); per-object notes.

## Next milestone: writer (merge into existing / transfer to new file)

Deferred to a fresh session. Do in order:

1. **Comparison / equality engine (start here — unblocked).** A name/CAS/GUID
   match is *identity*, not *equality*. Build `material_signature(node)` that
   extracts a material's frozen `DataItem` correlations so two files can be
   diffed and conflicts flagged (keep target / keep source / import-and-rename).
   See memory `material-comparison-engine-deferred` and README "Frozen and
   identity vs. equality". Frozen detection is already solved (`frozen_chemicals`).
2. **Extend `closure()` to GUID/CAS links.** It follows only `PS` pointers today,
   so it misses `StreamGuid` / `MaterialCasId` / `guidHandle` — the transfer set
   is incomplete for materials. A partial GUID index exists (`ws.stream_by_guid`).
3. **Round-trip writer.** Byte-faithful re-serialization, global `id` renumbering,
   reference remapping. Only validatable by reopening the output in PHAST.
4. **Results transfer** (later; inputs-only for now).

## Code map (phast/psu.py unless noted)

- `parse()` → `Workspace` (`.nodes`, `.children`, `.stream_by_guid`, `.mw_by_component`).
- `Node.attrs` / `.aflags` / `.arrays` = kept scalars / per-attr state code
  (`6`=default, `7`=user-set, `1`=computed) / kept arrays (`moleAmount`, `Notes`).
- `outline()` → the curated GUI tree (`View` objects).
- `model_inputs` / `model_discharge` / `model_material` / `material_rows` /
  `weather_fields` — the field views (all return `Field`/(label,value) rows).
- `_composition()` — mole/mass basis by MW-weighting + summation-miss flag.
- `mw_lookup()` — frozen MWs > user-loaded DB (`load_material_db`) > bundled
  `phast/mw_table.json` (399 MWs, snapshot of a `matls.xpu`; `*.xpu` git-ignored).
- `closure()` — PS-only transfer set (see gap #2).
- `gui.py`: `FileColumn` (lazy tree; `_expand` dispatches by node/view kind),
  `App` (toolbar: Open PSU, Material DB, Units).

## Gotchas / working agreements that paid off

- **Don't guess enums or defaults** — each was pinned by a named sample the user
  supplied (`Sample_*`). Several early guesses were wrong (frozen signal, Pasquill
  classes, pressure gauge-vs-abs). Ask for a targeted sample instead.
- Round-trip fidelity is **only checkable in PHAST** — not automatable here.
- The self-check + README are the source of truth; don't re-derive the format.
