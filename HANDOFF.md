**Latest (2026-07-25): the Results browser** — a per-file "Results" checkbox
adds a raw saved-results inspector at the bottom of that column's tree, with
right-click "Copy Values". Display-only, no writer change. See the
2026-07-25 section below; it also records where PHAST's **Commentary** text
lives (`DispersionResults.Comments`).

# Handoff — everything PHAST-validated as of 2026-07-19 (edit layer, edit-staling, Clear Location, Global/Local Parameters transfer incl. granular + per-study targeting, local weathers; 2026-07-19: results State column + dependency commands, PHAST-validated; second batch: deep Model/Weather equality, staging-only); pipeline feature-complete

Everything through **writer v1 is done and validated in PHAST** (2026-07-10):
reader/inspector, cross-file compare, the material equality engine, New File
staging (conflict duels, drag-and-drop, study containers), and
`psu.write_psu` + the Save… dialog. The user transferred models from both MPC
PSUs into new files; PHAST opened them, ran the models, and reproduced the
source files' results, and a forced material conflict resolved via the duel
persisted correctly. **The whole staged-edit layer is PHAST-validated**
(2026-07-11, user-confirmed in two rounds): weather/vessel/source renames,
input value edits, bund addition, bulk weather + vessel/source changes, the
bund 0-height default, drag-moved models, per-segment edits, and
added/edited Notes all resolved correctly in PHAST — the edit layer as of
2026-07-11 is fully validated (the later Mass/Volume edit was
PHAST-validated 2026-07-18: file opened, results correctly removed). Also shipped
2026-07-11: F2 = Rename, Enter =
OK in dialogs, the model Note as its own row after Bund (all
user-confirmed working), modified-marker propagation up the New
File tree, **CSV export** of the staged content (the "Excel export"
milestone — a real .xlsx stays deferred), and **stale-result stripping**
(mirrors PHAST's delete-on-change; our output verified structurally
identical to PHAST's own modify-and-save — see the resolved design
questions below, and README "Edit staling rules"). **2026-07-11 (second
batch, user-validated):** Add Study (empty
named container), Delete=Remove, F2=Rename-or-Edit, study-level + robust
multi-select bulk edit with common-value prefill, on-demand **Remove
Results** (model/study full, weather case file-wide), **force-Pure-to-Unfrozen**
(drops registry DataItems), note word-wrap, capitalized Frozen/Unfrozen
badges — **"Frozen"**, **"Unfrozen (PHAST Default)"**, **"Unfrozen
(Forced)"** — and a `.log` change-log checkbox. Also: right-click copy of a
Vessel/Source now targets the **study selected in the New File column**
(falls back to drop target, then generated New Study), and the writer's
`extern` resolver index was fixed to cover grafted nodes, not just kept
template nodes (was causing copy-order-dependent "unresolved pointer to
Weather" warnings). **PHAST-validated 2026-07-11:**
force-Pure-to-Unfrozen (chemical reads correctly), weather rename with
results present (results viewable under the renamed case), and per-weather
Remove Results (that case's data correctly gone). **2026-07-12:**
**Compare across files** now works on **individual Weather** rows
(`find_weather`); a writer bug where two donor-less studies overwrote each
other's grafted node ids was fixed (each graft gets its own id map — see
Writer, below); and **edit-staling was made precise** — an edit now strips
only the results it invalidates and marks derived values null, previewed
live in the staged tree (full rules in README "Edit staling rules";
**Mass/Volume editing PHAST-validated 2026-07-18**).
Also 2026-07-12 (UI, **user-confirmed working**): Bund Area no longer bolded;
right-click a staged study → **Copy Study** (clones it + its models with
their edits); **double-click** a row = Edit (or Rename if not editable);
right-click **Revert to Source** on any changed row (a field reverts itself,
a section/object/study reverts everything below it).
`gui.py` is the GUI; `phast/psu.py` holds the parser,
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
- Curated outline with **item counts in [n] square brackets** (parens read
  as PHAST naming — user call 2026-07-18): **Studies [n]** (each study, in
  fixed order: **Local Weathers [n]** node (weathers A-Z; shown only when
  present), **Local Parameters** (only when it has local overrides), then
  models A-Z) / **Materials** → **Pures [n]**
  (frozen=red / unfrozen=green badge) + **Mixtures [n]** (each mixture counts
  components) / **Global Weathers [n]** (7 curated fields + note) /
  **Global Parameters** (curated since 2026-07-18: categories +
  default-vs-modified fields, modified-only display, read-only — see the
  2026-07-18 additions below).
- **Mole % / Mass % table columns** on every tree. A top-level Mixture expands
  to the **true user-entered** composition (entered basis filled; opposite
  basis only when the total is complete — a summation miss makes it
  undefined). A model's **Input → Material [n]** node expands to the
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
  values. Pinned by `Sample_Frozen(Modified)`. **Method/property diffs are
  `notes` (not conflicts) when both materials are fully unfrozen**
  (`_all_unfrozen`) — they resolve to the destination install's DB, so the
  differences are install/version artifacts; the staging dedup
  (`App._collision`) drops those notes so two unfrozen same-composition
  materials dedup with no duel. (Prompted by the two large MPC files' unfrozen
  Ethanes: they differ only in which housekeeping Method/Property nodes each
  PHAST save recorded — every shared method's `SelectedMethod` is identical.
  There is NO intended distinction between two same-named unfrozen materials.)
- **Writer v1 (transfer to new file)**: `psu.write_psu` + Save… button.
  Template = most common staged source ws (scaffolding kept verbatim, own
  content stripped); same-ws items keep blocks/ids untouched; cross-ws grafts
  get fresh ids, PS remap, (class,name) extern matching, re-anchored parents.
  **The `extern` (class,name) index covers kept template nodes AND grafted
  nodes** (fixed 2026-07-11) — needed so a grafted model's result-wrapper
  `Weather` pointer resolves to a staged weather even when the weather came
  from a *different file* than the model (grafted, not kept). Was the cause of
  copy-order-dependent "unresolved pointer to Weather" warnings (order flips
  the template → flips whether a weather is kept/indexed or grafted).
  **PHAST-validated**: cross-file mixes open, run, and reproduce source
  results; duel choices persist. `Sample_EmptyStudy(NoWeather)` pin the
  minimal file shapes (empty study = Project+Local Parameters; zero
  materials/weathers legitimate).

## Staged-object editing (built 2026-07-10, PHAST-validated 2026-07-11)

- **Scope (user-set):** model Input Pressure / Temperature / Leak Size /
  Height / Direction, the model's own Note row (after Bund) + Bund Area /
  Bund Height — **including adding a
  bund to a model copied without one** — and, since 2026-07-12, a Vessel's
  **Mass / Volume** (the edited one becomes the entered basis; dependents
  staled — see the resolved design questions below + README "Edit staling
  rules") — (pinned by Sample_Bund: a bund-less
  LocationData has `Dike`=0 and NO `DikeArea` attr; adding = Dike→1
  substituted, DikeArea **inserted** by `_apply_edits`'s missing-scalar
  append, height set. GUI: Bund Area edit flips the section header to Yes and
  unlocks Bund Height — which **auto-defaults to 0** as an explicit staged
  edit when the area is first staged; clearing the area drops the orphaned
  height; save_new auto-adds the Dike=1 edit), and all weather fields.
  Materials deliberately
  NOT editable; nor Type / State / derived rows (Eq. Bund
  Rad. re-derives from an edited area). **2026-07-11 UX:** a model's Note is
  its **own row after the Bund section** (out of Input; `NT<id>` iids,
  refreshed by `_refresh_marks`; `model_inputs` no longer returns it — read
  via `psu.note`); **Enter = OK** in the edit/rename/bulk dialogs (except
  inside a note's multi-line text field).
- **Data model:** `staged[i]["edits"] = {display label: SI float | enum int |
  note str}`. `psu.edit_spec(ws, node, label)` maps a label to `(target child
  node, attr, kind, first_element)` and gates editability; `edit_entry` /
  `edit_to_si` / `edit_display` do dialog prefill / parse (unit-inverse is
  numeric — every conversion is affine) / render. Rendering goes through the
  `TreeColumn._edited_value` hook (blue-bold "edited" tag); unit switches
  convert edits like any stored value.
- **Writer:** `write_psu(..., edits={(id(ws), node_id): {attr: value}},
  new_notes=[(ws, owner_id, [lines])])`. `_apply_edits` flips the state code
  to `7` and rewrites the value in the file's own `%.15e` notation
  (`_fmt_val`); works on both the kept-verbatim and the graft path. A list
  value replaces an SA array (existing Note), `("a0", v)` replaces array
  element 0 (a Source's `Dispersion.Temperatures`). A Note added where none
  exists synthesizes the child `Notes` block — shape + state codes pinned by
  `Sample_Notes.PSU`, `ChildIndex` = owner's child count, appended as its own
  `-XT Notes` group. A node staged twice (kept + grafted copy) gets the edit
  in both copies.
- **Renames (same session):** right-click a staged Vessel/Source, Weather,
  or a study container → "Rename…" — or **F2** on the row (`_f2` /
  `_rename_target`) (`NewFileColumn.rename_staged` / `rename_container`;
  empty + same-group collisions rejected; rows renamed away from the source
  name show the blue-bold "edited" tag). Models go through
  `write_psu(renames={(id(ws), nid): name})` — the `-XO` line rewritten on
  the kept OR graft path; **weathers rename the same way** (they carry no PS
  pointers, so the -XO line is the whole rename) — plus `write_psu` then
  rewrites the result-wrapper names that embed the old weather name (matched
  via each wrapper's `Weather` pointer), across all staged models.
  **Studies need no writer
  change**: the container
  label flows into the studies plan; a label that no longer matches the
  template project routes through the existing graft-rename (exactly how the
  generated New Study gets its name). Materials not renameable
  (import-and-rename = fresh name + guidHandle, still backlog).
- **Organize + bulk (2026-07-11, PHAST-validated):** staged models
  **drag-move** between study containers (`NewFileColumn.move_staged` + the
  `DragMove` handler; edits/renames travel, name conflict in the target
  blocks the move, emptied New Study vanishes). **Bulk edit** (`bulk_apply` +
  the `_bulk_edit` dialog): multi-select staged models or weathers → Edit… →
  one field + one value; `_can_edit` gates per object, skips reported. The
  New File tree is extended-selection now; Remove handles a multi-selection.
- **Marker propagation (2026-07-11):** the blue-bold "edited" tag propagates
  up — field → its IN/BD/DG section row + the specific Segment row → the
  staged root (edits OR rename) → the study container (`_refresh_marks` /
  `_mark_container` / `_edit_sections`; the `_after_sections` hook re-marks
  lazily created section rows; a Source's segment-1 T/State edits also mark
  Input, which mirrors them). Reverting unmarks each level.
- **CSV export (2026-07-11):** the New File column's **CSV…** button →
  `export_rows`/`export_csv`: (Group, Object, Section, Field, Value, Edited)
  rows, renames as names, edits applied via the shared `_overlay` (also the
  tree's rendering overlay), current display units, mixture compositions,
  UTF-8-BOM for Excel.
- **Coverage:** psu self-check = kept path + graft path (`Sample_Source` into
  `Sample_EmptyStudy`, incl. array-element edit + synthesized note + a rename
  on each path) + bund addition round-trip; check_gui = edit targeting,
  overlay rendering, revert (field/object/**container**), unit-switch
  conversion, rename validation, bund auto-height, drag-move (incl. conflict
  block), bulk apply/skips, **Copy Study** (clone + independent edits),
  **double-click** edit/rename dispatch, save round-trips.

## Source discharge segments (added same session)

A Source's `Dispersion` arrays hold **one element per discharge segment**
(uncapped; ground truth user-pinned on the big file: `010-009\PCA` under
`1-Horizontal Impingement`, ReleaseRates [44.66, 20.0]). Parser keeps
`ReleaseRates`/`Velocities`/`LiquidFractions`/`Durations`/`Temperatures`/
`PhaseCodes` in full (KEEP_ARRAYS); `psu.source_segments()` builds
per-segment Fields in **SEGMENT_EDITS order = PHAST's segment-table order**:
State (`PhaseCodes[k]`), Release Rate, Discharge Velocity, Temperature
(`Temperatures[k]`, PHAST's "Final Temperature", labelled just
"Temperature"), Liquid Fraction, Duration. The GUI Discharge node shows
"n segments" and one expandable **Segment k** row each (Vessels stay flat —
they store only averages); compare/duel cells list Source discharge
per-segment. **All six segment fields are editable** (SEGMENT_EDITS;
composite edit keys `"Segment N · <field>"`; `edit_spec` returns
`elem = N-1`, gated on the element existing — no adding segments). The
writer's array-element edit form is `{attr: {element index: value}}`
(state code kept — the arrays ARE the source's input data). A Source's
**Input Temperature/State mirror segment 1** — read-only there (edit_spec
None; the old Dispersion.Temperatures[0] redirect is gone), and the staged
overlay + `model_inputs` after save both show a segment-1 edit through the
mirror. rerender rebuilds expanded Segment rows in place (they no longer
collapse on edit/unit switches). Self-check: big-file 2-segment read +
graft with a segment-2-only edit; Sample_Source graft edits segment-1
Temperature/State and checks the Input mirror.

## 2026-07-18 additions (self-check green; every one PHAST-validated same day)

- **Saturated-Liquid State** (display-only, no writer change): a Vessel with
  `Discharge.VesselCode == 2` reports State **Liquid** regardless of the stored
  PhaseCode (PHAST leaves it at 0/Vapor for 5 of the big file's 10 VC-2
  vessels). `model_inputs` in psu.py; pinned by
  `Sample_PressureAndTemperatureOptions` + a big-file VC-2 invariant. VesselCode
  decoding (0=Atmospheric, 2=Saturated Liquid) added to README enum table.
- **Clear Location** (writer change — **PHAST-validated 2026-07-18**): a model's
  map position = `Geometry.Xcoords`/`Ycoords` (East/North, single-element DA
  arrays; the parser now keeps them — `model_location(ws, node)`). Right-click a
  staged Vessel/Source → **"Clear Location"** (`clear_location` flag, toggles to
  "Restore Location") zeroes both coords on save via the existing array-element
  edit path (`{"Xcoords": {0: 0.0}, "Ycoords": {0: 0.0}}` on the Geometry node),
  the on-disk shape of a location-less model. Pinned by `Sample_Location.PSU`
  (VesselLocation 150/250 ft vs VesselNoLocation 0/0); psu self-check does a
  write→reparse clear round-trip, check_gui exercises the toggle+gating+save.
  Mirrors the Remove-Results toggle pattern (menu, ctx, revert, change log,
  marker). Only offered when the source has a non-zero location. Right-clicking
  an **individual study container** (via `_resolve_models`) or the top-level
  **"Studies"** node (a scoped expansion in `_compute_ctx`) propagates the clear
  to every located model beneath it, skipping zero-location ones.
  **PHAST-validated 2026-07-18** (cleared file opened successfully), as was
  the **Mass/Volume edit** the same day (results correctly removed).

- **Parameters awareness + transfer** (2026-07-18; the foreign-params swap
  was **PHAST-validated same day**): the Parameters node is no longer raw. Parser
  keeps every scalar on `*RefData` nodes (~20 per file, free);
  `param_categories` / `param_rows` / `local_params` / `modified_params` in
  psu.py decode default-vs-modified per the state codes — **a state-6 stored
  value is a placeholder (0), NOT the real default**, rendered as green
  "default"; state-7 renders the raw SI value bold ("input"); `RunState`/
  `ChildIndex`/`Expanded` hidden (`PARAM_INTERNAL` — Expanded is PHAST GUI
  tree state, quirked to 7 everywhere). GUI: the top-level Parameters row
  shows "n modified"/"default", expands to category rows (each counted) →
  parameter fields; a study's **Local Parameters** row appears (first) only
  when it has categories (= local overrides). Writer: `params` from a
  non-template file now **transfers** (template's root ParameterSet excluded,
  staged one grafted at root) instead of warning; since result wrappers PS-
  point at the global set, **save_new full-strips all staged models' results
  on a foreign-params save** (`foreign_params` in the strip loop) — avoids
  dangling kept-verbatim pointers and matches the staleness model; the writer
  warns if wrappers survive anyway. Local params travel with their study
  automatically on both writer paths (round-tripped in the self-check). No
  editing (user call). Pinned by `Sample_EmptyStudyGlobalParamChange`
  (MaxReleaseDuration 600 s) + `Sample_EmptyStudyAddLocalParam`
  (LFLFracToFinish 0.4) vs `Sample_EmptyStudy`.

- **Visual/UX round** (2026-07-18, second batch): every tree (file columns,
  New File, Compare windows) gains a **horizontal scrollbar** (bottom;
  column minwidths — #0 150, others ≤100 — make narrow frames scroll
  instead of squishing). **CellTip inconsistency fixed**: leaving the tree
  (or clicking/scrolling) now resets the remembered cell, so re-hovering
  the same cell re-shows the tip (the old stale cell short-circuited
  `_motion`); "edited" rows now measure with the bold font like "input".
  The top Parameters node is displayed **"Global Parameters"** (outline
  label + New File group text; group KEY stays "Parameters"). Parameter
  display is **modified-only**: an all-default set isn't expandable, and
  expansion hides defaulted categories/fields outright. **Local weathers**
  supported generically (per-study WeatherFolder, like Local Parameters; no
  sample yet): rendered after Local Parameters with Global-Weathers fields,
  `local_weathers()` + root-scoped global folder in outline/writer,
  `study_models` excludes it; check_gui simulates one by reparenting a
  folder in memory. A real local-weathers sample would still be useful to
  pin the on-disk shape.

- **Parameters round 2** (2026-07-18, after the foreign-set transfer was
  **PHAST-validated**): **granular staging** — copy_key now resolves a
  study's Local Parameters row (`params_set` → stages its modified
  categories), a category row (`params_cat`), and an individual modified
  param row (`params_val`, iid `<cat id>.<j>` indexed into
  `modified_param_attrs`); `NewFileColumn.stage_params` stages **per
  category** so the New File tree mirrors the source structure (category
  row → staged field rows; `s["attrs"]` = the staged attr subset, absent =
  whole category; more params from the same category merge into the row, a
  whole-category copy upgrades it; the `_param_fields` hook filters the
  expansion); on save they become **value edits on the class-matched
  category of the destination global set** (staged whole set if present,
  else template's) — no writer change, rides `_apply_edits` on both paths.
  **Granular save PHAST-validated 2026-07-18** (single Max Release Duration
  → opened as modified 600 s, results cleared). **Strip rules (user)**: any foreign params item (set/cat/val)
  → strip ALL staged models; plus `_local_change` — a model whose container
  donor's local-param signature (`_local_sig`: category cls + modified
  attrs/values) differs from its own source study's → full strip.
  **Merge-donor bug fixed** (root cause of "empty study's local param didn't
  copy"): same-named studies merge kept the FIRST container's donor project,
  silently dropping the second's Local Parameters — `add_study` now upgrades
  the donor to the side carrying local scaffolding (`_study_locals`: local
  param categories or local weathers); both carrying → keep first + dialog.
  CSV export covers staged param items. All regression-tested in check_gui
  (merge upgrade + local-change strip + granular save round-trip).

- **Per-study local parameter targeting** (2026-07-18, round 3;
  **PHAST-validated same day** — user combined test: one vessel copied into
  TWO studies, a local LFL category targeted at one, PLUS a foreign global
  set staged; PHAST showed the study-local parameter, the full default
  global set with Max Release Duration 600 modified, and correct results
  handling): parameter cat/val items can be staged INTO a study
  container — drag target or the study highlighted in the New File column
  (`copy_to_new` routes `params_set/cat/val` via `selected_study()`, falling
  back to the global Parameters group). Staged item keeps group=container
  (`_is_param(s)` = root node is `*RefData` — the discriminator used to
  exclude these from every models-only path: `_resolve_models`, save's
  models list, the strip loop, `update_status`, `move_staged`/marks).
  Display: nested under a per-container **"Local Parameters" display row**
  (iid `LP<container>`, pinned first by `_sort_group`, not counted by
  `_recount`, cleaned up when emptied by `remove_staged`/`move_staged`;
  drag-move between containers re-targets). Save: `save_new` builds
  `local_params={study label: [(ws, cat_id, attrs|None)]}` →
  `write_psu(local_params=)` grafts each category under the output study's
  Local Parameters ParameterSet on BOTH study paths (kept: `keep_back` drops
  a replaced same-class category, graft under the real lp id; grafted
  study: replaced categories go in the study graft's `skip_ids`, graft
  under `g["map"][lp.id]` — donor-less generated studies too). Subsets:
  non-kept modified attrs revert via the new **`psu.DEFAULT`** sentinel in
  `_apply_edits` (state 6 + 0 placeholder, the AddLocalParam shape); subsets
  of the same source category are UNIONED (edits are keyed by source node —
  per-study divergent subsets of one category share the union; ponytail
  ceiling, per-graft edit maps if it ever matters). Strip: a container
  receiving local params full-strips its models (`lp_changed`). Self-check:
  kept/graft/subset/replace round-trips; check_gui: selection targeting +
  two-study save + strip.

- **Parameters round 4** (2026-07-18, structural polish; user-confirmed
  direction): **whole-set copies fold** — `copy_to_new` decomposes a
  "params" (global view) or "params_set" (local set) copy into its modified
  categories via `stage_params`, so the New File tree never nests a set row
  inside the Global Parameters group; the GUI **no longer produces
  `write_psu(params=)`** (the verbatim whole-set swap stays as writer API +
  self-check, PHAST-validated). All four params copy kinds share the
  destination rule (drop target / highlighted study / global fallback).
  **Remove at any params level**: `_param_rm(iid)` resolves the Global
  Parameters group row + LP display rows (→ all items under it) and staged
  field rows (→ `_remove_param_attr`: drops one attr from `s["attrs"]`,
  whole-category items get attrs = modified-minus-one, last attr removes
  the item); wired into `_remove` + the popup's `removable` gate.

- **Local weathers** (2026-07-18, round 5; pinned by the user-supplied
  `Sample_LocalWeathers.PSU`; **PHAST-validated same day**): a study-local
  weather is a **Weather node
  parented DIRECTLY to the Project** — no folder (this supersedes the
  earlier generic WeatherFolder guess: `local_weathers()` now returns the
  Project's Weather children, `study_models` excludes cls Weather, the GUI
  renders them after Local Parameters via `_insert_real`, and the old
  folder-based display/simulation is gone). They function like Local
  Parameters: Weather copies route via drop-target/highlighted-study
  (`copy_to_new`; global fallback), staged weather items live in the
  container (`_non_model(s)` = RefData OR Weather — the models-only filter
  everywhere), and `write_psu(local_weathers={label: [(ws, wid)]})` grafts
  each as a direct Project child on both study paths, replacing same-named
  ones (kept: keep_back subtract; graft: study skip_ids). **Writer bug
  fixed en route**: a template-sourced weather staged globally was kept
  verbatim under its (excluded) source Project → dangling parent; the kept
  path now applies only to weathers already parented to the global folder,
  everything else grafts + re-anchors. **Strips are per-weather** (not the
  params full-strip): same-name replacement stales that case (`lw_stale`),
  and a model whose source study's local weathers are missing at its
  destination loses those cases (`_missing_wx`; destination = donor locals
  + staged container weathers + staged global weathers); ADDING a weather
  strips nothing, and `_local_sig`/`_local_change` stays params-only.
  Editable staged local weathers come free via the node-class-driven
  `_edit_target`. Self-check: sample decode + travel + targeting +
  same-name replace round-trips; check_gui: display order, global-vs-
  targeted copy, save round-trip, results survive an added weather.

## 2026-07-19: results State column (display-only; self-check + check_gui green)

**PHAST-validated 2026-07-19 (user)**: Copy with dependencies on a
Garyville vessel + a weather rename + deleting one staged weather case —
glyphs tracked each step, the saved file opened and behaved in PHAST;
Retrieve Dependencies then restored the deleted case (the renamed one
correctly left alone — presence matches label AND source name).
**Source ▼ fix (same day, user report)**: every Source showed ▽ — the ▼
keyed on DischargeResults wrappers, which only Vessels have. `_has_disch`
now gives a Source's ▼ from its Dispersion segment input
(`psu.source_segments`), which always travels and survives result strips
(so a staged Source keeps ▼ even under a full strip preview); applied at
all four glyph sites (model row, study aggregate, DG section row, New File
refresh).
**Copy Study fixes (same day)**: `_clone_staged` dropped the
`clear_location` flag, and — Copy Study predating per-study params/
weathers — cloned staged local param/weather items via `_insert_real`
(raw rows, no LP/LW nesting) and lost `attrs` subsets. It now routes
clones through the normal staging paths (`stage_params`/`stage_node`),
then copies edits/label/attrs/all flags onto the new item;
regression-locked in check_gui.

- Every tree gains a **State column between Name and Type** (user spec);
  Vessel/Source and Study rows show two glyphs: **▼**/**▽** discharge
  results (present/none) + **●**/**◐**/**○** weather-results coverage (all
  applicable cases — global + the study's local weathers / some, hovering
  the State cell lists them / none). Source columns = what's in the file;
  the **New File column previews what a save would keep**, refreshed on
  every change (`NewFileColumn._refresh_icons`; state recorded on
  `s["_res"]` for check_gui). A model's **Discharge section row carries
  its own ▼/▽** (source state at insert; `_after_sections` re-overlays the
  post-save state on staged models). **The New File circle counts a result
  only if its weather case will EXIST in the output** (`_dest_weathers`: staged
  Global Weathers + weathers staged into the container + the donor
  study's locals, template first-Project fallback for donor-less
  containers; lower-cased name match, a staged item contributes label AND
  source name so a same-file rename still matches;
  `psu.results_summary(present=)` filters) — copying a model without its
  weather shows ▼ ○ until the weather is copied over (user call
  2026-07-19; ● additionally requires no kept result pointing at a
  weather missing from the destination). **▼ ignores weather presence**
  (user call same day): discharge results are weather-independent (the
  NON_DISCHARGE rule, pinned 2026-07-11) — only the strip plan hollows
  it (the missing-weather pointer warning on save still stands).
  Study/container rows aggregate
  (▼ if any model; ● all full / ○ all empty / ◐ mixed).
- **Effective-locals strip refinement** (user call 2026-07-19, prompted by
  Garyville 007-015: its study carries a local Acc Int Cloud Disp
  override, so an individually-copied vessel hit the local-change full
  strip and no dependency copying could undo it): the local-parameter
  strip now compares the model's source-study signature against the
  destination's **EFFECTIVE** locals — donor categories overlaid with the
  categories staged INTO the container (`staged_lp`/`_eff_sig` in
  strip_plan; attr subsets narrow to `s["attrs"]`, matching the writer's
  replace-and-revert semantics). Equal → results kept, so hand-assembling
  the source study's locals at the destination works; the earlier blanket
  "container receiving staged local params → strip" rule (`lp_changed`)
  is GONE. Note the params copy must be **targeted at the study
  container** — a copy to the global Parameters group doesn't change study
  locals. Foreign GLOBAL params still full-strip everything. The 2026-07-18
  strip-rule text below predates this refinement.
- **Copy with dependencies / Retrieve Dependencies** (2026-07-19):
  `NewFileColumn.missing_deps(s)` = what a staged model's results still
  need — ("gwx"/"lwx"/"lp", node): wrapper weather cases missing at the
  destination (or staged same-named from ANOTHER file with different
  curated fields — the duel case), missing source-study local weathers,
  and the source study's local param categories when `_eff_sig` ≠ source
  `_local_sig` (those helpers + `_donor_of` were factored out of
  strip_plan so deps/glyphs/plan share one implementation). Global Params
  deliberately NOT deps (template supplies; foreign would strip all).
  Source-column menu "Copy with dependencies" (`App.copy_with_deps`,
  gated on Vessel/Source rows with wrappers; if the model duel keeps the
  staged rival the retrieval runs for the survivor) = copy_to_new +
  `App.retrieve_deps`; New File menu "Retrieve Dependencies" (menu index
  8, `_deps_ctx` via _resolve_models so a study row works) does retrieval
  alone. `App._stage_weather` (generalized 2026-07-19 second batch from the
  deps-only `_stage_dep_weather`; now EVERY weather staging path — direct,
  bulk, study-targeted, deps) = the **weather duel**: same name from
  another source + deep-signature difference → `_show_compare(pick=)` Keep
  staged / Use new (winner replaces via remove_staged+stage_node);
  identical content dedups silently. Note: retrieval can't DELETE excess
  local categories at the destination — an unfixable mismatch keeps the
  glyphs hollow and Retrieve enabled (truthful). Glyphs are text (`_TRI` /
  `_CIRC` + `_set_res_state`) and take the row's text color — the first cut
  used colored PhotoImages in the Name column (blue/orange/red), replaced
  by user call with the column placement (Treeview renders images only in
  #0; per-cell text coloring doesn't exist; the fill state carries the same
  information). **The `state` data column is stored LAST** so every
  positional `values=` tuple keeps meaning cls/mole/mass; `displaycolumns`
  shows it first — which is why `CellTip.text`/the extra hook resolve a
  display id via `tree.column(col, "id")`, and why check_gui's CellTip
  asserts address Type as display `#2`.
- **save_new's strip logic moved to `NewFileColumn.strip_plan(template)`**
  (+ `template_ws()`); save_new consumes the plan, so the glyph preview and
  the writer share one implementation. `psu._wrapper_dropped` is now the
  single drop predicate (write_psu's `dropped_wrappers` + the preview);
  `psu.results_summary(ws, node, spec=None)` (per-wrapper facts cached in
  `Workspace.res_cache`) and `psu.model_weather_names` feed the glyphs.
  `NewFileColumn.on_change` became a method (refresh glyphs, then notify
  the App's status bar). `CellTip` gained an `extra` hook — per-row hover
  text shown even when the cell isn't truncated (the ◐ weather list,
  served on the State cell).
- **Deep Model/Weather equality** (2026-07-19 second batch; the last
  backlog item besides import-and-rename; staging-only, NO writer change —
  full detail in README "Deep Model/Weather equality"):
  `psu.deep_signature(ws, node)` = the whole on-disk subtree ({label:
  (state, values)} over every stored attr, read via `read_block`), noise
  excluded (ids, PS pointers, RunState/ChildIndex/Expanded, state-6
  placeholder values); result wrappers compared **by name** as one
  "Saved results" entry (payloads not compared). Everything else compares
  at ANY state — real input sits at state 1 too (StreamGuid, PasqIndex,
  segment Temperatures), and model-subtree state-1 values proved stable
  across PHAST saves. `psu.deep_rows` = per-side diff rows. Wired into
  every staging clash: `_stage_model` (quiet= gates the direct-copy info
  boxes) dedups silently on equal content and passes the rows to
  `_model_duel(rows=)` as extra red rows; `App._stage_weather` (replaced
  `_stage_dep_weather`, generalized to every weather path incl. bulk +
  study-targeted) does the same for weathers. Made instant by the parser
  now recording a **byte offset per node** (`Node.off0`, `_iter_off` — BOM
  + separator sniffed, non-ASCII lines re-encoded for surrogate exactness)
  so `read_block` seeks instead of streaming (a "-XO " sanity guard falls
  back to the streaming scan). Pinned: SavedResults vs NoSavedResults
  differ ONLY in wrapper presence (inputs byte-identical — the sample's
  change was reverted before saving); vs SaveStripCheck exactly
  `Discharge · Temperature` + wrappers. check_gui: same-file re-copy
  dedups without a duel; the SavedResults/SaveStripCheck clash duels with
  the deep rows; an on-disk-modified weather copy duels, an identical one
  dedups (deep equality reads the FILE, so a test rival must differ on
  disk, not just in Node.attrs).

## 2026-07-25: Results browser (raw saved-results inspector; display-only)

New example file `examples/Eli Lilly Peptide Exp R3.PSU` (10 MB, 2495 nodes,
43 Vessels, 8 of them with results, 98 `Success` wrappers) — the file the
user supplied to review **how results are stored**. Small enough to iterate
on, unlike the MPC pair.

- **Per-file "Results" checkbox** (`FileColumn.toggle_results`, header, left
  of ◀▶✕): appends a **Results** node at the BOTTOM of that column's tree,
  one row per model that actually has wrappers (`text` = `<name> [n
  wrappers]`, Type column = its study), expanding to its `Success`/`NoResult`
  wrappers and then to their **raw on-disk content**. Unchecking deletes the
  node (`iid "RESULTS"`); the curated tree above is untouched, and the big
  files pay nothing unless checked.
- **Raw rows** (`TreeColumn._insert_raw` / `_raw_value`, iids `RM<model id>`
  and `RS<node id>`, attr rows `RS<id>.a<j>`; two branches at the top of
  `_expand`): a node expands to **its attributes as `read_block` reads
  them** — name in #0, value in Type, **the on-disk state code in the State
  column** — followed by its child nodes (always expandable: every node has
  attrs). `PS` pointers render `→ <target name> #<id>`; arrays over 3
  elements collapse to `[n] a, b, c, …` in the cell. Deliberately
  uncurated — the point is the storage shape, not an interpretation.
  `psu.block_attrs` is the new public alias of `_block_attrs` (the only
  psu.py change; no writer change, nothing staged, nothing editable).
- **Right-click "Copy Values"** (`FileColumn.copy_values` / `_results_lines`
  / `_dump_node` / `_dump_attr` / `_is_res`; first entry in the existing
  `_menu`, enabled only on Results rows via `_popup`'s `_res_iid`): puts the
  row's full content on the clipboard as plain text, `name ⇥ value ⇥
  [state n]`, indented by depth. Read from the FILE, not the tree, so
  **nothing is truncated the way the cells are** — an attribute row copies
  every array element one per line (this is how a Commentary comes out
  readable), a node row its attrs + whole subtree, and wrapper / model /
  `RESULTS` everything beneath (≈16k / 21k / 188k lines on the Eli Lilly
  file).
- **Structural learning — where the text lives**: PHAST's **Commentary** tab
  is `DispersionResults` · **`Comments`**, an `SA` array at state `0`, one
  line per entry (30–83 lines each; only `DispersionResults` nodes carry
  it). The wrapper's own `Success` · `SA Info` is a different thing — the
  one-line run log ("Running model Pipe/Orifice…"), on every wrapper. Also
  seen on the payload side: `DischargeResults` stores every `Avg*` array
  plus `FluidTemperature`/`FluidPressure`/`Inventory` at state 1, and a
  `DispersionResults` carries ~100-element profile arrays
  (`CentrelineDistance` etc.).
- Coverage: check_gui exercises the checkbox (bottom placement, model/wrapper
  counts on `Sample_SavedResults`, attr rows incl. the resolved PS pointer
  and state code, payload expansion, unchecking) and Copy Values at every
  level (attr / node / wrapper / all, the clipboard round-trip, the
  `_is_res` enable gate). psu self-check unchanged and green.

## Next session: backlog (no large milestone outstanding)

The transfer/edit/results pipeline is feature-complete. **Merging files is
already achievable** with the shipped features — load every source file,
stage from each into one New File, and save; the writer handles the
cross-file grafts, id/PS remap, and (class,name) extern matching, and the
equality engine dedups name collisions via the duel dialogs. So there is no
separate "merge into an existing file" milestone. CSV export shipped
(2026-07-11) — the user chose CSV over hand-rolled .xlsx ("can be easily
imported into Excel"); real `.xlsx` only if requested later (stdlib zip+xml,
or relax the no-dependency rule).

**Open design questions — BOTH RESOLVED 2026-07-11 (dependent properties +
result data on input changes).** They turned out to be one coupled problem:
an edit both strips saved results and stales derived values. **The complete,
authoritative ruleset is the "Edit staling rules" table in README** (which
edit strips which results, which dependents go stale, and the Unknown-vs-"-"
display convention) — read that first; this is the orientation.

- **Status:** the P/T / Leak Size / Height / Bund paths are **PHAST-validated**
  (user walked plain-copy + each edit through PHAST: scoped strips behaved,
  PHAST recomputed the staled State/Mass on open). **Mass/Volume editing —
  PHAST-validated 2026-07-18** (file opened, results correctly removed; the
  kept discharge wrapper's sentinel `AvgReleaseDurations` shape opened fine).
- **The two effects.** (a) *Result stripping* — `write_psu(strip_results=)`;
  PHAST deletes wrappers outright on an input change (RunState is NOT the
  signal — wrapper presence is; pinned by `Sample_SavedResults` vs
  `Sample_NoSavedResults`). Scope: P/T/Leak Size (or explicit Remove Results)
  → **all**; Height/Direction/Bund → **all except discharge** (`NON_DISCHARGE`
  spec, kept wrappers = those with a `DischargeResults` payload,
  `is_discharge_wrapper`); Source any non-Note edit → all; a value-edited
  staged weather → only that case per model. Plain copies strip nothing.
  (b) *Dependent staling* — the writer marks derived values null in PHAST's
  own idiom (pinned by `Sample_NullVesselSource`): a DS scalar → state 1 +
  the `-9.95e+36` sentinel; a DA array (the discharge `AvgReleaseDurations`
  after a Mass/Volume edit) → state 1 + sentinel elements; a phase enum keeps
  its int value at state 1. Passed through `edits` as the `psu.STALE`
  sentinel; `_apply_edits` handles all three forms.
- **Which edit stales what:** P/T → State + the computed one of Mass/Volume;
  Mass/Volume (now editable, Vessels) → the *other* one + the discharge
  `AvgReleaseDurations`; Leak Size/Height/Direction/Bund → nothing (their
  strip covers the discharge results). Sources stale nothing — segment arrays
  ARE the input data.
- **Display + preview.** Input-side staleness → **"Unknown"**, Discharge-tree
  staleness → **"-"** (`_fmt_field` / `model_inputs`). `NewFileColumn._staled`
  (single source of truth for "which labels does this edit invalidate",
  mirrors `save_new`) + `_overlay` **preview it live** in the staged tree and
  the CSV — a P/T/Leak Size edit blanks the Discharge rows to "-" instantly;
  revert restores them. State-1 caches elsewhere are left as-is (PHAST
  recomputes them on use — evidenced by the sample pair).
- **Weather rename → result names** (unchanged, PHAST-validated): a wrapper's
  `Weather` PS pointer already follows a renamed node; `write_psu` also
  rewrites the embedded name (`"Jet Fire <old> Results"` → `<new>`) across
  all staged models, both write paths.
- **Alignment vs PHAST's own output** (user, earlier): our Temperature-edit
  save (`SaveStripCheck.PSU`) matched PHAST's modify-and-save structurally
  (279 nodes; only the entered value + PHAST's refreshed state-1 stream cache
  differ; PHAST renumbers ~80% of ids, we keep source ids — both valid).

Remaining backlog (small): **no writer PHAST open-tests outstanding** —
local weathers validated 2026-07-18 like everything else. Display polish
same day (user calls): every tree groups a study's weathers under a
**Local Weathers** node (A-Z inside; source columns iid `LW<project id>`,
New File display row `LW<container>`); the fixed study child order is
**Local Weathers, Local Parameters, models A-Z** (`_sort_group` key +
Project-branch order); **item counts are [n]**, square brackets, not (n) —
parens read as PHAST naming (`_insert_view`, `Material [n]`, group
headers, `_recount` — which now splits on " [").
**import-and-rename** (fresh unique name + `guidHandle`; PHAST enforces
unique material names) is the one item left — **Model/Weather deep
equality shipped 2026-07-19** (second batch; see that section). (The
per-study weather shape is now pinned — `Sample_LocalWeathers.PSU` landed
2026-07-18: Weather nodes parented directly to the Project, no folder.) (Results transfer
is DONE — wrappers travel inside staged subtrees, PHAST-validated, stale
ones stripped automatically.) Note: `closure()` still follows only PS pointers and undercounts
materials — the GUI's old transfer-set preview built on it was **removed**
(2026-07-10) for that reason; the bottom area is now a **status bar**
(threaded load AND save progress via `parse(progress=)` /
`write_psu(progress=)` through the shared `App._run_bg` pump, + staged-work
summary via `App.update_status`, refreshed through
`NewFileColumn.on_change`). The
writer is unaffected because staging carries materials/registry components
explicitly.

## Code map (phast/psu.py unless noted)

- `parse()` → `Workspace` (`.nodes`, `.children`, `.stream_by_guid`, `.mw_by_component`).
- `Node.attrs` / `.aflags` / `.arrays` = kept scalars / per-attr state code
  (`6`=default, `7`=user-set, `1`=computed) / kept arrays (`moleAmount`, `Notes`);
  `.off0` = byte offset of the block (`_iter_off`) → `read_block` seeks
  instead of streaming (deep equality's speed; "-XO " guard falls back).
- `deep_signature(ws, node)` / `deep_rows(sa, sb)` / `_block_attrs` +
  `DEEP_SKIP_ATTRS` — deep Model/Weather equality over the full on-disk
  subtree (wrappers by name as "Saved results"; see the 2026-07-19 section).
- `outline()` → the curated GUI tree (`View` objects; `View.count` = the "[n]"
  item count — kept separate from `View.label`, which doubles as the compare key).
- `components(ws, st)` — chemical names under a streamType.
- `_composition(ws, st, dual=, normalize=)` — basis detection + the value
  table. `dual` → (name, mole %, mass %) triples; `normalize` → renormalise a
  summation miss + derive the opposite basis (model view). Neither → the
  original single-value rows.
- `material_rows` / `model_material` (dual+normalized) / `model_inputs` /
  `model_discharge` / `weather_fields` — the field views.
- `find_material(ws, name)` / `find_model(ws, name, study)` /
  `find_weather(ws, name)` / `study_of` — cross-file identity match
  (case-insensitive name; models prefer the same-named Study). All three
  `find_*` back the right-click **Compare across files** (Vessel/Source,
  Pure/Mixture, and individual Weather rows — `_weather_cells` =
  `weather_fields`).
- `material_of(ws, model)` — the streamType a Vessel/Source uses (StreamGuid).
- `material_signature(ws, st)` / `signature_diff(a, b)` / `signature_rows` /
  `_all_unfrozen(sig)` — the equality engine (parser keeps `equationString`/
  `equationCoefficients`/`SelectedMethod`/`Property.Result` for it). Method
  diffs are conflicts only when frozen-both; unfrozen-both → notes.
- `model_bund(ws, node, units)` — (has_bund, [Area, Height, Eq. Radius]);
  `LocationData.Dike`/`DikeArea` + `PoolVapnParameters.BundHeight`.
- `model_location(ws, node)` — (has_location, East, North) from the model's
  `Geometry.Xcoords`/`Ycoords` (SI m; pinned by `Sample_Location`); the GUI's
  Clear Location zeroes both via the array-element edit path.
- Parameters (2026-07-18, pinned by the `Sample_EmptyStudy*` param samples):
  `param_categories(ws, ps_node)` / `param_rows(ws, refdata)` (state 7 =
  bold value, state 6 = green "default" — the stored 0 is a placeholder) /
  `modified_params` / `modified_param_attrs` (the copyable content) /
  `local_params(ws, project_id)` (the study's Local Parameters set) +
  `PARAM_INTERNAL` (RunState/ChildIndex/Expanded hidden) + `_split_camel`.
  Parser keeps every scalar on `*RefData` nodes.
- `local_weathers(ws, project_id)` — the study's local Weather nodes
  (DIRECT Project children, no folder; pinned by `Sample_LocalWeathers`);
  `study_models` excludes them and ParameterSets.
- `DEFAULT` — edit sentinel: revert an attr to left-at-default (state 6 +
  the 0 placeholder), used by attr-subset local-parameter grafts.
- `source_segments(ws, node, units)` — a Source's per-segment discharge
  Fields incl. per-segment Temperature/State (Dispersion arrays
  index-aligned per segment, uncapped; pinned by big-file `010-009\PCA`:
  rates 44.66/20.0). `model_discharge` = segment 1 of the four discharge
  fields; the GUI's Discharge node shows one expandable Segment row per
  segment (`_fill_section`/`_fill_segment` in gui.py; Vessels stay flat).
  Per-segment edits: `SEGMENT_EDITS` + composite labels
  `"Segment N · <field>"` through the same edit pipeline.
- `write_psu(out, name, template, studies, materials, weathers, params,
  edits, new_notes, renames, strip_results, unfreeze, progress,
  local_params, local_weathers)` — the writer
  (+ `_collect_blocks`, `_transform_block`, `_apply_edits`, `_fmt_val`,
  `_sniff_sep`; parse records `ws.xt_base` for emitting new `-XT` groups).
  `local_params` / `local_weathers` = per-study-label grafts of parameter
  categories (under the study's Local Parameters set, class-replace,
  attr-subset via the `psu.DEFAULT` sentinel) and weathers (direct Project
  children, name-replace) — see the 2026-07-18 additions. `params` = the
  whole-set global swap (API + self-check only; the GUI stages folded
  category items instead).
  `unfreeze` = chemical names whose registry `DataItem` children are dropped
  (force-to-Unfrozen; the sole frozen/unfrozen diff, pinned byte-for-byte by
  Sample_Frozen vs Sample_Unfrozen — 95 DataItems vs 0, everything else
  identical). Returns warnings. **Each graft carries its OWN id map**
  (`g["map"]`, not one shared per source ws) so the same subtree grafted
  twice — two donor-less studies both cloning the template's first Project —
  doesn't overwrite the first clone's ids (was orphaning the first study's
  models; fixed + regression-tested 2026-07-11). The shared `per_ws_map`
  keeps the first graft's mapping for cross-graft pointers.
- **Staling primitives** (`_apply_edits` + the parser/GUI display):
  `psu.STALE` = an `edits` value meaning "mark this attr null/stale" — a DS
  scalar → state 1 + `NULL_SENTINEL` (`-9.95e+36`), a DA array → state 1 +
  sentinel elements, a phase enum keeps its int at state 1. `NULL_SENTINEL`
  and `NON_DISCHARGE` (a `strip_results` spec-set member = drop every
  wrapper except discharge ones) / `is_discharge_wrapper(ws, wrapper)`
  (`DischargeResults` payload) implement the scoped stripping. `_fmt_field`
  renders a sentinel as **"-"** (Discharge tree); `model_inputs` renders
  Input-side staleness (sentinel or state-1 phase) as **"Unknown"**. Pinned
  by `Sample_NullVesselSource`. **See "Edit staling rules" in README for the
  full which-edit-invalidates-what table.**
- **Results-glyph layer (2026-07-19)**: `results_summary(ws, node, spec=,
  present=)` — (has discharge results, weather coverage), optionally after
  a strip spec and a destination-presence filter; per-wrapper facts cached
  in `Workspace.res_cache`. `model_weather_names(ws, node)` — the
  applicable cases (global + study locals). `_wrapper_dropped` — the ONE
  drop predicate shared by write_psu's `dropped_wrappers` and the preview.
  In gui.py: `_TRI`/`_CIRC`/`_has_disch` (a Source's ▼ = its Dispersion
  segment input)/`_circle_state`/`_agg_results` + `TreeColumn
  ._set_res_state` fill the **State column** (data column stored last,
  displayed first via displaycolumns); `NewFileColumn._refresh_icons`
  previews post-save state (`s["_res"]`), `_dest_weathers` = the
  destination weather cases, `strip_plan`/`_eff_sig`/`_local_sig`/
  `_donor_of` = the shared strip logic, `missing_deps` +
  `App.copy_with_deps`/`retrieve_deps`/`_stage_weather` = the
  dependency commands incl. the weather duel (`_stage_weather` is also
  every OTHER weather staging path — deep-equality dedup/duel throughout).
- **Results browser (2026-07-25, gui.py only + `psu.block_attrs`)**:
  `FileColumn.toggle_results` (the "Results" checkbox → the bottom `RESULTS`
  node) / `copy_values` + `_results_lines`/`_dump_node`/`_dump_attr`/`_is_res`
  (right-click "Copy Values" → clipboard text) and, on `TreeColumn`,
  `_insert_raw`/`_raw_value` + the `RM`/`RS` branches in `_expand` (raw
  attrs via `read_block` + child nodes). Commentary =
  `DispersionResults.Comments`; `Success.Info` = the run log.
- `result_wrappers(ws, model)` / `RESULT_WRAPPERS` — a model's saved-result
  wrapper children (Success/NoResult); `strip_results` leaves their subtrees
  behind (PHAST's own delete-on-change, pinned by the results sample pair).
  `wrapper_weather(ws, wrapper)` — the weather name a wrapper was computed
  under (its `Weather` PS pointer), the key for per-weather result removal.
  `strip_results` accepts a set of model keys (strip all) OR a dict
  `{key: spec}` where spec is `True` (all), or a set holding weather names
  and/or `NON_DISCHARGE`; `dfs`/`add_graft` gained
  `skip_ids` so partial wrapper drops work on the graft path too.
- `edit_spec(ws, node, label)` / `edit_entry` / `edit_to_si` / `edit_display`
  + `MODEL_EDITS` / `WEATHER_EDITS` / `EDIT_ENUMS` — the staged-edit layer
  (which fields are editable, where they live, unit/enum/note conversion).
  `MODEL_EDITS` now includes **Mass / Volume** (Vessels; a Source has no
  Discharge child so the lookup self-gates) — editing one makes it the
  entered basis, the GUI stales the other + the discharge Duration.
- `mw_lookup()` — frozen MWs > user-loaded DB (`load_material_db`) > bundled
  `phast/mw_table.json` (399 MWs, snapshot of a `matls.xpu`; `*.xpu` git-ignored).
- `closure()` — PS-only transfer set (see gap #2).
- `gui.py`: `TreeColumn` (shared lazy-tree machinery; `_mk`/`_body`/`_enter`
  namespace iids per source ws), `FileColumn` (compare_key/copy_key +
  right-click menu), `DragCopy` (drag rows onto the New File column; a
  Vessel/Source drop can target a specific study container),
  `NewFileColumn` (staging; `staged` + `containers` = writer's input;
  **staged Studies are containers** — models staged into them individually;
  `find_staged`/`add_study`/`default_study`/`selected_study` (right-click
  copy of a Vessel/Source targets the study selected in the New File column,
  else drop target, else New Study); Save… button; staged edits:
  `_edit_target`/`_edit` dialog/`_set_edit`/`_clear_edit` + the
  `_edited_value` overlay hook, edits keyed by display label per staged
  item; staged renames: `rename_staged`/`rename_container` + the `_rename`
  dialog, `_f2` (F2 = rename or, if not renameable, edit), `_double`
  (double-click = edit or, if not editable, rename — inverse of F2);
  `add_empty_study` + `_add_study_dialog` = right-click "Add Study";
  `copy_study`/`_clone_staged`/`_copy_study` = right-click a container →
  "Copy Study" (clones the container + every model, carrying edits/renames/
  flags; `_name_prompt` is the shared name dialog for Add/Copy Study);
  revert: `_revert`/`_revert_plan`/`_revert_item`/`_scoped_labels`/
  `_label_section` = right-click "Revert to Source" on any changed row
  (a field reverts itself; a section/segment/object/container row reverts
  every change at-or-below it); `_delete_key` = Delete
  removes; `move_staged` + module-level `DragMove` = drag models between
  study containers; `_compute_ctx` resolves a selection to
  `_bulk_ctx`/`_edit_ctx`/`_rename_ctx`/`_results_ctx`/`_add_study_ok`/
  `_copy_study_ctx`/`_revert_ctx`
  (shared by right-click + F2 + double-click); `_resolve_models` expands study containers →
  their models (study-level + robust multi-select bulk);
  `bulk_apply`/`_bulk_edit`/`_can_edit`/`_common_value`/`_current_value` =
  multi-selection edits with common-value prefill; `_toggle_results` +
  `strip_results`/`strip_results_weather` flags = Remove/Restore Results;
  `_toggle_unfreeze` + `unfreeze` flag + `_pure_badge`/`_refresh_pure` =
  force a Pure to Unfrozen (Pures only, Frozen-source only);
  `_overlay` = edit display values (tree + CSV), calling `_staled(s)` =
  the labels a staged Vessel's edits invalidate (State / the computed
  Mass|Volume / discharge Duration / the whole Discharge section) — Input
  labels preview as "Unknown", Discharge labels as "-", mirroring what
  `save_new` stages on write; `DISCHARGE_LABELS` (module-level) = the
  Discharge section's field labels;
  `_refresh_marks`/`_mark_container`/`_edit_sections` = modified-marker
  propagation; `export_rows`/`export_csv` = the CSV… button;
  `change_log`/`_obj_changes`/`_source_display` + the `log` checkbox =
  the `.log` change log; `on_change` = App's status-bar refresh), `CellTip` (hover
  tooltip for truncated cells/headings, attached to every tree), `App`
  (toolbar: Open PSU, New File, Material DB, Units; `compare`/`_show_compare`
  (with `pick=` it's a modal chooser); `copy_to_new`/`_stage_model`/
  `_stage_mat` = staging + conflict duels; `_model_duel`/`_material_duel` =
  keep/replace dialogs; `save_new` = save dialog → `psu.write_psu` (also
  builds the scoped `strip_results` + the dependent-staling `psu.STALE`
  edits — the writer-side twin of `_staled`);
  `_run_bg` = worker thread + event pump + progress bar, shared by `load`
  and `save_new`; `update_status` = the status bar's staged-work summary).

## Gotchas / working agreements that paid off

- **Don't guess enums or defaults** — each was pinned by a named sample the user
  supplied (`Sample_*`). Several early guesses were wrong (frozen signal, Pasquill
  classes, pressure gauge-vs-abs — and 2026-07-18's local-weathers guess: the
  generic per-study WeatherFolder handling turned out wrong; the real shape is
  Weather nodes parented DIRECTLY to the Project). Ask for a targeted sample.
- **A state-6 stored value is a placeholder, not the real default** (0 for
  parameters — PHAST substitutes its install default at load). Never display
  or transfer a state-6 value as data; render "default"/green. Also:
  `Expanded` on `*RefData` sits at state 7 even in untouched files (PHAST GUI
  tree state) — it's bookkeeping, in `PARAM_INTERNAL`.
- **The template choice can tie** (equal staged counts per source ws;
  Counter insertion order wins). A tie flipped the template in a test and
  exposed the kept-verbatim local-weather bug — when reasoning about
  kept-vs-graft behavior, never assume which file is the template.
- **Result wrappers PS-point at the global ParameterSet** — replacing it
  invalidates (and would structurally dangle) kept models' results; that is
  why any global-parameter change full-strips staged models' results.
- The self-check's ground-truth ids/names (vessel 8895, mixture `005-051`, …)
  are pinned to `examples/MPC Garyville Rev20-DetailedFire.PSU` **explicitly** —
  other `.PSU` files land in `examples/` over time (e.g. `…-TrimR2.PSU`) and
  must not be picked up by a glob as the assert target.
- Two composition views, deliberately different: **Materials → Mixtures = what
  the user entered** (true values); **Studies → Input → Material = what the
  model uses** (normalized). Compare windows follow the same split.
- Round-trip fidelity is **only checkable in PHAST** — not automatable here.
- **A vessel-generated Source has NO link to its origin vessel** (verified
  2026-07-11 vs Sample_LinkedSource/Sample_Source): no PS pointer targets a
  Vessel, and no shared vessel GUID exists (the only common string is the
  *material* StreamGuid). It's a one-time snapshot — `Dispersion
  .BurstPressure`/`ReleasePressure` capture the vessel's release pressure
  (close-but-not-identical to `Discharge.Pressure`, proving a copy not a live
  read). `is_linked_source` tells *that* it came from a vessel, never *which*.
  So there is nothing to transfer/repair when moving a Source between files.
- The self-check + README are the source of truth; don't re-derive the format.
