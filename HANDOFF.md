# Handoff — reader/inspector + compare complete, writer is next

The **read/inspect** side is done, and so is the **cross-file compare** (the
identity half of the comparison engine): `gui.py` opens one or more `*.PSU`
files as reorderable/closable columns and shows a curated, read-only view;
`phast/psu.py` holds the parser + all domain logic. Every decoding is pinned by
a named sample and checked by the self-check:

```
python phast/psu.py     # parser self-check + inventory (asserts pinned to examples/MPC Garyville Rev20-DetailedFire.PSU)
python gui.py [file …]  # the viewer
```

`README.md` is the format reference and per-feature detail. This file is the
short orientation for the next session.

## What the viewer covers (all closed out, self-check green)

- Streaming parser (handles >2 GB, flat memory), tree, references, closure.
- Curated outline with **item counts**: **Studies (n)** (each study counts its
  models; models A-Z, no Local Parameters) / **Materials** → **Pures (n)**
  (frozen=red / unfrozen=green badge) + **Mixtures (n)** (each mixture counts
  components) / **Global Weathers (n)** (7 curated fields + note) /
  **Parameters** (still raw — intentionally).
- **Mole % / Mass % table columns** on every tree. A top-level Mixture expands
  to the **true user-entered** composition (entered basis filled; opposite
  basis only when the total is complete — a summation miss makes it
  undefined). A model's **Input → Material (n)** node expands to the
  **normalized** composition (renormalised over the entered components, both
  bases always filled — what the model effectively uses). The owning row
  labels the columns **"Basis"** / **"Calc."**; `sums to N%` flags stay as the
  audit trail (amber).
- Vessel/Source expand to **Input** + **Discharge** field views; units dropdown
  (Default metric / FACET imperial); saturated-liquid / ambient-pressure
  annotations; per-object notes.
- **Cross-file Compare**: right-click a Vessel/Source or Pure/Mixture row →
  side-by-side window across all loaded files; differing rows red, `— no
  match` columns excluded from the diff. Mixture compare = user-entered
  values (Basis/Frozen/Note rows); model compare = Input + Discharge fields +
  its material as normalized mole % (`Material · <chem>` rows unioned across
  files, deduped, A-Z, above `Material · Note`).
- File columns: multi-select Open dialog, ◀ ▶ reorder, ✕ close.

## Next milestone: writer (merge into existing / transfer to new file)

Do in order:

1. **Equality engine (start here).** Identity matching is done
   (`find_material` / `find_model` / `study_of` + the Compare UI). What
   remains: `material_signature(node)` extracting a material's frozen
   `DataItem` correlations so same-named materials compare on actual property
   content — the "same name, different frozen properties" conflict detector
   (keep target / keep source / import-and-rename). Unfrozen chemicals have no
   saved values → "verify in destination", not comparable. See memory
   `material-comparison-engine-deferred` and README "Frozen and identity vs.
   equality". Frozen detection is already solved (`frozen_chemicals`).
2. **Extend `closure()` to GUID/CAS links.** It follows only `PS` pointers
   today, so it misses `StreamGuid` / `MaterialCasId` / `guidHandle` — the
   transfer set is incomplete for materials. A partial GUID index exists
   (`ws.stream_by_guid`).
3. **Round-trip writer.** Byte-faithful re-serialization, global `id`
   renumbering, reference remapping. Only validatable by reopening the output
   in PHAST.
4. **Results transfer** (later; inputs-only for now).

## Code map (phast/psu.py unless noted)

- `parse()` → `Workspace` (`.nodes`, `.children`, `.stream_by_guid`, `.mw_by_component`).
- `Node.attrs` / `.aflags` / `.arrays` = kept scalars / per-attr state code
  (`6`=default, `7`=user-set, `1`=computed) / kept arrays (`moleAmount`, `Notes`).
- `outline()` → the curated GUI tree (`View` objects; `View.count` = the "(n)"
  item count — kept separate from `View.label`, which doubles as the compare key).
- `components(ws, st)` — chemical names under a streamType.
- `_composition(ws, st, dual=, normalize=)` — basis detection + the value
  table. `dual` → (name, mole %, mass %) triples; `normalize` → renormalise a
  summation miss + derive the opposite basis (model view). Neither → the
  original single-value rows.
- `material_rows` / `model_material` (dual+normalized) / `model_inputs` /
  `model_discharge` / `weather_fields` — the field views.
- `find_material(ws, name)` / `find_model(ws, name, study)` / `study_of` —
  cross-file identity match (case-insensitive name; models prefer the
  same-named Study).
- `mw_lookup()` — frozen MWs > user-loaded DB (`load_material_db`) > bundled
  `phast/mw_table.json` (399 MWs, snapshot of a `matls.xpu`; `*.xpu` git-ignored).
- `closure()` — PS-only transfer set (see gap #2).
- `gui.py`: `FileColumn` (lazy tree; `_expand` dispatches by node/view kind;
  `compare_key` + right-click `_popup` menu), `App` (toolbar: Open PSU
  (multi-select), Material DB, Units; `compare`/`_show_compare` = the
  side-by-side window; `close_column`/`move_column`).

## Gotchas / working agreements that paid off

- **Don't guess enums or defaults** — each was pinned by a named sample the user
  supplied (`Sample_*`). Several early guesses were wrong (frozen signal, Pasquill
  classes, pressure gauge-vs-abs). Ask for a targeted sample instead.
- The self-check's ground-truth ids/names (vessel 8895, mixture `005-051`, …)
  are pinned to `examples/MPC Garyville Rev20-DetailedFire.PSU` **explicitly** —
  other `.PSU` files land in `examples/` over time (e.g. `…-TrimR2.PSU`) and
  must not be picked up by a glob as the assert target.
- Two composition views, deliberately different: **Materials → Mixtures = what
  the user entered** (true values); **Studies → Input → Material = what the
  model uses** (normalized). Compare windows follow the same split.
- Round-trip fidelity is **only checkable in PHAST** — not automatable here.
- The self-check + README are the source of truth; don't re-derive the format.
