"""Minimal GUI to browse PHAST (*.PSU) workspaces and preview a transfer set.

Load one or more files, each shown as its own tree column; a "New File" column
stages copied objects (rendered exactly like their source, reading from the
source workspace) for the writer milestone. Writing to disk is not built yet.

Stdlib only (tkinter). Run:  python gui.py [file1.PSU file2.PSU ...]
"""
from __future__ import annotations
import sys
from collections import Counter
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont

from phast import psu

# Type-column label for each curated row kind and each raw class below it.
KIND_LABEL = {"group": "", "study": "Study", "pure": "Pure material",
              "mixture": "Mixture", "weather": "Weather folder", "params": "Parameters"}
FRIENDLY = {
    # Vessel (true model) and Source (discharge object) are shown by their PHAST
    # class names on purpose, so they fall through to the raw class here.
    "Weather": "Weather", "ModelMaterial": "Material", "component": "Chemical",
    "stream": "Stream", "streamType": "Material", "phase": "Phase",
}
# A model's expandable field sections: iid prefix -> field builder.
SECTION_FN = {"IN": psu.model_inputs, "DG": psu.model_discharge,
              "BD": lambda ws, n, units: psu.model_bund(ws, n, units)[1]}


class CellTip:
    """Hover tooltip showing a Treeview cell's full text whenever the column is
    too narrow to display it. Attach once per tree; covers the #0 tree column,
    every value column, and the column headings."""

    def __init__(self, tree: ttk.Treeview):
        self.tree = tree
        self.tip = None
        self.cell = (None, None)
        self._bold = None   # lazy bold copy of the default font, for "input" rows
        tree.bind("<Motion>", self._motion, add="+")
        for seq in ("<Leave>", "<ButtonPress>", "<MouseWheel>"):
            tree.bind(seq, lambda e: self._hide(), add="+")

    def text(self, iid, col) -> str:
        """The full text of a cell; col is a display id ('#0', '#1', ...)."""
        if col == "#0":
            return self.tree.item(iid, "text")
        vals = self.tree.item(iid, "values")
        i = int(col[1:]) - 1
        return str(vals[i]) if 0 <= i < len(vals) else ""

    def truncated(self, iid, col, text, heading=False) -> bool:
        """Whether the rendered text is wider than its column. The #0 indent is
        approximated at 20 px per level plus the expander."""
        if heading:
            try:
                f = tkfont.nametofont("TkHeadingFont")
            except tk.TclError:
                f = tkfont.nametofont("TkDefaultFont")
            return f.measure(text) + 16 > self.tree.column(col, "width")
        if "input" in self.tree.item(iid, "tags"):   # bold rows render wider
            if self._bold is None:
                self._bold = tkfont.nametofont("TkDefaultFont").copy()
                self._bold.configure(weight="bold")
            f = self._bold
        else:
            f = tkfont.nametofont("TkDefaultFont")
        pad = 24
        if col == "#0":
            depth, p = 1, self.tree.parent(iid)
            while p:
                depth, p = depth + 1, self.tree.parent(p)
            pad += 20 * depth
        return f.measure(text) + pad > self.tree.column(col, "width")

    def _motion(self, e):
        heading = self.tree.identify_region(e.x, e.y) == "heading"
        iid = "" if heading else self.tree.identify_row(e.y)
        col = self.tree.identify_column(e.x)
        cell = ("<heading>" if heading else iid, col)
        if cell == self.cell:
            return
        self.cell = cell
        self._hide()
        if not col or not (iid or heading):
            return
        text = (self.tree.heading(col, "text") if heading
                else self.text(iid, col))
        if not text or not self.truncated(iid, col, text, heading):
            return
        self.tip = tw = tk.Toplevel(self.tree)
        tw.wm_overrideredirect(True)   # no title bar: a floating label
        tk.Label(tw, text=text, background="#ffffe0", relief="solid",
                 borderwidth=1, justify="left", wraplength=480).pack()
        tw.wm_geometry(f"+{e.x_root + 12}+{e.y_root + 12}")

    def _hide(self):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class DragCopy:
    """Drag a copyable row from a loaded (read-only) column and drop it on the
    New File column to copy it — the same pipeline as right-click "Copy to new
    file" (linked materials, dedup and conflict duels included). Arms only
    after a small movement so click / select / expand / context-menu behave as
    before; multi-selected rows drag together. Intra-app only, and the New
    File column is the only drop target — loaded PSUs are never modified."""

    ARM_PX = 6

    def __init__(self, col, app):
        self.col, self.app = col, app
        self.press = None    # (x_root, y_root, iid) of the pressed row
        self.sel0 = ()       # selection at press time (ttk's own Button-1
        self.ids = ()        # handler collapses it before B1-Motion fires)
        self.ghost = None
        t = col.tree
        t.bind("<ButtonPress-1>", self._press, add="+")
        t.bind("<B1-Motion>", self._motion, add="+")
        t.bind("<ButtonRelease-1>", self._release, add="+")

    def _press(self, e):
        iid = self.col.tree.identify_row(e.y)
        self.press = (e.x_root, e.y_root, iid) if iid else None
        self.sel0 = self.col.tree.selection() if iid else ()

    def _motion(self, e):
        if self.press is None:
            return None
        if self.ghost is None:
            x0, y0, iid = self.press
            if abs(e.x_root - x0) + abs(e.y_root - y0) < self.ARM_PX:
                return None
            ids = self.sel0 if iid in self.sel0 else (iid,)
            self.ids = tuple(i for i in ids if self.col.copy_key(i))
            if not self.ids:     # nothing copyable under the cursor
                self.press = None
                return None
            if len(self.ids) > 1:   # restore what ttk's press handler collapsed
                self.col.tree.selection_set(self.ids)
            text = (self.col.tree.item(self.ids[0], "text") if len(self.ids) == 1
                    else f"{len(self.ids)} items")
            self.ghost = tw = tk.Toplevel(self.col)
            tw.wm_overrideredirect(True)
            tk.Label(tw, text=f"⧉ {text}", background="#e8f0fe",
                     relief="solid", borderwidth=1).pack()
        self.ghost.wm_geometry(f"+{e.x_root + 12}+{e.y_root + 12}")
        return "break"   # suppress rubber-band selection while dragging

    def _on_newcol(self, e) -> bool:
        """Whether the pointer is over the New File column (walk the widget
        under the cursor up its master chain)."""
        nc = self.app.newcol
        w = self.col.tree.winfo_containing(e.x_root, e.y_root)
        while w is not None and nc is not None:
            if w is nc:
                return True
            w = w.master
        return False

    def _drop_row(self, e):
        """The study-container iid under the cursor in the New File tree (the
        container row itself or anything inside it), else None — lets a dragged
        Vessel/Source target a specific Study."""
        nc = self.app.newcol
        row = nc.tree.identify_row(e.y_root - nc.tree.winfo_rooty())
        while row:
            if row in nc.containers:
                return row
            row = nc.tree.parent(row)
        return None

    def _release(self, e):
        armed, ids = self.ghost is not None, self.ids
        if self.ghost is not None:
            self.ghost.destroy()
        self.ghost, self.press, self.ids = None, None, ()
        if armed and self._on_newcol(e):
            target = self._drop_row(e)
            for i in ids:
                self.app.copy_to_new(self.col, i, target)


class TreeColumn(ttk.Frame):
    """Tree machinery shared by FileColumn and NewFileColumn: curated-row
    insertion and lazy expansion (psu.outline Views on top, raw containment
    tree below). Subclasses build their header first, then call _build_tree().

    The _mk/_body/_enter hooks namespace row iids so NewFileColumn can host
    subtrees from several source workspaces in one tree; in FileColumn they
    are identity (one workspace, bare iids).
    """

    COLUMNS = (("cls", "Type", 180, True), ("mole", "Mole %", 70, False),
               ("mass", "Mass %", 70, False))

    def __init__(self, master, units):
        super().__init__(master)
        self.ws: psu.Workspace | None = None   # workspace rows currently render from
        self.units = units
        self.views: dict[str, psu.View] = {}   # iid -> View, for curated rows
        self._vc = 0

    def _build_tree(self, selectmode="extended"):
        self.tree = ttk.Treeview(self, columns=[c[0] for c in self.COLUMNS],
                                 selectmode=selectmode, height=30)
        self.tree.heading("#0", text="Name")
        for cid, hdg, width, stretch in self.COLUMNS:
            self.tree.heading(cid, text=hdg)
            self.tree.column(cid, width=width, anchor="e", stretch=stretch)
        # green = unfrozen (uses PHAST defaults), red = frozen (saved in file).
        self.tree.tag_configure("unfrozen", foreground="#0a7d28")
        self.tree.tag_configure("frozen", foreground="#b00020")
        # amber = a composition that doesn't sum to ~100% (data-quality check).
        self.tree.tag_configure("check", foreground="#b26a00")
        # Field styling: green = left at PHAST default; bold = user-entered value.
        self.tree.tag_configure("default", foreground="#0a7d28")
        _bold = tkfont.nametofont("TkDefaultFont").copy()
        _bold.configure(weight="bold")
        self.tree.tag_configure("input", font=_bold)
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewOpen>>", self._expand)
        self.celltip = CellTip(self.tree)   # full text on hover when truncated

    # --- iid namespacing hooks (identity here; see NewFileColumn) ---
    def _mk(self, body: str) -> str:
        return body

    def _body(self, iid: str) -> str:
        return iid

    def _enter(self, iid: str):
        pass

    # --- inserting rows ---
    def _new_iid(self) -> str:
        self._vc += 1
        return self._mk(f"v{self._vc}")

    def _placeholder(self, iid: str, has_children: bool):
        if has_children:
            self.tree.insert(iid, "end", iid=iid + ".__", text="…")

    def _insert_view(self, parent: str, view: psu.View) -> str:
        iid = self._new_iid()
        self.views[iid] = view
        type_text = KIND_LABEL.get(view.kind, view.kind)
        vals, tags = None, ()
        if view.frozen is not None:  # a pure material
            type_text = "Pure — frozen" if view.frozen else "Pure — unfrozen (uses defaults)"
            tags = ("frozen",) if view.frozen else ("unfrozen",)
        elif view.kind == "mixture" and view.real_id is not None:
            type_text = psu.material_rows(self.ws, self.ws.nodes[view.real_id])[0]  # basis
            tags = ("check",) if "sums to" in type_text else ()
            # label the table columns on the mixture row itself: "Basis" under the
            # entered basis, "Calc." under the derived one (blank on a summation
            # miss, where the opposite basis can't be derived)
            if type_text.startswith(("mole", "mass")):
                calc = "" if "sums to" in type_text else "Calc."
                mole, mass = (("Basis", calc) if type_text.startswith("mole")
                              else (calc, "Basis"))
                vals = (type_text, mole, mass)
        text = f"{view.label} ({view.count})" if view.count is not None else view.label
        self.tree.insert(parent, "end", iid=iid, text=text,
                         values=vals or (type_text,), tags=tags)
        if view.kind == "pure":   # a Pure shows only its note, never its raw subtree
            has = view.real_id is not None and \
                bool(psu.note(self.ws, self.ws.nodes[view.real_id]))
        else:
            has = bool(view.children) if view.children is not None \
                else (view.real_id is not None and bool(self.ws.child_ids(view.real_id)))
        self._placeholder(iid, has)
        return iid

    def _insert_real(self, parent: str, nid: int) -> str:
        n = self.ws.nodes[nid]
        typ = FRIENDLY.get(n.cls, n.cls)
        if n.cls == "Source":
            typ = "Source (from vessel)" if psu.is_linked_source(self.ws, n) else "Source (manual)"
        iid = self._mk(str(nid))
        self.tree.insert(parent, "end", iid=iid, text=n.name or "(unnamed)", values=(typ,))
        self._placeholder(iid, bool(self.ws.child_ids(nid)))
        return iid

    def _insert_weather(self, parent: str, node):
        for j, fld in enumerate(psu.weather_fields(self.ws, node, self.units)):
            self.tree.insert(parent, "end", iid=f"{parent}.w{j}", text=fld.label,
                             values=(fld.value,))

    def _insert_fields(self, parent: str, fields, model_id=None):
        for j, fld in enumerate(fields):
            if fld.label == "Material" and model_id is not None:
                mat = self._mk(f"MAT{model_id}")
                tags = ("check",) if "sums to" in fld.value else ()
                # Basis/Calc. column labels; normalized view always derives the
                # opposite basis, so Calc. applies even on a summation miss
                vals = (fld.value,)
                if "(mole %" in fld.value or "(mass %" in fld.value:
                    mole, mass = (("Basis", "Calc.") if "(mole %" in fld.value
                                  else ("Calc.", "Basis"))
                    vals = (fld.value, mole, mass)
                rows = psu.model_material(self.ws, self.ws.nodes[model_id])[1]
                text = f"Material ({len(rows) - 1})" if rows else "Material"  # minus Note
                self.tree.insert(parent, "end", iid=mat, text=text,
                                 values=vals, tags=tags)
                self.tree.insert(mat, "end", iid=mat + ".__", text="…")  # expandable
            else:
                self.tree.insert(parent, "end", iid=f"{parent}.{j}", text=fld.label,
                                 values=(fld.value,), tags=(fld.state,) if fld.state else ())

    def _expand(self, _event):
        iid = self.tree.focus()
        kids = self.tree.get_children(iid)
        if not (kids and kids[0].endswith(".__")):
            return
        self.tree.delete(kids[0])
        self._enter(iid)
        body = self._body(iid)
        # Material node under Input: components A-Z as a normalized mole/mass
        # table (what the model effectively uses); Note row shows in Type column.
        if body.startswith("MAT") and body[3:].isdigit():
            _, comps = psu.model_material(self.ws, self.ws.nodes[int(body[3:])])
            for k, r in enumerate(comps):
                vals = ("", r[1], r[2]) if len(r) == 3 else (r[1],)
                self.tree.insert(iid, "end", iid=f"{iid}.{k}", text=r[0], values=vals)
            return
        # Field sections under a model: IN = Input, DG = Discharge, BD = Bund.
        if body[:2] in SECTION_FN and body[2:].isdigit():
            node = self.ws.nodes[int(body[2:])]
            self._insert_fields(iid, SECTION_FN[body[:2]](self.ws, node, self.units),
                                model_id=int(body[2:]) if body[:2] == "IN" else None)
            return
        view = self.views.get(iid)
        if view is not None and view.children is not None:
            for cv in view.children:
                self._insert_view(iid, cv)
            return
        real_id = view.real_id if view is not None else int(body)
        node = self.ws.nodes.get(real_id)
        # A top-level Mixture expands to its composition (like the Material node),
        # not its raw stream/component/property sub-nodes. dual=True: component
        # rows are (name, mole %, mass %) triples filling the table columns
        # (opposite basis "-" when the composition is incomplete); the Note row
        # stays a pair and shows in the Type column like other field rows.
        if view is not None and view.kind == "mixture":
            for k, r in enumerate(psu.material_rows(self.ws, node, dual=True)[1]):
                vals = ("", r[1], r[2]) if len(r) == 3 else (r[1],)
                self.tree.insert(iid, "end", iid=f"{iid}.{k}", text=r[0], values=vals)
            return
        # A Pure shows only its user note; the raw stream/component/property
        # subtree is intentionally hidden.
        if view is not None and view.kind == "pure":
            txt = psu.note(self.ws, node)
            if txt:
                self.tree.insert(iid, "end", iid=f"{iid}.n", text="Note", values=(txt,))
            return
        # A Weather node expands to its curated fields, not its WeatherParameters child.
        if node is not None and node.cls == "Weather":
            self._insert_weather(iid, node)
            return
        # A Vessel/Source expands to Input + Discharge + Bund sections, not raw
        # children; the Bund row resolves Yes/No in the Type column.
        if node is not None and node.cls in ("Vessel", "Source"):
            bund = "Yes" if psu.model_bund(self.ws, node)[0] else "No"
            for pref, label, val in (("IN", "Input", ""), ("DG", "Discharge", ""),
                                     ("BD", "Bund", bund)):
                sid = self._mk(f"{pref}{real_id}")
                self.tree.insert(iid, "end", iid=sid, text=label, values=(val,))
                self.tree.insert(sid, "end", iid=sid + ".__", text="…")
            return
        # A Study shows its models A-Z, without the Local Parameters node.
        if node is not None and node.cls == "Project":
            for m in psu.study_models(self.ws, real_id):
                self._insert_real(iid, m.id)
            return
        for cid in self.ws.child_ids(real_id):
            self._insert_real(iid, cid)

    def _walk(self, parent=""):
        for c in self.tree.get_children(parent):
            yield c
            yield from self._walk(c)

    def rerender(self):
        """Rebuild any already-open Input/Discharge sections (after a units or
        material-database change). Material nodes collapse and refresh on reopen."""
        for iid in list(self._walk()):
            kids = self.tree.get_children(iid)
            if not (kids and not kids[0].endswith(".__")):   # only expanded sections
                continue
            self._enter(iid)
            body = self._body(iid)
            if body[:2] in SECTION_FN and body[2:].isdigit():
                self.tree.delete(*kids)
                node = self.ws.nodes[int(body[2:])]
                self._insert_fields(iid, SECTION_FN[body[:2]](self.ws, node, self.units),
                                    model_id=int(body[2:]) if body[:2] == "IN" else None)
            elif body.isdigit() and self.ws is not None \
                    and self.ws.nodes.get(int(body), None) \
                    and self.ws.nodes[int(body)].cls == "Weather":
                self.tree.delete(*kids)
                self._insert_weather(iid, self.ws.nodes[int(body)])

    def set_units(self, units):
        self.units = units
        self.rerender()


class FileColumn(TreeColumn):
    """One loaded workspace shown as a lazily-populated, curated tree.

    Top levels come from psu.outline() (synthetic Studies/Materials/... rows);
    below those we fall back to the raw containment tree.
    """

    def __init__(self, master, ws: psu.Workspace, on_select, units,
                 on_close=None, on_move=None, on_compare=None, on_copy=None):
        super().__init__(master, units)
        self.ws = ws
        self.on_select = on_select

        hdr = ttk.Frame(self)
        hdr.pack(fill="x")
        ttk.Label(hdr, text=ws.path.split("\\")[-1].split("/")[-1],
                  font=("", 9, "bold")).pack(side="left")
        if on_close:   # pack right-to-left: [◀][▶][✕] at the right edge
            ttk.Button(hdr, text="✕", width=2,
                       command=lambda: on_close(self)).pack(side="right")
        if on_move:
            ttk.Button(hdr, text="▶", width=2,
                       command=lambda: on_move(self, +1)).pack(side="right")
            ttk.Button(hdr, text="◀", width=2,
                       command=lambda: on_move(self, -1)).pack(side="right")
        self._build_tree()
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        if on_compare or on_copy:   # right-click a row -> context menu
            self._cmp_key = None
            self._copy_iids = ()
            self._menu = tk.Menu(self, tearoff=0)
            if on_compare:
                self._menu.add_command(label="Compare across files",
                                       command=lambda: on_compare(self._cmp_key))
            if on_copy:
                self._menu.add_command(
                    label="Copy to new file",
                    command=lambda: [on_copy(self, i) for i in self._copy_iids])
            self.tree.bind("<Button-3>", self._popup)

        for v in psu.outline(ws):
            self._insert_view("", v)

    def compare_key(self, iid):
        """('material', name) or ('model', (name, study)) if this row is a
        comparable node (Pure/Mixture view or Vessel/Source), else None."""
        v = self.views.get(iid)
        if v is not None and v.kind in ("mixture", "pure"):
            return ("material", v.label)
        if iid.isdigit() and self.ws.nodes[int(iid)].cls in ("Vessel", "Source"):
            n = self.ws.nodes[int(iid)]
            return ("model", (n.name, psu.study_of(self.ws, n)))
        return None

    def copy_key(self, iid):
        """Truthy if this row can be staged into the New File column: a Study,
        Pure, Mixture or Parameters view, a Vessel/Source/Weather node, or the
        whole Materials / Global Weathers group (bulk copy)."""
        v = self.views.get(iid)
        if v is not None and v.kind in ("study", "pure", "mixture", "params"):
            return (v.kind, v)
        if v is not None and v.kind == "group" and v.label == "Materials":
            return ("Materials", v)
        if v is not None and v.kind == "weather":   # the Global Weathers folder
            return ("Weathers", v)
        if iid.isdigit():
            n = self.ws.nodes[int(iid)]
            if n.cls in ("Vessel", "Source", "Weather"):
                return (n.cls, n)
        return None

    def copy_targets(self, iid) -> tuple:
        """The copyable rows a right-click (or drag) on iid stands for: the
        whole multi-selection when iid is part of it, else iid alone."""
        sel = self.tree.selection()
        ids = sel if iid in sel else (iid,)
        return tuple(i for i in ids if self.copy_key(i) is not None)

    def _popup(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self._cmp_key = self.compare_key(iid)
        self._copy_iids = self.copy_targets(iid)
        if self._cmp_key is None and not self._copy_iids:
            return
        if iid not in self.tree.selection():   # keep a multi-selection intact
            self.tree.selection_set(iid)
            self.tree.focus(iid)
        for label, ok in (("Compare across files", self._cmp_key is not None),
                          ("Copy to new file", bool(self._copy_iids))):
            try:
                self._menu.entryconfig(label, state="normal" if ok else "disabled")
            except tk.TclError:
                pass   # entry absent when its callback wasn't wired
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def selected_ids(self) -> list[int]:
        out: list[int] = []
        for i in self.tree.selection():
            if i in self.views:
                out.extend(self.views[i].ids)
            elif i.isdigit():          # a real node row (field rows "f.." are skipped)
                out.append(int(i))
        return out


class NewFileColumn(TreeColumn):
    """Staging area for a file to be written: fixed top-level groups (Studies /
    Materials → Pures + Mixtures / Global Weathers / Parameters), filled via
    right-click "Copy to new file" in any loaded column.

    Staged subtrees render exactly like their source column (same lazy
    expansion), reading from the source workspace — each staged item's rows are
    namespaced "k|..." so several sources coexist in one tree. Copied models
    live under a generated "New Study" group node. `staged` (group / label /
    source ws / ids) is the writer's future input — nothing hits disk yet.
    Right-click a staged row to remove it."""

    COLUMNS = TreeColumn.COLUMNS + (("src", "From", 120, False),)
    GROUPS = ("Studies", "Materials", "Global Weathers", "Parameters")

    def __init__(self, master, units, on_close, on_save=None):
        super().__init__(master, units)
        self.staged: list[dict] = []
        self.containers: dict[str, dict] = {}   # study-container iid -> meta
        self._src: dict[int, psu.Workspace] = {}   # namespace k -> source ws
        self._k = 0     # staged-item counter
        self._sc = 0    # study-container counter
        self._cur = 0   # namespace in effect while inserting/expanding

        hdr = ttk.Frame(self)
        hdr.pack(fill="x")
        ttk.Label(hdr, text="New File", font=("", 9, "bold")).pack(side="left")
        ttk.Button(hdr, text="✕", width=2,
                   command=lambda: on_close(self)).pack(side="right")
        if on_save:
            ttk.Button(hdr, text="Save…",
                       command=lambda: on_save(self)).pack(side="right")
        self._build_tree(selectmode="browse")
        # everything starts collapsed and stays as the user toggles it; staging
        # never opens a row (new rows are inserted closed)
        for g in self.GROUPS:
            self.tree.insert("", "end", iid=g, text=f"{g} (0)")
        for g in ("Pures", "Mixtures"):
            self.tree.insert("Materials", "end", iid=g, text=f"{g} (0)")
        self.tree.item("Materials", text="Materials")
        self._menu = tk.Menu(self, tearoff=0)
        self._menu.add_command(label="Remove", command=self._remove)
        self.tree.bind("<Button-3>", self._popup)

    # --- iid namespacing: staged item k prefixes all its rows "k|..." ---
    def _mk(self, body: str) -> str:
        return f"{self._cur}|{body}"

    def _body(self, iid: str) -> str:
        head, sep, rest = iid.partition("|")
        return rest if sep and head.isdigit() else iid

    def _enter(self, iid: str):
        head, sep, _ = iid.partition("|")
        if sep and head.isdigit():
            self._cur = int(head)
            self.ws = self._src[self._cur]

    # --- staging ---
    def find_staged(self, group, label) -> dict | None:
        low = label.lower()
        return next((s for s in self.staged
                     if s["group"] == group and s["label"].lower() == low), None)

    def _stage(self, ws, group, label, fname, ids, insert_fn) -> bool:
        """Stage one item under a group row; False if already staged (by name)."""
        if self.find_staged(group, label) is not None:
            return False
        self._k += 1
        self._cur = self._k
        self._src[self._k] = ws
        self.ws = ws
        iid = insert_fn(group)
        self.tree.set(iid, "src", fname)
        self.staged.append({"group": group, "label": label, "ws": ws,
                            "ids": list(ids), "iid": iid, "src": fname})
        self._recount(group)
        self._sort_group(group)
        return True

    def _sort_group(self, group):
        """Keep staged rows A-Z under Studies, inside every study container
        (incl. the generated New Study), and under Pures / Mixtures."""
        if group not in ("Studies", "Pures", "Mixtures") \
                and group not in self.containers:
            return
        label = {s["iid"]: s["label"] for s in self.staged}
        key = lambda i: label.get(i, self.tree.item(i, "text")).lower()
        for pos, i in enumerate(sorted(self.tree.get_children(group), key=key)):
            self.tree.move(i, group, pos)

    def stage_view(self, ws, view: psu.View, fname, group) -> bool:
        """Stage a curated View (study / pure / mixture / params)."""
        return self._stage(ws, group, view.label, fname, view.ids,
                           lambda g: self._insert_view(g, view))

    def stage_node(self, ws, node, fname, group) -> bool:
        """Stage a real node (Vessel/Source under a study group, or Weather)."""
        return self._stage(ws, group, node.name, fname, [node.id],
                           lambda g: self._insert_real(g, node.id))

    def add_study(self, ws, view: psu.View, fname) -> str:
        """A staged Study container named after the source study; its models
        are staged into it individually (so they can be targeted, removed and
        dueled one by one). Same-named studies merge into one container."""
        low = view.label.lower()
        for iid, c in self.containers.items():
            if c["label"].lower() == low:
                return iid
        self._sc += 1
        iid = f"study{self._sc}"
        self.tree.insert("Studies", "end", iid=iid, text=view.label, values=("Study",))
        self.tree.set(iid, "src", fname)
        self.containers[iid] = {"label": view.label, "ws": ws,
                                "ids": list(view.ids), "src": fname}
        self._recount("Studies")
        self._sort_group("Studies")
        return iid

    def default_study(self) -> str:
        """The generated study container models land in when no target study is
        given (the source's own study grouping is not copied)."""
        if "newstudy" not in self.containers:
            self.tree.insert("Studies", 0, iid="newstudy", text="New Study",
                             values=("Study",))
            self.containers["newstudy"] = {"label": "New Study", "ws": None,
                                           "ids": [], "src": ""}
            self._recount("Studies")
            self._sort_group("Studies")
        return "newstudy"

    def _recount(self, group):
        base = self.tree.item(group, "text").rsplit(" (", 1)[0]
        self.tree.item(group, text=f"{base} ({len(self.tree.get_children(group))})")

    def _popup(self, event):
        iid = self.tree.identify_row(event.y)
        if iid not in self.containers \
                and not any(s["iid"] == iid for s in self.staged):
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def _remove(self):
        iid = self.tree.focus()
        if iid in self.containers:
            self.remove_container(iid)
            return
        s = next((s for s in self.staged if s["iid"] == iid), None)
        if s is not None:
            group = self.tree.parent(s["iid"])
            self.remove_staged(s)
            if group == "newstudy" and not self.tree.get_children(group):
                self.remove_container(group)   # emptied generated study vanishes

    def remove_container(self, iid):
        """Remove a study container and every model staged inside it."""
        for s in [s for s in self.staged if s["group"] == iid]:
            self.staged.remove(s)
            self.views.pop(s["iid"], None)
        del self.containers[iid]
        self.tree.delete(iid)
        self._recount("Studies")

    def remove_staged(self, s: dict):
        group = self.tree.parent(s["iid"])
        self.staged.remove(s)
        self.views.pop(s["iid"], None)
        self.tree.delete(s["iid"])
        self._recount(group)


class App(tk.Tk):
    def __init__(self, paths):
        super().__init__()
        self.title("PHAST File Operations")
        self.geometry("1100x700")
        self.columns: list[FileColumn] = []
        self.newcol: NewFileColumn | None = None

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="Open PSU…", command=self.open_file).pack(side="left")
        ttk.Button(bar, text="New File", command=self.new_file).pack(side="left", padx=4)
        ttk.Button(bar, text="Material DB…", command=self.load_matdb).pack(side="left")
        ttk.Label(bar, text="  Units:").pack(side="left")
        self.units_name = tk.StringVar(value=next(iter(psu.UNIT_SYSTEMS)))
        combo = ttk.Combobox(bar, textvariable=self.units_name, state="readonly",
                             values=list(psu.UNIT_SYSTEMS), width=48)
        combo.pack(side="left", padx=4)
        combo.bind("<<ComboboxSelected>>", self._on_units)

        self.paned = ttk.PanedWindow(self, orient="horizontal")
        self.paned.pack(fill="both", expand=True)

        self.info = tk.Text(self, height=10, wrap="word")
        self.info.pack(fill="x")
        self.info.insert("1.0", "Select objects in any column to preview the transfer set.")

        for p in paths:
            self.load(p)

    def open_file(self):
        for p in filedialog.askopenfilenames(filetypes=[("PHAST workspace", "*.PSU"),
                                                        ("All", "*.*")]):
            self.load(p)

    def _on_units(self, _event):
        units = psu.UNIT_SYSTEMS[self.units_name.get()]
        for col in self.columns:
            col.set_units(units)
        if self.newcol is not None:
            self.newcol.set_units(units)

    def load_matdb(self):
        p = filedialog.askopenfilename(title="Load PHAST material database",
                                       filetypes=[("PHAST material DB", "*.xpu *.psu *.PSU *.XPU"),
                                                  ("All", "*.*")])
        if p:
            psu.load_material_db(p)          # merges MWs for basis detection
            for col in self.columns:
                col.rerender()
            if self.newcol is not None:
                self.newcol.rerender()

    def load(self, path: str):
        ws = psu.parse(path)
        col = FileColumn(self.paned, ws, self.refresh, psu.UNIT_SYSTEMS[self.units_name.get()],
                         on_close=self.close_column, on_move=self.move_column,
                         on_compare=self.compare, on_copy=self.copy_to_new)
        if self.newcol is not None:   # keep the New File column pinned far right
            self.paned.insert(len(self.columns), col)
        else:
            self.paned.add(col, weight=1)
        self.columns.append(col)
        DragCopy(col, self)   # drag rows onto the New File column to copy

    # --- New File staging (the writer's input; nothing hits disk yet) ---
    def new_file(self):
        if self.newcol is None:
            self.newcol = NewFileColumn(self.paned, psu.UNIT_SYSTEMS[self.units_name.get()],
                                        on_close=self.close_new,
                                        on_save=self.save_new)
            self.paned.add(self.newcol, weight=1)

    def save_new(self, _col=None):
        """Write the staged New File to disk (save dialog -> psu.write_psu).
        The template scaffolding comes from the most common source workspace
        among the staged items. Only PHAST can prove the output valid."""
        nc = self.newcol
        cands = ([c["ws"] for c in nc.containers.values() if c["ws"] is not None]
                 + [s["ws"] for s in nc.staged]) if nc else []
        if not cands:
            messagebox.showinfo("Save New File", "Nothing staged yet.")
            return
        counts = Counter(id(w) for w in cands)
        template = next(w for w in cands if id(w) == counts.most_common(1)[0][0])
        path = filedialog.asksaveasfilename(
            title="Save New File", defaultextension=".PSU",
            filetypes=[("PHAST workspace", "*.PSU"), ("All", "*.*")])
        if not path:
            return
        name = path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
        studies, materials, weathers, params = [], [], [], None
        for iid, c in nc.containers.items():
            models = [(s["ws"], s["ids"][0]) for s in nc.staged
                      if s["group"] == iid]
            studies.append((c["label"], c["ws"],
                            c["ids"][0] if c["ids"] else None, models))
        for s in nc.staged:
            if s["group"] in ("Pures", "Mixtures"):
                materials.append((s["ws"], s["ids"][0]))
            elif s["group"] == "Global Weathers":
                weathers.append((s["ws"], s["ids"][0]))
            elif s["group"] == "Parameters":
                params = (s["ws"], s["ids"][0])
        try:
            warns = psu.write_psu(path, name, template, studies, materials,
                                  weathers, params)
        except Exception as e:   # surface it; don't take the GUI down
            messagebox.showerror("Save New File", f"Write failed: {e}")
            return
        msg = (f"Wrote {path}\n\nOpen it in PHAST to validate — "
               "that is the only real check.")
        if warns:
            msg += "\n\nWarnings:\n" + "\n".join(f"• {x}" for x in warns)
        messagebox.showinfo("Save New File", msg)

    def close_new(self, col):
        self.paned.forget(col)
        col.destroy()
        self.newcol = None

    def copy_to_new(self, col: FileColumn, iid, target=None):
        """Stage a row into the New File column, pulling its linked materials
        along: a model brings its mixture/pure, a mixture its component pures,
        a study every model's material. `target` (from drag-and-drop) names the
        study container a Vessel/Source should land in; other kinds route
        themselves."""
        key = col.copy_key(iid)
        if key is None:
            return
        self.new_file()   # create the column on first copy if needed
        kind, obj = key
        ws, nc = col.ws, self.newcol
        fname = ws.path.split("\\")[-1].split("/")[-1]
        if kind in ("pure", "mixture"):   # materials: name collision -> equality check
            self._stage_mat(ws, obj, fname,
                            "Pures" if kind == "pure" else "Mixtures", quiet=False)
            if kind == "mixture":
                self._stage_pures(ws, ws.nodes[obj.real_id], fname)
            return
        if kind == "Materials":   # bulk: every Pure + Mixture in the file
            for grp in obj.children or []:
                for cv in grp.children or []:
                    self._stage_mat(ws, cv, fname,
                                    "Pures" if cv.kind == "pure" else "Mixtures")
            return
        if kind == "Weathers":    # bulk: every weather in the Global Weathers folder
            for c in ws.child_ids(obj.real_id):
                n = ws.nodes[c]
                if n.cls == "Weather":
                    nc.stage_node(ws, n, fname, "Global Weathers")
            return
        if kind == "study":   # a named container; models staged into it one by one
            c_iid = nc.add_study(ws, obj, fname)
            for m in psu.study_models(ws, obj.real_id):
                self._stage_model(ws, m, fname, c_iid)
            return
        if kind in ("Vessel", "Source"):
            group = target if target in nc.containers else nc.default_study()
            prev = nc.find_staged(group, obj.name)
            if prev is not None and prev["ws"] is ws and prev["ids"][0] == obj.id:
                messagebox.showinfo("Copy to new file",
                                    f"{obj.name!r} is already staged.")
                return
            self._stage_model(ws, obj, fname, group)
            return
        if kind == "params":
            ok, label = nc.stage_view(ws, obj, fname, "Parameters"), obj.label
        else:   # Weather
            ok, label = nc.stage_node(ws, obj, fname, "Global Weathers"), obj.name
        if not ok:
            messagebox.showinfo("Copy to new file", f"{label!r} is already staged.")

    def _stage_model(self, ws, node, fname, group) -> bool:
        """Stage a Vessel/Source into a study container; a name clash within
        that study opens the modal duel. Its material travels too."""
        nc = self.newcol
        prev = nc.find_staged(group, node.name)
        if prev is not None:
            if prev["ws"] is ws and prev["ids"][0] == node.id:
                return False   # the same node again (e.g. a re-copied study)
            if not self._model_duel(prev, ws, node, fname):
                return False   # user kept the staged one (or closed the dialog)
            nc.remove_staged(prev)   # its material stays staged; remove by hand
        nc.stage_node(ws, node, fname, group)
        self._stage_material(ws, node, fname)
        return True

    def _model_duel(self, prev, ws, node, fname) -> bool:
        """Two same-named Vessels/Sources want the same staged slot: modal
        side-by-side compare (the Compare window + a pick button per column).
        True if the incoming model should replace the staged one."""
        units = psu.UNIT_SYSTEMS[self.units_name.get()]
        pm = prev["ws"].nodes[prev["ids"][0]]
        per_file = [(f"Staged — {prev['src']}", self._model_cells(prev["ws"], pm, units)),
                    (f"New — {fname}", self._model_cells(ws, node, units))]
        choice = self._show_compare(f"Name clash: {node.name} — pick the winner",
                                    self._ordered_labels(per_file, model=True),
                                    per_file,
                                    pick=("Keep staged", "Use new"))
        return choice == 1

    def _stage_mat(self, ws, view, fname, group, quiet=True) -> bool:
        """Stage a material view; a name collision triggers the equality check
        (names are unique per file, so same-file collisions are the same node).
        Real differences open the modal duel — the user picks the winner, same
        as model clashes. True if the incoming view ends up staged. The plain
        already-staged notice only shows for direct copies (quiet=False)."""
        nc = self.newcol
        prev = nc.find_staged(group, view.label)
        if prev is None:
            return nc.stage_view(ws, view, fname, group)
        if prev["ws"] is not ws:
            a = psu.material_signature(prev["ws"], prev["ws"].nodes[prev["ids"][0]])
            b = psu.material_signature(ws, ws.nodes[view.real_id])
            conflicts, verifies, notes = psu.signature_diff(a, b)
            # "unfrozen in both" alone is benign: with all stored content equal,
            # both copies resolve identically in the destination install
            verifies = [v for v in verifies if "unfrozen in both" not in v]
            if conflicts or verifies or notes:
                if self._material_duel(prev, ws, view, fname, a, b):
                    nc.remove_staged(prev)
                    return nc.stage_view(ws, view, fname, group)
                return False
        if not quiet:
            messagebox.showinfo("Copy to new file",
                                f"{view.label!r} is already staged (same content).")
        return False

    def _material_duel(self, prev, ws, view, fname, sa, sb) -> bool:
        """Two same-named materials with different content: modal side-by-side
        compare — the user-facing material rows plus one row per signature
        difference (correlations, methods, stored properties). True if the
        incoming material should replace the staged one."""
        ca = self._material_cells(prev["ws"], prev["ws"].nodes[prev["ids"][0]])
        cb = self._material_cells(ws, ws.nodes[view.real_id])
        for label, av, bv in psu.signature_rows(sa, sb):
            ca[label], cb[label] = av, bv
        per_file = [(f"Staged — {prev['src']}", ca), (f"New — {fname}", cb)]
        choice = self._show_compare(
            f"Material conflict: {view.label} — pick the winner",
            self._ordered_labels(per_file, model=False), per_file,
            pick=("Keep staged", "Use new"))
        return choice == 1

    def _stage_material(self, ws, model, fname):
        """Stage the streamType a model uses (linked by StreamGuid, not PS)."""
        st = psu.material_of(ws, model)
        if st is None:
            return
        if psu.is_pure(st):
            v = psu.View(st.name, "pure", [st.id], real_id=st.id,
                         frozen=st.name in psu.frozen_chemicals(ws))
            self._stage_mat(ws, v, fname, "Pures")
        else:
            v = psu.View(st.name, "mixture", [st.id], real_id=st.id,
                         count=len(psu.components(ws, st)))
            self._stage_mat(ws, v, fname, "Mixtures")
            self._stage_pures(ws, st, fname)

    def _stage_pures(self, ws, st, fname):
        """Stage the pure materials matching a mixture's component chemicals
        (name identity — only those defined as Pures in the source file)."""
        frozen = psu.frozen_chemicals(ws)
        for name in psu.components(ws, st):
            p = psu.find_material(ws, name)
            if p is not None and psu.is_pure(p):
                v = psu.View(p.name, "pure", [p.id], real_id=p.id,
                             frozen=p.name in frozen)
                self._stage_mat(ws, v, fname, "Pures")

    def close_column(self, col: FileColumn):
        self.paned.forget(col)
        self.columns.remove(col)
        col.destroy()
        self.refresh()

    def move_column(self, col: FileColumn, delta: int):
        i = self.columns.index(col)
        j = i + delta
        if 0 <= j < len(self.columns):
            self.paned.insert(j, col)   # repositions an already-managed pane
            self.columns.insert(j, self.columns.pop(i))
            self.refresh()

    # --- cross-file comparison (identity match by name; see psu.find_*) ---
    def _compare_target(self):
        """(kind, obj) from the first column holding a comparable selection."""
        for col in self.columns:
            for iid in col.tree.selection():
                key = col.compare_key(iid)
                if key is not None:
                    return key
        return None

    def compare(self, target=None):
        """Compare a node across all loaded files. `target` comes from a
        column's right-click menu; falls back to the current selection."""
        tgt = target or self._compare_target()
        if tgt is None:
            messagebox.showinfo("Compare", "Right-click a Vessel/Source or a "
                                "Pure/Mixture row to compare it across files.")
            return
        kind, obj = tgt
        units = psu.UNIT_SYSTEMS[self.units_name.get()]
        per_file, title = [], ""
        for col in self.columns:
            fname = col.ws.path.split("\\")[-1].split("/")[-1]
            if kind == "material":
                title = f"{obj} — user-entered values"
                st = psu.find_material(col.ws, obj)
                cells = self._material_cells(col.ws, st) if st is not None else None
            else:
                name, study = obj
                title = f"{name} ({study})" if study else name
                title += " — material as normalized mole %"
                m = psu.find_model(col.ws, name, study)
                cells = self._model_cells(col.ws, m, units) if m is not None else None
            per_file.append((fname, cells))
        if not any(c is not None for _, c in per_file):
            messagebox.showinfo("Compare", f"No match for {title!r} in the loaded files.")
            return
        self._show_compare(title, self._ordered_labels(per_file, kind == "model"),
                           per_file)

    @staticmethod
    def _material_cells(ws, st):
        """The compare-window rows for one material: Basis, the TRUE entered
        component values in the file's own basis, Frozen (pures), Note."""
        basis, rows = psu.material_rows(ws, st, dual=True)
        ent = (1 if basis.startswith("mole")
               else 2 if basis.startswith("mass") else None)
        cells = {"Basis": basis}
        for r in rows:
            if len(r) == 3:
                cells[r[0]] = r[ent] if ent else (r[1] if r[1] != "-" else r[2])
        if psu.is_pure(st):
            cells["Frozen"] = ("frozen" if st.name in psu.frozen_chemicals(ws)
                               else "unfrozen (uses defaults)")
        cells["Note"] = rows[-1][1]
        return cells

    @staticmethod
    def _model_cells(ws, m, units):
        """The compare-window rows for one Vessel/Source: Study, Input +
        Discharge fields, its material as normalized mole % (Note stays text)."""
        cells = {"Study": psu.study_of(ws, m)}
        for sec, fn in (("Input", psu.model_inputs), ("Discharge", psu.model_discharge)):
            for f in fn(ws, m, units):
                cells[f"{sec} · {f.label}"] = f.value
        for r in psu.model_material(ws, m)[1]:
            cells[f"Material · {r[0]}"] = r[1]
        return cells

    @staticmethod
    def _ordered_labels(per_file, model):
        """Row order: first column that matched, extras appended; for models the
        material chemicals are combined A-Z above the material Note."""
        labels = []
        for _, cells in per_file:
            labels += [k for k in (cells or {}) if k not in labels]
        if model:
            mat = sorted((l for l in labels if l.startswith("Material · ")), key=str.lower)
            if "Material · Note" in mat:
                mat.remove("Material · Note")
                mat.append("Material · Note")
            labels = [l for l in labels if not l.startswith("Material · ")] + mat
        return labels

    def _show_compare(self, title, labels, per_file, pick=None):
        """The side-by-side compare window. With `pick` (one button label per
        column) it turns modal and returns the chosen column index, or None if
        dismissed; without, it's the plain non-modal viewer."""
        win = tk.Toplevel(self)
        win.title(f"Compare: {title}")
        choice: list[int] = []
        if pick:   # button bar first so it survives resizing (packed bottom)
            bar = ttk.Frame(win)
            bar.pack(side="bottom", fill="x")
            for i, txt in enumerate(pick):
                ttk.Button(bar, text=txt,
                           command=lambda i=i: (choice.append(i), win.destroy())
                           ).pack(side="left", expand=True, padx=8, pady=6)
        cols = [f"f{i}" for i in range(len(per_file))]
        tv = ttk.Treeview(win, columns=cols, height=min(30, len(labels)))
        tv.heading("#0", text="Field")
        tv.column("#0", width=220)
        for c, (fname, cells) in zip(cols, per_file):
            tv.heading(c, text=fname if cells is not None else f"{fname} — no match")
            tv.column(c, width=170, anchor="e")
        tv.tag_configure("diff", foreground="#b00020")
        for lab in labels:
            vals = [(cells or {}).get(lab, "-") if cells is not None else "—"
                    for _, cells in per_file]
            present = {v for (_, cells), v in zip(per_file, vals) if cells is not None}
            tv.insert("", "end", text=lab, values=vals,
                      tags=("diff",) if len(present) > 1 else ())
        vsb = ttk.Scrollbar(win, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=vsb.set)
        tv.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        CellTip(tv)   # full text on hover when a column truncates it
        if pick:   # modal: block until a button is clicked or the window closes
            win.grab_set()
            win.wait_window()
            return choice[0] if choice else None
        return tv

    def refresh(self):
        lines = []
        for col in self.columns:
            sel = col.selected_ids()
            if not sel:
                continue
            clo = col.ws.closure(sel)
            by = Counter(col.ws.nodes[i].cls for i in clo)
            fname = col.ws.path.split("\\")[-1].split("/")[-1]
            lines.append(f"{fname}: {len(sel)} selected -> {len(clo)} nodes travel "
                         f"(subtree + hidden references)")
            for cls, c in by.most_common(12):
                lines.append(f"    {c:6d}  {FRIENDLY.get(cls, cls)}")
        self.info.delete("1.0", "end")
        self.info.insert("1.0", "\n".join(lines) or
                         "Select objects in any column to preview the transfer set.")


if __name__ == "__main__":
    App(sys.argv[1:]).mainloop()
