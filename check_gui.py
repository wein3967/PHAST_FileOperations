"""GUI smoke check (headless, no mainloop):  python check_gui.py

Covers New File staging (rendered subtrees, study containers, linked-material
auto-copy, multi-source iid namespacing), conflict duels (material + model),
bulk copy, multi-select right-click + drag-and-drop, drop targeting, A-Z
sorting, collapse-state preservation, Pure display rule, Bund section,
CellTip truncation logic, and the write_psu save round-trip. Dialogs are
monkeypatched; needs the examples/Sample_*.PSU fixtures."""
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
    labs = [nc.tree.item(c, "text").split(" (")[0] for c in nc.tree.get_children(grp)]
    assert st.name in labs, (st.name, labs)
# model renders like the source: Input/Discharge sections, fields inside
nc_expand(kids[0])
secs = nc.tree.get_children(kids[0])
assert [nc.tree.item(s, "text") for s in secs] == ["Input", "Discharge", "Bund"], secs
nc_expand(secs[0])
flds = [nc.tree.item(f, "text") for f in nc.tree.get_children(secs[0])]
assert "Type" in flds and any(f.startswith("Material") for f in flds), flds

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

# same-named model from a second parse of the file -> duel; "Keep staged"
app.load("examples/Sample_MoleMassBasis.PSU")
colF = app.columns[-1]
m2 = next(n for n in colF.ws.by_class("Vessel") + colF.ws.by_class("Source")
          if n.name == m.name)
fake_show_compare.choice = 0
app.copy_to_new(colF, str(m2.id))
assert len(duels) == 1 and duels[0][3] == ("Keep staged", "Use new")
kept = nc.find_staged("newstudy", m.name)
assert kept["ws"] is colA.ws, "keep-staged must not replace"
assert len(nc.tree.get_children("newstudy")) == 1
# duel rows carry both columns' cells (compare-window format)
(h1, c1), (h2, c2) = duels[0][2]
assert h1.startswith("Staged") and h2.startswith("New") and c1 and c2

# duel again; "Use new" -> replaced, renders, material still staged
fake_show_compare.choice = 1
app.copy_to_new(colF, str(m2.id))
assert nc.find_staged("newstudy", m.name)["ws"] is colF.ws, "use-new must replace"
assert len(nc.tree.get_children("newstudy")) == 1
row = nc.tree.get_children("newstudy")[0]
nc_expand(row)
assert [nc.tree.item(s, "text") for s in nc.tree.get_children(row)] == ["Input", "Discharge", "Bund"]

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
assert tipper.text(root_iid, "#0") == colA.tree.item(root_iid, "text")
assert tipper.text(root_iid, "#1") == str(colA.tree.item(root_iid, "values")[0])
long_iid = colA.tree.insert("", "end", text="X" * 200, values=("Y" * 200,))
colA.tree.column("#0", width=40)
colA.tree.column("cls", width=40)
assert tipper.truncated(long_iid, "#0", tipper.text(long_iid, "#0"))
assert tipper.truncated(long_iid, "#1", tipper.text(long_iid, "#1"))
colA.tree.column("cls", width=3000)
assert not tipper.truncated(long_iid, "#1", tipper.text(long_iid, "#1"))
colA.tree.delete(long_iid)
class _Ev: x = y = x_root = y_root = 5
# narrow column -> hover shows a tip; wide -> hover hides it
colA.tree.column("#0", width=10)
tipper._motion(_Ev())
assert tipper.tip is not None, "tip should appear over a truncated cell"
colA.tree.column("#0", width=3000)
tipper.cell = (None, None)   # force re-evaluation of the same cell
tipper._motion(_Ev())
assert tipper.tip is None, "tip should hide when the cell fits"
# headings: truncation detection against the heading font
colA.tree.heading("cls", text="A very long column heading indeed")
colA.tree.column("cls", width=30)
assert tipper.truncated("", "#1", "A very long column heading indeed", heading=True)
colA.tree.column("cls", width=3000)
assert not tipper.truncated("", "#1", "A very long column heading indeed", heading=True)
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

# --- units change re-renders staged sections without error ---
app.units_name.set(list(psu.UNIT_SYSTEMS)[-1]); app._on_units(None)

app.destroy()
print("new-file staging check OK")
