# PHAST File Operations

GUI tool to inspect PHAST 6.7 workspace files (`*.PSU`) and transfer/merge
objects (Studies, Models, Folders, Materials, Mixtures, Weathers) between them,
carrying their hidden references along.

`*.PSU` files are git-ignored (they are large; the sample is 532 MB).

> **Status:** read/inspect, cross-file compare (incl. individual Weather
> rows), the material equality engine, New File staging (with conflict duels
> + drag-and-drop), the **transfer-to-new-file writer**, and
> **staged-object editing** (value edits incl. Vessel Mass/Volume,
> vessel/source/weather renames, bund addition, per-segment Source edits,
> Add Study, bulk edit, on-demand **Remove Results**, and **force a Pure to
> Unfrozen**) are complete and **PHAST-validated** (2026-07-11–12: every edit
> type, bulk changes, drag-moved models, weather renames carrying into result
> names, per-weather result removal, forcing a Pure Unfrozen, and the scoped
> edit-staling paths — P/T, Leak Size, Height, Bund — all resolved correctly
> in PHAST). **CSV export** of the staged New File is built (real `.xlsx`
> deferred). **Edit-staling** strips only the results an edit invalidates and
> marks derived values null (Unknown / "-"), previewed live in the staged
> tree — see **"Edit staling rules"** below; **every staling path incl.
> Mass/Volume is PHAST-validated** (2026-07-18), as is **Clear Location**.
> **2026-07-18 additions, all PHAST-validated same day**: Saturated-Liquid
> State display, **Global/Local Parameters** (default-vs-modified
> visibility, transfer at whole-set / category / single-parameter
> granularity, per-study local targeting, parameter-change result
> stripping) and **local weathers** (per-study Weather nodes with full
> Local-Parameters-style staging/targeting) — see the "Parameters" and
> "Local weathers" sections. Item counts read **[n]**; a study lists
> Local Weathers, Local Parameters, then models A-Z.
> **2026-07-19 additions (PHAST-validated same day)**: a **results State
> column** (▼/▽ discharge + ●/◐/○ weather-coverage glyphs on model/study
> rows and the Discharge row; the New File column previews what a save
> keeps, counting only weather cases present at the destination), **Copy
> with dependencies / Retrieve Dependencies** (auto-stage the weather
> cases + source-study local params a model's results need, with a
> weather-clash duel), and the **effective-locals strip refinement**
> (hand-assembled local params keep results) — see "Results State
> column", "Copy with dependencies", and the Parameters strip rules.
> **2026-07-19 second batch: deep Model/Weather equality** — a same-named
> Vessel/Source or Weather staged from another source now compares on its
> **full on-disk subtree** (`psu.deep_signature`): identical content dedups
> silently, a real difference opens the duel with one red row per deep
> difference — see "Deep Model/Weather equality". Staging-only; no writer
> **2026-07-25: the Results browser** — a per-file **Results** checkbox adds
> a raw saved-results inspector at the bottom of that column's tree
> (wrappers → their on-disk attributes and subtrees), with right-click
> **"Copy Values"** to the clipboard. Display-only; it also documents where
> PHAST's **Commentary** text is stored (`DispersionResults.Comments`).
> Writer fixes (2026-07-11–12): staged
> weather pointers resolve regardless of copy order, and two donor-less
> studies keep distinct node ids. See [`HANDOFF.md`](HANDOFF.md) for
> remaining backlog (import-and-rename a material).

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
- [x] Cross-file **Compare**: right-click a Vessel/Source, Pure/Mixture, or
      **individual Weather** row → "Compare across files" → side-by-side
      window across all loaded files, differing rows red, `— no match` where
      a file lacks the node. Identity match by name (`find_material` /
      `find_model` (models prefer the same-named Study) / `find_weather`).
      Compare semantics mirror the views: a Mixture compares on the **true
      user-entered values** in each file's own basis (the Basis row flags a
      basis mismatch), with Basis / Frozen / Note rows; a model compare
      includes its material's composition as **normalized mole %**
      (`Material · <component>` rows — chemicals combined across the compared
      files, deduplicated, A-Z, above `Material · Note`), matching what the
      model uses; a Weather compares on its curated `weather_fields()`. Identity
      only — the deep frozen-property equality engine is still the writer
      milestone.
- [x] **Status bar** (replaced the old transfer-set preview, which undercounted
      via the `closure()` gap and is gone): one line at the bottom showing a
      **determinate progress bar while a file parses or saves** (both run on a
      worker thread — the window stays responsive; "Loading/Saving X.PSU —
      n of t objects…". Load progress = nodes parsed vs the header's
      `NodeCount`; save progress = graft blocks collected + blocks written,
      via `psu.parse(progress=)` / `psu.write_psu(progress=)`), otherwise the
      **staged-work summary** ("Staged: 2 models in 1 study · 3 materials ·
      1 weather · 4 edits · 1 rename"), and the last save result ("Wrote
      X.PSU — n warning(s)") until the next change.
- [x] Read-only GUI (`gui.py`): multi-file columns (multi-select Open dialog;
      ◀ ▶ reorder, ✕ close per column); curated outline (Studies /
      Materials → Pures + Mixtures / Global Weathers / Global Parameters)
      with **item counts in [n] square brackets** (never parentheses — those
      read as PHAST naming; user call 2026-07-18) on Studies (+each study's
      model count), Pures, Mixtures (+each
      mixture's component count), Global Weathers, a study's Local Weathers
      node, and the model's Material
      node; pures badged frozen (red) / unfrozen (green); models show
      **Input** + **Discharge** field views; sources labelled from-vessel vs
      manual; hovering any cell **or column heading**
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
      models land in the **study currently selected in the New File column**
      (the container row, or any row inside it), or — via drag-and-drop — in
      **a specific study container** by dropping on it (or anything inside it);
      with neither, they fall back to the generated **New Study** container.
      **Linked materials travel automatically**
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
      staged in the same study container runs the **deep-equality check**
      first (2026-07-19, see "Deep Model/Weather equality"): identical
      content dedups silently — the staged item and its edits stay — and only
      a real difference opens the **modal** compare window (same format as
      Compare: Study, Input/Discharge fields, material as normalized mole %,
      differing rows red, **plus one red row per deep-signature difference**
      so content outside the curated views is visible) with a *Keep staged* /
      *Use new* button per column.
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
      persisted correctly in the saved PSU. Foreign-file global Parameters
      transfer since 2026-07-18 (see "Parameters" below; PHAST-validated).
      Saved results travel with their model as
      part of the staged subtree — unless stripped as stale (see
      "Stale-result handling" below and "Saved results" in the format docs).
- [x] **Edit staged objects** (2026-07-10): right-click a field row on a staged
      model or weather in the New File column → **"Edit…"** opens a typed modal
      (numeric entry in the current unit system, enum dropdown for Direction /
      Pasquill, multi-line text for Note; **Revert to source** drops the
      override; **Enter = OK** in the edit/rename/bulk dialogs, except inside
      a note's multi-line text). Editable: model Input **Pressure,
      Temperature, Leak Size, Height, Direction**, the model's own **Note**
      row (after the Bund section) + **Bund Area / Bund Height** — including on a
      model copied **without** a bund: staging a Bund Area **adds a bund**
      (the writer flips `Dike` → 1 and **inserts** the `DikeArea` attribute a
      bund-less `LocationData` doesn't carry — structure pinned by
      `Sample_Bund`'s Bund vs NoBund vessels and **PHAST-validated**; the
      section header flips to Yes, **Bund Height auto-defaults to 0** as an
      explicit staged edit — revertible/overridable — and unlocks for
      editing once an area is staged), and
      **every weather field**, **every field of a Source's discharge
      segments** (see "Source discharge segments"), and — since 2026-07-11 —
      a Vessel's **Mass / Volume** (editing one makes it the user-entered
      basis; the other is staled to "Unknown" on save and the derived
      discharge Duration nulled — see "Edit staling rules").
      Deliberately not editable: Materials (Pures/Mixtures), Type/State, a
      Source's Input Temperature/State (they mirror segment 1), and derived
      rows (Eq. Bund Rad. re-derives from an edited Bund Area). Edits are stored **SI** on the
      staged item and rendered blue-bold through the normal field views (unit
      switches convert them like any value); `write_psu(edits=, new_notes=)`
      applies them on both the verbatim and the graft path — state code → `7`
      (user-specified), value rewritten in the file's own `%.15e` notation, a
      Source's Temperature lands in `Dispersion.Temperatures[0]`, and a Note
      added to an object that has none synthesizes the child `Notes` block
      (shape + state codes pinned by `Sample_Notes.PSU`; `ChildIndex` = the
      owner's child count). **Renaming**: right-click a staged Vessel/Source,
      **Weather**, or a study container → **"Rename…"**, or just press
      **F2** on the row (empty and same-group
      duplicate names rejected; a row renamed away from its source name shows
      blue-bold, renaming it back unmarks it). A model or weather rename
      rewrites its `-XO` line via `write_psu(renames=)` on either path; a
      study rename needs no writer change — the container label routes through
      the existing graft-rename (the New Study mechanism). Materials are not
      renameable (import-and-rename needs a fresh `guidHandle` — still
      backlog). **PHAST-validated 2026-07-11** (in full): weather renames,
      vessel/source renames, input value edits, bund addition, per-segment
      Source edits, and added/edited Notes all resolved correctly in PHAST.
- [x] **Organize + bulk edit the New File** (2026-07-11): staged
      Vessels/Sources can be **drag-moved to a different study container**
      inside the New File column (multi-selection drags together; edits and
      renames travel; a name already staged in the target study blocks that
      move — rename first; an emptied generated New Study disappears).
      **Bulk edit**: multi-select staged models (Vessels + Sources mixed) or
      staged weathers, right-click → Edit… → pick one field + one value,
      applied to every selected object; objects the field doesn't resolve on
      (Pressure on a Source, Bund Height with no bund/area) are skipped and
      reported ("applied to N of M"). Bulk Bund Area on bund-less models
      enables their bunds (auto height 0 each). Per-segment Source fields
      stay single-object. Remove also works on a multi-selection.
      **PHAST-validated 2026-07-11**: bulk weather property change, bulk
      vessel/source change (bund), bund default 0 height, drag-move within
      the New File, and segment property changes all resolved correctly.
      **Multi-select is robust**: selecting a **Study container** edits all
      its Vessel/Source subnodes, and a shift-click range that spans
      container/other rows still resolves to the like objects (models or
      weathers). When every selected object shares a value for the chosen
      field, the bulk dialog **prefills that common value**, else it's blank.
- [x] **More New-File actions** (2026-07-11): right-click the **Studies**
      group → **"Add Study"** (names an empty container to organize models
      into); **Delete** key = Remove (multi-selection aware); **F2** =
      Rename, or **Edit** when the row isn't renameable (a field row); the
      Note editor **word-wraps**. A header **"log"** checkbox writes a
      `<name>.log` change log (staged counts + every edit as old → new,
      rename, and result removal) next to the saved PSU.
- [x] **Copy Study / double-click / Revert to Source** (2026-07-12,
      **user-confirmed working**):
      right-click a staged **study container** → **"Copy Study"** clones it
      and everything staged in it — models AND staged local parameter
      categories (attr subsets kept) and local weathers, nested under their
      display rows (fixed 2026-07-19; edits, renames, and every flag incl.
      result/unfreeze/**Clear Location** travel) — into a new container,
      prompting for a unique name (default `<name> (copy)`). **Double-clicking** a row opens **Edit** if it's an
      editable field, else **Rename** if renameable (the inverse preference
      of F2, which favors Rename); on any other row it falls through to the
      normal expand/collapse. **"Revert to Source"** appears on any changed
      row — a single edited field reverts just that field, and a section /
      segment / staged-object / **study-container** row reverts every change
      **at or below it** (edits, rename, and result/unfreeze flags), so a
      whole model or study can be reset in one click.
- [x] **Remove Results on demand** (2026-07-11): right-click a
      **Vessel/Source** or a **Study** → "Remove Results" drops those models'
      saved results explicitly (independent of edits; toggles back with
      "Restore Results"); right-click a staged **weather** → "Remove Results"
      drops, from **every** staged model, the result wrappers computed under
      that weather case (`write_psu` gains per-weather stripping via the
      wrapper's `Weather` pointer — see "Saved results"). Flagged objects show
      the blue "edited" marker; the save dialog reports the model count.
      **Per-weather removal PHAST-validated 2026-07-11**: removing a single
      weather case's results saved and opened in PHAST with that case's data
      correctly gone. (Explicit model/study full-removal shares the
      already-validated strip output shape.)
- [x] **Force a Pure to Unfrozen** (2026-07-11, **PHAST-validated**):
      right-click a staged
      **Pure** → **"Change to Unfrozen"** drops its saved material data on
      save so PHAST fills the chemical from its own database (toggles back
      with "Restore to Frozen"). Pures only; the option is offered only on a
      Frozen-source Pure. On disk this is exactly the frozen-vs-unfrozen
      difference (the registry component's `DataItem` children — see "Frozen
      and identity vs. equality"); a chemical's registry data is shared by
      name, so forcing it Unfrozen affects every material that uses it. The
      Frozen/Unfrozen badges are capitalized, reading **"Pure — Frozen"**,
      **"Pure — Unfrozen (PHAST Default)"** (source-unfrozen), and
      **"Pure — Unfrozen (Forced)"** (forced via this action). **PHAST opened
      a forced output and the chemical read correctly.**
- [x] **Modified-marker propagation + CSV export** (2026-07-11): the
      blue-bold "edited" marker propagates **up the New File tree** — an
      edited field marks its Input/Bund/Discharge section row and the
      specific Segment row, any edit or rename marks the staged object row,
      and a modified/renamed model marks its **study container** (a Source's
      segment-1 Temperature/State edits also mark Input, which mirrors them;
      reverting the last change unmarks each level). **CSV…** button on the
      New File column exports the staged content as
      `Group, Object, Section, Field, Value, Edited` rows — renames as the
      object names, edits applied, values in the current unit system,
      mixture compositions included; written UTF-8-BOM so Excel opens the
      °C/m² symbols directly. A real `.xlsx` remains deferred.
- [x] **Edit staling — dependent values + result stripping** (2026-07-11;
      scope refined per user decisions the same day; **all paths
      PHAST-validated** — P/T/Leak Size/Height/Bund 2026-07-11, Mass/Volume
      2026-07-18). An edit invalidates only what it actually touches: results
      are stripped and derived values marked null in PHAST's own idiom, with
      a live preview in the staged tree. The complete ruleset — which edit
      strips which results, which dependents go stale, and how "Unknown"
      vs "-" is chosen — is in **"Edit staling rules"** below (pinned by
      `Sample_NullVesselSource`). Mass/Volume are now editable (Vessels); a
      plain copy strips and stales **nothing**.
- [ ] **Real `.xlsx` export** (deferred; CSV shipped 2026-07-11): stdlib-only
      constraint applies — hand-rolled zip+xml (doable) or relaxing the
      no-dependency rule (decision pending; CSV covers the Excel need for now)
- [x] **Clear Vessel/Source Location + Saturated-Liquid State** (2026-07-18,
      **PHAST-validated**): right-click "Clear Location" zeroes a model's
      map East/North on save (propagates from a study container or the
      Studies node; orthogonal to results — regression-locked); a Vessel
      whose material state is Saturated Liquid (`VesselCode` 2) reports
      State **Liquid** regardless of the stored PhaseCode.
- [x] **Global/Local Parameters + local weathers** (2026-07-18, **all
      PHAST-validated**): default-vs-modified visibility (modified-only
      display), transfer at whole-set / category / single-parameter
      granularity with per-study local targeting and structure-mirroring
      staging, parameter-change result stripping, the same-named-study
      merge-donor fix, and per-study **local weathers** with full
      Local-Parameters-style behavior — see the "Parameters (global +
      study-local)" and "Local weathers" sections for the complete rules.
- [x] **Results State column** (2026-07-19): every tree has a **State**
      column between Name and Type; Vessel/Source rows and Study rows show
      two glyphs — **▼**/**▽** for discharge results (present / none) and
      **●**/**◐**/**○** for weather-results coverage (every applicable
      weather case — global + the study's local weathers — has results /
      some — hovering the cell lists the covered weathers / none). Loaded
      (read-only) files show what IS saved; the **New File column shows what
      a save WOULD keep** — the strip rules applied live, refreshed on every
      stage/edit/flag change. A model's **Discharge** section row carries
      its own ▼/▽. **The ▼ means different things per model type**: a
      Vessel's discharge data is a computed result (the `DischargeResults`
      wrappers), but a **Source's** Discharge section is its own
      `Dispersion` segment **input** — always present, travels verbatim,
      never touched by result strips — so a Source's ▼ reflects the
      segment data (fixed 2026-07-19; Sources previously showed ▽ despite
      data). **In the New File column a weather-dependent result only
      counts if its weather case will exist in the output** (staged Global
      Weathers, weathers staged into the study, and the destination study's
      own local weathers): copying a model without its weather shows an
      open circle — those results travel but their case is missing, so they
      are unusable — and it fills in the moment the weather is copied over.
      The **▼ ignores weather presence**: discharge results are
      weather-independent (the calc depends only on P/T/inventory/Leak
      Size — the NON_DISCHARGE rule, pinned 2026-07-11), so only a strip
      hollows it. The strip logic moved from `save_new` into
      `NewFileColumn.strip_plan()` so the preview and the writer share one
      implementation (`psu.results_summary()` applies a strip spec with the
      same predicate `write_psu` drops wrappers with). Study rows aggregate
      their models: ▼ if **any** model has discharge results; ● only when
      **every** model is complete, ○ when none has weather results, else ◐.
      (Text glyphs, so they take the row's text color — a colored-icon
      variant was built first but a Treeview can only render images in the
      Name column, and the column placement won; the fill state carries the
      same information. The `state` data column is stored last so positional
      `values=` tuples keep their meaning; `displaycolumns` shows it first.)
- [x] **Copy with dependencies / Retrieve Dependencies** (2026-07-19):
      right-click a Vessel/Source **with saved results** in a loaded file →
      **"Copy with dependencies"** copies it normally (material, study
      targeting, name-clash duels) and then stages what its results need:
      the **global weather cases** its wrappers were computed under, any
      **source-study local weathers** (into the container), and the source
      study's **local parameter categories** when the destination's
      effective locals differ. **Global Parameters are deliberately not
      copied** — the template supplies the global set, and copying a
      foreign one would strip every staged model. Right-click a staged
      Vessel/Source (or its study) in the New File column →
      **"Retrieve Dependencies"** runs the same retrieval for
      already-staged models (enabled only when something is missing). A
      needed weather whose **name** is already staged **from another file
      with different content** opens the **weather duel** (deep-equality
      compare since 2026-07-19: curated fields + one red row per deep
      difference, Keep staged / Use new — identical content dedups
      silently).
      The glyphs fill in as dependencies land; retrieval is driven by
      `NewFileColumn.missing_deps()`, which reuses the glyphs'
      `_dest_weathers`/`_eff_sig` logic so the menu, the icons, and the
      strip plan can't disagree.
- [x] **Deep Model/Weather equality** (2026-07-19): a name match is only
      identity — equality now compares the **entire on-disk subtree**
      (`psu.deep_signature(ws, node)`: every stored attribute of a model's
      ~19 parameter-tab children, or a Weather + its WeatherParameters, read
      via `read_block`, which seeks straight to a block through the byte
      offset the parser now records per node — instant even on the 532 MB
      file). Excluded as cross-file noise: node ids and PS pointers
      (renumbered/remapped between files), `RunState`/`ChildIndex`/
      `Expanded` bookkeeping, and state-6 stored values (placeholders, per
      the parameters doctrine — two defaults are equal whatever they store).
      Saved-result **wrappers are compared by name** (calc × weather) as one
      "Saved results" entry — payload values deliberately not compared —
      so results presence is a visible difference, never silently dropped.
      Everything else compares by its exact on-disk string **at any state**:
      real input data sits at state 1 too (`StreamGuid`, a Weather's
      `PasqIndex`, a Source's segment `Temperatures`), and model-subtree
      state-1 values are stable across PHAST saves (the SaveStripCheck
      comparison — only the material stream's cache refreshed).
      `psu.deep_rows(sa, sb)` renders each difference as a per-side row for
      the duel dialogs; empty = safe to dedup. Wired into every staging
      clash: models (`_stage_model`), weathers on **all** paths — direct
      copy, bulk folder copy, study-targeted local weathers, and dependency
      retrieval share `App._stage_weather` (which replaced the deps-only
      `_stage_dep_weather` and its curated-fields-only compare). Pinned by
      the sample pair + SaveStripCheck: SavedResults vs NoSavedResults
      differ **only** in wrapper presence (the change was reverted before
      saving — inputs byte-identical), SavedResults vs SaveStripCheck in
      exactly `Discharge · Temperature` + the wrappers.
- [x] **Results browser** (2026-07-25): each loaded file's header carries a
      **Results** checkbox; checking it appends a **Results** node at the
      bottom of that column's tree — one row per model that actually has
      saved results (Type column = its study, `[n]` = wrapper count),
      expanding to its `Success`/`NoResult` wrappers and then to their
      **raw on-disk content**: every attribute as `read_block` reads it
      (name, value, the state code in the State column; a `PS` pointer
      resolves to `→ <target name> #<id>`), followed by the child nodes.
      Deliberately uncurated and read-only — the point is to see how PHAST
      stores results (`DischargeResults` `AvgMassFlows` etc.). Unchecking
      removes the node; the curated tree above is untouched. Built against
      `examples/Eli Lilly Peptide Exp R3.PSU` (8 of 43 models with results,
      98 wrappers). Right-click any Results row → **"Copy Values"** puts its
      full content on the clipboard as plain text (tab-separated
      `name / value / [state n]`, indented by depth): an attribute row copies
      **every** array element one per line — how the **Commentary**
      (`DispersionResults.Comments`, an SA array of 30–80 lines) comes out
      readable — a node row copies its attributes and whole subtree, a
      wrapper/model/the Results node itself everything beneath. Read from the
      file, so nothing is truncated the way the cells are.
- [ ] **Import-and-rename** a material (fresh unique name + `guidHandle`;
      PHAST enforces unique material names) — see [`HANDOFF.md`](HANDOFF.md).
      (Merging into an existing file is achievable today: load both files,
      stage from each into one New File, and save.)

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

A user note lives in a child `Notes` node (`-A SA Notes` string array);
`_note()` reads it. In the GUI it is the model's **own Note row after the
Bund section** (not an Input field; `-` if none), and the mixture's own note
is appended as the last row of the Material node (after the last component).

Each model also expands to a **Bund** section (`model_bund()`): the section row
resolves **Yes**/**No** in the Type column from `LocationData.Dike`; expanding
shows Bund Area (`LocationData.DikeArea`, stored m² — the attribute only exists
once a bund is set), Bund Height (the model's `PoolVapnParameters.BundHeight`),
and **Eq. Bund Rad.** — *not stored*: the radius of the circle with the bund's
area, √(area/π), labelled "(derived)". All three show `-` when No. Area honours
the units dropdown (m² / ft²); heights use the large length unit. Bund Area is
deliberately **not bolded** even though it's user-entered (user call, 2026-07-12);
Bund Height keeps the bold/green state styling.

On-disk bund structure, pinned by `Sample_Bund.PSU`'s Bund vs NoBund vessels
(the two `LocationData` blocks differ by exactly one attribute) and
**PHAST-validated** for writing:

| Attribute | Bund | NoBund |
|---|---|---|
| `LocationData` · `IS Dike` | `1` (state 7) | `0` (state 7) |
| `LocationData` · `DS DikeArea` | value (state 7) | **absent** |
| `PoolVapnParameters` · `DS BundHeight` | value (state 7) | `0` (state 6, default) |

So **adding a bund** on save = substitute `Dike` → 1, **insert** `DikeArea`
(state 7), and set `BundHeight` (state 7; the GUI auto-stages 0 when
enabling).

`Mass` and `Volume` are **both stored**, but only one is the user's input (state
`7`, shown **bold**); PHAST computes the other from it (state `1`). `Building`
backs PHAST's Indoor/Outdoor tab despite the name.

**State** normally decodes the stored `PhaseCode`/`PhaseCodes`, but a Vessel whose
material state is **Saturated Liquid** (`Discharge.VesselCode == 2`) reports
**Liquid** regardless — it is a saturated liquid by definition, and PHAST may
leave the stored PhaseCode at `0`/Vapor (pinned by
`Sample_PressureAndTemperatureOptions.PSU`).

A model's **map location** (the Geometry tab's East/North) lives on its
`Geometry` child as single-element `Xcoords`/`Ycoords` arrays (SI metres). It is
not shown in the field views, but a staged Vessel/Source with a location set can
be **right-click → "Clear Location"** (toggles back with "Restore Location"),
which zeroes both coordinates on save — the on-disk shape of a location-less
model (pinned by `Sample_Location.PSU`; **PHAST-validated 2026-07-18**). The
clear also propagates from a study container or the Studies node.

### Parameters (global + study-local)

Read-only by design (user call, 2026-07-18): the goal is **awareness of
default vs. modified vs. local**, plus transfer — no editing.

- On disk, the global set is the root `ParameterSet` "Parameters" with 14
  `*RefData` **category** nodes ("General Parameters", "Flammable
  Parameters", …); each parameter is one scalar attr on its category, using
  the standard state codes: **7 = user-modified**, **6 = left at PHAST
  default**. A state-6 stored value is a **placeholder (0), not the real
  default** — PHAST substitutes its own at load — so the GUI shows the word
  **"default"** (green), never the stored 0. Modified parameters show their
  raw SI value in **bold**. (`RunState`/`ChildIndex`/`Expanded` are
  bookkeeping, hidden; `Expanded` is the PHAST GUI's remembered
  tree-expansion state, at state 7 even in untouched files.)
- **Display**: the top-level row is labelled **Global Parameters** (the file
  calls it just "Parameters") to distinguish it from the studies' Local
  Parameters. It shows "n modified" / "default" in the Type column and,
  since the defaulted list isn't valuable (user call), **expands only when
  something is modified — and then shows only the modified categories and
  fields** (camel-case attr names split for reading: `MaxReleaseDuration` →
  "Max Release Duration"). A study's **Local Parameters** node appears
  (first, before its models) **only when the study carries local
  overrides** — a category node under the local set is a local override;
  the empty default set stays hidden, and the row expands only when a local
  value is actually modified.
- **Local weathers** (pinned by `Sample_LocalWeathers.PSU`, 2026-07-18): a
  per-study weather is a **Weather node parented directly to the Project**
  — no folder wrapper. A study carrying local weathers shows them after
  Local Parameters (before its models), each expanding to the same curated
  fields as Global Weathers; they travel inside their Project subtree on
  both writer paths, and `study_models` excludes them. They **function
  like Local Parameters throughout**: right-click/drag a weather (global
  or local) with a study targeted → it stages as that study's **local
  weather** (grafted as a direct Project child on save,
  `write_psu(local_weathers=)`, replacing a same-named local weather the
  study already carried); with no target it stages as a Global Weather —
  including copying a *local* weather out to the global folder (the writer
  re-anchors it; a template-sourced local weather staged globally grafts
  rather than keeping its block, which would dangle under its excluded
  source Project). **Strips** are per-weather: replacing a same-named
  local weather strips that case's wrappers from the study's models, and a
  model whose source study had local weathers **missing at its
  destination** loses those weathers' wrappers (their pointers can't
  resolve); merely *adding* a weather strips nothing. The global
  outline/writer scope to the **root-parented** WeatherFolder only.
  **PHAST-validated 2026-07-18.** Display (user call): every tree groups a
  study's weather cases under a **Local Weathers** node (like Local
  Parameters), weathers A-Z inside; a study's fixed child order is **Local
  Weathers, Local Parameters, then models A-Z**. Item counts throughout
  the app read **[n]** (square brackets — parentheses read as PHAST
  naming conventions).
- **Transfer** (2026-07-18, **PHAST-validated** at both the whole-set and
  single-param level): under Global Parameters or a study's Local
  Parameters, the **whole set, a category (e.g. General Parameters), or an
  individual modified parameter** can be right-clicked/dragged to the new
  file. **Every copy folds into the new file's own tree structure** (user
  call): a whole-set copy stages its modified categories directly — no
  nested set row — and staging is **per category**, each category row
  expanding to exactly the staged field rows; copying more params from the
  same category merges into its row, and copying the whole category
  upgrades it. On save they apply as **value edits (state 7) on the
  class-matched category** of the template's global set. Modified values
  only (defaults are placeholders and never transfer individually).
  (`write_psu(params=)` — swapping in a whole foreign root set verbatim —
  remains as writer API, PHAST-validated, but the GUI now always stages
  folded category items instead.) **Study-local parameters travel with
  their study automatically** (the Project subtree carries its Local
  Parameters on both the kept and graft paths). Pinned by
  `Sample_EmptyStudy` / `…GlobalParamChange` / `…AddLocalParam`.
- **Remove at any level**: in the New File column, right-click **Remove**
  works on the Global Parameters group row and a study's Local Parameters
  row (removes everything staged under it), a staged category row, or an
  **individual staged field row** (un-stages just that attr; the last one
  removes its category item).
- **Per-study local targeting** (2026-07-18): a parameter category or
  individual modified parameter can be staged **into a specific study** —
  drag it onto the study container, or right-click copy while that study is
  **highlighted in the New File column** (same targeting as Vessel/Source
  copies; with no study selected it goes to Global Parameters). The item
  shows under the container's own **Local Parameters** row (mirroring the
  source tree) and, on save, the category is **grafted under that study's
  Local Parameters set** (`write_psu(local_params=)`) — replacing a
  same-class category the study already carried, on the kept and graft
  study paths alike. The same parameter can be staged into **several
  studies**; staged local categories can also be drag-moved between
  containers. A single-param subset reverts the category's other modified
  attrs to left-at-default (state 6 + the 0 placeholder — the
  `Sample_EmptyStudyAddLocalParam` shape, `psu.DEFAULT`). The whole
  *global* set always stays a global transfer. **PHAST-validated
  2026-07-18** — a combined save (vessel in two studies, a local category
  targeted at one, plus a foreign global set) opened with the study-local
  parameter and the modified global value both correct.
- **Result stripping on parameter change** (user rule; local-parameter
  part refined 2026-07-19): a **global** parameter change invalidates every
  staged model's results, removed for **all** weather cases — a foreign
  whole set or any foreign category/param item destined for the global set
  strips every staged model. For **local** parameters, a model keeps its
  results exactly when the destination study's **effective** local content
  equals its source study's: effective = the container donor study's
  categories **overlaid with the categories staged into that container**
  (a staged category replaces the same-class donor one; an attr subset
  reverts the category's other modified attrs — the writer's own
  semantics). Same study → same locals → kept; a mismatch full-strips; and
  **hand-assembling the source study's locals at the destination counts**
  — e.g. copying a vessel from a study with a local override into New
  Study strips, until that study's local category is staged **into the
  container** (targeted at it — a copy to the global Parameters group
  doesn't change study locals), which restores the match and keeps the
  results.
- **Same-named study merge keeps local scaffolding** (bug fixed 2026-07-18):
  merging a copied study into an existing same-named container now
  **upgrades the container's donor** to the study that carries Local
  Parameters/local weathers (was silently dropping them when the first-
  copied study had none); if both sides carry local scaffolding the first
  is kept and a dialog says so.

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
| Release Rate | `AvgMassFlows` | `ReleaseRates[k]` |
| Discharge Velocity | `AvgFinalVelocities` | `Velocities[k]` |
| Liquid Fraction | `AvgLiquidFractions` | `LiquidFractions[k]` |
| Duration of Discharge | `AvgReleaseDurations` | `Durations[k]` |

**Source discharge segments.** A Source's `Dispersion` arrays are
index-aligned, **one element per discharge segment** — usually one or two,
uncapped (ground truth: big-file Source `010-009\PCA` under `1-Horizontal
Impingement` has `ReleaseRates` [44.66, 20.0]; `Temperatures`, `PhaseCodes`,
`Velocities`, `Durations`, `LiquidFractions` etc. are all n=2 there). In the
GUI a Source's **Discharge** node shows the segment count in the Type column
and expands to one **Segment k** row per segment (`source_segments()`), each
expanding — in PHAST's own segment-table order — to **State**
(`PhaseCodes[k]`), **Release Rate**, **Discharge Velocity**, **Temperature**
(`Temperatures[k]` — PHAST's "Final Temperature", shown as just
"Temperature"), **Liquid Fraction**, and **Duration of Discharge**; a
Vessel's Discharge stays flat (it only stores averages). Cross-file compare lists a Source's
discharge rows per-segment (`Discharge · Segment k · …`). The Input
section's Temperature/State **mirror segment 1** (shown when
present/available, `-` otherwise) and are not directly editable on a Source
— **all six segment fields are editable per segment** in the New File column
(edit keys `Segment N · <field>`; the writer substitutes the single array
element, `write_psu` edits value form `{attr: {element: value}}`;
**PHAST-validated 2026-07-11**), and a
segment-1 edit shows through on the Input mirror. `model_discharge()`
likewise = segment 1 of the four discharge fields. Segments survive the
writer verbatim/structurally — asserted by the self-check (graft of the
two-segment source into `Sample_EmptyStudy`, incl. a segment-2-only edit).

Enum decodings (unknown codes shown as `code <n>`):

- **EventCode** (Type): `0` Catastrophic Rupture, `1` Line Rupture, `4` Leak,
  `5` Fixed Duration, `7` Long Pipeline
- **PhaseCode/PhaseCodes** (State): `0` Vapor, `1` Liquid, `2` 2-Phase
- **VesselCode** (Discharge, the material-state selection): `0` Atmospheric
  pressure (P shows "Ambient"), `2` Saturated Liquid (P or T computed —
  the "(saturated)" one; State reports **Liquid** regardless of the stored
  PhaseCode) — from `Sample_PressureAndTemperatureOptions.PSU`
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
(= the origin vessel's release pressure); a manual source has neither.

A vessel-generated Source is a **one-time copy (a static snapshot), not a link**
— verified against `Sample_LinkedSource.PSU` vs `Sample_Source.PSU` down to the
string level:

- **No `PS` pointer** from anywhere in the Source's subtree targets a Vessel node
  (checked in both the linked and manual samples).
- **No shared vessel-identity GUID.** The only string identifier common to the
  Vessel and the Source is the *material* GUID (`StreamGuid` / `Dispersion
  .GuidToTrack`), and only because both use the same material — the Vessel itself
  carries no `guidHandle` for a Source to reference. `MaterialToTrack` is an
  internal material-database index (differs across unrelated files), not a link.
- The whole distinction lives in the Source's own `Dispersion`: `UseBurstPressure`
  `1` vs `0`, and `BurstPressure` / `ReleasePressure` **present** (linked) vs
  **absent** (manual).
- It is provably a captured value, not a live one: the snapshot `BurstPressure`
  (`8.963184375e5`) is *close to but not identical* to the origin vessel's
  `Discharge.Pressure` (`8.963184360e5`) — a live reference would read the exact
  same number.

So you can tell **that** a Source came from a vessel, but not **which** one, and
editing the origin vessel later does not update the Source.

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
| `Sample_LinkedSource` / `Sample_Source` | vessel-generated vs manual source — and the proof that a vessel-generated source is a one-time snapshot, not a link (no PS pointer, no shared vessel GUID; see "Vessel-generated vs manual Source") |
| `Sample_PressureAndTemperatureOptions` | Saturated Liquid (P/T) + Ambient Pressure |
| `Sample_MoleMassBasis` | a mole- and a mass-based mixture (no basis flag on disk) |
| `Sample_Notes` | note on a Vessel/Source and on a mixture |
| `Sample_PasquillStability` | PasqIndex → A..G (with half-classes) + weather note |
| `Sample_Bund` | bund = `LocationData.Dike`; area `LocationData.DikeArea` (only present once set); height model's `PoolVapnParameters.BundHeight` (vessels 'Bund' 123 m²/0.5 m vs 'NoBund') |
| `Sample_Location` | a model's map position = `Geometry.Xcoords`/`Ycoords` (East/North, single-element arrays; vessel 'VesselLocation' 150/250 ft vs 'VesselNoLocation' 0/0). Clearing a location zeroes both (arrays stay) |
| `Sample_EmptyStudyGlobalParamChange` | a global parameter change = the attr flips state 6→7 on its `*RefData` category node (`GeneralRefData.MaxReleaseDuration` → 600 s). State-6 stored values are **placeholders (0), not the real defaults** |
| `Sample_EmptyStudyAddLocalParam` | adding a study-local parameter = a copy of the category node inserted under the study's `Local Parameters` set (`FlammableMassRefData` with `LFLFracToFinish` 0.4 at state 7, everything else state 6). Empty `Local Parameters` = no local overrides |
| `Eli Lilly Peptide Exp R3` (not a `Sample_*`, no asserts) | a real 10 MB workspace with results kept: 43 Vessels, 8 with saved results, 98 `Success` wrappers. The file behind the **Results browser**; pins where the **Commentary** text lives (`DispersionResults.Comments`, `SA`, state 0) vs the wrapper run log (`Success.Info`) |
| `Sample_LocalWeathers` | a study-local weather = a `Weather` node parented **directly to the Project** (no folder wrapper); two studies with 'New Weather' / 'New Weather 2', global folder unaffected |
| `Sample_PressureAndTemperatureOptions` | also pins `Discharge.VesselCode`: `0` = Atmospheric (Ambient), `2` = Saturated Liquid (State reports Liquid regardless of the stored PhaseCode) |
| `Sample_EmptyStudy` | a fresh PHAST file: empty study = `Project` + `Local Parameters` only; **zero** streamTypes/registry components (a material-less file is legitimate); 3 default weathers. Writer self-check grafts a full study + materials into it cross-file |
| `Sample_EmptyStudyNoWeather` | a PHAST-saved file with an **empty `WeatherFolder`** — a zero-weather file is legitimate, matching the writer's output when no weathers are staged |
| `Sample_SavedResults` | one vessel, run + saved: 8 `Success` wrappers (one per calc × weather) holding every `*Results` node |
| `Sample_NoSavedResults` | the same file, one change (Temperature), saved **without re-running**: zero wrappers — PHAST deletes results on change (RunState unchanged — not the signal); also shows PHAST renumbering node ids and refreshing the stream's state-1 cache on save |
| `Sample_NullVesselSource` | a freshly created, never-run Vessel + user-defined Source — pins PHAST's null/stale idiom: unset scalars **absent** (vessel P/T/VolumeInventory), `-9.95e+36` sentinel at state 1 in unpopulated DS values, placeholder phase codes at state 1 (every real model stores them at 7). Wired to the self-check; the GUI shows Input-side staleness as **"Unknown"**, Discharge-tree staleness as **"-"** (see "Edit staling rules") |

Molecular weights come from `phast/mw_table.json`, a snapshot of the PHAST
material database export `matls.xpu` (git-ignored). The self-check also asserts
the six ground-truth mixtures above and the `009-017` "sums to 78%" flag.

### Edit staling rules (which edits invalidate what)

Editing a model's independent input invalidates the values PHAST derived
from it. PHAST's own behavior is to **delete** what an input change makes
stale (results outright, dependent caches recomputed on load) — our writer
mimics it, scoped to exactly what each edit touches (user decisions
2026-07-11, all paths PHAST-validated — Mass/Volume on 2026-07-18). Two
coupled effects:
**dependent-value staling** (a stored value is marked null so it can't be
read as real) and **result stripping** (saved-result wrappers dropped).

The full ruleset for a **Vessel** edit:

| Edited field | Saved results | Dependent values marked stale | Discharge tree |
|---|---|---|---|
| **Pressure** or **Temperature** | **all** stripped | **State** → Unknown; the **computed** one of Mass/Volume (whichever isn't the user-entered basis) → Unknown | all rows → `-` (its result holder is stripped) |
| **Leak Size** | **all** stripped | none | all rows → `-` (holder stripped) |
| **Mass** or **Volume** | **non-discharge only** (discharge results kept) | the **other** of Mass/Volume → Unknown (the edited one becomes the user-entered basis, bold) | **Duration of Discharge** → `-`; the other discharge rows keep their values |
| **Height**, **Direction**, **Bund Area/Height** (incl. adding a bund) | **non-discharge only** | none | unchanged (discharge results kept) |
| **Note**, **rename** | none | none | unchanged |
| explicit **Remove Results** (model/study) | **all** stripped | none | all rows → `-` |

For a **Source**, any non-Note edit (segment fields, bund) strips **all**
results — its `Dispersion` segment arrays *are* the input data, so nothing
is a derived dependent (they're kept as edited). A value-edited **staged
weather** strips, from every staged model, only the wrappers computed under
**that weather case** (per-weather strip; same as its explicit "Remove
Results"). "Non-discharge only" uses the `NON_DISCHARGE` strip spec — every
wrapper except the ones carrying a `DischargeResults` payload
(`is_discharge_wrapper()`), because the discharge calculation depends only
on Pressure/Temperature/inventory/Leak Size.

**On-disk staling idiom** (pinned by `Sample_NullVesselSource`, a freshly
created never-run model): a stale **DS** scalar is written state `1` with
PHAST's null sentinel `-9.95e+36`; a stale **DA** array (e.g. the discharge
`AvgReleaseDurations` after a Mass/Volume edit) is state `1` with every
element the sentinel; a stale **phase** enum keeps its integer value but at
state `1` (the null sample's placeholder shape — every real model stores
phase codes at state 7). `write_psu` applies these via the `psu.STALE`
sentinel passed in `edits`; `_apply_edits` handles the scalar, array, and
kept-value-at-state-1 forms.

**Display convention** (user call): **Input-side** staleness reads
**"Unknown"** (State, a staled Mass/Volume, any sentinel/state-1 value in
the Input view); **Discharge-tree** staleness reads **"-"**, like an absent
value. Both the parser (`_fmt_field` / `model_inputs`) and the staged tree
apply this, so a file saved here and reopened here never shows a stale
number as real.

**Live preview before save.** The GUI stages all of the above in
`save_new`, but the staged New File tree (and the CSV export) also
**preview** it immediately via `NewFileColumn._staled` + `_overlay`: the
moment you edit Pressure on a staged Vessel with results, its Discharge rows
blank to "-" and State/computed-Mass-or-Volume read "Unknown"; reverting the
edit restores them. `_staled` is the single source of truth for which
labels an edit invalidates, mirroring `save_new`'s writer-side staling.

### Saved results (Success/NoResult wrappers)

A model's saved results live **only** under wrapper children of the
Vessel/Source with class **`Success`** (calc produced results) or
**`NoResult`** (calc ran, nothing to report) — verified across all 537
big-file models; nothing result-like exists anywhere else in a file. One
wrapper per **calculation × weather**, named `"<Calculation> <Weather>
Results"` (Pipe/Orifice = discharge, Dispersion (+ pool vaporization),
Safeti Dispersion (+ flammable-cloud history), Jet Fire, Early/Late Pool
Fire, Linked Radiation, Late Explosion, Flash Fire, Concentration-Distance,
Toxic); payload classes all end in `*Results`. Each wrapper carries real PS
pointers to the **Weather**, **ParameterSet** and **MaterialSet** it was
computed under, plus `Info`/`Warnings` text, and its **name embeds the
weather name** (`"Jet Fire Summer Day Results"`). `result_wrappers(ws, model)`
lists them; `wrapper_weather(ws, wrapper)` returns its weather name.

**Where the text lives** (2026-07-25, from `Eli Lilly Peptide Exp R3.PSU`):
PHAST's **Commentary** tab is `DispersionResults` · **`Comments`** — an `SA`
array, one line per commentary entry (30–80 lines: "Unified Dispersion Model
in use.", rainout distances, segment durations), at state `0`. Only
`DispersionResults` nodes carry it. Don't confuse it with the wrapper's own
`Info` (`Success` · `SA Info`), which is the one-line run log ("Running model
Pipe/Orifice…") present on every wrapper. Both are visible — and copyable —
through the **Results browser** (the per-column "Results" checkbox, above).

**Renaming a weather carries through to its results.** The wrapper's
`Weather` PS pointer already follows a renamed weather node automatically,
but the embedded name would go stale — so `write_psu` rewrites every affected
wrapper's name (`"Jet Fire <old> Results"` → `"Jet Fire <new> Results"`) for
wrappers whose `Weather` points at the renamed weather, across all staged
models. Verified on both the kept-verbatim and graft paths, and
**PHAST-validated 2026-07-11**: a copied study with results and its weathers,
one weather renamed, saved and opened in PHAST with the results viewable
under the renamed case.

**Staleness (pinned by `Sample_SavedResults` vs `Sample_NoSavedResults`
— the same file run+saved, then one change saved without re-running):
PHAST deletes the wrappers outright when an input changes.** It never
writes stale results, and `RunState` is NOT the signal (identical on the
model in both files) — wrapper presence is. The only other diff: internal
state-1 caches (the material `stream`'s pressure/temperature) were
recomputed.

The writer mimics this: `write_psu(strip_results=…)` leaves flagged models'
wrapper subtrees behind (kept-verbatim and graft paths both). `strip_results`
is either an iterable of `(id(ws), model_id)` keys (drop **all** of that
model's wrappers) or a dict `{key: spec}` where `spec` is `True` or a set
holding **weather names** (drop only wrappers computed under those weathers,
matched via each wrapper's `Weather` PS pointer — `wrapper_weather()`)
and/or **`NON_DISCHARGE`** (drop every wrapper *except* the discharge ones —
identified by a `DischargeResults` payload, `is_discharge_wrapper()`). On
Save…, the GUI applies the scoped rules (user decision 2026-07-11): a
Vessel's **P/T/Leak Size** edit full-strips (the discharge calc itself is
invalid); a **Height/Direction/Bund**-only edit strips `NON_DISCHARGE`
(discharge results stay valid); a Source full-strips on any non-Note edit;
a **value-edited staged weather** per-weather-strips just that case across
every model — exactly like the weather's explicit **"Remove Results"**; an
explicitly flagged model ("Remove Results") full-strips. Notes and renames
never strip. The save dialog reports how many models were affected.
Unedited, unflagged models keep their results verbatim — PHAST-validated
previously (transferred models re-ran to matching results).

**Alignment verified against PHAST's own output (2026-07-11):** editing the
`Sample_SavedResults` vessel's Temperature in our GUI and saving
(`SaveStripCheck.PSU`) produced a file structurally identical to PHAST's own
modify-and-save (`Sample_NoSavedResults`) — same 279 nodes, zero node-set
differences, three benign attribute diffs: the (differently) entered
temperature itself, and the material `stream`'s state-1 P/T cache, which
PHAST refreshed and we carry verbatim. That cache gap is demonstrably
harmless: `Sample_SavedResults` itself stored the same out-of-sync cache
(1 atm/293 K vs the vessel's 8.96 bar/299 K) and PHAST ran it to full
results — the cache is recomputed on use. (PHAST also renumbered ~80% of
node ids on its save; we keep source ids — both self-consistent.)

### Material / mixture / weather linkage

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
  The GUI shows each Pure as **Frozen** (red) or **Unfrozen** (green). The
  frozen-vs-unfrozen difference is *exactly* those `DataItem` children and
  nothing else — verified byte-for-byte against the sample pair (Frozen PROPANE
  = 95 DataItems, Unfrozen = 0; the component node's own attributes and the
  whole `streamType` subtree are identical). So **"force to Unfrozen"** on a
  staged Pure (right-click → "Change to Unfrozen"; see the New-File features)
  just drops those DataItems on write — `write_psu(unfreeze={names})` — and the
  chemical falls back to the destination install's database, the exact shape
  of a natively-unfrozen chemical.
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
- **Method differences are conflicts only when the material carries frozen
  data on both sides.** `Method` → `SelectedMethod` is a per-material choice,
  but when both materials are **fully unfrozen** (`_all_unfrozen`) the chemical
  resolves entirely to the destination install's database, so method (and
  property) differences are install/version artifacts → they go to `notes`,
  and the staging dedup (`App._collision`) drops those notes so two unfrozen
  same-composition materials **dedup silently, no duel**. This was prompted by
  the two large MPC files: their unfrozen *Ethanes* were flagged different, but
  the difference is only *which housekeeping nodes each PHAST save recorded* —
  file A stores 95 `Method` nodes / 0 `Property` values, file B stores 83 / 19,
  and **every method the two share has an identical `SelectedMethod`** (zero
  genuine disagreements). So there is **no intended distinction between two
  same-named unfrozen materials** — they are the same chemical; only the save
  metadata differs. Composition and frozen-coefficient differences stay
  conflicts regardless.

### Writer mechanics

- Round-trip proved byte-faithful enough: PHAST re-opens `write_psu` output,
  runs the transferred models, and reproduces their source-file results
  (validated 2026-07-10). Still not automatable — every writer change needs a
  fresh PHAST open-test.
- Node `id`s are global; `write_psu` keeps template-sourced blocks verbatim
  (ids untouched) and grafts cross-file blocks with fresh ids + full `PS`
  remap. GUID/CAS strings are copied as-is. Merging content from several
  files is done by loading them all and staging from each into one New File
  (the writer already handles cross-file grafts, id/PS remap, and
  (class,name) extern matching) — no separate merge path is needed.
- **Pointers that leave a graft resolve by `(class, name)`** through the
  `extern` index, which covers **both** kept template nodes **and** grafted
  nodes (grafted mapped to their new ids; kept wins a name tie). Indexing the
  grafted half matters for result wrappers: a grafted model's `Weather`
  pointer resolves to a staged weather even when that weather came from a
  *different source file* than the model (so it was grafted, not kept). Before
  grafts were indexed, that produced `unresolved pointer to Weather` warnings
  that appeared to depend on **copy order** — because the order flips which
  file becomes the template, and with it whether a staged weather is kept
  (indexed) or grafted (was not). Fixed 2026-07-11; regression-tested.
- **Each graft carries its own id map** (`g["map"]`), not one shared per
  source workspace. The same source subtree can be grafted **twice** — two
  donor-less studies (a renamed New Study + an Add-Study container) both
  clone the template's first Project for scaffolding — and a shared map let
  the second clone's new ids overwrite the first's, emitting duplicate node
  ids and orphaning the first study's models (the study opened empty in
  PHAST and vanished on reopen here). Now each graft emits its own ids and
  resolves internal pointers against its own map; the shared per-ws map
  keeps the *first* graft's mapping for cross-graft pointers. Fixed
  2026-07-11; regression-tested (two generated studies each grafting a
  model → distinct Projects, both keep their models).
- **`closure()` gap** (informational only): it follows only `PS` pointers,
  missing the GUID/CAS material graph, so it undercounts what a model needs.
  The GUI's old transfer-set preview built on it was removed for this reason
  (replaced by the status bar's staged summary — the writer's actual input);
  the writer itself is unaffected: staging carries materials and registry
  components explicitly. `closure()` remains in psu.py (self-check demo).
- Saved results (the `Success`/`NoResult` wrapper subtrees — see "Saved
  results") travel with their model and re-run to matching values
  (PHAST-validated); models whose calculation inputs were edited get them
  stripped automatically, mirroring PHAST's own delete-on-change.
- **PHAST reassigns node ids on its own saves** (225 of 279 changed between
  `Sample_SavedResults` and `Sample_NoSavedResults` — same objects, new
  ids); our writer instead keeps template/source ids verbatim. Both are
  self-consistent: ids are internal bookkeeping, the tree is defined by
  Parent/PS pointers.
