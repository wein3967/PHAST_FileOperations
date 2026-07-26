"""GUI smoke check (headless, no mainloop):  python check_gui.py

Covers New File staging (rendered subtrees, study containers, linked-material
auto-copy, multi-source iid namespacing), conflict duels (material + model),
bulk copy, multi-select right-click + drag-and-drop, drop targeting, A-Z
sorting, collapse-state preservation, Pure display rule, Bund section,
CellTip truncation logic, the write_psu save round-trip, staged edits (Edit
targeting, rendered overlay, revert, unit-switch conversion, and the edited
save round-trip incl. a synthesized note), staged renames (models + study
containers, collision/empty rejection, save round-trip), Source discharge
Segment rows (per-segment rendering + editing, Input mirrors segment 1,
Vessels stay flat), bund addition (auto height 0, header flip, gating),
bulk edit (apply + skip reporting), drag-moving staged models between study
containers (conflict block), modified-marker propagation (sections, roots,
containers, revert unmarks), CSV export (edits applied, renames, units),
the model Note row (own row after Bund, editable, exported), F2 rename/edit,
Add Study, Delete=Remove, study-level + robust multi-select bulk with
common-value prefill, stale-result stripping (input edits strip, note edits
don't, an edited weather strips all) plus on-demand Remove Results
(model/study/weather), a weather rename carrying into result-wrapper names,
force-Pure-to-Unfrozen (drops registry DataItems), the unfrozen-both material
collision rule (App._collision — install-artifact method/property diffs don't
duel), right-click copy targeting the selected study, the change log, the
status bar (staged summary, save result), CellTip truncation + the
leave/re-hover reset, Clear/Restore Location (gating, study/Studies-level
propagation, save round-trip, results untouched), Global/Local Parameters
(modified-only display, whole-set fold-in, category/single-param staging
with merge/upgrade, per-study local targeting via selection/drop, save
round-trips, parameter-change result strips, Remove at every level, the
merge-donor upgrade), local weathers (grouped Local Weathers node,
study order, global-vs-targeted copies, save round-trip, added weathers
keep results), the results State column (glyphs + display order,
source-column state, the New File post-save preview via strip_plan, study
aggregation, the half-circle weather hover tip), the effective-locals strip
comparison (hand-assembled local params keep results), Copy with
dependencies / Retrieve Dependencies (missing-deps gating, weather-clash
duel both ways), the Source ▼-from-segment-input rule, and the Copy Study
clone fixes (clear_location flag, local param/weather nesting + attr
subsets), and the Results browser (the per-file checkbox: bottom placement,
wrapper rows, raw attrs with resolved PS pointers + state codes, payload
expansion, unchecking — plus "Copy Values" at attribute / node / wrapper /
whole-node level and its clipboard round-trip). Dialogs are monkeypatched; needs
the examples/Sample_*.PSU fixtures. (The extern-indexes-grafts weather-pointer
fix is regression-tested in phast/psu.py's self-check.)"""
import sys, os
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
import gui
from phast import psu

gui.messagebox.showinfo = lambda *a, **k: None   # no blocking dialogs

app = gui.App(["examples/Sample_MoleMassBasis.PSU",
               "examples/Sample_PasquillStability.PSU"])
# any modal duel defaults to "Keep staged" unless a section installs its own fake
def default_sc(title, labels, per_file, pick=None):
    return 0 if pick else None
app._show_compare = default_sc
colA, colB = app.columns
nc_expand = lambda iid: (app.newcol.tree.focus(iid), app.newcol._expand(None))

# --- copy a mixture view from file A -> staged under Mixtures, expandable ---
def expand_all_views(col):
    done = set()
    for _ in range(2):
        for iid, v in list(col.views.items()):
            if v.children is not None and iid not in done:
                done.add(iid)
                for cv in v.children:
                    col._insert_view(iid, cv)
expand_all_views(colA)

mix_iid, mix_v = next((i, v) for i, v in colA.views.items() if v.kind == "mixture")
app.copy_to_new(colA, mix_iid)
nc = app.newcol
mixes = nc.tree.get_children("Mixtures")
assert len(mixes) == 1 and nc.tree.set(mixes[0], "src").endswith(".PSU")
assert any(s["group"] == "Mixtures" and s["ids"] for s in nc.staged)
nc_expand(mixes[0])   # composition rows render from the source ws
rows = nc.tree.get_children(mixes[0])
assert rows and nc.tree.item(rows[-1], "text") == "Note", \
    [nc.tree.item(r, "text") for r in rows]
# duplicate rejected silently (count unchanged)
n_before = len(nc.staged)
app.copy_to_new(colA, mix_iid)
assert len(nc.staged) == n_before

# --- copy a model -> generated New Study + its material staged ---
ws = colA.ws
models = ws.by_class("Vessel") + ws.by_class("Source")
assert models, "sample has no models"
m = models[0]
app.copy_to_new(colA, str(m.id))
assert nc.tree.exists("newstudy")
kids = nc.tree.get_children("newstudy")
assert len(kids) == 1 and nc.tree.item(kids[0], "text") == m.name
st = psu.material_of(ws, m)
if st is not None:   # linked material auto-staged
    grp = "Pures" if psu.is_pure(st) else "Mixtures"
    labs = [nc.tree.item(c, "text").split(" [")[0] for c in nc.tree.get_children(grp)]
    assert st.name in labs, (st.name, labs)
# model renders like the source: Input/Discharge sections, fields inside
nc_expand(kids[0])
secs = nc.tree.get_children(kids[0])
assert [nc.tree.item(s, "text") for s in secs] == \
    ["Input", "Discharge", "Bund", "Note"], secs   # Note = own row after Bund
nc_expand(secs[0])
flds = [nc.tree.item(f, "text") for f in nc.tree.get_children(secs[0])]
assert "Type" in flds and any(f.startswith("Material") for f in flds), flds
assert "Note" not in flds, "the note is no longer an Input field"

# --- copy a weather from file B (second source ws in the same tree) ---
wnode = colB.ws.by_class("Weather")[0]
# find its iid: expand Global Weathers in colB
gw = next(i for i, v in colB.views.items() if v.kind == "weather")
colB.tree.focus(gw); colB._expand(None)
w_iid = next(i for i in colB.tree.get_children(gw) if i.isdigit())
app.copy_to_new(colB, w_iid)
wrows = nc.tree.get_children("Global Weathers")
assert len(wrows) == 1
nc_expand(wrows[0])   # weather fields render from file B's ws
wf = [nc.tree.item(f, "text") for f in nc.tree.get_children(wrows[0])]
assert "Wind Speed" in wf, wf

# --- remove the model; emptied New Study disappears ---
n = len(nc.staged)
nc.tree.focus(kids[0]); nc._remove()
assert len(nc.staged) == n - 1 and not nc.tree.exists("newstudy")

# --- a Pure shows only a Note (or nothing), never its raw subtree ---
app.load("examples/Sample_Frozen.PSU")
colC = app.columns[-1]
expand_all_views(colC)
pures = [(i, v) for i, v in colC.views.items() if v.kind == "pure"]
assert pures, "Sample_Frozen has no pures"
for iid, v in pures:
    colC.tree.focus(iid); colC._expand(None)
    kids = colC.tree.get_children(iid)
    assert all(colC.tree.item(k, "text") == "Note" for k in kids), \
        [colC.tree.item(k, "text") for k in kids]
# same rule in the staged column
app.copy_to_new(colC, pures[0][0])
p_st = nc.tree.get_children("Pures")[-1]
nc_expand(p_st)
assert all(nc.tree.item(k, "text") == "Note" for k in nc.tree.get_children(p_st))

# --- equality engine: same-named material with modified content -> modal duel ---
mat_duels = []
def fake_mat_sc(title, labels, per_file, pick=None):
    if pick:
        mat_duels.append((title, labels, per_file, pick))
        return fake_mat_sc.choice
    return None
fake_mat_sc.choice = 0
app._show_compare = fake_mat_sc
app.close_new(nc)   # fresh staging column so PROPANE's first copy is colC's
def propane_of(col):
    return next(i for i, v in col.views.items()
                if v.kind == "pure" and v.label == "PROPANE")
app.copy_to_new(colC, propane_of(colC))   # Sample_Frozen (0.464, frozen)
nc = app.newcol
assert len(nc.staged) == 1 and not mat_duels
app.load("examples/Sample_FrozenModified.PSU")
colD = app.columns[-1]
expand_all_views(colD)
app.copy_to_new(colD, propane_of(colD))   # modified (0.6) -> duel; keep staged
assert len(mat_duels) == 1 and mat_duels[0][3] == ("Keep staged", "Use new")
assert nc.find_staged("Pures", "PROPANE")["ws"] is colC.ws, "keep must not replace"
# the duel rows carry the per-side correlation values
(ha, ca), (hb, cb) = mat_duels[0][2]
lab = "PROPANE · laminarBurningVelocity"
assert ha.startswith("Staged") and "0.464" in ca[lab] and "0.6" in cb[lab], (ca.get(lab), cb.get(lab))
assert lab in mat_duels[0][1]   # ordered labels include the diff row
# identical content (a second parse of the same file) -> silent dedup, no duel
app.load("examples/Sample_Frozen.PSU")
colE = app.columns[-1]
expand_all_views(colE)
app.copy_to_new(colE, propane_of(colE))
assert len(nc.staged) == 1 and len(mat_duels) == 1
# duel again, "Use new" -> replaced
fake_mat_sc.choice = 1
app.copy_to_new(colD, propane_of(colD))
assert nc.find_staged("Pures", "PROPANE")["ws"] is colD.ws, "use-new must replace"
assert len(nc.staged) == 1

# --- model name clash -> modal duel via the compare window ---
duels = []
def fake_show_compare(title, labels, per_file, pick=None):
    if pick:
        duels.append((title, labels, per_file, pick))
        return fake_show_compare.choice
    return None
app._show_compare = fake_show_compare
app.close_new(app.newcol)   # fresh staging column

m = (colA.ws.by_class("Vessel") + colA.ws.by_class("Source"))[0]
app.copy_to_new(colA, str(m.id))
nc = app.newcol
assert len(nc.tree.get_children("newstudy")) == 1

# same node again -> plain dup info, no duel
app.copy_to_new(colA, str(m.id))
assert not duels

# same-named model from a second parse of the SAME file -> deep-equal ->
# silent dedup, NO duel (deep Model equality, 2026-07-19)
app.load("examples/Sample_MoleMassBasis.PSU")
colF = app.columns[-1]
m2 = next(n for n in colF.ws.by_class("Vessel") + colF.ws.by_class("Source")
          if n.name == m.name)
app.copy_to_new(colF, str(m2.id))
assert not duels, "identical content must dedup without a duel"
assert nc.find_staged("newstudy", m.name)["ws"] is colA.ws, \
    "dedup must keep the staged item"
assert len(nc.tree.get_children("newstudy")) == 1

# genuinely different same-named model (Sample_SavedResults vs
# SaveStripCheck: one Temperature apart, wrappers present vs stripped) ->
# duel carrying the deep-diff rows; "Keep staged"
fake_show_compare.choice = 0   # any linked-material clash: keep staged
app.load("examples/Sample_SavedResults.PSU")
colFa = app.columns[-1]
va = colFa.ws.by_class("Vessel")[0]
app.copy_to_new(colFa, str(va.id))     # no model clash: lands beside m
base = len(duels)                      # material duels may have fired
app.load("examples/SaveStripCheck.PSU")
colFb = app.columns[-1]
vb = next(n for n in colFb.ws.by_class("Vessel") if n.name == va.name)
app.copy_to_new(colFb, str(vb.id))
duel = duels[base]                     # the model duel fires before material staging
assert len(duels) == base + 1 and duel[3] == ("Keep staged", "Use new")
assert nc.find_staged("newstudy", va.name)["ws"] is colFa.ws, \
    "keep-staged must not replace"
# duel rows carry both columns' cells PLUS the deep-signature diffs
(h1, c1), (h2, c2) = duel[2]
assert h1.startswith("Staged") and h2.startswith("New") and c1 and c2
assert "Discharge · Temperature" in c1 and "Saved results" in c1, list(c1)
assert c1["Discharge · Temperature"] != c2["Discharge · Temperature"]
assert "Discharge · Temperature" in duel[1]   # ordered labels include it

# duel again; "Use new" -> replaced, renders, material still staged
fake_show_compare.choice = 1
app.copy_to_new(colFb, str(vb.id))
assert nc.find_staged("newstudy", va.name)["ws"] is colFb.ws, "use-new must replace"
assert len(nc.tree.get_children("newstudy")) == 2   # m + the replaced 000-000
row = nc.find_staged("newstudy", va.name)["iid"]
nc_expand(row)
assert [nc.tree.item(s, "text") for s in nc.tree.get_children(row)] == \
    ["Input", "Discharge", "Bund", "Note"]

# --- Bund section: Yes/No in Type column, three field rows ---
app.load("examples/Sample_Bund.PSU")
colG = app.columns[-1]
for vname, want in (("NoBund", "No"), ("Bund", "Yes")):   # reverse alpha order
    v = next(n for n in colG.ws.by_class("Vessel") if n.name == vname)
    fake_show_compare.choice = 1   # replace any prior same-name staging
    app.copy_to_new(colG, str(v.id))
    srow = nc.find_staged("newstudy", vname)["iid"]
    nc_expand(srow)
    bd = nc.tree.get_children(srow)[2]
    assert nc.tree.item(bd, "text") == "Bund"
    assert nc.tree.set(bd, "cls") == want, (vname, nc.tree.set(bd, "cls"))
    nc_expand(bd)
    rows = {nc.tree.item(r, "text"): nc.tree.set(r, "cls")
            for r in nc.tree.get_children(bd)}
    if want == "Yes":
        assert rows["Bund Area"] == "123 m²" and rows["Bund Height"] == "0.5 m", rows
        assert rows["Eq. Bund Rad."].endswith("(derived)"), rows
    else:
        assert set(rows.values()) == {"-"}, rows
# staged rows stay A-Z despite reverse-order copies
def assert_sorted(group):
    labs = [nc.tree.item(i, "text").lower() for i in nc.tree.get_children(group)]
    assert labs == sorted(labs), (group, labs)
for g in ("newstudy", "Studies", "Pures", "Mixtures"):
    assert_sorted(g)


# --- bulk copy: whole Materials group and Global Weathers folder ---
app.close_new(app.newcol)
mat_iid = next(i for i, v in colA.views.items()
               if v.kind == "group" and v.label == "Materials")
assert colA.copy_key(mat_iid), "Materials group must be copyable"
app.copy_to_new(colA, mat_iid)
nc = app.newcol
mv = colA.views[mat_iid]
n_pure = len(mv.children[0].children)
n_mix = len(mv.children[1].children)
assert len(nc.tree.get_children("Pures")) == n_pure, (n_pure,)
assert len(nc.tree.get_children("Mixtures")) == n_mix, (n_mix,)
gw_iid = next(i for i, v in colB.views.items() if v.kind == "weather")
assert colB.copy_key(gw_iid), "Global Weathers folder must be copyable"
app.copy_to_new(colB, gw_iid)
n_weather = sum(1 for c in colB.ws.child_ids(colB.views[gw_iid].real_id)
                if colB.ws.nodes[c].cls == "Weather")
assert n_weather and len(nc.tree.get_children("Global Weathers")) == n_weather
# bulk copy again from a reparse: identical content -> silent dedup, no growth
app.load("examples/Sample_MoleMassBasis.PSU")
colH = app.columns[-1]
mat2 = next(i for i, v in colH.views.items()
            if v.kind == "group" and v.label == "Materials")
app.copy_to_new(colH, mat2)
assert len(nc.tree.get_children("Pures")) == n_pure
assert len(nc.tree.get_children("Mixtures")) == n_mix
assert_sorted("Pures"); assert_sorted("Mixtures")

# --- drag-and-drop copy onto the New File column ---
app.close_new(app.newcol); app.new_file()
nc = app.newcol
# collapse/expand status: groups start collapsed; user toggles survive a copy;
# staged rows are inserted closed
assert not int(nc.tree.item("Materials", "open") or 0)
nc.tree.item("Mixtures", open=True)   # user opens one group
dc = gui.DragCopy(colA, app)
class Ev: x_root = y_root = 0
mix2 = next(i for i, v in colA.views.items() if v.kind == "mixture")
colA.tree.selection_set(mix2)
# below threshold: no ghost
dc.press = (100, 100, mix2)
ev = Ev(); ev.x_root, ev.y_root = 102, 102
assert dc._motion(ev) is None and dc.ghost is None
# beyond threshold: ghost armed with the copyable selection
ev.x_root, ev.y_root = 120, 120
assert dc._motion(ev) == "break" and dc.ghost is not None and dc.ids == (mix2,)
# release over the New File column -> staged (mixture + linked pures)
dc._on_newcol = lambda e: True
dc._release(ev)
assert dc.ghost is None and nc.find_staged("Mixtures", colA.views[mix2].label)
assert int(nc.tree.item("Mixtures", "open")), "user-opened group must stay open"
assert not int(nc.tree.item("Materials", "open") or 0), "closed group must stay closed"
s_iid = nc.find_staged("Mixtures", colA.views[mix2].label)["iid"]
assert not int(nc.tree.item(s_iid, "open") or 0), "new rows insert collapsed"
n_after_drop = len(nc.staged)
# drag of a non-copyable row never arms
dc.press = (100, 100, colA.tree.get_children(mix2)[0] if colA.tree.get_children(mix2) else mix2)
grp = next(i for i, v in colA.views.items() if v.kind == "group" and v.label == "Studies")
dc.press = (100, 100, grp)
dc._motion(ev)
assert dc.ghost is None and dc.press is None
# release NOT over the New File column -> nothing staged
dc.press = (100, 100, mix2)
ev.x_root, ev.y_root = 140, 140
dc._motion(ev)
dc._on_newcol = lambda e: False
dc._release(ev)
assert len(nc.staged) == n_after_drop

# --- multi-select: right-click targets + drag payload carry the selection ---
app.close_new(app.newcol); app.new_file()
nc = app.newcol
pures_ids = [i for i, v in colA.views.items() if v.kind == "pure"]
assert len(pures_ids) >= 2, "need two pures in the sample"
colA.tree.selection_set(pures_ids)
# right-click on one of the selected rows -> all copyable selected rows
tgts = colA.copy_targets(pures_ids[0])
assert set(tgts) == set(pures_ids), (tgts, pures_ids)
for i in tgts:   # what the menu command does
    app.copy_to_new(colA, i)
assert len(nc.tree.get_children("Pures")) == len(pures_ids)
# right-click on a row OUTSIDE the selection -> just that row
mixA = next(i for i, v in colA.views.items() if v.kind == "mixture")
assert colA.copy_targets(mixA) == (mixA,)
# drag: selection snapshotted at press survives ttk's collapse-on-press
app.close_new(nc); app.new_file(); nc = app.newcol
colA.tree.selection_set(pures_ids)
dc2 = gui.DragCopy(colA, app)
dc2.press = (100, 100, pures_ids[0])
dc2.sel0 = tuple(pures_ids)
colA.tree.selection_set(pures_ids[0])   # simulate ttk collapsing the selection
ev3 = Ev(); ev3.x_root, ev3.y_root = 130, 130
dc2._motion(ev3)
assert set(dc2.ids) == set(pures_ids), dc2.ids
assert set(colA.tree.selection()) == set(pures_ids), "selection restored on arm"
dc2._on_newcol = lambda e: True
dc2._release(ev3)
assert len(nc.tree.get_children("Pures")) == len(pures_ids)

# --- study copy -> named container; targeted model drop into it ---
app.close_new(app.newcol); app.new_file()
nc = app.newcol
study_iid = next(i for i, v in colA.views.items() if v.kind == "study")
sv = colA.views[study_iid]
app.copy_to_new(colA, study_iid)
models = psu.study_models(colA.ws, sv.real_id)
cont = next(i for i, c in nc.containers.items() if c["label"] == sv.label)
kids = [nc.tree.item(i, "text").lower() for i in nc.tree.get_children(cont)]
assert len(kids) == len(models) and kids == sorted(kids), kids
app.copy_to_new(colA, study_iid)   # same study again -> merges, no duplicates
assert len(nc.tree.get_children(cont)) == len(models)
# a model dropped ON the named study container lands inside it, not New Study
vb = next(n for n in colG.ws.by_class("Vessel") if n.name == "Bund")
app.copy_to_new(colG, str(vb.id), target=cont)
assert nc.find_staged(cont, "Bund") is not None
assert "newstudy" not in nc.containers
# without a target it falls back to the generated New Study
vn = next(n for n in colG.ws.by_class("Vessel") if n.name == "NoBund")
app.copy_to_new(colG, str(vn.id))
assert nc.find_staged("newstudy", "NoBund") is not None
# removing the container takes its staged models with it
nc.remove_container(cont)
assert nc.find_staged(cont, "Bund") is None and not nc.tree.exists(cont)

# --- CellTip: cell text retrieval + truncation detection ---
tipper = colA.celltip
root_iid = colA.tree.get_children("")[0]
# display #1 = State (empty on a group row), #2 = Type = values[0]
assert tipper.text(root_iid, "#0") == colA.tree.item(root_iid, "text")
assert tipper.text(root_iid, "#2") == str(colA.tree.item(root_iid, "values")[0])
long_iid = colA.tree.insert("", "end", text="X" * 200, values=("Y" * 200,))
colA.tree.column("#0", width=40)
colA.tree.column("cls", width=40)
assert tipper.truncated(long_iid, "#0", tipper.text(long_iid, "#0"))
assert tipper.truncated(long_iid, "#2", tipper.text(long_iid, "#2"))
colA.tree.column("cls", width=3000)
assert not tipper.truncated(long_iid, "#2", tipper.text(long_iid, "#2"))
colA.tree.delete(long_iid)
class _Ev: x = y = x_root = y_root = 5
# narrow column -> hover shows a tip; wide -> hover hides it
colA.tree.column("#0", minwidth=10, width=10)   # under the layout minwidth
tipper._motion(_Ev())
assert tipper.tip is not None, "tip should appear over a truncated cell"
# leaving the tree resets the remembered cell, so re-hovering the SAME
# cell re-shows the tip (was the "inconsistent tooltip" bug: the stale
# cell short-circuited _motion and the tip never came back)
tipper._hide(reset=True)     # what the <Leave>/<ButtonPress> bindings do
assert tipper.tip is None and tipper.cell == (None, None)
tipper._motion(_Ev())
assert tipper.tip is not None, "tip must reappear after leave + re-hover"
colA.tree.column("#0", width=3000)
tipper.cell = (None, None)   # force re-evaluation of the same cell
tipper._motion(_Ev())
assert tipper.tip is None, "tip should hide when the cell fits"
# headings: truncation detection against the heading font
colA.tree.heading("cls", text="A very long column heading indeed")
colA.tree.column("cls", width=30)
assert tipper.truncated("", "#2", "A very long column heading indeed", heading=True)
colA.tree.column("cls", width=3000)
assert not tipper.truncated("", "#2", "A very long column heading indeed", heading=True)
colA.tree.heading("cls", text="Type")

# --- save the New File (write_psu) and reparse it ---
app.close_new(app.newcol); app.new_file()
nc = app.newcol
app.copy_to_new(colA, mix_iid)          # mixture + its pures (file A = template)
app.copy_to_new(colA, str(m.id))        # model -> cloned "New Study"
app.copy_to_new(colB, w_iid)            # weather from file B (cross-file graft)
out_psu = os.path.join(os.environ.get("TEMP", "."), "smoke_out.PSU")
gui.filedialog.asksaveasfilename = lambda **k: out_psu
infos = []
gui.messagebox.showinfo = lambda t, msg, **k: infos.append((t, msg))
app.save_new()
assert infos and "Wrote" in infos[-1][1], infos
assert "Warnings" not in infos[-1][1], infos[-1][1]
w3 = psu.parse(out_psu)
assert all(n.parent in w3.nodes for n in w3.nodes.values()
           if n.parent is not None), "dangling Parent in output"
assert psu.find_material(w3, colA.views[mix_iid].label) is not None
assert wnode.name in [n.name for n in w3.by_class("Weather")]
m3 = psu.find_model(w3, m.name, "New Study")
assert m3 is not None and psu.study_of(w3, m3) == "New Study"
assert [f.value for f in psu.model_inputs(w3, m3)] == \
       [f.value for f in psu.model_inputs(colA.ws, m)]
os.remove(out_psu)

# --- staged edits: Edit targets, rendering overlay, save substitution ---
app.close_new(app.newcol); app.new_file()
nc = app.newcol
vb = next(n for n in colG.ws.by_class("Vessel") if n.name == "Bund")
app.copy_to_new(colG, str(vb.id))          # template-kept path (colG majority)
app.copy_to_new(colB, w_iid)               # weather from file B = graft path
s_bund = nc.find_staged("newstudy", "Bund")
s_wx = nc.staged[-1]
assert s_wx["group"] == "Global Weathers"
srow = s_bund["iid"]
nc_expand(srow)
inn, dgn, bdn, ntn = nc.tree.get_children(srow)
nc_expand(inn); nc_expand(bdn)
def in_rows():
    return {nc.tree.item(r, "text"): r for r in nc.tree.get_children(inn)}
def bd_rows():
    return {nc.tree.item(r, "text"): r for r in nc.tree.get_children(bdn)}
rows = in_rows()
# targets: the requested fields resolve; excluded/derived/absent ones don't
for lab in ("Pressure", "Temperature", "Leak Size", "Height", "Direction",
            "Mass", "Volume"):   # Mass/Volume editable on Vessels (2026-07-11)
    assert nc._edit_target(rows[lab]) is not None, lab
assert "Note" not in rows, "the note is no longer an Input field"
assert nc.tree.item(ntn, "text") == "Note"       # own row after Bund
assert nc._edit_target(ntn) is not None
for lab in ("Type", "State"):
    assert nc._edit_target(rows[lab]) is None, lab
mat_row = next(r for t, r in rows.items() if t.startswith("Material"))
assert nc._edit_target(mat_row) is None, "Material row must not be editable"
b_rows = bd_rows()
assert nc._edit_target(b_rows["Bund Area"]) is not None
assert nc._edit_target(b_rows["Eq. Bund Rad."]) is None, "derived, not editable"
assert nc._edit_target(srow) is None                     # the model row itself
assert nc._edit_target(nc.tree.get_children("Mixtures")[0]) is None \
    if nc.tree.get_children("Mixtures") else True
# weather field rows are editable
wrow = s_wx["iid"]
nc_expand(wrow)
wx_rows = {nc.tree.item(r, "text"): r for r in nc.tree.get_children(wrow)}
for lab in ("Wind Speed", "Relative Humidity", "Pasquill Stability", "Note"):
    assert nc._edit_target(wx_rows[lab]) is not None, lab
# store edits (what the dialog's OK does) and check the rendered overlay
u = nc.units
nc._set_edit(s_bund, "Pressure", psu.edit_to_si("5", "pressure", u))
nc._set_edit(s_bund, "Bund Area", psu.edit_to_si("200", "area", u))
nc._set_edit(s_bund, "Direction",
             psu.edit_to_si("Horizontal Impingement", "direction", u))
nc._set_edit(s_bund, "Note", "note added by check")
nc._set_edit(s_wx, "Wind Speed", psu.edit_to_si("10", "wind", u))
nc._set_edit(s_wx, "Pasquill Stability", psu.edit_to_si("F", "pasquill", u))
nc._set_edit(s_wx, "Relative Humidity", psu.edit_to_si("80", "percent", u))
rows, b_rows = in_rows(), bd_rows()   # rerender rebuilt the rows
assert nc.tree.set(rows["Pressure"], "cls") == "5 barg"
assert "edited" in nc.tree.item(rows["Pressure"], "tags")
assert nc.tree.set(rows["Direction"], "cls") == "Horizontal Impingement"
assert nc.tree.set(ntn, "cls") == "note added by check"   # the Note row
assert "edited" in nc.tree.item(ntn, "tags")
assert "edited" not in nc.tree.item(rows["Temperature"], "tags")  # untouched
assert nc.tree.set(b_rows["Bund Area"], "cls") == "200 m²"
exp_rad = f"{(200 / 3.141592653589793) ** 0.5:.4g} m (derived)"
assert nc.tree.set(b_rows["Eq. Bund Rad."], "cls") == exp_rad, \
    nc.tree.set(b_rows["Eq. Bund Rad."], "cls")   # re-derived from the edit
wx_rows = {nc.tree.item(r, "text"): r for r in nc.tree.get_children(wrow)}
assert nc.tree.set(wx_rows["Wind Speed"], "cls") == "10 m/s"
assert nc.tree.set(wx_rows["Pasquill Stability"], "cls") == "F"
assert nc.tree.set(wx_rows["Relative Humidity"], "cls") == "80.0%"
# clearing an edit restores the source rendering
nc._clear_edit(s_bund, "Direction")
assert "edited" not in nc.tree.item(in_rows()["Direction"], "tags")
# a units switch re-renders edits converted (SI is the stored truth)
app.units_name.set(list(psu.UNIT_SYSTEMS)[-1]); app._on_units(None)
assert nc.tree.set(in_rows()["Pressure"], "cls").endswith("psig")
app.units_name.set(list(psu.UNIT_SYSTEMS)[0]); app._on_units(None)
assert nc.tree.set(in_rows()["Pressure"], "cls") == "5 barg"
# save: edits land in the file (state 7), the added note synthesized
out_psu = os.path.join(os.environ.get("TEMP", "."), "smoke_edit_out.PSU")
gui.filedialog.asksaveasfilename = lambda **k: out_psu
infos = []
gui.messagebox.showinfo = lambda t, msg, **k: infos.append((t, msg))
app.save_new()
assert infos and "Wrote" in infos[-1][1], infos
w4 = psu.parse(out_psu)
m4 = psu.find_model(w4, "Bund", "New Study")
assert m4 is not None
d4 = next(w4.nodes[c] for c in w4.child_ids(m4.id)
          if w4.nodes[c].cls == "Discharge")
assert abs(float(d4.attrs["Pressure"]) - 5e5) < 1e-6, d4.attrs["Pressure"]
assert d4.aflags["Pressure"] == "7"
l4 = next(w4.nodes[c] for c in w4.child_ids(m4.id)
          if w4.nodes[c].cls == "LocationData")
assert abs(float(l4.attrs["DikeArea"]) - 200) < 1e-9
assert psu.note(w4, m4) == "note added by check"
inp4 = {f.label: f for f in psu.model_inputs(w4, m4)}
assert inp4["Pressure"].value == "5 barg", inp4["Pressure"]
# dependent staling: a Vessel P/T edit invalidates the stored phase and the
# PHAST-computed inventory basis — the saved file reads them as Unknown; the
# user-entered basis is kept
assert d4.aflags["PhaseCode"] == "1", d4.aflags["PhaseCode"]
assert inp4["State"].value == "Unknown", inp4["State"]
src_inp = {f.label: f for f in psu.model_inputs(colG.ws, vb)}
for lab in ("Mass", "Volume"):
    if src_inp[lab].state == "input":
        assert inp4[lab].value == src_inp[lab].value, (lab, inp4[lab])
    elif src_inp[lab].value != "-":
        assert inp4[lab].value == "Unknown", (lab, inp4[lab])
assert inp4["Direction"].value == \
    {f.label: f.value for f in psu.model_inputs(colG.ws, vb)}["Direction"], \
    "cleared edit must fall back to the source value"
wx4 = next(n for n in w4.by_class("Weather") if n.name == s_wx["label"])
wf4 = {f.label: f.value for f in psu.weather_fields(w4, wx4)}
assert wf4["Wind Speed"] == "10 m/s" and wf4["Pasquill Stability"] == "F"
assert wf4["Relative Humidity"] == "80.0%"
os.remove(out_psu)

# --- rename staged models + study containers ---
assert nc.rename_staged(s_bund, "Bund Renamed")
assert nc.tree.item(s_bund["iid"], "text") == "Bund Renamed"
assert "edited" in nc.tree.item(s_bund["iid"], "tags")
assert not nc.rename_staged(s_bund, "  ")            # empty rejected
vn2 = next(n for n in colG.ws.by_class("Vessel") if n.name == "NoBund")
app.copy_to_new(colG, str(vn2.id))
s_nb = nc.find_staged("newstudy", "NoBund")
assert not nc.rename_staged(s_nb, "Bund Renamed")    # collision rejected
assert s_nb["label"] == "NoBund"
assert nc.rename_staged(s_nb, "NoBund2") and nc.rename_staged(s_nb, "NoBund")
assert "edited" not in nc.tree.item(s_nb["iid"], "tags"), \
    "renamed back to the source name -> unmarked"
assert nc.rename_container("newstudy", "Renamed Study")
assert nc.containers["newstudy"]["label"] == "Renamed Study"
assert nc.tree.item("newstudy", "text") == "Renamed Study"
assert not nc.rename_container("newstudy", "")
labs = [nc.tree.item(i, "text").lower() for i in nc.tree.get_children("newstudy")]
assert labs == sorted(labs), labs                    # A-Z survives renames
# save: renamed model + renamed study land in the file; edits ride along
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
w5 = psu.parse(out_psu)
m5 = psu.find_model(w5, "Bund Renamed", "Renamed Study")
assert m5 is not None and psu.study_of(w5, m5) == "Renamed Study"
assert psu.find_model(w5, "Bund", "Renamed Study") is None, "old name gone"
assert psu.find_model(w5, "NoBund", "Renamed Study") is not None
d5 = next(w5.nodes[c] for c in w5.child_ids(m5.id)
          if w5.nodes[c].cls == "Discharge")
assert abs(float(d5.attrs["Pressure"]) - 5e5) < 1e-6, "edits ride along"
assert psu.note(w5, m5) == "note added by check"
os.remove(out_psu)

# --- F2 triggers Rename on renameable rows only ---
f2_calls = []
_orig_rename = nc._rename
nc._rename = lambda: f2_calls.append(nc._rename_ctx)
nc.tree.focus(s_bund["iid"])
nc._f2(None)
assert f2_calls and f2_calls[-1] == ("staged", s_bund), f2_calls
nc.tree.focus("newstudy")
nc._f2(None)
assert f2_calls[-1] == ("container", "newstudy")
nc.tree.focus("Materials")   # a fixed group row is not renameable
nc._f2(None)
assert len(f2_calls) == 2, "non-renameable rows must ignore F2"
nc._rename = _orig_rename

# --- a Source's Discharge renders as Segment rows; a Vessel's stays flat ---
app.load("examples/Sample_Source.PSU")
colS = app.columns[-1]
srcn = colS.ws.by_class("Source")[0]
app.copy_to_new(colS, str(srcn.id))
srow2 = nc.find_staged("newstudy", srcn.name)["iid"]
nc_expand(srow2)
in2, dg2, bd2, nt2 = nc.tree.get_children(srow2)
assert nc.tree.set(dg2, "cls") == "1 segment", nc.tree.set(dg2, "cls")
nc_expand(dg2)
segrows = nc.tree.get_children(dg2)
assert [nc.tree.item(r, "text") for r in segrows] == ["Segment 1"], segrows
nc_expand(segrows[0])
fl = {nc.tree.item(r, "text"): nc.tree.set(r, "cls")
      for r in nc.tree.get_children(segrows[0])}
dgflat = {f.label: f.value for f in psu.model_discharge(colS.ws, srcn)}
for lab, val in dgflat.items():   # the four discharge fields match the flat view
    assert fl[lab] == val, (lab, fl[lab], val)
inp_src = {f.label: f.value for f in psu.model_inputs(colS.ws, srcn)}
assert fl["Temperature"] == inp_src["Temperature"]   # segment 1 = Input's values
assert fl["State"] == inp_src["State"]
# the Vessel's Discharge section stays flat (no segment rows)
nc_expand(dgn)
vkids = nc.tree.get_children(dgn)
assert vkids and nc.tree.item(vkids[0], "text") == "Release Rate", \
    [nc.tree.item(k, "text") for k in vkids]
# compare cells: a Source's discharge rows are per-segment
cells = app._model_cells(colS.ws, srcn, nc.units)
assert "Discharge · Segment 1 · Release Rate" in cells, list(cells)
assert "Discharge · Segment 1 · State" in cells
assert not any(k.startswith("Discharge · Release") for k in cells)

# --- per-segment editing; Input Temperature/State inherit segment 1 ---
seg_rows = {nc.tree.item(r, "text"): r for r in nc.tree.get_children(segrows[0])}
tgt = nc._edit_target(seg_rows["Release Rate"])
assert tgt is not None and tgt[2] == "Segment 1 · Release Rate", tgt
assert nc._edit_target(seg_rows["State"]) is not None
s_src = nc.find_staged("newstudy", srcn.name)
u = nc.units
nc._set_edit(s_src, "Segment 1 · Release Rate", psu.edit_to_si("12.5", "rate", u))
nc._set_edit(s_src, "Segment 1 · Temperature",
             psu.edit_to_si("26.85", "temperature", u))   # = 300 K
nc._set_edit(s_src, "Segment 1 · State", psu.edit_to_si("Vapor", "state", u))
# the segment stays expanded and shows the edits (blue-bold)
segrows = nc.tree.get_children(dg2)
segf = {nc.tree.item(r, "text"): (nc.tree.set(r, "cls"), nc.tree.item(r, "tags"))
        for r in nc.tree.get_children(segrows[0])}
assert segf["Release Rate"][0] == "12.5 kg/s", segf["Release Rate"]
assert "edited" in segf["Release Rate"][1]
assert segf["Temperature"][0] == "26.85 °C" and segf["State"][0] == "Vapor"
assert "edited" not in segf["Liquid Fraction"][1]          # untouched
# Input rows mirror the edited segment 1 and are not directly editable
nc_expand(in2)
irows = {nc.tree.item(r, "text"): r for r in nc.tree.get_children(in2)}
assert nc.tree.set(irows["Temperature"], "cls") == "26.85 °C"
assert "edited" in nc.tree.item(irows["Temperature"], "tags")
assert nc.tree.set(irows["State"], "cls") == "Vapor"
assert nc._edit_target(irows["Temperature"]) is None
assert nc._edit_target(irows["State"]) is None
# save: the element edits land in the Dispersion arrays
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
w6 = psu.parse(out_psu)
s6 = psu.find_model(w6, srcn.name, "Renamed Study")
d6 = next(w6.nodes[c] for c in w6.child_ids(s6.id)
          if w6.nodes[c].cls == "Dispersion")
assert abs(float(d6.arrays["ReleaseRates"][0]) - 12.5) < 1e-9
assert abs(float(d6.arrays["Temperatures"][0]) - 300.0) < 1e-9
assert d6.arrays["PhaseCodes"][0] == "0"
inp6 = {f.label: f.value for f in psu.model_inputs(w6, s6)}
assert inp6["Temperature"] == "26.85 °C" and inp6["State"] == "Vapor", inp6
os.remove(out_psu)

# --- bulk edit: one field + value across a multi-selection ---
done, skipped = nc.bulk_apply([s_bund, s_src], "Direction",
                              psu.edit_to_si("Horizontal", "direction", nc.units))
assert (done, skipped) == (2, []), (done, skipped)
assert s_bund["edits"]["Direction"] == 0 and s_src["edits"]["Direction"] == 0
# a field an object doesn't have is skipped and reported (Pressure on a Source)
done, skipped = nc.bulk_apply([s_bund, s_src], "Pressure",
                              psu.edit_to_si("3", "pressure", nc.units))
assert done == 1 and skipped == [s_src["label"]], (done, skipped)
assert abs(s_bund["edits"]["Pressure"] - 3e5) < 1e-9
# bulk bund enable: the bund-less vessel gains area + auto height 0
done, skipped = nc.bulk_apply([s_bund, s_nb], "Bund Area",
                              psu.edit_to_si("99", "area", nc.units))
assert (done, skipped) == (2, [])
assert s_nb["edits"]["Bund Area"] == 99.0 and s_nb["edits"]["Bund Height"] == 0.0
assert "Bund Height" not in s_bund["edits"], "existing bund keeps its height"
# bulk Bund Height skips models with neither a bund nor a staged area
nc._clear_edit(s_nb, "Bund Area")   # also drops the auto height
done, skipped = nc.bulk_apply([s_bund, s_nb], "Bund Height",
                              psu.edit_to_si("1", "height", nc.units))
assert done == 1 and skipped == [s_nb["label"]], (done, skipped)
nc._clear_edit(s_bund, "Bund Height")   # restore for later sections
assert "Bund Height" not in s_bund["edits"]

# --- move staged models between study containers (drag-and-drop) ---
app.copy_to_new(colA, study_iid)          # a second container from colA's study
cont2 = next(i for i, c in nc.containers.items() if c["label"] == sv.label)
assert nc.move_staged(s_nb, cont2)
assert s_nb["group"] == cont2 and nc.tree.parent(s_nb["iid"]) == cont2
labs = [nc.tree.item(i, "text").lower() for i in nc.tree.get_children(cont2)]
assert labs == sorted(labs), labs
assert nc.find_staged(cont2, "NoBund") is s_nb
# conflict: a same-named model can't move into a study that stages the name
vn3 = next(n for n in colG.ws.by_class("Vessel") if n.name == "NoBund")
app.copy_to_new(colG, str(vn3.id))        # a fresh NoBund lands in New Study
dup = nc.find_staged("newstudy", "NoBund")
assert dup is not None and dup is not s_nb
assert not nc.move_staged(dup, cont2), "name conflict must block the move"
assert dup["group"] == "newstudy"
nc.remove_staged(dup)
# same-container and non-container targets are no-ops
assert not nc.move_staged(s_nb, cont2)
assert not nc.move_staged(s_nb, "Global Weathers")
# edits travel with a move
nc._set_edit(s_nb, "Height", psu.edit_to_si("2", "height", nc.units))
assert nc.move_staged(s_nb, "newstudy") and s_nb["edits"]["Height"] == 2.0
nc._clear_edit(s_nb, "Height")
# the DragMove wiring: arm on a staged row, drop on a container
dm = nc._dragmove
class Ev2: x_root = y_root = 0
dm.press = (100, 100, s_nb["iid"])
dm.sel0 = (s_nb["iid"],)
ev4 = Ev2(); ev4.x_root, ev4.y_root = 130, 130
assert dm._motion(ev4) == "break" and dm.ids == (s_nb["iid"],)
dm._on_col = lambda e: True
dm._target = lambda e: cont2
dm._release(ev4)
assert s_nb["group"] == cont2, "drag-move should land it in the target study"
assert nc.move_staged(s_nb, "newstudy")   # back home for the later sections
# a drag pressed on a container row never arms (containers aren't movable)
dm.press = (100, 100, cont2)
dm.sel0 = (cont2,)
dm._motion(ev4)
assert dm.ghost is None and dm.press is None
nc.remove_container(cont2)

# --- weather rename + adding a bund to a bund-less model ---
old_wname = s_wx["label"]
assert nc.rename_staged(s_wx, "My Weather")
assert nc.tree.item(s_wx["iid"], "text") == "My Weather"
assert "edited" in nc.tree.item(s_wx["iid"], "tags")
srow_nb = s_nb["iid"]
nc_expand(srow_nb)
in_n, dg_n, bd_n, nt_n = nc.tree.get_children(srow_nb)
assert nc.tree.set(bd_n, "cls") == "No"
nc_expand(bd_n)
def nb_rows():
    return {nc.tree.item(r, "text"): r for r in nc.tree.get_children(bd_n)}
assert nc._edit_target(nb_rows()["Bund Height"]) is None, "height needs area first"
assert nc._edit_target(nb_rows()["Bund Area"]) is not None
nc._set_edit(s_nb, "Bund Area", psu.edit_to_si("150", "area", nc.units))
assert nc.tree.set(bd_n, "cls") == "Yes", "header flips once an area is staged"
assert nc.tree.set(nb_rows()["Bund Area"], "cls") == "150 m²"
assert nc.tree.set(nb_rows()["Eq. Bund Rad."], "cls").endswith("(derived)")
# enabling a bund auto-defaults the height to 0 (explicit staged edit)
assert s_nb["edits"]["Bund Height"] == 0.0
assert nc.tree.set(nb_rows()["Bund Height"], "cls") == "0 m"
assert "edited" in nc.tree.item(nb_rows()["Bund Height"], "tags")
assert nc._edit_target(nb_rows()["Bund Height"]) is not None   # unlocked
nc._set_edit(s_nb, "Bund Height", psu.edit_to_si("0.6", "height", nc.units))
# clearing the area of a NEW bund drops the orphaned height and the header
nc._clear_edit(s_nb, "Bund Area")
assert "Bund Height" not in s_nb["edits"]
assert nc.tree.set(bd_n, "cls") == "No"
nc._set_edit(s_nb, "Bund Area", psu.edit_to_si("150", "area", nc.units))
nc._set_edit(s_nb, "Bund Height", psu.edit_to_si("0.6", "height", nc.units))
# save: weather renamed; NoBund gains a real bund (Dike=1, DikeArea inserted)
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
w7 = psu.parse(out_psu)
wn7 = [n.name for n in w7.by_class("Weather")]
assert "My Weather" in wn7 and old_wname not in wn7, wn7
nb7 = psu.find_model(w7, "NoBund", "Renamed Study")
yes7, f7 = psu.model_bund(w7, nb7)
assert yes7 and [x.value for x in f7[:2]] == ["150 m²", "0.6 m"], f7
l7 = next(w7.nodes[c] for c in w7.child_ids(nb7.id)
          if w7.nodes[c].cls == "LocationData")
assert l7.attrs["Dike"] == "1" and l7.aflags["DikeArea"] == "7"
os.remove(out_psu)
# the save result persists in the status bar until the next staging change
assert app.status.cget("text").startswith("Wrote "), app.status.cget("text")
assert not app.pbar.winfo_manager(), "progress bar must hide after load/save"
assert not app._loading

# --- modified marker propagates to sections, roots and containers ---
assert "edited" in nc.tree.item(s_bund["iid"], "tags")      # edited + renamed
assert "edited" in nc.tree.item(inn, "tags")     # Pressure/Direction/Note
assert "edited" in nc.tree.item(bdn, "tags")     # Bund Area
assert "edited" not in nc.tree.item(dgn, "tags"), \
    "a vessel's Discharge holds no edits"
assert "edited" in nc.tree.item("newstudy", "tags")   # container: modified kids
# a Source's segment edits mark Discharge, the segment row, and Input (mirror)
assert "edited" in nc.tree.item(s_src["iid"], "tags")
assert "edited" in nc.tree.item(dg2, "tags")
assert "edited" in nc.tree.item(nc.tree.get_children(dg2)[0], "tags")
assert "edited" in nc.tree.item(in2, "tags")
assert "edited" in nc.tree.item(s_wx["iid"], "tags")   # edited + renamed weather
# a freshly staged untouched object stays unmarked; edit marks, revert unmarks
w_iid2 = [i for i in colB.tree.get_children(gw) if i.isdigit()][1]
app.copy_to_new(colB, w_iid2)
s_wx2 = nc.staged[-1]
assert s_wx2["group"] == "Global Weathers" and s_wx2 is not s_wx
assert "edited" not in nc.tree.item(s_wx2["iid"], "tags")
nc._set_edit(s_wx2, "Wind Speed", 5.0)
assert "edited" in nc.tree.item(s_wx2["iid"], "tags")
nc._clear_edit(s_wx2, "Wind Speed")
assert "edited" not in nc.tree.item(s_wx2["iid"], "tags")

# --- CSV export: staged content with edits applied, in display units ---
app.copy_to_new(colA, mix_iid)   # a mixture, for composition rows
out_csv = os.path.join(os.environ.get("TEMP", "."), "smoke_export.csv")
gui.filedialog.asksaveasfilename = lambda **k: out_csv
nc.export_csv()
import csv as _csv
with open(out_csv, encoding="utf-8-sig", newline="") as fh:
    data = list(_csv.reader(fh))
assert data[0] == ["Group", "Object", "Section", "Field", "Value", "Edited"]
cells = {(r[0], r[1], r[2], r[3]): (r[4], r[5]) for r in data[1:]}
study = "Study: Renamed Study"
assert cells[(study, "Bund Renamed", "Input", "Pressure")] == ("3 barg", "yes")
assert cells[(study, "Bund Renamed", "", "Name")] == ("Bund Renamed", "yes")
assert cells[(study, "Bund Renamed", "", "Note")] == \
    ("note added by check", "yes")   # own row, exported after Bund
assert cells[(study, "NoBund", "", "Name")][1] == ""       # not renamed
assert cells[(study, "NoBund", "Bund", "Enabled")] == ("Yes", "yes")
assert cells[(study, "NoBund", "Bund", "Bund Area")] == ("150 m²", "yes")
assert cells[(study, "NoBund", "Bund", "Bund Height")] == ("0.6 m", "yes")
assert cells[(study, s_src["label"], "Discharge · Segment 1",
              "Release Rate")] == ("12.5 kg/s", "yes")
assert cells[("Global Weathers", "My Weather", "", "Name")][1] == "yes"
assert cells[("Global Weathers", "My Weather", "Weather",
              "Wind Speed")] == ("10 m/s", "yes")
assert cells[("Global Weathers", "My Weather", "Weather",
              "Atmospheric Temperature")][1] == ""         # untouched field
assert any(k[0] == "Mixtures" and k[2].startswith("Composition")
           for k in cells), "mixture composition rows must export"
os.remove(out_csv)

# --- status bar: staged summary refreshes on the next change ---
nc._set_edit(s_src, "Segment 1 · Liquid Fraction", 0.5)   # any change refreshes
txt = app.status.cget("text")
assert txt.startswith("Staged:"), txt
assert "edit" in txt and "rename" in txt, txt   # from the sections above
n_models = sum(1 for s in nc.staged if s["group"] in nc.containers)
assert f"{n_models} model" in txt, (n_models, txt)
app.close_new(app.newcol)
assert "loaded" in app.status.cget("text"), app.status.cget("text")
app.new_file(); nc = app.newcol
app.copy_to_new(colA, str(m.id))
txt = app.status.cget("text")
assert "1 model in 1 study" in txt and "edit" not in txt, txt

# --- stale results: edited models lose their saved results on save ---
app.load("examples/Sample_SavedResults.PSU")
colR = app.columns[-1]
vres = colR.ws.by_class("Vessel")[0]
assert len(psu.result_wrappers(colR.ws, vres)) == 8
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colR, str(vres.id))
s_res = nc.find_staged("newstudy", vres.name)

# --- results icons: state helpers + source-column rows + staged preview ---
assert gui._circle_state(set(), {"A"}) == "empty"
assert gui._circle_state({"A"}, {"A", "B"}) == "half"
assert gui._circle_state({"A", "B"}, {"A", "B"}) == "full"
assert gui._agg_results([(True, "full", {"A"}), (False, "empty", set())]) \
    == (True, "half", {"A"})
expand_all_views(colR)
st_res = next(i for i, v in colR.views.items() if v.kind == "study")
colR.tree.focus(st_res); colR._expand(None)   # inserts the model rows
exp_d, exp_wx = psu.results_summary(colR.ws, vres)
exp_c = gui._circle_state(exp_wx, psu.model_weather_names(colR.ws, vres))
assert exp_d and exp_wx, "run+saved sample has discharge + weather results"
_state = lambda t, i: t.set(i, "state")
assert _state(colR.tree, str(vres.id)) == \
    f"{gui._TRI[exp_d]} {gui._CIRC[exp_c]}", "source model row glyphs"
assert _state(colR.tree, st_res), "source study row aggregates glyphs"
# the source Discharge row carries its own ▼ (model expanded above)
colR.tree.focus(str(vres.id)); colR._expand(None)
assert _state(colR.tree, f"DG{vres.id}") == "▼", "source Discharge glyph"
# the staged copy's circle is open: its weather case hasn't been copied
# over, so the weather-dependent results are unusable in the output (user
# call 2026-07-19). The ▼ stays solid — discharge results are
# weather-INdependent (the NON_DISCHARGE rule), only a strip hollows it.
assert s_res["_res"] == (True, "empty"), s_res.get("_res")
assert _state(nc.tree, "newstudy") == "▼ ○", "container aggregate"
nc_expand(s_res["iid"])   # staged sections; Discharge row previews post-save
_k_res = s_res["iid"].partition("|")[0]
assert _state(nc.tree, f"{_k_res}|DG{vres.id}") == "▼", \
    "staged Discharge glyph solid even without the weather"
# the State column displays first (between Name and Type) on every tree
assert colR.tree.column("#1", "id") == "state"
assert nc.tree.column("#1", "id") == "state" \
    and nc.tree.column("#2", "id") == "cls"
out_psu = os.path.join(os.environ.get("TEMP", "."), "smoke_results.PSU")
gui.filedialog.asksaveasfilename = lambda **k: out_psu
infos2 = []
gui.messagebox.showinfo = lambda t, msg, **k: infos2.append(msg)
# untouched -> results survive
app.save_new()
w8 = psu.parse(out_psu)
v8 = psu.find_model(w8, vres.name, "New Study")
assert len(psu.result_wrappers(w8, v8)) == 8
assert "stripped" not in infos2[-1]
# a note-only edit isn't a calculation input -> results survive
nc._set_edit(s_res, "Note", "annotation only")
app.save_new()
w8 = psu.parse(out_psu)
assert len(psu.result_wrappers(
    w8, psu.find_model(w8, vres.name, "New Study"))) == 8
assert s_res["_res"] == (True, "empty"), "circle still open: weather missing"
# an input edit -> stripped (and reported), the edit itself still applied
nc._set_edit(s_res, "Pressure", psu.edit_to_si("7", "pressure", nc.units))
app.save_new()
w8 = psu.parse(out_psu)
v8 = psu.find_model(w8, vres.name, "New Study")
assert psu.result_wrappers(w8, v8) == []
assert "removed from 1 model" in infos2[-1], infos2[-1]
d8 = next(w8.nodes[c] for c in w8.child_ids(v8.id)
          if w8.nodes[c].cls == "Discharge")
assert abs(float(d8.attrs["Pressure"]) - 7e5) < 1e-6
assert s_res["_res"] == (False, "empty"), "a P edit previews the full strip"
# an edited weather stales EVERY staged model's results
nc._clear_edit(s_res, "Pressure")   # only the Note edit remains
wres = next(x for x in colR.ws.by_class("Weather")
            if colR.ws.nodes[x.parent].cls == "WeatherFolder")
nc.stage_node(colR.ws, wres, "Sample_SavedResults.PSU", "Global Weathers")
s_wxr = nc.staged[-1]
# the weather case is now at the destination -> the glyphs fill in (the
# sample's single case covers everything), incl. the staged Discharge row
assert s_res["_res"] == (exp_d, exp_c), s_res.get("_res")
assert _state(nc.tree, f"{_k_res}|DG{vres.id}") == "▼"
# the weather case is now at the destination -> the glyphs fill in (the
# sample's single case covers everything), incl. the staged Discharge row
assert s_res["_res"] == (exp_d, exp_c), s_res.get("_res")
assert _state(nc.tree, f"{_k_res}|DG{vres.id}") == "▼"
app.save_new()
w8 = psu.parse(out_psu)   # weather staged but unedited -> results survive
assert len(psu.result_wrappers(
    w8, psu.find_model(w8, vres.name, "New Study"))) == 8
assert s_res["_res"] == (exp_d, exp_c), "an unedited weather strips nothing"
assert s_res["_res"] == (exp_d, exp_c), "an unedited weather strips nothing"
nc._set_edit(s_wxr, "Wind Speed", psu.edit_to_si("9", "wind", nc.units))
app.save_new()
w8 = psu.parse(out_psu)
assert psu.result_wrappers(
    w8, psu.find_model(w8, vres.name, "New Study")) == []
assert s_res["_res"] == (False, "empty"), \
    "the edited weather's per-case strip covers every wrapper here"
# half-circle hover: the tip lists covered weathers, served on the State
# cell only (display column #1)
nc._set_res_state(s_res["iid"], True, "half", {"B", "A"}, kept=True)
assert nc.tree.set(s_res["iid"], "state") == "▼ ◐"
assert nc._icon_tips[s_res["iid"]] == "Weather results kept: A, B"
assert nc.celltip.extra(s_res["iid"], "#1") == "Weather results kept: A, B"
assert nc.celltip.extra(s_res["iid"], "#0") is None
assert nc.celltip.extra(s_res["iid"], "#2") is None
nc._refresh_icons()   # restore the computed state; non-half clears the tip
assert s_res["iid"] not in nc._icon_tips
assert s_res["_res"] == (False, "empty"), \
    "the edited weather's per-case strip covers every wrapper here"
# half-circle hover: the tip lists covered weathers, served on the State
# cell only (display column #1)
nc._set_res_state(s_res["iid"], True, "half", {"B", "A"}, kept=True)
assert nc.tree.set(s_res["iid"], "state") == "▼ ◐"
assert nc._icon_tips[s_res["iid"]] == "Weather results kept: A, B"
assert nc.celltip.extra(s_res["iid"], "#1") == "Weather results kept: A, B"
assert nc.celltip.extra(s_res["iid"], "#0") is None
assert nc.celltip.extra(s_res["iid"], "#2") is None
nc._refresh_icons()   # restore the computed state; non-half clears the tip
assert s_res["iid"] not in nc._icon_tips
os.remove(out_psu)

# --- effective-locals comparison (2026-07-19): hand-assembling the source
# study's local params at the destination keeps the model's results ---
wF = psu.parse("examples/Sample_SavedResults.PSU")
prjF = next(n for n in wF.nodes.values() if n.cls == "Project")
lpF = psu.local_params(wF, prjF.id)
gsetF = next(n for n in wF.nodes.values() if n.cls == "ParameterSet"
             and n.parent == wF.root)
catF = psu.param_categories(wF, gsetF)[0]
# fabricate a study-local override in memory: move a global category under
# the study's Local Parameters and mark one scalar user-modified
wF.children[gsetF.id].remove(catF.id)
wF.children.setdefault(lpF.id, []).append(catF.id)
catF.parent = lpF.id
attrF = next(a for a in catF.attrs if a not in psu.PARAM_INTERNAL)
catF.aflags[attrF] = "7"
vF = next(n for n in wF.nodes.values() if n.cls == "Vessel")
app.close_new(app.newcol); app.new_file(); nc = app.newcol
stviewA = next(v for v in colA.views.values() if v.kind == "study")
cidF = nc.add_study(colA.ws, stviewA, "A.PSU")   # donor: no local params
nc.stage_node(wF, vF, "F.PSU", cidF)
sF = nc.find_staged(cidF, vF.name)
plan = nc.strip_plan(nc.template_ws())
assert plan.get(id(sF)) is True, "source-study locals missing at the dest"
assert sF["_res"] == (False, "empty")
assert nc.stage_params(wF, "cat", catF, "F.PSU", group=cidF)
plan = nc.strip_plan(nc.template_ws())
assert id(sF) not in plan, "hand-assembled matching locals keep results"
assert sF["_res"] == (True, "empty"), "kept (circle waits on the weather)"
# an EXTRA staged category makes the effective content differ again
cat2 = psu.param_categories(wF, gsetF)[0]
attr2 = next(a for a in cat2.attrs if a not in psu.PARAM_INTERNAL)
cat2.aflags[attr2] = "7"
assert nc.stage_params(wF, "cat", cat2, "F.PSU", group=cidF)
assert nc.strip_plan(nc.template_ws()).get(id(sF)) is True, \
    "extra local category at the destination differs -> strip again"

# --- Copy with dependencies / Retrieve Dependencies (2026-07-19) ---
# Retrieve: plain copy leaves the circle open (weather missing) and lists
# the missing dependencies; retrieving stages them and fills the glyphs
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colR, str(vres.id))
sD = nc.find_staged("newstudy", vres.name)
assert sD["_res"] == (True, "empty")
nc._compute_ctx(sD["iid"])
assert nc._deps_ctx == [sD], "missing weather -> Retrieve enabled"
app.retrieve_deps([sD])
assert sD["_res"] == (exp_d, exp_c), sD.get("_res")
assert {x["label"] for x in nc.staged
        if x["group"] == "Global Weathers"} == exp_wx
nc._compute_ctx(sD["iid"])
assert nc._deps_ctx is None, "nothing missing after retrieval"

# Copy with dependencies = copy + retrieve in one action
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_with_deps(colR, str(vres.id))
sD = nc.find_staged("newstudy", vres.name)
assert sD["_res"] == (exp_d, exp_c)
assert {x["label"] for x in nc.staged
        if x["group"] == "Global Weathers"} == exp_wx

# weather clash: a same-named weather with DIFFERENT content staged from
# another source opens the pick-a-winner duel (Keep staged / Use new).
# Deep equality reads the FILE (not Node.attrs), so the rival must differ
# on disk: write a copy of the sample with the weather's stored WindSpeed
# changed, and parse that.
dup_psu = os.path.join(os.environ.get("TEMP", "."), "smoke_dupwx.PSU")
_src = "examples/Sample_SavedResults.PSU"
_w0 = psu.parse(_src)
_wx0 = next(x for x in _w0.by_class("Weather")
            if _w0.nodes[x.parent].cls == "WeatherFolder")
_k = _wx0.line0 + psu.read_block(_src, _wx0).index("-A DS WindSpeed") + 2
_lines = list(psu.iter_lines(_src))
_lines[_k] = "9.900000000000000e+001"          # the WindSpeed value line
with open(dup_psu, "w", encoding="utf-16") as f:
    f.write("\n".join(_lines) + "\n")
wDup = psu.parse(dup_psu)
wxD = next(x for x in wDup.by_class("Weather")
           if wDup.nodes[x.parent].cls == "WeatherFolder")
assert wxD.attrs["WindSpeed"] == "9.900000000000000e+001"
app.close_new(app.newcol); app.new_file(); nc = app.newcol
nc.stage_node(wDup, wxD, "Dup.PSU", "Global Weathers")
app._show_compare = lambda t, l, pf, pick=None: 0 if pick else None
app.copy_with_deps(colR, str(vres.id))
sw = nc.find_staged("Global Weathers", wxD.name)
assert sw["ws"] is wDup, "Keep staged: the rival weather stays"
sD = nc.find_staged("newstudy", vres.name)
assert sD["_res"] == (exp_d, exp_c), "present by name either way"
nc._compute_ctx(sD["iid"])
assert nc._deps_ctx == [sD], "content clash keeps Retrieve available"
app._show_compare = lambda t, l, pf, pick=None: 1 if pick else None
app.retrieve_deps([sD])
sw = nc.find_staged("Global Weathers", wxD.name)
assert sw["ws"] is colR.ws, "Use new: the model's own weather replaces it"
nc._compute_ctx(sD["iid"])
assert nc._deps_ctx is None
# identical content from a fresh parse -> deep-equal -> silent dedup, no duel
app._show_compare = lambda *a, **k: (_ for _ in ()).throw(
    AssertionError("deep-equal weather must not duel"))
w3 = psu.parse("examples/Sample_SavedResults.PSU")
wx3 = next(x for x in w3.by_class("Weather")
           if w3.nodes[x.parent].cls == "WeatherFolder")
assert app._stage_weather(w3, wx3, "S3.PSU", "Global Weathers") is False
assert nc.find_staged("Global Weathers", wx3.name)["ws"] is colR.ws
app._show_compare = default_sc

# --- a Source's ▼ reflects its Dispersion segment INPUT, not the
# (Vessel-only) DischargeResults wrappers (user report 2026-07-19: every
# Source showed ▽ despite discharge data being present) ---
app.load("examples/Sample_Source.PSU")
colS = app.columns[-1]
srcn = colS.ws.by_class("Source")[0]
assert psu.source_segments(colS.ws, srcn), "fixture has segment data"
expand_all_views(colS)
stS = next(i for i, v in colS.views.items() if v.kind == "study")
colS.tree.focus(stS); colS._expand(None)          # model rows
assert colS.tree.set(str(srcn.id), "state").startswith("▼")
assert colS.tree.set(stS, "state").startswith("▼")  # study aggregate too
colS.tree.focus(str(srcn.id)); colS._expand(None)   # section rows
assert colS.tree.set(f"DG{srcn.id}", "state") == "▼"
# staged: the segment input survives even a full result strip
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colS, str(srcn.id))
sS = nc.find_staged("newstudy", srcn.name)
assert sS["_res"][0] is True
nc._set_edit(sS, "Height", 5.0)   # any non-Note Source edit -> full strip
assert sS["_res"][0] is True, "Dispersion input persists through a strip"
app.close_column(colS)

# --- Copy Study fixes (2026-07-19): clear_location travels, and staged
# local params (attr subset) / local weathers clone with proper nesting ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
cidC = nc.add_empty_study("Gamma")
app.copy_to_new(colR, str(vres.id), target=cidC)
sC = nc.find_staged(cidC, vres.name)
sC["clear_location"] = True
assert nc.stage_params(wF, "val", (catF, attrF), "F.PSU", group=cidC)
nc.stage_node(colR.ws, wres, "R.PSU", cidC)     # a local weather
new_cid = nc.copy_study(cidC, "Gamma2")
assert new_cid is not None
cM = nc.find_staged(new_cid, vres.name)
assert cM is not None and cM.get("clear_location") is True, \
    "Clear Location flag travels with Copy Study"
cP = nc.find_staged(new_cid, catF.name)
assert cP is not None and cP.get("attrs") == {attrF}, "attr subset kept"
assert nc.tree.parent(cP["iid"]) == f"LP{new_cid}", \
    "cloned local param nests under the Local Parameters row"
cW = nc.find_staged(new_cid, wres.name)
assert cW is not None and nc.tree.parent(cW["iid"]) == f"LW{new_cid}", \
    "cloned local weather nests under the Local Weathers row"

# === revisions: Add Study, Delete, F2->Edit, study/multi bulk, common value,
#     Remove Results (model/study/weather), change log ===
app.units_name.set(list(psu.UNIT_SYSTEMS)[0]); app._on_units(None)   # default units
app.close_new(app.newcol); app.new_file(); nc = app.newcol
nc_expand = lambda iid: (nc.tree.focus(iid), nc._expand(None))
u = nc.units

# --- Add Study: gated on the Studies group row; makes an empty container ---
nc._compute_ctx("Studies"); assert nc._add_study_ok
nc._compute_ctx("Pures");   assert not nc._add_study_ok
sid = nc.add_empty_study("Alpha")
assert sid in nc.containers and nc.containers[sid]["label"] == "Alpha"
assert nc.containers[sid]["ws"] is None            # empty/new
assert nc.add_empty_study("alpha") is None         # dup (case-insensitive)
assert nc.add_empty_study("   ") is None            # empty rejected

# --- stage two bund vessels into Alpha via targeted copy ---
vb = next(n for n in colG.ws.by_class("Vessel") if n.name == "Bund")
vn = next(n for n in colG.ws.by_class("Vessel") if n.name == "NoBund")
app.copy_to_new(colG, str(vb.id), target=sid)
app.copy_to_new(colG, str(vn.id), target=sid)
s_vb, s_vn = nc.find_staged(sid, "Bund"), nc.find_staged(sid, "NoBund")
assert s_vb and s_vn

# --- study-level bulk: right-click a study resolves to all its models (item 6) ---
nc.tree.selection_set(sid); nc._compute_ctx(sid)
assert nc._bulk_ctx is not None
assert {id(x) for x in nc._bulk_ctx} == {id(s_vb), id(s_vn)}
done, skipped = nc.bulk_apply(nc._bulk_ctx, "Direction",
                              psu.edit_to_si("Horizontal", "direction", u))
assert done == 2 and s_vb["edits"]["Direction"] == 0 == s_vn["edits"]["Direction"]

# --- robust multi-select: 2 like model rows (no container) still bulk (item 5) ---
nc.tree.selection_set((s_vb["iid"], s_vn["iid"])); nc._compute_ctx(s_vb["iid"])
assert nc._bulk_ctx is not None and len(nc._bulk_ctx) == 2
# a selection spanning the container + a model resolves without duplicates
nc.tree.selection_set((sid, s_vb["iid"])); nc._compute_ctx(sid)
assert len(nc._bulk_ctx) == 2

# --- common value prefill (item 9): shared -> value, differing -> None ---
assert nc._common_value([s_vb, s_vn], "Direction") == 0   # both Horizontal
nc._set_edit(s_vb, "Direction", psu.edit_to_si("Horizontal Impingement", "direction", u))
assert nc._common_value([s_vb, s_vn], "Direction") is None
nc._set_edit(s_vb, "Direction", 0)
# a field absent on one object -> no common value (Pressure exists on vessels)
assert nc._common_value([s_vb, s_vn], "Pressure") is not None   # both vessels

# --- Delete key removes the focused selection (item 2) ---
nc.tree.selection_set(s_vn["iid"]); nc.tree.focus(s_vn["iid"])
nc._delete_key(None)
assert nc.find_staged(sid, "NoBund") is None
assert nc.find_staged(sid, "Bund") is s_vb        # sibling untouched

# --- F2 opens Edit on a non-renameable field row (item 3) ---
nc_expand(s_vb["iid"])
inn = nc.tree.get_children(s_vb["iid"])[0]
nc_expand(inn)
prow = {nc.tree.item(r, "text"): r for r in nc.tree.get_children(inn)}["Pressure"]
edit_calls, orig_edit = [], nc._edit
nc._edit = lambda: edit_calls.append((nc._edit_ctx, nc._bulk_ctx))
nc.tree.focus(prow)
nc._f2(None)
assert edit_calls and edit_calls[-1][0] is not None   # single-field edit ctx
# F2 on a renameable row still renames, not edits
ren_calls, orig_rename = [], nc._rename
nc._rename = lambda: ren_calls.append(nc._rename_ctx)
nc.tree.focus(s_vb["iid"]); nc._f2(None)
assert ren_calls and not any(c[0] for c in edit_calls[len(edit_calls):])
nc._edit, nc._rename = orig_edit, orig_rename

# --- Copy Study clones a container + its models (with edits, independent) ---
new_sid = nc.copy_study(sid, "Alpha Copy")
assert new_sid is not None and new_sid in nc.containers
cmods = [s for s in nc.staged if s["group"] == new_sid]
assert len(cmods) == len([s for s in nc.staged if s["group"] == sid]) == 1
cclone = cmods[0]
assert cclone is not s_vb and cclone["label"] == s_vb["label"]
assert cclone.get("edits") == s_vb.get("edits") and cclone["edits"] is not s_vb["edits"]
assert nc.copy_study(sid, "alpha copy") is None       # dup name rejected
nc._set_edit(cclone, "Pressure", psu.edit_to_si("3", "pressure", u))
assert "Pressure" not in (s_vb.get("edits") or {})    # clone edits are independent

# --- double-click: Edit on a field row, Rename on the object row ---
dbl_e, dbl_r = [], []
oe, orn, oir = nc._edit, nc._rename, nc.tree.identify_row
nc._edit = lambda: dbl_e.append(nc._edit_ctx or nc._bulk_ctx)
nc._rename = lambda: dbl_r.append(nc._rename_ctx)
nc.tree.identify_row = lambda y: prow                  # a field row -> Edit
nc._double(type("E", (), {"y": 0})())
assert dbl_e and not dbl_r
nc.tree.identify_row = lambda y: s_vb["iid"]           # the object row -> Rename
nc._double(type("E", (), {"y": 0})())
assert dbl_r
nc.tree.identify_row, nc._edit, nc._rename = oir, oe, orn

# --- Revert to Source: field / object / container (propagates down) ---
nc_expand(cclone["iid"])
inn_c = nc.tree.get_children(cclone["iid"])[0]
nc_expand(inn_c)
prow_c = {nc.tree.item(r, "text"): r for r in nc.tree.get_children(inn_c)}["Pressure"]
nc._revert_ctx = nc._revert_plan(prow_c)              # field-level: just Pressure
assert nc._revert_ctx == ("item", cclone, ["Pressure"])
nc._revert()
assert "Pressure" not in cclone["edits"] and cclone["edits"].get("Direction") == 0
nc._revert_ctx = nc._revert_plan(cclone["iid"])       # object-level: everything
assert nc._revert_ctx == ("item", cclone, "all")
nc._revert()
assert not cclone.get("edits") and nc._revert_plan(cclone["iid"]) is None
# container-level: edit + rename a model, revert the whole study propagates down
nc._set_edit(s_vb, "Pressure", psu.edit_to_si("9", "pressure", u))
assert nc.rename_staged(s_vb, "Renamed VB")
assert nc._revert_plan(sid) == ("container", sid)
nc._revert_ctx = ("container", sid); nc._revert()
assert not s_vb.get("edits") and s_vb["label"] == "Bund"   # source name restored
assert nc._revert_plan(sid) is None
nc.remove_container(new_sid)                          # tidy up the clone study

# --- Remove Results: fresh column staging the results sample ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
nc_expand = lambda iid: (nc.tree.focus(iid), nc._expand(None))
app.copy_to_new(colR, str(vres.id))
s_r = nc.find_staged("newstudy", vres.name)
# model level: menu resolves, toggle sets the flag + marks the row
nc.tree.selection_set(s_r["iid"]); nc._compute_ctx(s_r["iid"])
assert nc._results_ctx and nc._results_ctx[0] == "models"
assert any(x is s_r for x in nc._results_ctx[1])
nc._toggle_results()
assert s_r.get("strip_results") and "edited" in nc.tree.item(s_r["iid"], "tags")
# toggling again restores (Restore Results)
nc._compute_ctx(s_r["iid"]); nc._toggle_results()
assert not s_r.get("strip_results")
# study level: results removal applies to every model under the study
nc.tree.selection_set("newstudy"); nc._compute_ctx("newstudy")
assert nc._results_ctx and any(x is s_r for x in nc._results_ctx[1])
nc._toggle_results()
assert s_r.get("strip_results")
# save strips the flagged model's results
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wR = psu.parse(out_psu)
assert psu.result_wrappers(wR, psu.find_model(wR, vres.name, "New Study")) == []
os.remove(out_psu)

# --- weather-level Remove Results: file-wide by weather case (item 8) ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colR, str(vres.id))            # model with 8 wrappers, untouched
wres = next(x for x in colR.ws.by_class("Weather")
            if colR.ws.nodes[x.parent].cls == "WeatherFolder")
nc.stage_node(colR.ws, wres, "Sample_SavedResults.PSU", "Global Weathers")
s_w = nc.staged[-1]
nc.tree.selection_set(s_w["iid"]); nc._compute_ctx(s_w["iid"])
assert nc._results_ctx and nc._results_ctx[0] == "weathers"
nc._toggle_results()
assert s_w.get("strip_results_weather") and "edited" in nc.tree.item(s_w["iid"], "tags")
app.save_new()   # the sample's single weather -> all wrappers reference it
wW = psu.parse(out_psu)
assert psu.result_wrappers(wW, psu.find_model(wW, vres.name, "New Study")) == []
os.remove(out_psu)

# --- change log: content + the .log file written next to the PSU ---
s_rw = nc.find_staged("newstudy", vres.name)
nc.rename_staged(s_rw, "Renamed Model")
nc._set_edit(s_rw, "Pressure", psu.edit_to_si("4", "pressure", u))
log = nc.change_log("MyOut")
assert "Change log for MyOut.PSU" in log
assert 'renamed from' in log and "Pressure:" in log and "-> 4 barg" in log
assert "removed file-wide" in log            # the weather removal
nc.save_log.set(True)
app.save_new()
log_path = os.path.splitext(out_psu)[0] + ".log"
assert os.path.exists(log_path) and "Change log" in open(log_path, encoding="utf-8").read()
os.remove(log_path); os.remove(out_psu)
nc.save_log.set(False)

# --- renaming a staged weather carries into result-wrapper names ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colR, str(vres.id))            # vessel with 8 wrappers
wres2 = next(x for x in colR.ws.by_class("Weather")
             if colR.ws.nodes[x.parent].cls == "WeatherFolder")
old_wx = wres2.name
nc.stage_node(colR.ws, wres2, "Sample_SavedResults.PSU", "Global Weathers")
s_wname = nc.staged[-1]
assert nc.rename_staged(s_wname, "Renamed Case")
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wN = psu.parse(out_psu)
vN = psu.find_model(wN, vres.name, "New Study")
wraps = psu.result_wrappers(wN, vN)
assert wraps and all(old_wx not in x.name and "Renamed Case Results" in x.name
                     for x in wraps), [x.name for x in wraps]
assert all(psu.wrapper_weather(wN, x) == "Renamed Case" for x in wraps)
os.remove(out_psu)

# --- scoped result stripping (user decision 2026-07-11) ---
# a plain copy (no edits) keeps every wrapper and the Discharge data
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colR, str(vres.id))
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wP = psu.parse(out_psu)
vP = psu.find_model(wP, vres.name, "New Study")
assert len(psu.result_wrappers(wP, vP)) == 8, "plain copy keeps all results"
assert {f.label: f.value for f in psu.model_discharge(wP, vP)} == \
       {f.label: f.value for f in psu.model_discharge(colR.ws, vres)}
os.remove(out_psu)
# a Direction-only edit keeps the still-valid discharge wrappers, drops the
# rest; State is not staled (no P/T edit)
s_d = nc.find_staged("newstudy", vres.name)
nc._set_edit(s_d, "Direction",
             psu.edit_to_si("Horizontal Impingement", "direction", nc.units))
assert nc._overlay(s_d, "Release Rate") is None, \
    "Direction edit keeps the discharge -> no stale preview"
app.save_new()
wD = psu.parse(out_psu)
vD = psu.find_model(wD, vres.name, "New Study")
keptD = psu.result_wrappers(wD, vD)
assert keptD and all(psu.is_discharge_wrapper(wD, x) for x in keptD), \
    [x.name for x in keptD]
assert {f.label: f.value for f in psu.model_discharge(wD, vD)} == \
       {f.label: f.value for f in psu.model_discharge(colR.ws, vres)}
inpD = {f.label: f for f in psu.model_inputs(wD, vD)}
assert inpD["State"].value != "Unknown", "no P/T edit -> State kept"
os.remove(out_psu)

# --- Mass/Volume edit: the edited one becomes the entered basis, the other
# stales, non-discharge wrappers strip, only the discharge Duration nulls ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colR, str(vres.id))
s_m = nc.find_staged("newstudy", vres.name)
# staged-tree preview, full-strip case: a Pressure edit blanks the whole
# Discharge section ("-") and stales State/Mass ("Unknown") pre-save
nc._set_edit(s_m, "Pressure", psu.edit_to_si("1", "pressure", nc.units))
assert nc._overlay(s_m, "Release Rate") == "-"
assert nc._overlay(s_m, "Duration of Discharge") == "-"
assert nc._overlay(s_m, "State") == "Unknown"
nc._clear_edit(s_m, "Pressure")
assert nc._overlay(s_m, "Release Rate") is None, "revert restores the preview"
# the sample vessel's entered basis is Mass; edit Volume -> basis flips
nc._set_edit(s_m, "Volume", psu.edit_to_si("1000", "volume", nc.units))
# staged-tree preview: the counterpart reads Unknown, the derived Duration
# "-", the rest of Discharge untouched
assert nc._overlay(s_m, "Mass") == "Unknown"
assert nc._overlay(s_m, "Duration of Discharge") == "-"
assert nc._overlay(s_m, "Release Rate") is None
assert nc._overlay(s_m, "State") is None, "no P/T edit -> State not staled"
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wM = psu.parse(out_psu)
vM = psu.find_model(wM, vres.name, "New Study")
keptM = psu.result_wrappers(wM, vM)
assert keptM and all(psu.is_discharge_wrapper(wM, x) for x in keptM), \
    [x.name for x in keptM]
inpM = {f.label: f for f in psu.model_inputs(wM, vM)}
assert inpM["Volume"].value == "1000 m³" and inpM["Volume"].state == "input"
assert inpM["Mass"].value == "Unknown", inpM["Mass"]
assert inpM["State"].value != "Unknown"
dM = {f.label: f.value for f in psu.model_discharge(wM, vM)}
dS = {f.label: f.value for f in psu.model_discharge(colR.ws, vres)}
assert dM["Duration of Discharge"] == "-", dM   # staled -> "-" (user call)
assert all(dM[k] == dS[k] for k in dS if k != "Duration of Discharge"), (dM, dS)
os.remove(out_psu)

# --- force a Pure to Unfrozen (Pures only) ---
app.load("examples/Sample_Frozen.PSU")
colFz = app.columns[-1]
expand_all_views(colFz)
app.close_new(app.newcol); app.new_file(); nc = app.newcol
pf_iid = next(i for i, v in colFz.views.items()
              if v.kind == "pure" and v.label == "PROPANE")
app.copy_to_new(colFz, pf_iid)
s_pf = nc.find_staged("Pures", "PROPANE")
assert s_pf is not None
assert nc.tree.set(s_pf["iid"], "cls") == "Pure — Frozen"   # capitalized badge
# the menu resolves force-Unfrozen only on a frozen-source Pure
nc.tree.selection_set(s_pf["iid"]); nc._compute_ctx(s_pf["iid"])
assert nc._unfreeze_ctx and any(x is s_pf for x in nc._unfreeze_ctx)
nc._toggle_unfreeze()
assert s_pf.get("unfreeze")
assert nc.tree.set(s_pf["iid"], "cls") == "Pure — Unfrozen (Forced)"
assert "edited" in nc.tree.item(s_pf["iid"], "tags")
# change log records the forced pure
assert "forced to Unfrozen" in nc.change_log("X")
# save -> forced pure reads Unfrozen in the output
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wU = psu.parse(out_psu)
assert psu.find_material(wU, "PROPANE") is not None
assert "PROPANE" not in psu.frozen_chemicals(wU), "forced pure must read Unfrozen"
os.remove(out_psu)
# toggle back -> Frozen again, output keeps it frozen
nc._compute_ctx(s_pf["iid"]); nc._toggle_unfreeze()
assert not s_pf.get("unfreeze")
assert nc.tree.set(s_pf["iid"], "cls") == "Pure — Frozen"
app.save_new()
assert "PROPANE" in psu.frozen_chemicals(psu.parse(out_psu))
os.remove(out_psu)
# an already-Unfrozen pure (Sample_Unfrozen) is not forceable
app.load("examples/Sample_Unfrozen.PSU")
colUf = app.columns[-1]
expand_all_views(colUf)
app.close_new(app.newcol); app.new_file(); nc = app.newcol
puf = next(i for i, v in colUf.views.items()
           if v.kind == "pure" and v.label == "PROPANE")
app.copy_to_new(colUf, puf)
s_uf = nc.find_staged("Pures", "PROPANE")
assert nc.tree.set(s_uf["iid"], "cls") == "Pure — Unfrozen (PHAST Default)"
nc.tree.selection_set(s_uf["iid"]); nc._compute_ctx(s_uf["iid"])
assert nc._unfreeze_ctx is None, "an unfrozen pure has nothing to force"

# --- right-click copy targets the study selected in the New File column ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
sidT = nc.add_empty_study("Target Study")
nc.tree.selection_set(sidT)                    # a study is selected
vbT = next(n for n in colG.ws.by_class("Vessel") if n.name == "Bund")
app.copy_to_new(colG, str(vbT.id))             # no drop target -> selected study
assert nc.find_staged(sidT, "Bund") is not None
assert "newstudy" not in nc.containers, "must not fall back to New Study"
# a field row inside the study counts as that study being selected
nc_expand2 = lambda iid: (nc.tree.focus(iid), nc._expand(None))
srowT = nc.find_staged(sidT, "Bund")["iid"]
nc_expand2(srowT)
nc.tree.selection_set(nc.tree.get_children(srowT)[0])   # a section row inside it
vgT = next(n for n in colG.ws.by_class("Vessel") if n.name == "NoBund")
app.copy_to_new(colG, str(vgT.id))
assert nc.find_staged(sidT, "NoBund") is not None
# nothing selected -> falls back to the generated New Study
nc.tree.selection_remove(*nc.tree.selection())
vmA = (colA.ws.by_class("Vessel") + colA.ws.by_class("Source"))[0]
app.copy_to_new(colA, str(vmA.id))
assert nc.find_staged("newstudy", vmA.name) is not None
# an explicit drop target still overrides the selection
sidO = nc.add_empty_study("Other Study")
nc.tree.selection_set(sidT)
vmA2 = next(n for n in colG.ws.by_class("Vessel") if n.name == "Bund")
app.copy_to_new(colG, str(vmA2.id), target=sidO)   # drop target wins
assert nc.find_staged(sidO, "Bund") is not None

# --- material collision: two fully-unfrozen materials don't duel over
#     install-artifact method/property diffs; real conflicts still do ---
coll = gui.App._collision
unf_a = {"composition": {"X": 1.0}, "chemicals": {"X": None},
         "methods": {"m1": "a", "m2": "b"}, "properties": {"p": (1.0,)}}
unf_b = {"composition": {"X": 1.0}, "chemicals": {"X": None},
         "methods": {"m1": "a"}, "properties": {}}
assert coll(unf_a, unf_b) == ([], [], []), "unfrozen-both artifacts must not duel"
# a composition difference still opens the duel, even unfrozen
c, v, n = coll(unf_a, {**unf_b, "composition": {"X": 2.0}})
assert c and not n, (c, n)
# frozen-both with a method difference: still a conflict (duel)
frz_a = {"composition": {"X": 1.0}, "chemicals": {"X": {"d": ("eq", (1.0,))}},
         "methods": {"m1": "a", "m2": "b"}, "properties": {}}
frz_b = {**frz_a, "methods": {"m1": "a"}}
c2, _, _ = coll(frz_a, frz_b)
assert c2 and any(x.startswith("method ") for x in c2), c2

# --- Clear Location: toggle flag, gating, and save round-trip ---
app.load("examples/Sample_Location.PSU")
colL = app.columns[-1]
vloc = next(v for v in colL.ws.by_class("Vessel") if v.name == "VesselLocation")
vnoloc = next(v for v in colL.ws.by_class("Vessel") if v.name == "VesselNoLocation")
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colL, str(vloc.id))
app.copy_to_new(colL, str(vnoloc.id))
s_loc = nc.find_staged("newstudy", vloc.name)
s_noloc = nc.find_staged("newstudy", vnoloc.name)
# a model with a location resolves; a zero-location one does not (gating)
nc.tree.selection_set(s_loc["iid"]); nc._compute_ctx(s_loc["iid"])
assert nc._location_ctx and any(x is s_loc for x in nc._location_ctx)
nc.tree.selection_set(s_noloc["iid"]); nc._compute_ctx(s_noloc["iid"])
assert nc._location_ctx is None, "no location -> no Clear Location"
# study-container level: propagates to the located model, skips the zero one
nc.tree.selection_set("newstudy"); nc._compute_ctx("newstudy")
assert nc._location_ctx and any(x is s_loc for x in nc._location_ctx) \
    and not any(x is s_noloc for x in nc._location_ctx)
# top-level Studies node: same propagation across every container
nc.tree.selection_set("Studies"); nc._compute_ctx("Studies")
assert nc._location_ctx and any(x is s_loc for x in nc._location_ctx)
# toggle sets the flag + marks the row; toggling again restores
nc.tree.selection_set(s_loc["iid"]); nc._compute_ctx(s_loc["iid"])
nc._toggle_location()
assert s_loc.get("clear_location") and "edited" in nc.tree.item(s_loc["iid"], "tags")
nc._compute_ctx(s_loc["iid"]); nc._toggle_location()
assert not s_loc.get("clear_location")
# clearing/restoring Location must NOT touch results (discharge or otherwise):
# stage the 8-wrapper results vessel, flag clear_location on it, and confirm
# every wrapper survives the save (the flag never sets strip_results, never
# adds an edit label, never stales a dependent)
app.copy_to_new(colR, str(vres.id))
s_res = nc.find_staged("newstudy", vres.name)
s_res["clear_location"] = True
assert not s_res.get("strip_results"), "clear_location must not imply strip"
assert not (s_res.get("edits") or {}), "clear_location must not add an edit"
# save clears the location on disk (-> 0/0); the untouched one keeps its coords
nc._compute_ctx(s_loc["iid"]); nc._toggle_location()
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wL = psu.parse(out_psu)
assert not psu.model_location(wL, psu.find_model(wL, vloc.name, "New Study"))[0]
# results vessel: all 8 wrappers intact — Location changes don't strip results
assert len(psu.result_wrappers(
    wL, psu.find_model(wL, vres.name, "New Study"))) == 8, "results must survive"
os.remove(out_psu)

# --- Parameters: default-vs-modified visibility + local params + transfer ---
app.load("examples/Sample_EmptyStudyGlobalParamChange.PSU")
colP = app.columns[-1]
expand_all_views(colP)
prow = next(i for i, v in colP.views.items() if v.kind == "params")
assert colP.tree.item(prow, "text") == "Global Parameters", \
    colP.tree.item(prow, "text")            # renamed from the file's "Parameters"
assert colP.tree.item(prow)["values"][0] == "1 modified", \
    colP.tree.item(prow)["values"]          # awareness on the top-level row
colP.tree.focus(prow); colP._expand(None)
cats = {colP.tree.item(c, "text"): c for c in colP.tree.get_children(prow)}
assert list(cats) == ["General Parameters"], \
    list(cats)                              # default-only categories hidden
colP.tree.focus(cats["General Parameters"]); colP._expand(None)
prows = {colP.tree.item(c, "text"): c
         for c in colP.tree.get_children(cats["General Parameters"])}
assert list(prows) == ["Max Release Duration"], \
    list(prows)                             # default fields hidden too
mrd = prows["Max Release Duration"]
assert str(colP.tree.item(mrd)["values"][0]) == "600"   # Tk coerces to int
assert "input" in colP.tree.item(mrd, "tags"), "modified param renders bold"
# a study with a local override shows its Local Parameters node (first);
# one without (the change file's study) does not
app.load("examples/Sample_EmptyStudyAddLocalParam.PSU")
colPL = app.columns[-1]
expand_all_views(colPL)
strow = next(i for i, v in colPL.views.items() if v.kind == "study")
colPL.tree.focus(strow); colPL._expand(None)
skids = colPL.tree.get_children(strow)
assert skids and colPL.tree.item(skids[0], "text") == "Local Parameters", \
    [colPL.tree.item(k, "text") for k in skids]
assert colPL.tree.item(skids[0])["values"][0] == "1 modified"
strow2 = next(i for i, v in colP.views.items() if v.kind == "study")
colP.tree.focus(strow2); colP._expand(None)
assert all(colP.tree.item(k, "text") != "Local Parameters"
           for k in colP.tree.get_children(strow2)), "empty local set stays hidden"
# an all-default global set is not expandable (defaults aren't shown)
prow_l = next(i for i, v in colPL.views.items() if v.kind == "params")
assert colPL.tree.item(prow_l)["values"][0] == "default"
assert not colPL.tree.get_children(prow_l), "no placeholder on an all-default set"

# --- local weathers (real sample): direct Project children render under
#     the study like Global Weathers; copies target studies like params ---
prj_l = next(n for n in colPL.ws.nodes.values() if n.cls == "Project")
app.load("examples/Sample_LocalWeathers.PSU")
colLW = app.columns[-1]
expand_all_views(colLW)
strowW = next(i for i, v in colLW.views.items()
              if v.kind == "study" and v.label == "Study")
colLW.tree.focus(strowW); colLW._expand(None)
srowsW = [colLW.tree.item(k, "text") for k in colLW.tree.get_children(strowW)]
assert srowsW == ["Local Weathers [1]", "000-000"], \
    srowsW   # grouped node first (bracket count), then models
lw_node = colLW.tree.get_children(strowW)[0]
wrow = colLW.tree.get_children(lw_node)[0]
assert colLW.tree.item(wrow, "text") == "New Weather"
colLW.tree.focus(wrow); colLW._expand(None)
wlabels = [colLW.tree.item(k, "text") for k in colLW.tree.get_children(wrow)]
assert wlabels[0] == "Wind Speed" and wlabels[-1] == "Note", wlabels
# copy with no target/selection -> Global Weathers; with a target -> LOCAL
app.close_new(app.newcol); app.new_file(); nc = app.newcol
lw_id = psu.local_weathers(
    colLW.ws, next(n for n in colLW.ws.nodes.values()
                   if n.cls == "Project" and n.name == "Study").id)[0].id
app.copy_to_new(colLW, str(lw_id))
assert nc.find_staged("Global Weathers", "New Weather") is not None
app.copy_to_new(colR, str(vres.id))            # colR template; model staged
app.copy_to_new(colLW, str(lw_id), target="newstudy")
s_lwx = nc.find_staged("newstudy", "New Weather")
assert s_lwx is not None and nc.tree.parent(s_lwx["iid"]) == "LWnewstudy", \
    "nested under the study's Local Weathers display row"
assert nc.tree.item("LWnewstudy", "text") == "Local Weathers"
assert nc.tree.get_children("newstudy")[0] == "LWnewstudy", \
    "study order: Local Weathers first, then models"
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wW = psu.parse(out_psu)
prjW = next(n for n in wW.nodes.values()
            if n.cls == "Project" and n.name == "New Study")
assert [x.name for x in psu.local_weathers(wW, prjW.id)] == ["New Weather"]
wfW = next(n for n in wW.nodes.values()
           if n.cls == "WeatherFolder" and n.parent == wW.root)
assert "New Weather" in [wW.nodes[c].name for c in wW.child_ids(wfW.id)], \
    "the untargeted copy lands in the global folder"
# ADDING a local weather doesn't invalidate existing results (per-weather
# results model; only a same-name replacement would per-weather strip)
assert len(psu.result_wrappers(
    wW, psu.find_model(wW, vres.name, "New Study"))) == 8
os.remove(out_psu)
# transfer: stage a results-carrying model (template ws) + foreign Parameters;
# save replaces the global set AND strips the model's stale results
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colR, str(vres.id))            # first -> colR.ws is template
app.copy_to_new(colP, prow)
# the whole-set copy folds into its modified categories — no nested set row
assert nc.find_staged("Parameters", "Global Parameters") is None
s_fold = nc.find_staged("Parameters", "General Parameters")
assert s_fold is not None and s_fold.get("attrs") is None
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wP = psu.parse(out_psu)
gsetP = next(n for n in wP.nodes.values()
             if n.cls == "ParameterSet" and n.parent == wP.root)
genP = next(c for c in psu.param_categories(wP, gsetP)
            if c.name == "General Parameters")
rowsP = {f.label: f for f in psu.param_rows(wP, genP)}
assert rowsP["Max Release Duration"].value == "600", "foreign params transferred"
assert psu.result_wrappers(wP, psu.find_model(wP, vres.name, "New Study")) == [], \
    "results computed under the replaced Parameters must be stripped"
os.remove(out_psu)

# --- merging same-named studies keeps the local-params donor (was silently
#     dropping the second study's Local Parameters) ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
sP = next(i for i, v in colP.views.items() if v.kind == "study")   # no locals
app.copy_to_new(colP, sP)
app.copy_to_new(colPL, strow)          # same name "Study", HAS local params
cidM = next(iter(nc.containers))
assert nc.containers[cidM]["ws"] is colPL.ws, "donor must upgrade on merge"
# a model landing in that container: its source study has no local params,
# the donor's do differ -> local change -> its results must strip
app.copy_to_new(colR, str(vres.id), target=cidM)
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wM = psu.parse(out_psu)
prjM = next(n for n in wM.nodes.values() if n.cls == "Project")
lpM = psu.local_params(wM, prjM.id)
assert lpM is not None and \
    [c.name for c in psu.param_categories(wM, lpM)] == ["Flammable Parameters"]
vM = psu.find_model(wM, vres.name, prjM.name)
assert vM is not None and psu.result_wrappers(wM, vM) == [], \
    "local params changed for the model's study -> results stripped"
os.remove(out_psu)

# --- granular parameter staging: category, single param, local-set source ---
kc = colP.copy_key(cats["General Parameters"])
assert kc and kc[0] == "params_cat", kc
kv = colP.copy_key(mrd)
assert kv and kv[0] == "params_val" and kv[1][1] == "MaxReleaseDuration", kv
lp_id = psu.local_params(colPL.ws, prj_l.id).id
klp = colPL.copy_key(str(lp_id))
assert klp and klp[0] == "params_set", klp
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colR, str(vres.id))            # colR = template (majority)
app.copy_to_new(colP, mrd)                     # single foreign param
# staged tree mirrors the source structure: category row -> the field row
s_pv = nc.find_staged("Parameters", "General Parameters")
assert s_pv is not None and s_pv["attrs"] == {"MaxReleaseDuration"}
nc.tree.focus(s_pv["iid"]); nc._expand(None)
pv_kids = [nc.tree.item(k, "text") for k in nc.tree.get_children(s_pv["iid"])]
assert pv_kids == ["Max Release Duration"], pv_kids
# a second copy of the same param dedups; the whole category upgrades it
assert not app.newcol.stage_params(colP.ws, "val",
                                   colP.copy_key(mrd)[1], "x")
app.copy_to_new(colP, cats["General Parameters"])
assert s_pv.get("attrs") is None, "whole-category copy upgrades the subset"
app.copy_to_new(colPL, str(lp_id))             # local set -> its category
assert nc.find_staged("Parameters", "Flammable Parameters") is not None
app.save_new()
wG = psu.parse(out_psu)
gsetG = next(n for n in wG.nodes.values()
             if n.cls == "ParameterSet" and n.parent == wG.root)
gcats = {c.cls: c for c in psu.param_categories(wG, gsetG)}
rG = {f.label: f for f in psu.param_rows(wG, gcats["GeneralRefData"])}
assert rG["Max Release Duration"] == \
    ("Max Release Duration", "600", "input"), rG["Max Release Duration"]
rF = {f.label: f for f in psu.param_rows(wG, gcats["FlammableMassRefData"])}
assert rF["LFL Frac To Finish"] == \
    ("LFL Frac To Finish", "0.4", "input"), rF["LFL Frac To Finish"]
assert psu.result_wrappers(wG, psu.find_model(wG, vres.name, "New Study")) == [], \
    "a parameter-value change must strip staged models' results"
os.remove(out_psu)

# --- per-study LOCAL parameter targeting: right-click targets the selected
#     study; drag target wins; the category lands as that study's Local
#     Parameters on save and strips its models' results ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
expand_all_views(colR)
srowR = next(i for i, v in colR.views.items() if v.kind == "study")
app.copy_to_new(colR, srowR)                   # colR study (kept path) + vres
cid_R = next(iter(nc.containers))
nc.tree.selection_set(cid_R)                   # highlighted study ->
app.copy_to_new(colP, mrd)                     # right-click copy goes LOCAL
s_lp = nc.find_staged(cid_R, "General Parameters")
assert s_lp is not None and s_lp["attrs"] == {"MaxReleaseDuration"}
assert nc.tree.parent(s_lp["iid"]) == f"LP{cid_R}", "nested under Local Parameters"
assert nc.tree.item(f"LP{cid_R}", "text") == "Local Parameters"
# a second study via explicit target (the drag path): local Flammable there
sid_O = nc.add_empty_study("Other")
lcat_id = psu.param_categories(colPL.ws,
                               psu.local_params(colPL.ws, prj_l.id))[0].id
app.copy_to_new(colPL, str(lcat_id), target=sid_O)
assert nc.find_staged(sid_O, "Flammable Parameters") is not None
gui.filedialog.asksaveasfilename = lambda **k: out_psu
app.save_new()
wL2 = psu.parse(out_psu)
prjs = {n.name: n for n in wL2.nodes.values() if n.cls == "Project"}
lS = psu.param_categories(wL2, psu.local_params(wL2, prjs["Study"].id))
assert [c.name for c in lS] == ["General Parameters"], lS
assert {f.label: f for f in psu.param_rows(wL2, lS[0])}["Max Release Duration"] \
    == ("Max Release Duration", "600", "input")
lO = psu.param_categories(wL2, psu.local_params(wL2, prjs["Other"].id))
assert [c.name for c in lO] == ["Flammable Parameters"], lO
assert {f.label: f for f in psu.param_rows(wL2, lO[0])}["LFL Frac To Finish"] \
    == ("LFL Frac To Finish", "0.4", "input")
assert psu.result_wrappers(wL2, psu.find_model(wL2, vres.name, "Study")) == [], \
    "local params changed for the study -> its models' results stripped"
os.remove(out_psu)

# --- Remove at any parameter-tree level: field row, LP display row, and
#     the Global Parameters group row ---
app.close_new(app.newcol); app.new_file(); nc = app.newcol
app.copy_to_new(colP, mrd)                     # global: General/{MRD}
s_g = nc.find_staged("Parameters", "General Parameters")
nc.tree.focus(s_g["iid"]); nc._expand(None)
frow = nc.tree.get_children(s_g["iid"])[0]     # the Max Release Duration row
assert nc._param_rm(frow) is not None and nc._param_rm("Parameters") is not None
nc.tree.selection_set(frow); nc.tree.focus(frow); nc._remove()
assert nc.find_staged("Parameters", "General Parameters") is None, \
    "removing the only staged attr removes the category item"
# subset shrink: whole category staged (1 attr here) plus a local one
app.copy_to_new(colP, cats["General Parameters"])
sid_rm = nc.add_empty_study("RmStudy")
app.copy_to_new(colPL, str(lcat_id), target=sid_rm)
lp_row_rm = f"LP{sid_rm}"
assert nc._param_rm(lp_row_rm) is not None
nc.tree.selection_set(lp_row_rm); nc.tree.focus(lp_row_rm); nc._remove()
assert nc.find_staged(sid_rm, "Flammable Parameters") is None \
    and not nc.tree.exists(lp_row_rm), "LP row removes its items and itself"
nc.tree.selection_set("Parameters"); nc.tree.focus("Parameters"); nc._remove()
assert not [s for s in nc.staged if s["group"] == "Parameters"], \
    "group-row Remove clears all staged global param items"

# --- the per-file "Results" checkbox: raw saved-results browser at the
#     bottom of the tree (Sample_SavedResults has one run+saved vessel) ---
app.load("examples/Sample_SavedResults.PSU")
colR, tR = app.columns[-1], app.columns[-1].tree
colR.show_results.set(True); colR.toggle_results()
assert tR.get_children("")[-1] == "RESULTS", "Results node sits at the bottom"
rmods = tR.get_children("RESULTS")
assert len(rmods) == 1 and tR.item("RESULTS", "text") == "Results [1]"
r_expand = lambda iid: (tR.focus(iid), colR._expand(None))
r_expand(rmods[0])
wraps = tR.get_children(rmods[0])
assert len(wraps) == 8 and all(w.startswith("RS") for w in wraps), wraps
r_expand(wraps[0])
kids = tR.get_children(wraps[0])
attrs = {tR.item(k, "text"): (tR.set(k, "cls"), tR.set(k, "state"))
         for k in kids if ".a" in k}
assert attrs["Weather"][0].startswith("→ ") and attrs["RunState"][0] == "5", attrs
payload = [k for k in kids if ".a" not in k]      # the wrapper's result node
assert payload, "wrapper expands to its payload node too"
r_expand(payload[0])
vals = {tR.item(k, "text"): tR.set(k, "cls") for k in tR.get_children(payload[0])}
assert any(a.startswith("Avg") for a in vals), vals   # raw on-disk result values
# right-click "Copy Values": full content from the FILE, not the truncated
# cells — an attr row copies every array element, a node its whole subtree
arow = [k for k in kids if ".a" in k and tR.item(k, "text") == "Info"][0]
assert colR.copy_values(arow).splitlines()[0].startswith("Info\t")
node_txt = colR.copy_values(payload[0])
assert node_txt.splitlines()[0].startswith("Discharge Results\t[DischargeResults]")
assert any(l.strip().startswith("AvgMassFlows") for l in node_txt.splitlines())
assert len(colR.copy_values("RESULTS").splitlines()) \
    >= len(colR.copy_values(wraps[0]).splitlines()) > len(node_txt.splitlines())
all_txt = colR.copy_values("RESULTS")
assert colR.clipboard_get().replace("\r\n", "\n") == all_txt, "lands on the clipboard"
assert colR._is_res("RESULTS") and colR._is_res(wraps[0]) and colR._is_res(arow) \
    and not colR._is_res("12"), "Copy Values is offered on Results rows only"
colR.show_results.set(False); colR.toggle_results()
assert not tR.exists("RESULTS"), "unchecking removes the Results node"

# --- units change re-renders staged sections without error ---
app.units_name.set(list(psu.UNIT_SYSTEMS)[-1]); app._on_units(None)

app.destroy()
print("new-file staging check OK")
