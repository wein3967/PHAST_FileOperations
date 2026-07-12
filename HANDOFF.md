# Handoff — edit layer + scoped edit-staling PHAST-validated (Mass/Volume check pending), CSV export shipped; transfer/merge pipeline feature-complete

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
2026-07-11 is fully validated (the later Mass/Volume edit is the sole
pending open-test; see the resolved design questions). Also shipped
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
**Mass/Volume editing is the one piece still awaiting a PHAST open-test**).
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
  PHAST recomputed the staled State/Mass on open). **Mass/Volume editing was
  added afterward — PHAST check still pending** (its kept discharge wrapper
  now carries a sentinel `AvgReleaseDurations` array, a shape PHAST hasn't
  opened from us yet).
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

Remaining backlog (small): the pending **Mass/Volume edit PHAST open-test**,
**import-and-rename** (fresh unique name + `guidHandle`; PHAST enforces
unique material names), and Model/Weather deep equality. (Results transfer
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
- `source_segments(ws, node, units)` — a Source's per-segment discharge
  Fields incl. per-segment Temperature/State (Dispersion arrays
  index-aligned per segment, uncapped; pinned by big-file `010-009\PCA`:
  rates 44.66/20.0). `model_discharge` = segment 1 of the four discharge
  fields; the GUI's Discharge node shows one expandable Segment row per
  segment (`_fill_section`/`_fill_segment` in gui.py; Vessels stay flat).
  Per-segment edits: `SEGMENT_EDITS` + composite labels
  `"Segment N · <field>"` through the same edit pipeline.
- `write_psu(out, name, template, studies, materials, weathers, params,
  edits, new_notes, renames, strip_results, unfreeze, progress)` — the writer
  (+ `_collect_blocks`, `_transform_block`, `_apply_edits`, `_fmt_val`,
  `_sniff_sep`; parse records `ws.xt_base` for emitting new `-XT` groups).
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
  classes, pressure gauge-vs-abs). Ask for a targeted sample instead.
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
