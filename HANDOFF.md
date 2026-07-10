# Handoff — transfer-to-new-file writer shipped & PHAST-validated; next: edit staged objects + Excel export

Everything through **writer v1 is done and validated in PHAST** (2026-07-10):
reader/inspector, cross-file compare, the material equality engine, New File
staging (conflict duels, drag-and-drop, study containers), and
`psu.write_psu` + the Save… dialog. The user transferred models from both MPC
PSUs into new files; PHAST opened them, ran the models, and reproduced the
source files' results, and a forced material conflict resolved via the duel
persisted correctly. `gui.py` is the GUI; `phast/psu.py` holds the parser,
domain logic and writer. Every decoding is pinned by a named sample and
checked by the self-check:

```
python phast/psu.py     # parser self-check + inventory (asserts pinned to examples/MPC Garyville Rev20-DetailedFire.PSU)
python check_gui.py     # headless GUI regression (staging, duels, drag-drop, save round-trip)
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

## Where things stand (all self-check green, PHAST-validated)

- **Viewer** (details in README): curated outline, Mole %/Mass % tables,
  Input/Discharge/**Bund** field views (Bund: Yes/No + Area/Height/derived
  Eq. Radius, from `Sample_Bund.PSU`), units dropdown incl. area, weather
  views, cross-file Compare, hover tooltips on truncated cells & headings
  (`CellTip`).
- **New File staging**: "New File" toolbar button → pinned-right column with
  fixed groups, all collapsed by default; right-click copy AND drag-and-drop
  (multi-select works in both; a dragged Vessel/Source can target a specific
  study container). **Staged Studies are containers** (models staged into
  them individually; same-named studies merge; A-Z sorting everywhere except
  inside Vessel/Source sections). Linked materials auto-stage; name
  collisions run the equality engine and open **modal duel dialogs** (Keep
  staged / Use new, compare-window format).
- **Equality engine**: `material_signature` / `signature_diff` (conflicts /
  verifies / notes tiers) / `signature_rows` — registry `DataItem`
  correlations + composition + `SelectedMethod` + stored phase `Property`
  values. Pinned by `Sample_Frozen(Modified)`.
- **Writer v1 (transfer to new file)**: `psu.write_psu` + Save… button.
  Template = most common staged source ws (scaffolding kept verbatim, own
  content stripped); same-ws items keep blocks/ids untouched; cross-ws grafts
  get fresh ids, PS remap, (class,name) extern matching, re-anchored parents.
  **PHAST-validated**: cross-file mixes open, run, and reproduce source
  results; duel choices persist. `Sample_EmptyStudy(NoWeather)` pin the
  minimal file shapes (empty study = Project+Local Parameters; zero
  materials/weathers legitimate).

## Next session: edit the New File's objects + Excel export

1. **Manual modification of staged objects.** Staged rows currently render
   read-only from their source ws. Editing needs a per-staged-item
   **override layer** (e.g. `staged[i]["edits"] = {node_id: {attr: value}}`),
   shown in the tree (probably bold/marked), and applied by `write_psu` when
   copying blocks — `_transform_block` already rewrites blocks structurally,
   so extending it to substitute attr value lines (and set state code 7) is
   the natural seam. Mind the working agreement: pin any "what does PHAST
   accept" question with a named sample instead of guessing.
2. **Excel export of the New File.** Constraint check: the repo is stdlib-only
   — CSV is free; a real `.xlsx` is a zip of XML (hand-rollable with
   `zipfile` + string templates) or means relaxing the no-dependency rule.
   Decision pending with the user. Scope also open: which fields per object
   (the existing field views — `model_inputs`/`model_discharge`/`model_bund`/
   `material_rows`/`weather_fields` — are the obvious export source).

Backlog after that: **merge into an existing file** (target = unstripped
template + staged-vs-target dedup via the equality engine),
**import-and-rename** (fresh unique name + `guidHandle`; PHAST enforces
unique material names), **results transfer**, and Model/Weather deep
equality. Note: `closure()` still follows only PS pointers (preview
undercounts materials) — the writer is unaffected because staging carries
materials/registry components explicitly.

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
- `material_of(ws, model)` — the streamType a Vessel/Source uses (StreamGuid).
- `material_signature(ws, st)` / `signature_diff(a, b)` / `signature_rows` —
  the equality engine (parser keeps `equationString`/`equationCoefficients`/
  `SelectedMethod`/`Property.Result` for it).
- `model_bund(ws, node, units)` — (has_bund, [Area, Height, Eq. Radius]);
  `LocationData.Dike`/`DikeArea` + `PoolVapnParameters.BundHeight`.
- `write_psu(out, name, template, studies, materials, weathers, params)` — the
  writer (+ `_collect_blocks`, `_transform_block`, `_sniff_sep`; parse records
  `ws.xt_base` for emitting new `-XT` groups). Returns warnings.
- `mw_lookup()` — frozen MWs > user-loaded DB (`load_material_db`) > bundled
  `phast/mw_table.json` (399 MWs, snapshot of a `matls.xpu`; `*.xpu` git-ignored).
- `closure()` — PS-only transfer set (see gap #2).
- `gui.py`: `TreeColumn` (shared lazy-tree machinery; `_mk`/`_body`/`_enter`
  namespace iids per source ws), `FileColumn` (compare_key/copy_key +
  right-click menu), `DragCopy` (drag rows onto the New File column; a
  Vessel/Source drop can target a specific study container),
  `NewFileColumn` (staging; `staged` + `containers` = writer's input;
  **staged Studies are containers** — models staged into them individually;
  `find_staged`/`add_study`/`default_study`; Save… button), `CellTip` (hover
  tooltip for truncated cells/headings, attached to every tree), `App`
  (toolbar: Open PSU, New File, Material DB, Units; `compare`/`_show_compare`
  (with `pick=` it's a modal chooser); `copy_to_new`/`_stage_model`/
  `_stage_mat` = staging + conflict duels; `_model_duel`/`_material_duel` =
  keep/replace dialogs; `save_new` = save dialog → `psu.write_psu`).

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
