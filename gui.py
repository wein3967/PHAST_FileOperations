"""Minimal GUI to browse PHAST (*.PSU) workspaces and preview a transfer set.

Read-only for now: load one or more files, each shown as its own tree column,
select the objects you want, and see the full set of nodes that would travel
with them once hidden references (Materials/Weathers/parameter sets) are pulled
in. Writing the merged/new file is the next milestone (see NOTES in README).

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


class FileColumn(ttk.Frame):
    """One loaded workspace shown as a lazily-populated, curated tree.

    Top levels come from psu.outline() (synthetic Studies/Materials/... rows);
    below those we fall back to the raw containment tree.
    """

    def __init__(self, master, ws: psu.Workspace, on_select, units,
                 on_close=None, on_move=None, on_compare=None):
        super().__init__(master)
        self.ws = ws
        self.on_select = on_select
        self.units = units
        self.views: dict[str, psu.View] = {}   # iid -> View, for curated rows
        self._vc = 0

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
        self.tree = ttk.Treeview(self, columns=("cls", "mole", "mass"),
                                 selectmode="extended", height=30)
        self.tree.heading("#0", text="Name")
        self.tree.heading("cls", text="Type")
        self.tree.column("cls", width=180, anchor="e")   # right-align values (incl. %)
        # composition table columns, filled only by mixture component rows
        for col, hdg in (("mole", "Mole %"), ("mass", "Mass %")):
            self.tree.heading(col, text=hdg)
            self.tree.column(col, width=70, anchor="e", stretch=False)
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
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        if on_compare:   # right-click a comparable row -> context menu
            self._cmp_key = None
            self._menu = tk.Menu(self, tearoff=0)
            self._menu.add_command(label="Compare across files",
                                   command=lambda: on_compare(self._cmp_key))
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

    def _popup(self, event):
        iid = self.tree.identify_row(event.y)
        key = self.compare_key(iid) if iid else None
        if key is None:
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self._cmp_key = key
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    # --- inserting rows ---
    def _new_iid(self) -> str:
        self._vc += 1
        return f"v{self._vc}"

    def _placeholder(self, iid: str, has_children: bool):
        if has_children:
            self.tree.insert(iid, "end", iid=iid + ".__", text="…")

    def _insert_view(self, parent: str, view: psu.View):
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
        has = bool(view.children) if view.children is not None \
            else (view.real_id is not None and bool(self.ws.child_ids(view.real_id)))
        self._placeholder(iid, has)

    def _insert_real(self, parent: str, nid: int):
        n = self.ws.nodes[nid]
        typ = FRIENDLY.get(n.cls, n.cls)
        if n.cls == "Source":
            typ = "Source (from vessel)" if psu.is_linked_source(self.ws, n) else "Source (manual)"
        self.tree.insert(parent, "end", iid=str(nid), text=n.name or "(unnamed)", values=(typ,))
        self._placeholder(str(nid), bool(self.ws.child_ids(nid)))

    def _insert_weather(self, parent: str, node):
        for j, fld in enumerate(psu.weather_fields(self.ws, node, self.units)):
            self.tree.insert(parent, "end", iid=f"{parent}.w{j}", text=fld.label,
                             values=(fld.value,))

    def _insert_fields(self, parent: str, fields, model_id=None):
        for j, fld in enumerate(fields):
            if fld.label == "Material" and model_id is not None:
                mat = f"MAT{model_id}"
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
        # Material node under Input: components A-Z as a normalized mole/mass
        # table (what the model effectively uses); Note row shows in Type column.
        if iid.startswith("MAT") and iid[3:].isdigit():
            _, comps = psu.model_material(self.ws, self.ws.nodes[int(iid[3:])])
            for k, r in enumerate(comps):
                vals = ("", r[1], r[2]) if len(r) == 3 else (r[1],)
                self.tree.insert(iid, "end", iid=f"{iid}.{k}", text=r[0], values=vals)
            return
        # Field sections under a model: "IN<id>" = Input, "DG<id>" = Discharge.
        if iid[:2] in ("IN", "DG") and iid[2:].isdigit():
            node = self.ws.nodes[int(iid[2:])]
            fn = psu.model_inputs if iid[:2] == "IN" else psu.model_discharge
            self._insert_fields(iid, fn(self.ws, node, self.units),
                                model_id=int(iid[2:]) if iid[:2] == "IN" else None)
            return
        view = self.views.get(iid)
        if view is not None and view.children is not None:
            for cv in view.children:
                self._insert_view(iid, cv)
            return
        real_id = view.real_id if view is not None else int(iid)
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
        # A Weather node expands to its curated fields, not its WeatherParameters child.
        if node is not None and node.cls == "Weather":
            self._insert_weather(iid, node)
            return
        # A Vessel/Source expands to Input + Discharge sections, not raw children.
        if node is not None and node.cls in ("Vessel", "Source"):
            for pref, label in (("IN", "Input"), ("DG", "Discharge")):
                sid = f"{pref}{real_id}"
                self.tree.insert(iid, "end", iid=sid, text=label, values=("",))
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
            if iid[:2] in ("IN", "DG") and iid[2:].isdigit():
                self.tree.delete(*kids)
                node = self.ws.nodes[int(iid[2:])]
                fn = psu.model_inputs if iid[:2] == "IN" else psu.model_discharge
                self._insert_fields(iid, fn(self.ws, node, self.units),
                                    model_id=int(iid[2:]) if iid[:2] == "IN" else None)
            elif iid.isdigit() and self.ws.nodes.get(int(iid), None) \
                    and self.ws.nodes[int(iid)].cls == "Weather":
                self.tree.delete(*kids)
                self._insert_weather(iid, self.ws.nodes[int(iid)])

    def set_units(self, units):
        self.units = units
        self.rerender()

    def selected_ids(self) -> list[int]:
        out: list[int] = []
        for i in self.tree.selection():
            if i in self.views:
                out.extend(self.views[i].ids)
            elif i.isdigit():          # a real node row (field rows "f.." are skipped)
                out.append(int(i))
        return out


class App(tk.Tk):
    def __init__(self, paths):
        super().__init__()
        self.title("PHAST File Operations")
        self.geometry("1100x700")
        self.columns: list[FileColumn] = []

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="Open PSU…", command=self.open_file).pack(side="left")
        ttk.Button(bar, text="Material DB…", command=self.load_matdb).pack(side="left", padx=4)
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

    def load_matdb(self):
        p = filedialog.askopenfilename(title="Load PHAST material database",
                                       filetypes=[("PHAST material DB", "*.xpu *.psu *.PSU *.XPU"),
                                                  ("All", "*.*")])
        if p:
            psu.load_material_db(p)          # merges MWs for basis detection
            for col in self.columns:
                col.rerender()

    def load(self, path: str):
        ws = psu.parse(path)
        col = FileColumn(self.paned, ws, self.refresh, psu.UNIT_SYSTEMS[self.units_name.get()],
                         on_close=self.close_column, on_move=self.move_column,
                         on_compare=self.compare)
        self.paned.add(col, weight=1)
        self.columns.append(col)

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
                cells = None
                if st is not None:
                    # Mixtures-node semantics: the TRUE entered values, in each
                    # file's own basis (the Basis row flags a basis mismatch)
                    basis, rows = psu.material_rows(col.ws, st, dual=True)
                    ent = (1 if basis.startswith("mole")
                           else 2 if basis.startswith("mass") else None)
                    cells = {"Basis": basis}
                    for r in rows:
                        if len(r) == 3:
                            cells[r[0]] = r[ent] if ent else (r[1] if r[1] != "-" else r[2])
                    if psu.is_pure(st):
                        cells["Frozen"] = ("frozen" if st.name in psu.frozen_chemicals(col.ws)
                                           else "unfrozen (uses defaults)")
                    cells["Note"] = rows[-1][1]
            else:
                name, study = obj
                title = f"{name} ({study})" if study else name
                title += " — material as normalized mole %"
                m = psu.find_model(col.ws, name, study)
                cells = None
                if m is not None:
                    cells = {"Study": psu.study_of(col.ws, m)}
                    for sec, fn in (("Input", psu.model_inputs), ("Discharge", psu.model_discharge)):
                        for f in fn(col.ws, m, units):
                            cells[f"{sec} · {f.label}"] = f.value
                    # material composition (normalized mole %; Note stays text)
                    for r in psu.model_material(col.ws, m)[1]:
                        cells[f"Material · {r[0]}"] = r[1]
            per_file.append((fname, cells))
        if not any(c is not None for _, c in per_file):
            messagebox.showinfo("Compare", f"No match for {title!r} in the loaded files.")
            return
        labels = []   # row order: first file that matched, extras appended
        for _, cells in per_file:
            labels += [k for k in (cells or {}) if k not in labels]
        if kind == "model":
            # chemicals combined across files, A-Z, above the material Note
            mat = sorted((l for l in labels if l.startswith("Material · ")), key=str.lower)
            if "Material · Note" in mat:
                mat.remove("Material · Note")
                mat.append("Material · Note")
            labels = [l for l in labels if not l.startswith("Material · ")] + mat
        self._show_compare(title, labels, per_file)

    def _show_compare(self, title, labels, per_file):
        win = tk.Toplevel(self)
        win.title(f"Compare: {title}")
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
