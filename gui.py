"""Minimal GUI to browse PHAST (*.PSU) workspaces and assemble a New File.

Load one or more files, each shown as its own tree column; a "New File" column
stages copied objects (rendered exactly like their source, reading from the
source workspace), lets model/weather fields be edited (right-click "Edit…"),
and saves via psu.write_psu (the Save… button). A status bar shows load
progress (files parse on a worker thread) and the staged-work summary.

Stdlib only (tkinter). Run:  python gui.py [file1.PSU file2.PSU ...]
"""
from __future__ import annotations
import csv
import math
import os
import sys
import threading
from collections import Counter
from datetime import datetime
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
# The Discharge section's field labels — stale ones render "-" (see _staled).
DISCHARGE_LABELS = {lab for lab, *_ in psu._DISCHARGE_FIELDS}

# --- results state glyphs (Vessel/Source + Study rows, "State" column) ------
# ▼ = discharge results present, ▽ = none; ● / ◐ / ○ = weather-results
# coverage (all / some / none of the applicable weather cases). Shown in a
# dedicated State column between Name and Type (user call 2026-07-19). Text
# glyphs render in the row's text color — a Treeview cell can't be colored
# individually, so the earlier blue/orange/red PhotoImage icons were traded
# for the column placement (the fill state carries the same information).
# In a loaded file they show what IS saved; in the New File column they show
# what a save WOULD keep (post strip rules).
_TRI = {True: "▼", False: "▽"}
_CIRC = {"full": "●", "half": "◐", "empty": "○"}


def _has_disch(ws, node, wrapped: bool) -> bool:
    """The ▼ state. A Vessel's discharge data is a computed RESULT (the
    DischargeResults wrappers — `wrapped`); a Source's Discharge section is
    its own Dispersion segment INPUT — always present, travels verbatim,
    and result strips never touch it — so its glyph reflects the segment
    data (user report 2026-07-19: Sources showed ▽ despite data)."""
    return bool(psu.source_segments(ws, node)) if node.cls == "Source" \
        else wrapped


def _circle_state(wx: set, applicable: set) -> str:
    """full = every applicable weather case covered, empty = none, else half."""
    if not wx:
        return "empty"
    return "full" if wx >= applicable else "half"


def _agg_results(per_model: list) -> tuple[bool, str, set]:
    """Aggregate (disch, circle state, weather set) rows onto a Study row:
    ▼ solid when ANY model has discharge results; circle full only when
    EVERY model is full, empty when every model is empty, else half."""
    tri = any(d for d, _, _ in per_model)
    states = [c for _, c, _ in per_model]
    circ = ("full" if all(c == "full" for c in states) else
            "empty" if all(c == "empty" for c in states) else "half")
    wx = set().union(*(w for _, _, w in per_model))
    return tri, circ, wx

# --- results state glyphs (Vessel/Source + Study rows, "State" column) ------
# ▼ = discharge results present, ▽ = none; ● / ◐ / ○ = weather-results
# coverage (all / some / none of the applicable weather cases). Shown in a
# dedicated State column between Name and Type (user call 2026-07-19). Text
# glyphs render in the row's text color — a Treeview cell can't be colored
# individually, so the earlier blue/orange/red PhotoImage icons were traded
# for the column placement (the fill state carries the same information).
# In a loaded file they show what IS saved; in the New File column they show
# what a save WOULD keep (post strip rules).
_TRI = {True: "▼", False: "▽"}
_CIRC = {"full": "●", "half": "◐", "empty": "○"}


def _has_disch(ws, node, wrapped: bool) -> bool:
    """The ▼ state. A Vessel's discharge data is a computed RESULT (the
    DischargeResults wrappers — `wrapped`); a Source's Discharge section is
    its own Dispersion segment INPUT — always present, travels verbatim,
    and result strips never touch it — so its glyph reflects the segment
    data (user report 2026-07-19: Sources showed ▽ despite data)."""
    return bool(psu.source_segments(ws, node)) if node.cls == "Source" \
        else wrapped


def _circle_state(wx: set, applicable: set) -> str:
    """full = every applicable weather case covered, empty = none, else half."""
    if not wx:
        return "empty"
    return "full" if wx >= applicable else "half"


def _agg_results(per_model: list) -> tuple[bool, str, set]:
    """Aggregate (disch, circle state, weather set) rows onto a Study row:
    ▼ solid when ANY model has discharge results; circle full only when
    EVERY model is full, empty when every model is empty, else half."""
    tri = any(d for d, _, _ in per_model)
    states = [c for _, c, _ in per_model]
    circ = ("full" if all(c == "full" for c in states) else
            "empty" if all(c == "empty" for c in states) else "half")
    wx = set().union(*(w for _, _, w in per_model))
    return tri, circ, wx


def _is_param(s: dict) -> bool:
    """A staged parameter item (category/param subset) — its root node is a
    *RefData category. Lives in the Parameters group (global destination) or
    a study container (local destination); excluded wherever a container's
    staged items are assumed to be Vessels/Sources."""
    return s["ws"].nodes[s["ids"][0]].cls.endswith("RefData")


def _non_model(s: dict) -> bool:
    """A staged item in a study container that is NOT a Vessel/Source: a
    local parameter category or a local weather (a Weather staged into a
    container becomes that study's local weather)."""
    cls = s["ws"].nodes[s["ids"][0]].cls
    return cls.endswith("RefData") or cls == "Weather"


class CellTip:
    """Hover tooltip showing a Treeview cell's full text whenever the column is
    too narrow to display it. Attach once per tree; covers the #0 tree column,
    every value column, and the column headings."""

    def __init__(self, tree: ttk.Treeview):
        self.tree = tree
        self.tip = None
        self.cell = (None, None)
        self._bold = None   # lazy bold copy of the default font, for "input" rows
        self.extra = None   # optional (iid, col) -> str: extra tip text shown
                            # even untruncated (the results icons' weather list)
        tree.bind("<Motion>", self._motion, add="+")
        # these also reset the remembered cell — otherwise re-hovering the
        # cell the mouse left from would early-return in _motion and the tip
        # would never reappear (the "inconsistent tooltip" bug)
        for seq in ("<Leave>", "<ButtonPress>", "<MouseWheel>"):
            tree.bind(seq, lambda e: self._hide(reset=True), add="+")

    def text(self, iid, col) -> str:
        """The full text of a cell; col is a display id ('#0', '#1', ...) —
        resolved to its data column, since displaycolumns reorders (the
        State column displays first but is stored last)."""
        if col == "#0":
            return self.tree.item(iid, "text")
        try:
            return str(self.tree.set(iid, self.tree.column(col, "id")))
        except tk.TclError:
            return ""

    def truncated(self, iid, col, text, heading=False) -> bool:
        """Whether the rendered text is wider than its column. The #0 indent is
        approximated at 20 px per level plus the expander."""
        if heading:
            try:
                f = tkfont.nametofont("TkHeadingFont")
            except tk.TclError:
                f = tkfont.nametofont("TkDefaultFont")
            return f.measure(text) + 16 > self.tree.column(col, "width")
        # bold rows render wider — "input" (user-set) AND "edited" (staged
        # edit) both use the bold font
        if {"input", "edited"} & set(self.tree.item(iid, "tags")):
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
            text = ""
        extra = (self.extra(iid, col)
                 if self.extra is not None and iid and not heading else None)
        if extra:
            text = f"{text}\n{extra}" if text else extra
        if not text:
            return
        self.tip = tw = tk.Toplevel(self.tree)
        tw.wm_overrideredirect(True)   # no title bar: a floating label
        tk.Label(tw, text=text, background="#ffffe0", relief="solid",
                 borderwidth=1, justify="left", wraplength=480).pack()
        tw.wm_geometry(f"+{e.x_root + 12}+{e.y_root + 12}")

    def _hide(self, reset=False):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None
        if reset:               # forget the cell so re-hovering it re-shows
            self.cell = (None, None)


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


class DragMove:
    """Drag a staged Vessel/Source row (multi-selection drags together) onto
    another study container IN the New File column to MOVE it there. Same
    arming rules as DragCopy; drops outside a study container are no-ops; a
    name already staged in the target study blocks that move (rename first —
    no silent replace). Edits/renames travel with the moved item."""

    ARM_PX = 6

    def __init__(self, col: "NewFileColumn"):
        self.col = col
        self.press = None
        self.sel0 = ()
        self.ids = ()
        self.ghost = None
        t = col.tree
        t.bind("<ButtonPress-1>", self._press, add="+")
        t.bind("<B1-Motion>", self._motion, add="+")
        t.bind("<ButtonRelease-1>", self._release, add="+")

    def _movable(self, iid):
        s = next((s for s in self.col.staged if s["iid"] == iid), None)
        return s if s is not None and s["group"] in self.col.containers else None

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
            self.ids = tuple(i for i in ids if self._movable(i) is not None)
            if not self.ids:
                self.press = None
                return None
            if len(self.ids) > 1:
                self.col.tree.selection_set(self.ids)
            text = (self.col.tree.item(self.ids[0], "text") if len(self.ids) == 1
                    else f"{len(self.ids)} models")
            self.ghost = tw = tk.Toplevel(self.col)
            tw.wm_overrideredirect(True)
            tk.Label(tw, text=f"⇄ {text}", background="#fef3e0",
                     relief="solid", borderwidth=1).pack()
        self.ghost.wm_geometry(f"+{e.x_root + 12}+{e.y_root + 12}")
        return "break"

    def _on_col(self, e) -> bool:
        w = self.col.tree.winfo_containing(e.x_root, e.y_root)
        while w is not None:
            if w is self.col:
                return True
            w = w.master
        return False

    def _target(self, e):
        row = self.col.tree.identify_row(e.y_root - self.col.tree.winfo_rooty())
        while row:
            if row in self.col.containers:
                return row
            row = self.col.tree.parent(row)
        return None

    def _release(self, e):
        armed, ids = self.ghost is not None, self.ids
        if self.ghost is not None:
            self.ghost.destroy()
        self.ghost, self.press, self.ids = None, None, ()
        if not (armed and self._on_col(e)):
            return
        target = self._target(e)
        if target is None:
            return
        blocked = []
        for i in ids:
            s = self._movable(i)
            if s is not None and s["group"] != target \
                    and not self.col.move_staged(s, target):
                blocked.append(s["label"])
        if blocked:
            messagebox.showinfo(
                "Move to study",
                "Already staged in the target study (rename first): "
                + ", ".join(blocked))


class TreeColumn(ttk.Frame):
    """Tree machinery shared by FileColumn and NewFileColumn: curated-row
    insertion and lazy expansion (psu.outline Views on top, raw containment
    tree below). Subclasses build their header first, then call _build_tree().

    The _mk/_body/_enter hooks namespace row iids so NewFileColumn can host
    subtrees from several source workspaces in one tree; in FileColumn they
    are identity (one workspace, bare iids).
    """

    # "state" sits LAST in the data columns so existing positional values=
    # tuples still map cls/mole/mass — but it DISPLAYS first, between Name
    # and Type (displaycolumns in _build_tree)
    COLUMNS = (("cls", "Type", 180, True), ("mole", "Mole %", 70, False),
               ("mass", "Mass %", 70, False), ("state", "State", 50, False))

    def __init__(self, master, units):
        super().__init__(master)
        self.ws: psu.Workspace | None = None   # workspace rows currently render from
        self.units = units
        self.views: dict[str, psu.View] = {}   # iid -> View, for curated rows
        self._vc = 0
        self._seg = None   # segment index while inserting a Segment's fields
        self._icon_tips: dict[str, str] = {}   # iid -> results-icon hover text

    def _build_tree(self, selectmode="extended"):
        self.tree = ttk.Treeview(self, columns=[c[0] for c in self.COLUMNS],
                                 selectmode=selectmode, height=30)
        # State (the results glyphs) displays first, right after Name
        self.tree.configure(displaycolumns=["state"] + [
            c[0] for c in self.COLUMNS if c[0] != "state"])
        self.tree.heading("#0", text="Name")
        # minwidths keep the columns readable in a narrow frame — beyond
        # them the tree overflows sideways and the horizontal bar takes over
        self.tree.column("#0", minwidth=150)
        for cid, hdg, width, stretch in self.COLUMNS:
            self.tree.heading(cid, text=hdg)
            self.tree.column(cid, width=width, stretch=stretch,
                             anchor="center" if cid == "state" else "e",
                             minwidth=min(width, 100))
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
        # blue bold = a staged edit pending in the New File column
        self.tree.tag_configure("edited", foreground="#0b5394", font=_bold)
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        hsb.pack(side="bottom", fill="x")   # before tree/vsb so it spans the frame
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewOpen>>", self._expand)
        self.celltip = CellTip(self.tree)   # full text on hover when truncated
        # hovering a row's State glyphs (◐) lists the covered weather cases
        self.celltip.extra = lambda iid, col: (
            self._icon_tips.get(iid) if col != "#0"
            and self.tree.column(col, "id") == "state" else None)

    # --- iid namespacing hooks (identity here; see NewFileColumn) ---
    def _mk(self, body: str) -> str:
        return body

    def _body(self, iid: str) -> str:
        return iid

    def _enter(self, iid: str):
        pass

    def _edited_value(self, label: str) -> str | None:
        """Staged-edit overlay for a field row; NewFileColumn overrides it."""
        return None

    def _param_fields(self, node) -> list:
        """A parameter category's displayable fields (modified only);
        NewFileColumn narrows this to a staged item's attr subset."""
        return [f for f in psu.param_rows(self.ws, node) if f.state == "input"]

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
            type_text = "Pure — Frozen" if view.frozen else "Pure — Unfrozen (PHAST Default)"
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
        elif view.kind == "params" and view.real_id is not None:
            # awareness at a glance: how many global parameters are user-set
            n = psu.modified_params(self.ws, self.ws.nodes[view.real_id])
            type_text = f"{n} modified" if n else "default"
            tags = ("input",) if n else ()
        # counts use [n], not (n) — parentheses read as PHAST naming (user call)
        text = f"{view.label} [{view.count}]" if view.count is not None else view.label
        self.tree.insert(parent, "end", iid=iid, text=text,
                         values=vals or (type_text,), tags=tags)
        if view.kind == "study" and view.real_id is not None:
            per = []
            for m in psu.study_models(self.ws, view.real_id):
                d, wx = psu.results_summary(self.ws, m)
                per.append((_has_disch(self.ws, m, d),
                            _circle_state(wx, psu.model_weather_names(self.ws, m)),
                            wx))
            if per:   # aggregate results glyphs; empty studies show none
                self._set_res_state(iid, *_agg_results(per))
        if view.kind == "pure":   # a Pure shows only its note, never its raw subtree
            has = view.real_id is not None and \
                bool(psu.note(self.ws, self.ws.nodes[view.real_id]))
        elif view.kind == "params":
            # defaulted parameters aren't valuable (user call) — expandable
            # only when something is actually modified
            has = view.real_id is not None and \
                psu.modified_params(self.ws, self.ws.nodes[view.real_id]) > 0
        else:
            has = bool(view.children) if view.children is not None \
                else (view.real_id is not None and bool(self.ws.child_ids(view.real_id)))
        self._placeholder(iid, has)
        return iid

    def _set_res_state(self, iid, disch: bool, circ: str, wx: set, kept=False):
        """Fill a model/study row's State cell with the results glyphs; a
        half circle's hover tip lists the covered weather cases."""
        self.tree.set(iid, "state", f"{_TRI[disch]} {_CIRC[circ]}")
        if circ == "half":
            self._icon_tips[iid] = ("Weather results kept: " if kept else
                                    "Weather results: ") + ", ".join(sorted(wx))
        else:
            self._icon_tips.pop(iid, None)

    def _insert_real(self, parent: str, nid: int) -> str:
        n = self.ws.nodes[nid]
        typ = FRIENDLY.get(n.cls, n.cls)
        if n.cls == "Source":
            typ = "Source (from vessel)" if psu.is_linked_source(self.ws, n) else "Source (manual)"
        iid = self._mk(str(nid))
        self.tree.insert(parent, "end", iid=iid, text=n.name or "(unnamed)", values=(typ,))
        if n.cls in ("Vessel", "Source"):   # results glyphs (source state;
            disch, wx = psu.results_summary(self.ws, n)   # the New File
            disch = _has_disch(self.ws, n, disch)
            circ = _circle_state(wx, psu.model_weather_names(self.ws, n))
            self._set_res_state(iid, disch, circ, wx)     # column re-overlays
        self._placeholder(iid, bool(self.ws.child_ids(nid)))  # post-save state
        return iid

    def _insert_weather(self, parent: str, node):
        for j, fld in enumerate(psu.weather_fields(self.ws, node, self.units)):
            ev = self._edited_value(fld.label)
            self.tree.insert(parent, "end", iid=f"{parent}.w{j}", text=fld.label,
                             values=(ev if ev is not None else fld.value,),
                             tags=("edited",) if ev is not None else ())

    def _insert_fields(self, parent: str, fields, model_id=None):
        for j, fld in enumerate(fields):
            ev = self._edited_value(fld.label)
            if ev is not None:
                fld = fld._replace(value=ev, state="edited")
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
                text = f"Material [{len(rows) - 1}]" if rows else "Material"  # minus Note
                self.tree.insert(parent, "end", iid=mat, text=text,
                                 values=vals, tags=tags)
                self.tree.insert(mat, "end", iid=mat + ".__", text="…")  # expandable
            else:
                self.tree.insert(parent, "end", iid=f"{parent}.{j}", text=fld.label,
                                 values=(fld.value,), tags=(fld.state,) if fld.state else ())

    # --- raw Results browser (FileColumn's "Results" checkbox) ---
    def _raw_value(self, typ: str, vals: tuple) -> str:
        """One on-disk attribute value, shown as stored (this view exists to
        inspect the file, not to interpret it); a PS pointer resolves to its
        target so a wrapper's Weather/ParameterSet links are readable."""
        if typ == "PS":
            t = self.ws.nodes.get(int(vals[0])) if vals[0].isdigit() else None
            return f"→ {t.name or t.cls} #{vals[0]}" if t else f"→ #{vals[0]}"
        if len(vals) > 3:
            return f"[{len(vals)}] " + ", ".join(vals[:3]) + ", …"
        return ", ".join(vals)

    def _insert_raw(self, parent: str, node) -> str:
        iid = self._mk(f"RS{node.id}")
        self.tree.insert(parent, "end", iid=iid, text=node.name or node.cls,
                         values=(node.cls,))
        self.tree.insert(iid, "end", iid=iid + ".__", text="…")  # attrs always exist
        return iid

    def _after_sections(self):
        """Hook: section/segment rows were just created for the current
        namespace; NewFileColumn re-applies its modified markers."""

    def _fill_section(self, iid: str, pref: str, node):
        """Populate an IN/DG/BD section. A Source's Discharge holds one
        expandable row per discharge segment (Dispersion arrays are
        index-aligned per segment); everything else is flat fields."""
        if pref == "DG" and node.cls == "Source":
            for k in range(len(psu.source_segments(self.ws, node))):
                sid = self._mk(f"SG{node.id}.{k}")
                self.tree.insert(iid, "end", iid=sid, text=f"Segment {k + 1}",
                                 values=("",))
                self.tree.insert(sid, "end", iid=sid + ".__", text="…")
            self._after_sections()
            return
        self._insert_fields(iid, SECTION_FN[pref](self.ws, node, self.units),
                            model_id=node.id if pref == "IN" else None)

    def _fill_segment(self, iid: str, node, k: int):
        """Populate one discharge Segment row (fields incl. its Temperature/
        State); _seg gives the staged-edit overlay its segment context."""
        segs = psu.source_segments(self.ws, node, self.units)
        self._seg = k
        self._insert_fields(iid, segs[k] if k < len(segs) else [])
        self._seg = None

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
        # Results browser: RM<model id> = its result wrappers; RS<node id> =
        # that node exactly as stored (attributes via read_block, then its
        # child nodes). Deliberately uncurated — the point is to see the
        # on-disk shape of saved results.
        if body[:2] == "RM" and body[2:].isdigit():
            for w in psu.result_wrappers(self.ws, self.ws.nodes[int(body[2:])]):
                self._insert_raw(iid, w)
            return
        if body[:2] == "RS" and body[2:].isdigit():
            node = self.ws.nodes[int(body[2:])]
            for j, (typ, attr, state, vals) in enumerate(
                    psu.block_attrs(psu.read_block(self.ws.path, node))):
                aid = f"{iid}.a{j}"
                self.tree.insert(iid, "end", iid=aid, text=attr,
                                 values=(self._raw_value(typ, vals),))
                self.tree.set(aid, "state", state)   # the on-disk state code
            for cid in self.ws.child_ids(node.id):
                self._insert_raw(iid, self.ws.nodes[cid])
            return
        # A discharge segment row under a Source's Discharge section.
        if body[:2] == "SG":
            mid, _, kk = body[2:].partition(".")
            if mid.isdigit() and kk.isdigit():
                self._fill_segment(iid, self.ws.nodes[int(mid)], int(kk))
                return
        # Field sections under a model: IN = Input, DG = Discharge, BD = Bund.
        if body[:2] in SECTION_FN and body[2:].isdigit():
            self._fill_section(iid, body[:2], self.ws.nodes[int(body[2:])])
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
        # A ParameterSet (Global Parameters or a study's Local Parameters)
        # expands to its parameter-category rows, each expanding to its
        # MODIFIED parameters only (bold values) — categories and fields
        # still at their defaults are hidden outright, the defaulted list
        # isn't valuable (user call). Read-only by design.
        if node is not None and node.cls == "ParameterSet":
            for cat in psu.param_categories(self.ws, node):
                n_mod = sum(1 for f in psu.param_rows(self.ws, cat)
                            if f.state == "input")
                if not n_mod:
                    continue
                cid = self._mk(str(cat.id))
                self.tree.insert(iid, "end", iid=cid, text=cat.name,
                                 values=(f"{n_mod} modified",),
                                 tags=("input",))
                self.tree.insert(cid, "end", iid=cid + ".__", text="…")
            return
        if node is not None and node.cls.endswith("RefData"):
            self._insert_fields(iid, self._param_fields(node))
            return
        # A Weather node expands to its curated fields, not its WeatherParameters child.
        if node is not None and node.cls == "Weather":
            self._insert_weather(iid, node)
            return
        # A Vessel/Source expands to Input + Discharge + Bund sections, not raw
        # children; the Bund row resolves Yes/No, the Discharge row a Source's
        # segment count, in the Type column.
        if node is not None and node.cls in ("Vessel", "Source"):
            bund = "Yes" if psu.model_bund(self.ws, node)[0] else "No"
            nseg = len(psu.source_segments(self.ws, node))
            dgv = f"{nseg} segment{'s' if nseg != 1 else ''}" if nseg else ""
            # the Discharge row carries the ▼/▽ glyph (source state; the New
            # File column re-overlays the post-save state in _after_sections)
            dg_glyph = _TRI[_has_disch(self.ws, node,
                                       psu.results_summary(self.ws, node)[0])]
            for pref, label, val in (("IN", "Input", ""), ("DG", "Discharge", dgv),
                                     ("BD", "Bund", bund)):
                sid = self._mk(f"{pref}{real_id}")
                self.tree.insert(iid, "end", iid=sid, text=label, values=(val,))
                if pref == "DG":
                    self.tree.set(sid, "state", dg_glyph)
                self.tree.insert(sid, "end", iid=sid + ".__", text="…")
            # the user note is its own row after Bund (not an Input field)
            ev = self._edited_value("Note")
            self.tree.insert(iid, "end", iid=self._mk(f"NT{real_id}"), text="Note",
                             values=(ev if ev is not None
                                     else psu.note(self.ws, node) or "-",),
                             tags=("edited",) if ev is not None else ())
            self._after_sections()
            return
        # A Study shows, in this fixed order (user call): a **Local
        # Weathers** node (the study's Weather children — direct Project
        # children on disk, pinned by Sample_LocalWeathers — nested A-Z,
        # each expanding to the Global Weathers fields), the **Local
        # Parameters** node (only when the study carries local overrides;
        # expands only when a value is modified), then the models A-Z.
        if node is not None and node.cls == "Project":
            lws = sorted(psu.local_weathers(self.ws, real_id),
                         key=lambda n: n.name.lower())
            if lws:
                lwid = self._mk(f"LW{real_id}")
                self.tree.insert(iid, "end", iid=lwid,
                                 text=f"Local Weathers [{len(lws)}]",
                                 values=("local",))
                for lw in lws:
                    self._insert_real(lwid, lw.id)
            lp = psu.local_params(self.ws, real_id)
            if lp is not None and psu.param_categories(self.ws, lp):
                n_mod = psu.modified_params(self.ws, lp)
                lpid = self._mk(str(lp.id))
                self.tree.insert(iid, "end", iid=lpid,
                                 text=lp.name or "Local Parameters",
                                 values=(f"{n_mod} modified" if n_mod
                                         else "local",),
                                 tags=("input",) if n_mod else ())
                self._placeholder(lpid, n_mod > 0)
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
        material-database change). Material nodes and a Source's discharge
        Segments collapse and refresh on reopen."""
        for iid in list(self._walk()):
            if not self.tree.exists(iid):   # removed by an earlier rebuild
                continue                     # (e.g. Segment rows under Discharge)
            kids = self.tree.get_children(iid)
            if not (kids and not kids[0].endswith(".__")):   # only expanded sections
                continue
            self._enter(iid)
            body = self._body(iid)
            if body[:2] in SECTION_FN and body[2:].isdigit():
                node = self.ws.nodes[int(body[2:])]
                if body[:2] == "DG" and node.cls == "Source":
                    continue   # static Segment rows; each rebuilds itself below
                self.tree.delete(*kids)
                self._fill_section(iid, body[:2], node)
            elif body[:2] == "SG":
                mid, _, kk = body[2:].partition(".")
                if mid.isdigit() and kk.isdigit():
                    self.tree.delete(*kids)
                    self._fill_segment(iid, self.ws.nodes[int(mid)], int(kk))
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

    def __init__(self, master, ws: psu.Workspace, units,
                 on_close=None, on_move=None, on_compare=None, on_copy=None,
                 on_copy_deps=None):
        super().__init__(master, units)
        self.ws = ws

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
        self.show_results = tk.BooleanVar(value=False)
        ttk.Checkbutton(hdr, text="Results", variable=self.show_results,
                        command=self.toggle_results).pack(side="right")
        self._build_tree()
        if on_compare or on_copy:   # right-click a row -> context menu
            self._cmp_key = None
            self._copy_iids = ()
            self._deps_iids = ()
            self._res_iid = None
            self._menu = tk.Menu(self, tearoff=0)
            self._menu.add_command(label="Copy Values",
                                   command=lambda: self.copy_values(self._res_iid))
            if on_compare:
                self._menu.add_command(label="Compare across files",
                                       command=lambda: on_compare(self._cmp_key))
            if on_copy:
                self._menu.add_command(
                    label="Copy to new file",
                    command=lambda: [on_copy(self, i) for i in self._copy_iids])
            if on_copy_deps:
                # a Vessel/Source with saved results: copy it AND stage what
                # those results need (weathers + source-study local params)
                self._menu.add_command(
                    label="Copy with dependencies",
                    command=lambda: [on_copy_deps(self, i)
                                     for i in self._deps_iids])
            self.tree.bind("<Button-3>", self._popup)

        for v in psu.outline(ws):
            self._insert_view("", v)

    def toggle_results(self):
        """The "Results" checkbox: append (or drop) a **Results** node at the
        bottom of the tree — one row per model that actually has saved
        results, expanding to its wrappers and then their raw on-disk
        content. Read-only inspection; the curated tree above is unaffected."""
        if self.tree.exists("RESULTS"):
            self.tree.delete("RESULTS")
        if not self.show_results.get():
            return
        models = sorted(((n, psu.result_wrappers(self.ws, n))
                         for n in self.ws.nodes.values()
                         if n.cls in ("Vessel", "Source")),
                        key=lambda t: (t[0].name or "").lower())
        models = [(n, w) for n, w in models if w]
        self.tree.insert("", "end", iid="RESULTS", values=("saved results",),
                         text=f"Results [{len(models)}]")
        for n, w in models:
            iid = f"RM{n.id}"
            self.tree.insert("RESULTS", "end", iid=iid,
                             text=f"{n.name} [{len(w)}]",
                             values=(psu.study_of(self.ws, n) or n.cls,))
            self.tree.insert(iid, "end", iid=iid + ".__", text="…")

    # --- Results browser: right-click "Copy Values" ---
    @staticmethod
    def _is_res(iid: str) -> bool:
        head = iid.partition(".a")[0]
        return iid == "RESULTS" or (head[:2] in ("RM", "RS") and head[2:].isdigit())

    def _dump_attr(self, typ, attr, state, vals, depth=0) -> list[str]:
        pad = "  " * depth
        if typ == "PS" or len(vals) == 1:
            v = self._raw_value(typ, vals) if typ == "PS" else vals[0]
            return [f"{pad}{attr}\t{v}\t[state {state}]"]
        # a multi-element array gets one line per element — that is how a
        # Commentary (DispersionResults.Comments) copies out readably
        return [f"{pad}{attr}\t[{len(vals)} values]\t[state {state}]"] \
            + [f"{pad}  {v}" for v in vals]

    def _dump_node(self, node, depth=0) -> list[str]:
        out = ["  " * depth + f"{node.name or node.cls}\t[{node.cls}]"]
        for ent in psu.block_attrs(psu.read_block(self.ws.path, node)):
            out += self._dump_attr(*ent, depth=depth + 1)
        for cid in self.ws.child_ids(node.id):
            out += self._dump_node(self.ws.nodes[cid], depth + 1)
        return out

    def _results_lines(self, iid: str) -> list[str]:
        """Everything a Results-browser row holds, read from the FILE (not the
        tree), so arrays come out complete rather than truncated."""
        if iid == "RESULTS":
            return [l for m in self.tree.get_children(iid)
                    for l in self._results_lines(m)]
        head, _, a = iid.partition(".a")
        if head[:2] == "RM" and head[2:].isdigit():   # a model: its wrappers
            n = self.ws.nodes[int(head[2:])]
            return [f"{n.name}\t[{n.cls}]"] + [
                l for w in psu.result_wrappers(self.ws, n)
                for l in self._dump_node(w, 1)]
        if head[:2] == "RS" and head[2:].isdigit():
            node = self.ws.nodes[int(head[2:])]
            if not a.isdigit():                       # a node: attrs + subtree
                return self._dump_node(node)
            ents = list(psu.block_attrs(psu.read_block(self.ws.path, node)))
            return self._dump_attr(*ents[int(a)]) if int(a) < len(ents) else []
        return []

    def copy_values(self, iid: str | None) -> str | None:
        """Put a Results row's full content on the clipboard as plain text."""
        lines = self._results_lines(iid) if iid else []
        if not lines:
            return None
        text = "\n".join(lines)
        self.clipboard_clear()
        self.clipboard_append(text)
        return text

    def compare_key(self, iid):
        """('material', name) / ('model', (name, study)) / ('weather', name) if
        this row is a comparable node (Pure/Mixture view, Vessel/Source, or
        Weather), else None."""
        v = self.views.get(iid)
        if v is not None and v.kind in ("mixture", "pure"):
            return ("material", v.label)
        if iid.isdigit() and self.ws.nodes[int(iid)].cls in ("Vessel", "Source"):
            n = self.ws.nodes[int(iid)]
            return ("model", (n.name, psu.study_of(self.ws, n)))
        if iid.isdigit() and self.ws.nodes[int(iid)].cls == "Weather":
            return ("weather", self.ws.nodes[int(iid)].name)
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
            if n.cls == "ParameterSet":     # a study's Local Parameters row
                return ("params_set", n)
            if n.cls.endswith("RefData"):   # a parameter category row
                return ("params_cat", n)
        # an individual modified-parameter row: "<category id>.<j>" where j
        # indexes the category's modified params (the only fields shown)
        head, _, j = iid.partition(".")
        if head.isdigit() and j.isdigit():
            n = self.ws.nodes.get(int(head))
            if n is not None and n.cls.endswith("RefData"):
                mods = psu.modified_param_attrs(self.ws, n)
                if int(j) < len(mods):
                    return ("params_val", (n, mods[int(j)][0]))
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
        self._deps_iids = tuple(
            i for i in self._copy_iids if i.isdigit()
            and self.ws.nodes[int(i)].cls in ("Vessel", "Source")
            and psu.result_wrappers(self.ws, self.ws.nodes[int(i)]))
        self._res_iid = iid if self._is_res(iid) else None
        if self._cmp_key is None and not self._copy_iids and self._res_iid is None:
            return
        if iid not in self.tree.selection():   # keep a multi-selection intact
            self.tree.selection_set(iid)
            self.tree.focus(iid)
        for label, ok in (("Compare across files", self._cmp_key is not None),
                          ("Copy to new file", bool(self._copy_iids)),
                          ("Copy with dependencies", bool(self._deps_iids)),
                          ("Copy Values", self._res_iid is not None)):
            try:
                self._menu.entryconfig(label, state="normal" if ok else "disabled")
            except tk.TclError:
                pass   # entry absent when its callback wasn't wired
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

class NewFileColumn(TreeColumn):
    """Staging area for a file to be written: fixed top-level groups (Studies /
    Materials → Pures + Mixtures / Global Weathers / Parameters), filled via
    right-click "Copy to new file" in any loaded column.

    Staged subtrees render exactly like their source column (same lazy
    expansion), reading from the source workspace — each staged item's rows are
    namespaced "k|..." so several sources coexist in one tree. Copied models
    live under a generated "New Study" group node. `staged` (group / label /
    source ws / ids / optional per-field edits) is the writer's input.
    Right-click a staged row to remove it; right-click a model Input/Bund or
    weather field row to edit its value (stored SI on the staged item, shown
    blue bold, applied by write_psu on save)."""

    COLUMNS = TreeColumn.COLUMNS + (("src", "From", 120, False),)
    GROUPS = ("Studies", "Materials", "Global Weathers", "Parameters")

    def __init__(self, master, units, on_close, on_save=None, on_change=None,
                 on_retrieve=None):
        super().__init__(master, units)
        self._notify = on_change or (lambda: None)   # App's status-bar refresh
        self._retrieve_cb = on_retrieve   # App.retrieve_deps (needs the duel)
        self.staged: list[dict] = []
        self.containers: dict[str, dict] = {}   # study-container iid -> meta
        self._src: dict[int, psu.Workspace] = {}   # namespace k -> source ws
        self._ns: dict[int, dict] = {}             # namespace k -> staged item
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
        ttk.Button(hdr, text="CSV…",
                   command=self.export_csv).pack(side="right")
        self.save_log = tk.BooleanVar(value=False)   # write a .log on save
        ttk.Checkbutton(hdr, text="log", variable=self.save_log).pack(side="right")
        self._build_tree()   # extended selection: bulk edit / move / remove
        # everything starts collapsed and stays as the user toggles it; staging
        # never opens a row (new rows are inserted closed)
        for g in self.GROUPS:
            # group KEY stays "Parameters" (iids, staging, save); only the
            # display text says Global, matching the outline (user call)
            disp = "Global Parameters" if g == "Parameters" else g
            self.tree.insert("", "end", iid=g, text=f"{disp} [0]")
        for g in ("Pures", "Mixtures"):
            self.tree.insert("Materials", "end", iid=g, text=f"{g} [0]")
        self.tree.item("Materials", text="Materials")
        self._menu = tk.Menu(self, tearoff=0)
        for label, cmd in (("Add Study", self._add_study_dialog),
                           ("Copy Study", self._copy_study),
                           ("Edit…", self._edit), ("Rename…", self._rename),
                           ("Revert to Source", self._revert),
                           ("Change to Unfrozen", self._toggle_unfreeze),
                           ("Remove Results", self._toggle_results),
                           ("Clear Location", self._toggle_location),
                           ("Retrieve Dependencies", self._retrieve),
                           ("Remove", self._remove)):
            self._menu.add_command(label=label, command=cmd)
        self._edit_ctx = None      # (staged item, its node, field label)
        self._rename_ctx = None    # ("container", iid) | ("staged", item)
        self._bulk_ctx = None      # [staged items] for a multi-selection edit
        self._results_ctx = None   # ("models"|"weathers", [items]) for results
        self._location_ctx = None  # [staged model items] with a map location
        self._unfreeze_ctx = None  # [staged Pure items] (frozen-source) to force
        self._add_study_ok = False
        self._copy_study_ctx = None   # a study container iid to clone
        self._revert_ctx = None       # revert plan for the right-clicked row
        self._deps_ctx = None         # staged models with missing_deps
        self.tree.bind("<Button-3>", self._popup)
        self.tree.bind("<F2>", self._f2)         # keyboard rename / edit
        self.tree.bind("<Double-1>", self._double)   # dbl-click = Edit or Rename
        self.tree.bind("<Delete>", self._delete_key)   # Delete = Remove
        self._dragmove = DragMove(self)   # drag models between study containers

    def on_change(self):
        """Every staging/edit/flag change funnels through here: refresh the
        post-save results icons, then tell the App (status bar)."""
        self._refresh_icons()
        self._notify()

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

    def _edited_value(self, label: str) -> str | None:
        s = self._ns.get(self._cur)
        return None if s is None else self._overlay(s, label, self._seg)

    def _param_fields(self, node) -> list:
        """A staged category with an attr subset shows only those fields."""
        fields = super()._param_fields(node)
        s = self._ns.get(self._cur)
        if s is not None and s.get("attrs") is not None \
                and s["ids"] and s["ids"][0] == node.id:
            keep = {lab for a, lab, _ in
                    psu.modified_param_attrs(s["ws"], node)
                    if a in s["attrs"]}
            fields = [f for f in fields if f.label in keep]
        return fields

    def _overlay(self, s: dict, label: str, seg=None) -> str | None:
        """The staged-edit display value for one field of a staged object, or
        None when unedited — drives both the tree rendering (via
        _edited_value) and the CSV export. `seg` = discharge-segment index
        (edit key becomes "Segment N · <label>"); a Source's Input
        Temperature/State inherit segment 1 (incl. its edits); Eq. Bund Rad.
        isn't stored, so it re-derives from an edited Bund Area."""
        edits = s.get("edits") or {}
        node = s["ws"].nodes[s["ids"][0]]
        if seg is not None:                           # inside a Segment node
            label = f"Segment {seg + 1} · {label}"
        elif node.cls == "Source" and label in ("Temperature", "State"):
            label = f"Segment 1 · {label}"            # Input mirrors segment 1
        elif label == "Eq. Bund Rad." and "Bund Area" in edits:
            conv, ul = self.units["height"]
            r = math.sqrt(edits["Bund Area"] / math.pi)
            return f"{conv(r):.4g} {ul} (derived)"
        if label not in edits:
            # preview the save-time dependent staling (see save_new) already
            # in the staged tree (and the CSV), not just after save+reopen:
            # Input-side staleness reads "Unknown"; a stale Discharge value
            # reads "-" like an absent one (user call)
            if node.cls == "Vessel" and seg is None \
                    and label in self._staled(s):
                return "-" if label in DISCHARGE_LABELS else "Unknown"
            return None
        spec = psu.edit_spec(s["ws"], node, label)
        if spec is None:
            return None
        return psu.edit_display(edits[label], spec[2], self.units)

    @staticmethod
    def _staled(s: dict) -> set:
        """Display labels a staged Vessel's edits invalidate (mirrors
        save_new's dependent staling + result stripping): P/T -> State + the
        computed one of Mass/Volume; an edited Mass/Volume -> the other one
        + the derived discharge Duration; P/T/Leak Size (or an explicit
        Remove Results) -> the whole Discharge section (its wrappers are
        stripped on save). Models without saved results have no Discharge
        data to go stale."""
        labs = set(s.get("edits") or {})
        out = set()
        node = s["ws"].nodes[s["ids"][0]]
        has_res = bool(psu.result_wrappers(s["ws"], node))
        mv_edit = labs & {"Mass", "Volume"}
        if mv_edit:
            out |= {"Mass", "Volume"} - mv_edit
            if has_res:
                out.add("Duration of Discharge")
        if has_res and (s.get("strip_results")
                        or labs & {"Pressure", "Temperature", "Leak Size"}):
            out |= DISCHARGE_LABELS
        if {"Pressure", "Temperature"} & labs:
            out.add("State")
            if not mv_edit:
                disc = psu._child(s["ws"], node.id, "Discharge")
                for lab, a in (("Mass", "Inventory"),
                               ("Volume", "VolumeInventory")):
                    if disc is not None and disc.aflags.get(a) != "7":
                        out.add(lab)
        return out

    # --- post-save result stripping (save_new + the results-icon preview) ---
    def template_ws(self) -> psu.Workspace | None:
        """The template workspace a save would use: the most common source
        workspace among the staged items (None when nothing is staged)."""
        cands = [c["ws"] for c in self.containers.values()
                 if c["ws"] is not None] + [s["ws"] for s in self.staged]
        if not cands:
            return None
        counts = Counter(id(w) for w in cands)
        return next(w for w in cands if id(w) == counts.most_common(1)[0][0])

    @staticmethod
    def _local_sig(ws, pid) -> tuple:
        """A study's local-parameter signature: (category cls, modified
        attrs/values) tuples. LOCAL PARAMETERS only — local-weather
        differences are handled per-weather (adding a weather never
        invalidates results)."""
        if ws is None or pid is None:
            return ()
        lp = psu.local_params(ws, pid)
        if lp is None:
            return ()
        return tuple(sorted((c.cls, tuple(psu.modified_param_attrs(ws, c)))
                            for c in psu.param_categories(ws, lp)))

    def _donor_of(self, group, template):
        """A container's donor study as (ws, project id): its own donor,
        else the template's first Project — the scaffolding a donor-less
        (generated/added) study clones."""
        c = self.containers.get(group)
        if c is not None and c["ws"] is not None and c["ids"]:
            return c["ws"], c["ids"][0]
        first = next((n for n in template.nodes.values()
                      if n.cls == "Project"), None) \
            if template is not None else None
        return template, (first.id if first is not None else None)

    def _eff_sig(self, group, template) -> tuple:
        """The EFFECTIVE local parameters at a destination study: the donor
        study's categories overlaid with the categories staged into the
        container (a staged category replaces the same-class donor one on
        save; an attr subset reverts the category's other modified attrs to
        default — exactly the writer's local_params= semantics). A model
        keeps its results only when this equals its source study's
        signature — so hand-assembling the source study's locals at the
        destination counts (user call 2026-07-19)."""
        dws, dpid = self._donor_of(group, template)
        cats = {}
        if dws is not None and dpid is not None:
            lp = psu.local_params(dws, dpid)
            if lp is not None:
                for c in psu.param_categories(dws, lp):
                    cats[c.cls] = tuple(psu.modified_param_attrs(dws, c))
        for x in self.staged:
            if x["group"] == group and _is_param(x):
                cat = x["ws"].nodes[x["ids"][0]]
                mods = psu.modified_param_attrs(x["ws"], cat)
                if x.get("attrs") is not None:
                    mods = [t for t in mods if t[0] in x["attrs"]]
                cats[cat.cls] = tuple(mods)
        return tuple(sorted(cats.items()))

    def missing_deps(self, s) -> list[tuple[str, object]]:
        """What a staged Vessel/Source's saved results still need to be
        usable in the output — drives "Copy with dependencies" / "Retrieve
        Dependencies": ("gwx", Weather node) a global weather case its
        wrappers were computed under that is missing at the destination OR
        staged from another file with different content (the duel case);
        ("lwx", Weather node) a missing source-study local weather (staged
        into the container); ("lp", RefData node) the source study's local
        parameter categories when the destination's effective locals
        differ. Global Parameters are deliberately NOT dependencies: the
        template supplies the global set, and copying a foreign one would
        strip every staged model. Empty when nothing is missing."""
        if s["group"] not in self.containers or _non_model(s):
            return []
        template = self.template_ws()
        if template is None:
            return []
        ws = s["ws"]
        node = ws.nodes[s["ids"][0]]
        p = node
        while p is not None and p.cls != "Project":
            p = ws.nodes.get(p.parent)
        out: list[tuple[str, object]] = []
        psu.results_summary(ws, node)              # primes ws.res_cache
        need = {nm for _, nm in ws.res_cache[node.id] if nm}
        if need:
            cases = self._dest_weathers(s["group"], template)
            present = set().union(*cases) if cases else set()
            locs = {x.name.lower(): x
                    for x in psu.local_weathers(ws, p.id)} if p else {}
            wf = next((ws.nodes[c] for c in ws.child_ids(ws.root)
                       if ws.nodes[c].cls == "WeatherFolder"), None)
            glob = {ws.nodes[c].name.lower(): ws.nodes[c]
                    for c in ws.child_ids(wf.id)
                    if ws.nodes[c].cls == "Weather"} if wf is not None else {}
            wfields = lambda w_, n_: [(f.label, f.value) for f in
                                      psu.weather_fields(w_, n_, self.units)]
            for nm in sorted(need):
                low = nm.lower()
                if low in present:
                    # present by name — but a same-named staged global from
                    # ANOTHER file with different content is a clash worth
                    # surfacing (retrieval runs it through the duel)
                    prev = self.find_staged("Global Weathers", nm)
                    if prev is not None and prev["ws"] is not ws \
                            and low in glob and wfields(
                                prev["ws"], prev["ws"].nodes[prev["ids"][0]]) \
                            != wfields(ws, glob[low]):
                        out.append(("gwx", glob[low]))
                elif low in locs:
                    out.append(("lwx", locs[low]))
                elif low in glob:
                    out.append(("gwx", glob[low]))
        if self._eff_sig(s["group"], template) \
                != self._local_sig(ws, p.id if p else None):
            lp = psu.local_params(ws, p.id) if p is not None else None
            if lp is not None:
                out += [("lp", c) for c in psu.param_categories(ws, lp)]
        return out

    def strip_plan(self, template) -> dict[int, object]:
        """id(staged model item) -> the strip spec a save would apply: True
        (all result wrappers) or a set of weather names and/or
        psu.NON_DISCHARGE; absent = results kept. The single source of truth
        shared by save_new and the results icons, so the preview can't drift
        from what the writer does.

        The rules (user decisions, PHAST-validated): PHAST deletes a model's
        saved results when an input changes without a re-run. Vessels: a
        P/T/Leak Size edit invalidates the discharge calc -> ALL wrappers go;
        any other value edit (Mass/Volume/Height/Direction/Bund) keeps the
        still-valid discharge wrappers (NON_DISCHARGE). Sources: any non-Note
        edit strips all (segments/bund feed every calc). A value-edited
        staged weather stales just that case across every model — same as
        its explicit per-weather "Remove Results". A foreign global
        Parameters item full-strips every staged model. LOCAL parameters
        (refined 2026-07-19): a model keeps its results only when the
        destination study's EFFECTIVE locals — the donor's categories
        overlaid with those staged into the container — equal its source
        study's; any difference full-strips, and hand-assembling the source
        study's locals at the destination counts as equal. A staged local
        weather replacing a same-named donor one stales that case; a model
        whose source study's local weathers are missing at its destination
        loses those cases. Notes and renames never strip."""
        nc = self
        wx_stale = {s["ws"].nodes[s["ids"][0]].name for s in nc.staged
                    if s["group"] == "Global Weathers"
                    and (s.get("strip_results_weather")
                         or any(lab != "Note"
                                for lab in s.get("edits") or {}))}
        disch_inputs = {"Pressure", "Temperature", "Leak Size"}
        granular = [s for s in nc.staged if s["group"] == "Parameters"
                    and s["ws"].nodes[s["ids"][0]].cls.endswith("RefData")]
        foreign_params = any(s["ws"] is not template for s in granular)

        def _src_project(s):
            p = s["ws"].nodes[s["ids"][0]]
            while p is not None and p.cls != "Project":
                p = s["ws"].nodes.get(p.parent)
            return p
        _donor = lambda group: self._donor_of(group, template)
        eff_cache: dict[str, tuple] = {}

        def _local_change(s) -> bool:
            g = s["group"]
            if g not in eff_cache:
                eff_cache[g] = self._eff_sig(g, template)
            p = _src_project(s)
            return self._local_sig(s["ws"], p.id if p else None) != eff_cache[g]
        # a staged local weather REPLACING a same-named one in the target
        # study's donor stales the results computed under that weather case
        lw_stale: dict[str, set] = {}
        staged_lwx: dict[str, set] = {}
        for s in nc.staged:
            if s["group"] in nc.containers \
                    and s["ws"].nodes[s["ids"][0]].cls == "Weather":
                nm = s["ws"].nodes[s["ids"][0]].name
                staged_lwx.setdefault(s["group"], set()).add(nm.lower())
                dws, dpid = _donor(s["group"])
                if dws is not None and dpid is not None and nm.lower() in \
                        {x.name.lower() for x in psu.local_weathers(dws, dpid)}:
                    lw_stale.setdefault(s["group"], set()).add(nm)
        # a model whose SOURCE study had local weathers that don't exist at
        # its destination (donor's locals + weathers staged into the
        # container + staged global weathers) loses THOSE weathers' wrappers
        # — their pointers can't resolve in the output. Adding a weather
        # never strips; results are per calc x weather.
        staged_gwx = {s["ws"].nodes[s["ids"][0]].name.lower()
                      for s in nc.staged if s["group"] == "Global Weathers"}

        def _missing_wx(s) -> set:
            p = _src_project(s)
            src = psu.local_weathers(s["ws"], p.id) if p is not None else []
            if not src:
                return set()
            dws, dpid = _donor(s["group"])
            dst = {x.name.lower() for x in psu.local_weathers(dws, dpid)} \
                if dws is not None and dpid is not None else set()
            dst |= staged_lwx.get(s["group"], set()) | staged_gwx
            return {x.name for x in src if x.name.lower() not in dst}
        plan: dict[int, object] = {}
        for s in nc.staged:
            if s["group"] not in nc.containers or _non_model(s):
                continue
            labs = {lab for lab in (s.get("edits") or {}) if lab != "Note"}
            is_source = s["ws"].nodes[s["ids"][0]].cls == "Source"
            miss = _missing_wx(s)
            if s.get("strip_results") or foreign_params or _local_change(s) \
                    or labs & disch_inputs or (labs and is_source):
                plan[id(s)] = True
            elif labs or wx_stale or lw_stale.get(s["group"]) or miss:
                spec = set(wx_stale) | lw_stale.get(s["group"], set()) | miss
                if labs:
                    spec.add(psu.NON_DISCHARGE)
                plan[id(s)] = spec
        return plan

    def _dest_weathers(self, group, template) -> list[set]:
        """The weather cases that will EXIST in the output for models staged
        in study container `group`: one lower-cased alias-name set per case.
        Staged Global Weathers and weathers staged into the container carry
        {label, source name} (a rename keeps the wrapper pointer valid on
        the same-file path); the container donor study's local weathers
        (the template's first Project for a donor-less container — the New
        Study clones its scaffolding) carry their name. A name-based
        approximation of the writer's pointer/extern resolution: a result
        computed under a weather case NOT present here is unusable in the
        output, so the glyphs count it as absent (user call 2026-07-19)."""
        cases = []
        for x in self.staged:
            if x["group"] == "Global Weathers" or (
                    x["group"] == group
                    and x["ws"].nodes[x["ids"][0]].cls == "Weather"):
                cases.append({x["label"].lower(),
                              x["ws"].nodes[x["ids"][0]].name.lower()})
        dws, dpid = self._donor_of(group, template)
        if dws is not None and dpid is not None:
            cases += [{x.name.lower()}
                      for x in psu.local_weathers(dws, dpid)]
        return cases

    def _refresh_icons(self):
        """Results glyphs on staged models + study containers, showing what
        a save would KEEP: source results minus the strip plan, counting
        only results whose weather case exists at the destination
        (_dest_weathers). Runs on every change; also records the state on
        the item (s["_res"]) for tests."""
        template = self.template_ws()
        plan = self.strip_plan(template) if template is not None else {}
        agg: dict[str, list] = {}
        cases_of: dict[str, list] = {}
        for s in self.staged:
            if s["group"] not in self.containers or _non_model(s):
                continue
            g = s["group"]
            if g not in cases_of:
                cases_of[g] = self._dest_weathers(g, template)
            cases = cases_of[g]
            present = set().union(*cases) if cases else set()
            spec = plan.get(id(s))
            node = s["ws"].nodes[s["ids"][0]]
            # ▼ ignores weather presence: the discharge calc depends only on
            # P/T/inventory/Leak Size (pinned 2026-07-11, the NON_DISCHARGE
            # rule), so its results are the same under every weather case —
            # only the strip plan can hollow it. The circle stays
            # destination-filtered.
            disch, surv = psu.results_summary(s["ws"], node, spec)
            disch = _has_disch(s["ws"], node, disch)   # a Source's segment
            wx = psu.results_summary(s["ws"], node, spec,   # input survives
                                     present=present)[1]    # any strip
            low = {w.lower() for w in wx}
            # ● = every destination case has results AND no kept result
            # points at a weather missing from the destination; ○ = nothing
            # usable; ◐ = in between (hover lists the usable cases)
            if not wx:
                circ = "empty"
            elif all(cs & low for cs in cases) \
                    and {w.lower() for w in surv} <= present:
                circ = "full"
            else:
                circ = "half"
            s["_res"] = (disch, circ)
            agg.setdefault(g, []).append((disch, circ, wx))
            if self.tree.exists(s["iid"]):
                self._set_res_state(s["iid"], disch, circ, wx, kept=True)
            dg = s["iid"].partition("|")[0] + f"|DG{node.id}"
            if self.tree.exists(dg):   # the Discharge row's own ▼/▽
                self.tree.set(dg, "state", _TRI[disch])
        for iid in self.containers:
            if not self.tree.exists(iid):
                continue
            per = agg.get(iid)
            if per:
                self._set_res_state(iid, *_agg_results(per), kept=True)
            else:   # empty study (or only local params/weathers): no glyphs
                self.tree.set(iid, "state", "")
                self._icon_tips.pop(iid, None)

    # --- "modified" marker propagation (blue bold up the tree) ---
    def _modified(self, s: dict) -> bool:
        return bool(s.get("edits")) or s.get("strip_results") \
            or s.get("strip_results_weather") or s.get("unfreeze") \
            or s.get("clear_location") \
            or s["label"] != s["ws"].nodes[s["ids"][0]].name

    def _pure_badge(self, s: dict) -> tuple[str, tuple]:
        """(Type-column text, tags) for a staged Pure — reflecting a forced
        Unfrozen override (blue 'edited'), else its source Frozen/Unfrozen."""
        node = s["ws"].nodes[s["ids"][0]]
        if s.get("unfreeze"):
            return ("Pure — Unfrozen (Forced)", ("edited",))
        if node.name in psu.frozen_chemicals(s["ws"]):
            return ("Pure — Frozen", ("frozen",))
        return ("Pure — Unfrozen (PHAST Default)", ("unfrozen",))

    def _refresh_pure(self, s: dict):
        self.tree.set(s["iid"], "cls", self._pure_badge(s)[0])
        self.tree.item(s["iid"], tags=self._pure_badge(s)[1])

    def _edit_sections(self, s: dict) -> tuple[set, set]:
        """(section prefixes, segment indices) carrying edits. A Source's
        segment-1 Temperature/State edits also mark Input (which mirrors
        them); bund fields mark BD; everything else is an Input field."""
        node = s["ws"].nodes[s["ids"][0]]
        secs, segs = set(), set()
        for label in (s.get("edits") or {}):
            if label.startswith("Segment "):
                secs.add("DG")
                num, _, rest = label[len("Segment "):].partition(" · ")
                if num.isdigit():
                    segs.add(int(num) - 1)
                if num == "1" and rest in ("Temperature", "State") \
                        and node.cls == "Source":
                    secs.add("IN")
            elif label in ("Bund Area", "Bund Height"):
                secs.add("BD")
            elif label == "Note" and node.cls in ("Vessel", "Source"):
                pass   # its own top-level row (NT), refreshed in _refresh_marks
            else:
                secs.add("IN")
        return secs, segs

    def _after_sections(self):
        s = self._ns.get(self._cur)
        if s is not None:
            self._refresh_marks(s)
            self._refresh_icons()   # the fresh Discharge row's post-save ▼/▽

    def _refresh_marks(self, s: dict):
        """Propagate the modified marker up: edits mark their section/segment
        rows, any edit or rename marks the staged root, and a modified model
        marks its study container."""
        node = s["ws"].nodes[s["ids"][0]]
        self.tree.item(s["iid"], tags=("edited",) if self._modified(s) else ())
        if node.cls in ("Vessel", "Source"):
            k = s["iid"].partition("|")[0]
            secs, segs = self._edit_sections(s)
            for pref in ("IN", "DG", "BD"):
                iid = f"{k}|{pref}{node.id}"
                if self.tree.exists(iid):
                    self.tree.item(iid, tags=("edited",) if pref in secs else ())
            dg = f"{k}|DG{node.id}"
            if self.tree.exists(dg):
                for kid in self.tree.get_children(dg):
                    n = self._body(kid).rpartition(".")[2]
                    if n.isdigit():
                        self.tree.item(kid, tags=("edited",)
                                       if int(n) in segs else ())
            nt = f"{k}|NT{node.id}"
            if self.tree.exists(nt):   # the model's own Note row after Bund
                ov = self._overlay(s, "Note")
                self.tree.set(nt, "cls", ov if ov is not None
                              else psu.note(s["ws"], node) or "-")
                self.tree.item(nt, tags=("edited",) if ov is not None else ())
        self._mark_container(s["group"])

    def _mark_container(self, iid: str):
        c = self.containers.get(iid)
        if c is None or not self.tree.exists(iid):
            return
        src = (c["ws"].nodes[c["ids"][0]].name
               if c["ws"] is not None and c["ids"] else "New Study")
        mod = c["label"] != src or any(self._modified(s) for s in self.staged
                                       if s["group"] == iid)
        self.tree.item(iid, tags=("edited",) if mod else ())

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
        s = {"group": group, "label": label, "ws": ws,
             "ids": list(ids), "iid": iid, "src": fname}
        self.staged.append(s)
        self._ns[self._k] = s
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
        # fixed study order (user call): Local Weathers, Local Parameters,
        # then the models A-Z; weathers inside the LW row also sort A-Z
        byl = lambda i: label.get(i, self.tree.item(i, "text")).lower()
        key = lambda i: (0 if i.startswith("LW") else
                         1 if i.startswith("LP") else 2, byl(i))
        for pos, i in enumerate(sorted(self.tree.get_children(group), key=key)):
            self.tree.move(i, group, pos)
        lw = f"LW{group}"
        if self.tree.exists(lw):
            for pos, i in enumerate(sorted(self.tree.get_children(lw), key=byl)):
                self.tree.move(i, lw, pos)

    def stage_view(self, ws, view: psu.View, fname, group) -> bool:
        """Stage a curated View (study / pure / mixture / params)."""
        return self._stage(ws, group, view.label, fname, view.ids,
                           lambda g: self._insert_view(g, view))

    def stage_params(self, ws, kind, obj, fname, group="Parameters") -> bool:
        """Stage a parameter category ("cat" = a *RefData node) or one
        modified parameter ("val" = (RefData node, attr)). Staged per
        CATEGORY so the New File tree mirrors the source structure
        (category row -> its staged field rows): a "val" adds one attr to
        the category's staged subset (s["attrs"]), a "cat" stages all its
        modified attrs (attrs absent = all). `group` = "Parameters" (global
        destination: value edits on the new file's global set) or a study
        container iid (LOCAL destination: the category lands under that
        study's Local Parameters on save, shown under a "Local Parameters"
        display row in the container)."""
        if kind == "cat":
            node, attr = obj, None
        else:
            node, attr = obj
        mods = psu.modified_param_attrs(ws, node)
        if attr is not None and not any(a == attr for a, _, _ in mods):
            return False
        prev = self.find_staged(group, node.name)
        if prev is not None:
            if prev["ws"] is not ws or prev.get("attrs") is None \
                    or (attr is not None and attr in prev["attrs"]):
                return False   # other-file same-name, whole category already
                               # staged, or this attr already staged
            if attr is None:
                prev.pop("attrs")          # upgrade subset -> whole category
            else:
                prev["attrs"].add(attr)
            n = len(mods) if prev.get("attrs") is None else len(prev["attrs"])
            self.tree.set(prev["iid"], "cls", f"{n} modified")
            kids = self.tree.get_children(prev["iid"])
            if kids and not kids[0].endswith(".__"):   # re-render if expanded
                self.tree.delete(*kids)
                self.tree.insert(prev["iid"], "end",
                                 iid=prev["iid"] + ".__", text="…")
            return True

        def ins(g):
            parent = g
            if g in self.containers:   # local: nest under the study's
                parent = f"LP{g}"      # "Local Parameters" display row
                if not self.tree.exists(parent):
                    self.tree.insert(g, 0, iid=parent,
                                     text="Local Parameters", values=("local",))
            iid = self._mk(str(node.id))
            self.tree.insert(parent, "end", iid=iid, text=node.name,
                             values=(f"{len(mods) if attr is None else 1} "
                                     "modified",), tags=("input",))
            self.tree.insert(iid, "end", iid=iid + ".__", text="…")
            return iid
        ok = self._stage(ws, group, node.name, fname, [node.id], ins)
        if ok and attr is not None:
            self.find_staged(group, node.name)["attrs"] = {attr}
        return ok

    def stage_node(self, ws, node, fname, group) -> bool:
        """Stage a real node (Vessel/Source under a study group, or Weather).
        A Weather staged into a study container nests under that study's
        'Local Weathers' display row, mirroring the source tree."""
        def ins(g):
            parent = g
            if g in self.containers and node.cls == "Weather":
                parent = f"LW{g}"
                if not self.tree.exists(parent):
                    self.tree.insert(g, 0, iid=parent, text="Local Weathers",
                                     values=("local",))
            return self._insert_real(parent, node.id)
        return self._stage(ws, group, node.name, fname, [node.id], ins)

    @staticmethod
    def _study_locals(ws, pid) -> bool:
        """Whether a source study carries local scaffolding worth keeping:
        local-parameter categories or local weathers."""
        if ws is None or pid is None:
            return False
        lp = psu.local_params(ws, pid)
        if lp is not None and psu.param_categories(ws, lp):
            return True
        return bool(psu.local_weathers(ws, pid))

    def add_study(self, ws, view: psu.View, fname) -> str:
        """A staged Study container named after the source study; its models
        are staged into it individually (so they can be targeted, removed and
        dueled one by one). Same-named studies merge into one container.
        The container's donor project supplies the study scaffolding (incl.
        Local Parameters / local weathers) — on a merge, a donor WITH local
        scaffolding wins over one without (was silently dropping the second
        study's Local Parameters); both having it keeps the first and says so."""
        low = view.label.lower()
        for iid, c in self.containers.items():
            if c["label"].lower() == low:
                inc = self._study_locals(ws, view.ids[0] if view.ids else None)
                cur = self._study_locals(c["ws"], c["ids"][0] if c["ids"] else None)
                if inc and not cur:
                    c.update(ws=ws, ids=list(view.ids), src=fname)
                    self.tree.set(iid, "src", fname)
                elif inc and cur and c["ws"] is not ws:
                    messagebox.showinfo(
                        "Copy to new file",
                        f"Study {view.label!r} merged into the staged study; its "
                        f"Local Parameters/Weathers were kept from {c['src']!r}. "
                        "Remove the staged study and copy this one first if you "
                        "want this file's local scaffolding instead.")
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

    def add_empty_study(self, name: str) -> str | None:
        """A new, empty, user-named study container (right-click Add Study).
        None if the name is blank or already a container."""
        name = name.strip()
        if not name or any(c["label"].lower() == name.lower()
                           for c in self.containers.values()):
            return None
        self._sc += 1
        iid = f"study{self._sc}"
        self.tree.insert("Studies", "end", iid=iid, text=name, values=("Study",))
        self.containers[iid] = {"label": name, "ws": None, "ids": [], "src": ""}
        self._recount("Studies")
        self._sort_group("Studies")
        return iid

    def _clone_staged(self, s: dict, group: str):
        """Stage a fresh copy of an already-staged item under another
        container — Vessels/Sources, local parameter categories, and local
        weathers alike (the item side of Copy Study). Inserts go through
        the normal staging paths so params/weathers nest under their Local
        Parameters / Local Weathers display rows; edits, a rename, an attr
        subset, and every flag (incl. clear_location — fixed 2026-07-19)
        travel with the clone."""
        node = s["ws"].nodes[s["ids"][0]]
        ok = (self.stage_params(s["ws"], "cat", node, s["src"], group)
              if _is_param(s)
              else self.stage_node(s["ws"], node, s["src"], group))
        if not ok:   # can't happen for a fresh container (unique names)
            return
        clone = self.find_staged(group, node.name)
        clone["label"] = s["label"]
        if s["label"] != node.name:   # carry a rename into the tree row
            self.tree.item(clone["iid"], text=s["label"])
            self._sort_group(group)
        if s.get("edits"):
            clone["edits"] = dict(s["edits"])   # values are immutable scalars
        if s.get("attrs") is not None:          # a single-param subset
            clone["attrs"] = set(s["attrs"])
            self.tree.set(clone["iid"], "cls",
                          f"{len(clone['attrs'])} modified")
        for flag in ("strip_results", "strip_results_weather", "unfreeze",
                     "clear_location"):
            if s.get(flag):
                clone[flag] = s[flag]
        if not _is_param(s):   # params carry no modified markers
            self._refresh_marks(clone)

    def copy_study(self, src_iid: str, name: str) -> str | None:
        """Clone a study container and everything staged in it — models,
        local parameter categories, local weathers — into a NEW container
        with a unique name; edits/renames/flags/attr-subsets travel. None
        if the source isn't a container or the name is blank/taken."""
        if src_iid not in self.containers:
            return None
        new_iid = self.add_empty_study(name)   # validates uniqueness
        if new_iid is None:
            return None
        for s in sorted((s for s in self.staged if s["group"] == src_iid),
                        key=lambda s: s["label"].lower()):
            self._clone_staged(s, new_iid)
        self._mark_container(new_iid)
        self.on_change()
        return new_iid

    def _copy_study(self):
        """Prompt for a unique name and clone the right-clicked study."""
        src = self._copy_study_ctx
        if src is None:
            return
        base = self.containers[src]["label"]
        suggest = f"{base} (copy)"
        n = 2
        while any(c["label"].lower() == suggest.lower()
                  for c in self.containers.values()):
            suggest = f"{base} (copy {n})"
            n += 1
        self._name_prompt("Copy Study", "New study name", suggest,
                          lambda name: self.copy_study(src, name) is not None,
                          "empty or already a study")

    def _name_prompt(self, title, label, initial, apply, err_reason):
        """A modal single-field name entry; `apply(name)` returns True on
        success. Shared by Add Study / Copy Study."""
        win = tk.Toplevel(self)
        win.title(title)
        frm = ttk.Frame(win, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=label).grid(row=0, column=0, padx=(0, 8))
        var = tk.StringVar(value=initial)
        ent = ttk.Entry(frm, textvariable=var, width=32)
        ent.grid(row=0, column=1)
        bar = ttk.Frame(frm)
        bar.grid(row=1, column=0, columnspan=2, pady=(10, 0))

        def ok():
            if not apply(var.get()):
                messagebox.showerror(title, f"Cannot use {var.get().strip()!r}"
                                     f" — {err_reason}.", parent=win)
                return
            win.destroy()
        ttk.Button(bar, text="OK", command=ok).pack(side="left", padx=4)
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side="left", padx=4)
        win.bind("<Return>", lambda e: ok())
        ent.focus_set()
        ent.select_range(0, "end")
        win.grab_set()
        win.wait_window()

    def _add_study_dialog(self):
        """Prompt for a name and create an empty study container."""
        if not self._add_study_ok:
            return
        self._name_prompt("Add Study", "Study name", "New Study",
                          lambda name: self.add_empty_study(name) is not None,
                          "empty or already a study")

    def move_staged(self, s: dict, target: str) -> bool:
        """Move a staged Vessel/Source into another study container (its
        edits/rename travel — only the grouping changes). False when target
        isn't a different container or already stages that name."""
        old = s["group"]
        if target not in self.containers or old == target \
                or old not in self.containers:
            return False
        if self.find_staged(target, s["label"]) is not None:
            return False
        s["group"] = target
        if _non_model(s):   # local params/weathers nest under the target's
            pref, disp = (("LP", "Local Parameters") if _is_param(s)
                          else ("LW", "Local Weathers"))
            old_row = self.tree.parent(s["iid"])
            row = f"{pref}{target}"
            if not self.tree.exists(row):
                self.tree.insert(target, 0, iid=row, text=disp,
                                 values=("local",))
            self.tree.move(s["iid"], row, "end")
            if old_row.startswith(("LP", "LW")) \
                    and not self.tree.get_children(old_row):
                self.tree.delete(old_row)
        else:
            self.tree.move(s["iid"], target, "end")
        self._sort_group(target)
        if old == "newstudy" and not self.tree.get_children("newstudy"):
            self.remove_container("newstudy")   # emptied generated study
        else:
            self._mark_container(old)
        if not _is_param(s):
            self._refresh_marks(s)   # model edit markers; params carry none
        self.on_change()
        return True

    def selected_study(self) -> str | None:
        """The study container currently selected in this column (the container
        row itself, or whatever row is inside one), else None — a right-click
        copy of a Vessel/Source lands here when no drop target is given."""
        for iid in self.tree.selection():
            row = iid
            while row:
                if row in self.containers:
                    return row
                row = self.tree.parent(row)
        return None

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
        base = self.tree.item(group, "text").rsplit(" [", 1)[0]
        n = len([c for c in self.tree.get_children(group)   # the Local
                 if not c.startswith(("LP", "LW"))])  # Parameters/Weathers
        self.tree.item(group, text=f"{base} [{n}]")   # rows aren't items
        self.on_change()   # every stage/remove passes through here

    def _resolve_models(self, sel) -> list[dict]:
        """The staged Vessel/Source items a selection names: study containers
        expand to every model inside them; direct model rows included too.
        Deduped, order-stable — the basis for study-level and multi bulk edit
        and result removal (items 5/6)."""
        byiid = {s["iid"]: s for s in self.staged}
        out, seen = [], set()
        for i in sel:
            for s in ([s for s in self.staged if s["group"] == i]
                      if i in self.containers
                      else [byiid[i]] if i in byiid
                      and byiid[i]["group"] in self.containers else []):
                if id(s) not in seen and not _non_model(s):
                    seen.add(id(s))   # local params/weathers aren't models
                    out.append(s)
        return out

    def _results_target(self, sel, models, wxs):
        """('weathers', items) when the selection is staged weather(s) — their
        results are removed file-wide by weather case; ('models', items) for
        staged models/studies that have (or already dropped) saved results;
        else None."""
        if wxs and not models:
            return ("weathers", wxs)
        mods = [s for s in models
                if s.get("strip_results")
                or psu.result_wrappers(s["ws"], s["ws"].nodes[s["ids"][0]])]
        return ("models", mods) if mods else None

    def _location_target(self, models):
        """Staged models that have a map location set (or already flagged to
        clear it) — the target of Clear/Restore Location; None if none."""
        locs = [s for s in models
                if s.get("clear_location")
                or psu.model_location(s["ws"], s["ws"].nodes[s["ids"][0]])[0]]
        return locs or None

    def _compute_ctx(self, iid):
        """Populate _bulk_ctx / _edit_ctx / _rename_ctx / _results_ctx /
        _add_study_ok for the current selection (shared by right-click + F2)."""
        sel = self.tree.selection()
        if iid and iid not in sel:
            sel = (iid,)
        byiid = {s["iid"]: s for s in self.staged}
        containers_sel = [i for i in sel if i in self.containers]
        models = self._resolve_models(sel)
        wxs = [byiid[i] for i in sel if i in byiid
               and byiid[i]["group"] == "Global Weathers"]
        if models and wxs:                       # mixed kinds -> no bulk
            self._bulk_ctx = None
        elif models and (containers_sel or len(models) >= 2):
            self._bulk_ctx = models              # study-level or 2+ models
        elif len(wxs) >= 2:
            self._bulk_ctx = wxs
        else:
            self._bulk_ctx = None
        self._edit_ctx = self._edit_target(iid) if self._bulk_ctx is None else None
        self._rename_ctx = self._rename_target(iid)
        self._results_ctx = self._results_target(sel, models, wxs)
        # Clear Location also propagates from the top-level "Studies" node (every
        # staged model under every container); individual containers already
        # expand via _resolve_models above
        loc_models = models
        if "Studies" in sel:
            seen = {id(s) for s in loc_models}
            loc_models = loc_models + [s for s in self._resolve_models(self.containers)
                                       if id(s) not in seen]
        self._location_ctx = self._location_target(loc_models)
        # force-Unfrozen: staged Pures whose source is Frozen (or already forced)
        pures = [byiid[i] for i in sel if i in byiid and byiid[i]["group"] == "Pures"]
        forceable = [s for s in pures if s.get("unfreeze")
                     or s["ws"].nodes[s["ids"][0]].name
                     in psu.frozen_chemicals(s["ws"])]
        self._unfreeze_ctx = forceable or None
        self._add_study_ok = iid == "Studies"
        self._copy_study_ctx = iid if iid in self.containers else None
        self._revert_ctx = self._revert_plan(iid)
        self._deps_ctx = [s for s in models if self.missing_deps(s)] or None

    def _popup(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        if iid not in self.tree.selection():   # keep a multi-selection intact
            self.tree.selection_set(iid)
            self.tree.focus(iid)
        self._compute_ctx(iid)
        editable = self._edit_ctx is not None or self._bulk_ctx is not None
        removable = iid in self.containers \
            or any(s["iid"] == iid for s in self.staged) \
            or self._param_rm(iid) is not None
        res_label = "Remove Results"
        if self._results_ctx is not None:
            kind, items = self._results_ctx
            flag = "strip_results_weather" if kind == "weathers" else "strip_results"
            if all(s.get(flag) for s in items):
                res_label = "Restore Results"
        frz_label = ("Restore to Frozen"
                     if self._unfreeze_ctx and all(s.get("unfreeze")
                                                   for s in self._unfreeze_ctx)
                     else "Change to Unfrozen")
        loc_label = ("Restore Location"
                     if self._location_ctx and all(s.get("clear_location")
                                                   for s in self._location_ctx)
                     else "Clear Location")
        # 0 Add Study | 1 Copy Study | 2 Edit… | 3 Rename… |
        # 4 Revert to Source | 5 Change/Restore Frozen |
        # 6 Remove/Restore Results | 7 Clear/Restore Location |
        # 8 Retrieve Dependencies | 9 Remove
        states = (self._add_study_ok, self._copy_study_ctx is not None,
                  editable, self._rename_ctx is not None,
                  self._revert_ctx is not None,
                  self._unfreeze_ctx is not None,
                  self._results_ctx is not None,
                  self._location_ctx is not None,
                  self._deps_ctx is not None, removable)
        if not any(states):
            return
        for i, ok in enumerate(states):
            self._menu.entryconfig(i, state="normal" if ok else "disabled")
        self._menu.entryconfig(5, label=frz_label)
        self._menu.entryconfig(6, label=res_label)
        self._menu.entryconfig(7, label=loc_label)
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def _delete_key(self, _event):
        self._remove()

    def _toggle_results(self):
        """Flag/unflag saved-result removal for the resolved target (applied by
        write_psu on save). Models: drop all their wrappers. Weathers: drop
        every staged model's wrappers computed under that weather case."""
        if self._results_ctx is None:
            return
        kind, items = self._results_ctx
        flag = "strip_results_weather" if kind == "weathers" else "strip_results"
        on = not all(s.get(flag) for s in items)
        for s in items:
            s[flag] = on
            self._refresh_marks(s)
        self.on_change()

    def _retrieve(self):
        """Right-click "Retrieve Dependencies": stage what the resolved
        staged models' saved results still need (missing_deps) — runs
        through the App so weather clashes can open the duel."""
        if self._deps_ctx and self._retrieve_cb is not None:
            self._retrieve_cb(self._deps_ctx)

    def _toggle_location(self):
        """Flag/unflag clearing a staged model's map location (East/North set
        to 0 by write_psu on save — the VesselNoLocation shape). Toggles back
        with Restore Location."""
        if self._location_ctx is None:
            return
        on = not all(s.get("clear_location") for s in self._location_ctx)
        for s in self._location_ctx:
            s["clear_location"] = on
            self._refresh_marks(s)
        self.on_change()

    def _toggle_unfreeze(self):
        """Force staged Pure(s) to Unfrozen (drop their saved material data so
        PHAST uses its database) — or restore to Frozen. Applied on save via
        write_psu(unfreeze=). Pures only."""
        if self._unfreeze_ctx is None:
            return
        on = not all(s.get("unfreeze") for s in self._unfreeze_ctx)
        for s in self._unfreeze_ctx:
            s["unfreeze"] = on
            self._refresh_pure(s)
        self.on_change()

    # --- staged edits (right-click "Edit…" on a field row) ---
    def _edit_target(self, iid) -> tuple | None:
        """(staged item, its node, field label) when iid is an editable field
        row: directly inside a staged model's Input/Bund section, or directly
        under a staged weather. Materials are deliberately not editable."""
        byiid = {s["iid"]: s for s in self.staged}
        top = self.tree.parent(iid)   # a field row is never the staged root
        while top and top not in byiid:
            top = self.tree.parent(top)
        if not top:
            return None
        s = byiid[top]
        node = s["ws"].nodes[s["ids"][0]]
        label = self.tree.item(iid, "text")
        if node.cls == "Weather":
            ok = self.tree.parent(iid) == top
        elif node.cls in ("Vessel", "Source"):
            pb = self._body(self.tree.parent(iid))
            if pb[:2] == "SG":                 # a field inside a Segment node
                mid, _, kk = pb[2:].partition(".")
                ok = mid.isdigit() and kk.isdigit()
                if ok:
                    label = f"Segment {int(kk) + 1} · {label}"
            elif self.tree.parent(iid) == top:
                ok = True   # the model's own Note row (section rows fail the
            else:           # edit_spec lookup below by label anyway)
                ok = pb[:2] in ("IN", "BD") and pb[2:].isdigit()
        else:
            return None
        if not ok or not self._can_edit(s, node, label):
            return None
        return (s, node, label)

    def _can_edit(self, s: dict, node, label: str) -> bool:
        """Whether a field resolves on this staged object — shared by the
        single-row Edit target and bulk apply. Adding a bund starts with its
        area; height follows once one is staged."""
        if psu.edit_spec(s["ws"], node, label) is None:
            return False
        if label == "Bund Height" and not psu.model_bund(s["ws"], node)[0] \
                and "Bund Area" not in (s.get("edits") or {}):
            return False
        return True

    def bulk_apply(self, items, label: str, value) -> tuple[int, list[str]]:
        """Apply one staged edit to many objects; (applied count, skipped
        labels). Objects the field doesn't resolve on are skipped — e.g.
        Pressure on a Source, Bund Height with no bund/area."""
        done, skipped = 0, []
        for s in items:
            node = s["ws"].nodes[s["ids"][0]]
            if self._can_edit(s, node, label):
                self._set_edit(s, label, value)
                done += 1
            else:
                skipped.append(s["label"])
        return done, skipped

    def _current_value(self, s: dict, label: str):
        """(kind, value) of a field on one staged object right now — its staged
        edit if any, else the source stored value (SI float / enum int / note
        str). None when the field doesn't resolve on this object."""
        node = s["ws"].nodes[s["ids"][0]]
        spec = psu.edit_spec(s["ws"], node, label)
        if spec is None:
            return None
        target, attr, kind, elem = spec
        edits = s.get("edits") or {}
        if label in edits:
            return (kind, edits[label])
        if kind == "note":
            return (kind, psu.note(s["ws"], node))
        raw = (target.arrays[attr][elem] if elem is not None
               else target.attrs.get(attr))
        if raw is None:
            return None
        return (kind, int(float(raw)) if kind in psu.EDIT_ENUMS else float(raw))

    def _common_value(self, items, label):
        """The shared current value across items (for prefilling a bulk edit),
        or None when they differ or the field doesn't resolve on all of them
        (item 9: show the common value, else leave blank)."""
        vals = [self._current_value(s, label) for s in items]
        if any(v is None for v in vals):
            return None
        kind, first = vals[0]
        for _, v in vals[1:]:
            same = (math.isclose(v, first, rel_tol=1e-9, abs_tol=1e-12)
                    if isinstance(v, float) else v == first)
            if not same:
                return None
        return first

    def _bulk_edit(self, items):
        """Modal bulk editor: one field + one value for every selected staged
        object of the same kind (models or weathers). Prefills the field's
        common value when all objects share it, else blank. Segment fields are
        single-object only (segment counts vary per Source)."""
        node0 = items[0]["ws"].nodes[items[0]["ids"][0]]
        table = psu.WEATHER_EDITS if node0.cls == "Weather" else psu.MODEL_EDITS
        win = tk.Toplevel(self)
        win.title(f"Bulk edit — {len(items)} objects")
        frm = ttk.Frame(win, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Field").grid(row=0, column=0, sticky="w", padx=(0, 8))
        fvar = tk.StringVar(value=next(iter(table)))
        fbox = ttk.Combobox(frm, textvariable=fvar, state="readonly",
                            values=list(table), width=26)
        fbox.grid(row=0, column=1, sticky="w")
        ttk.Label(frm, text="Value").grid(row=1, column=0, sticky="nw",
                                          padx=(0, 8), pady=(6, 0))
        val_frm = ttk.Frame(frm)
        val_frm.grid(row=1, column=1, sticky="w", pady=(6, 0))
        state = {"var": None, "txt": None, "kind": None}

        def build_value(_event=None):
            for child in val_frm.winfo_children():
                child.destroy()
            label = fvar.get()
            kind = table[label][2]
            common = self._common_value(items, label)   # shared value or None
            state.update(kind=kind, var=None, txt=None)
            if kind in psu.EDIT_ENUMS:
                state["var"] = tk.StringVar(
                    value="" if common is None
                    else psu.edit_display(common, kind, self.units))
                ttk.Combobox(val_frm, textvariable=state["var"],
                             state="readonly", width=24,
                             values=list(psu.EDIT_ENUMS[kind].values())
                             ).pack(side="left")
            elif kind == "note":
                state["txt"] = tk.Text(val_frm, width=40, height=3, wrap="word")
                if common:
                    state["txt"].insert("1.0", common)
                state["txt"].pack(side="left")
            else:
                state["var"] = tk.StringVar(
                    value="" if common is None
                    else psu.edit_entry(common, kind, self.units)[0])
                ttk.Entry(val_frm, textvariable=state["var"], width=16,
                          justify="right").pack(side="left")
                ttk.Label(val_frm, text=psu.edit_entry(0.0, kind, self.units)[1]
                          ).pack(side="left", padx=(4, 0))
        fbox.bind("<<ComboboxSelected>>", build_value)
        build_value()
        bar = ttk.Frame(frm)
        bar.grid(row=2, column=0, columnspan=2, pady=(10, 0))

        def ok():
            label = fvar.get()
            try:
                v = (state["txt"].get("1.0", "end").rstrip("\n")
                     if state["kind"] == "note"
                     else psu.edit_to_si(state["var"].get(), state["kind"],
                                         self.units))
            except ValueError:
                messagebox.showerror("Bulk edit",
                                     f"Not a valid value: {state['var'].get()!r}",
                                     parent=win)
                return
            win.destroy()
            done, skipped = self.bulk_apply(items, label, v)
            if skipped:
                messagebox.showinfo(
                    "Bulk edit", f"Applied to {done} of {done + len(skipped)} "
                    "objects. Not applicable to: " + ", ".join(skipped))
        ttk.Button(bar, text="OK", command=ok).pack(side="left", padx=4)
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side="left", padx=4)
        # Enter = OK, unless typing in a note's multi-line text field
        win.bind("<Return>", lambda e: None if state["kind"] == "note"
                 and win.focus_get() is state["txt"] else ok())
        win.grab_set()
        win.wait_window()

    # --- staged renames (right-click "Rename…" or F2 on a renameable row) ---
    def _rename_target(self, iid):
        """("container", iid) | ("staged", item) when iid is renameable: a
        study container, a Vessel/Source staged inside one, or a staged
        Weather; else None."""
        if iid in self.containers:
            return ("container", iid)
        s = next((s for s in self.staged if s["iid"] == iid), None)
        if s is not None and (s["group"] in self.containers
                              or s["group"] == "Global Weathers"):
            return ("staged", s)
        return None

    def _f2(self, _event):
        """F2 renames if the row is renameable, else opens Edit (item 3)."""
        iid = self.tree.focus()
        if not iid:
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        self._compute_ctx(iid)
        if self._rename_ctx is not None:
            self._rename()
        elif self._edit_ctx is not None or self._bulk_ctx is not None:
            self._edit()

    def _double(self, event):
        """Double-click opens Edit if the row is editable, else Rename — the
        inverse preference of F2 (per user: default to Edit). Falls through to
        the default expand/collapse when the row is neither."""
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self._compute_ctx(iid)
        if self._edit_ctx is not None or self._bulk_ctx is not None:
            self._edit()
            return "break"
        if self._rename_ctx is not None:
            self._rename()
            return "break"
        # neither: let Treeview toggle the row open/closed as usual

    def rename_staged(self, s: dict, new: str) -> bool:
        """Rename a staged Vessel/Source or Weather (written via write_psu's
        renames). False if empty or already staged in the same group."""
        new = new.strip()
        if not new or self.find_staged(s["group"], new) is not None:
            return False
        s["label"] = new
        self.tree.item(s["iid"], text=new)
        self._refresh_marks(s)
        self._sort_group(s["group"])
        self.on_change()
        return True

    def rename_container(self, iid: str, new: str) -> bool:
        """Rename a study container (its label IS the study name the writer
        emits). False if empty or another container already has the name."""
        new = new.strip()
        if not new or any(k != iid and c["label"].lower() == new.lower()
                          for k, c in self.containers.items()):
            return False
        c = self.containers[iid]
        c["label"] = new
        self.tree.item(iid, text=new)
        self._mark_container(iid)
        self._sort_group("Studies")
        self.on_change()
        return True

    def _rename(self):
        """Modal name entry for the right-clicked model / study container."""
        if self._rename_ctx is None:
            return
        kind, obj = self._rename_ctx
        cur = self.containers[obj]["label"] if kind == "container" else obj["label"]
        win = tk.Toplevel(self)
        win.title(f"Rename: {cur}")
        frm = ttk.Frame(win, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Name").grid(row=0, column=0, padx=(0, 8))
        var = tk.StringVar(value=cur)
        ent = ttk.Entry(frm, textvariable=var, width=32)
        ent.grid(row=0, column=1)
        bar = ttk.Frame(frm)
        bar.grid(row=1, column=0, columnspan=2, pady=(10, 0))

        def ok():
            new = var.get()
            done = (self.rename_container(obj, new) if kind == "container"
                    else self.rename_staged(obj, new))
            if not done:
                messagebox.showerror(
                    "Rename", f"Cannot rename to {new.strip()!r} — empty or "
                    "that name is already staged there.", parent=win)
                return
            win.destroy()
        ttk.Button(bar, text="OK", command=ok).pack(side="left", padx=4)
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side="left", padx=4)
        win.bind("<Return>", lambda e: ok())   # Enter = OK
        ent.focus_set()
        ent.select_range(0, "end")
        win.grab_set()
        win.wait_window()

    def _set_edit(self, s: dict, label: str, value):
        """Store one staged edit (an SI float, enum code, or note text) and
        refresh the open sections so the row shows it (blue bold)."""
        edits = s.setdefault("edits", {})
        edits[label] = value
        node = s["ws"].nodes[s["ids"][0]]
        if label == "Bund Area" and node.cls in ("Vessel", "Source") \
                and not psu.model_bund(s["ws"], node)[0]:
            # enabling a bund: height defaults to 0 (explicit, revertible)
            edits.setdefault("Bund Height", 0.0)
        self._fix_bund_header(s)
        self.rerender()
        self._refresh_marks(s)
        self.on_change()

    def _clear_edit(self, s: dict, label: str):
        edits = s.get("edits", {})
        edits.pop(label, None)
        node = s["ws"].nodes[s["ids"][0]]
        if label == "Bund Area" and node.cls in ("Vessel", "Source") \
                and not psu.model_bund(s["ws"], node)[0]:
            edits.pop("Bund Height", None)   # a new bund can't outlive its area
        self._fix_bund_header(s)
        self.rerender()
        self._refresh_marks(s)
        self.on_change()

    # --- revert to source (right-click "Revert to Source") ---
    @staticmethod
    def _label_section(label: str) -> str:
        """Which model section a staged-edit label belongs to: DG (a segment
        field), BD (a bund field), NT (the model's own Note row), else IN."""
        if label.startswith("Segment "):
            return "DG"
        if label in ("Bund Area", "Bund Height"):
            return "BD"
        if label == "Note":
            return "NT"
        return "IN"

    def _scoped_labels(self, s: dict, iid: str) -> list:
        """The staged-edit labels of `s` living at-or-below tree row `iid` (a
        section / segment / Note / single-field row). [] when none."""
        edits = list(s.get("edits") or {})
        if not edits:
            return []
        node = s["ws"].nodes[s["ids"][0]]
        nid = node.id
        body = self._body(iid)
        if body == f"NT{nid}":
            return [l for l in edits if l == "Note"]
        if body in (f"IN{nid}", f"DG{nid}", f"BD{nid}"):
            return [l for l in edits if self._label_section(l) == body[:2]]
        if body.startswith(f"SG{nid}."):
            k = body[len(f"SG{nid}."):]
            if k.isdigit():            # the whole Segment row (all its fields)
                return [l for l in edits
                        if l.startswith(f"Segment {int(k) + 1} · ")]
            # else a field row within a segment -> _edit_target resolves it
        tgt = self._edit_target(iid)   # a single editable field row
        if tgt is not None:
            lab = tgt[2]
            return [lab] if lab in edits else []
        return []

    def _revert_plan(self, iid):
        """What a "Revert to Source" on row `iid` would undo, or None when
        nothing there is modified: ("container", iid) reverts every model in a
        study (+ its own rename); ("item", s, "all") reverts a whole staged
        object; ("item", s, [labels]) reverts a section / field subtree."""
        if iid in self.containers:
            c = self.containers[iid]
            # only a COPIED study has a source name to revert to; a user-added
            # study (ws None) is revertable only through its models' changes
            renamed = (c["ws"] is not None and c["ids"]
                       and c["label"] != c["ws"].nodes[c["ids"][0]].name)
            mod = renamed or any(self._modified(s) for s in self.staged
                                 if s["group"] == iid)
            return ("container", iid) if mod else None
        byiid = {s["iid"]: s for s in self.staged}
        if iid in byiid:                       # the staged object's own row
            s = byiid[iid]
            return ("item", s, "all") if self._modified(s) else None
        top = self.tree.parent(iid)            # a field/section row inside one
        while top and top not in byiid:
            top = self.tree.parent(top)
        if not top:
            return None
        s = byiid[top]
        labels = self._scoped_labels(s, iid)
        return ("item", s, labels) if labels else None

    def _revert_item(self, s: dict, scope):
        """Undo staged changes on one object: scope "all" drops every edit,
        the rename, and the result/unfreeze flags; else it's a list of edit
        labels to drop."""
        edits = s.setdefault("edits", {})
        node = s["ws"].nodes[s["ids"][0]]
        drop = list(edits) if scope == "all" else list(scope)
        for lab in drop:
            edits.pop(lab, None)
            if lab == "Bund Area" and not psu.model_bund(s["ws"], node)[0]:
                edits.pop("Bund Height", None)
        if scope == "all":
            s.pop("strip_results", None)
            s.pop("strip_results_weather", None)
            s.pop("clear_location", None)
            if s.get("unfreeze"):
                s["unfreeze"] = False
                self._refresh_pure(s)
            if s["label"] != node.name \
                    and self.find_staged(s["group"], node.name) in (None, s):
                s["label"] = node.name        # undo rename (unless it collides)
                self.tree.item(s["iid"], text=node.name)
                self._sort_group(s["group"])
        self._fix_bund_header(s)
        self.rerender()
        self._refresh_marks(s)
        self.on_change()

    def _revert(self):
        """Execute the computed revert plan (right-click "Revert to Source")."""
        plan = self._revert_ctx
        if plan is None:
            return
        if plan[0] == "container":
            iid = plan[1]
            c = self.containers[iid]
            for s in [s for s in self.staged if s["group"] == iid]:
                self._revert_item(s, "all")
            src = (c["ws"].nodes[c["ids"][0]].name
                   if c["ws"] is not None and c["ids"] else None)
            if src is not None and c["label"] != src \
                    and not any(k != iid and cc["label"].lower() == src.lower()
                                for k, cc in self.containers.items()):
                c["label"] = src
                self.tree.item(iid, text=src)
                self._sort_group("Studies")
            self._mark_container(iid)
            self.on_change()
        else:
            _, s, scope = plan
            self._revert_item(s, scope)

    # --- CSV export (opens straight into Excel) ---
    def export_rows(self) -> list[tuple]:
        """The New File's contents as (Group, Object, Section, Field, Value,
        Edited) rows — what write_psu will produce: staged edits applied,
        renames as the object names, values in the current display units."""
        rows = []

        def put(group, obj, section, label, value, edited=False):
            rows.append((group, obj, section, label, value,
                         "yes" if edited else ""))

        def obj_rows(group, s):
            ws, node = s["ws"], s["ws"].nodes[s["ids"][0]]
            ed = s.get("edits") or {}
            put(group, s["label"], "", "Name", s["label"],
                s["label"] != node.name)

            def fields(section, flds, seg=None):
                for f in flds:
                    ov = self._overlay(s, f.label, seg)
                    put(group, s["label"], section, f.label,
                        ov if ov is not None else f.value, ov is not None)
            if node.cls in ("Vessel", "Source"):
                fields("Input", psu.model_inputs(ws, node, self.units))
                segs = psu.source_segments(ws, node, self.units)
                if segs:
                    for k, seg in enumerate(segs):
                        fields(f"Discharge · Segment {k + 1}", seg, seg=k)
                else:
                    fields("Discharge", psu.model_discharge(ws, node, self.units))
                new_bund = "Bund Area" in ed and not psu.model_bund(ws, node)[0]
                put(group, s["label"], "Bund", "Enabled",
                    "Yes" if new_bund or psu.model_bund(ws, node)[0] else "No",
                    new_bund)
                fields("Bund", psu.model_bund(ws, node, self.units)[1])
                ov = self._overlay(s, "Note")   # own row after Bund
                put(group, s["label"], "", "Note",
                    ov if ov is not None else psu.note(ws, node) or "-",
                    ov is not None)
            elif node.cls == "Weather":
                fields("Weather", psu.weather_fields(ws, node, self.units))
            elif node.cls == "ParameterSet":     # staged whole global set
                for cat in psu.param_categories(ws, node):
                    for _, lab, val in psu.modified_param_attrs(ws, cat):
                        put(group, s["label"], cat.name, lab, val)
            elif node.cls.endswith("RefData"):   # staged category / param subset
                for attr, lab, val in psu.modified_param_attrs(ws, node):
                    if s.get("attrs") is not None and attr not in s["attrs"]:
                        continue
                    put(group, s["label"], node.name, lab, val)
            elif node.cls == "streamType":
                if psu.is_pure(node):
                    frozen = node.name in psu.frozen_chemicals(ws)
                    put(group, s["label"], "Material", "Frozen",
                        "Unfrozen (Forced)" if s.get("unfreeze")
                        else "Frozen" if frozen
                        else "Unfrozen (PHAST Default)", s.get("unfreeze"))
                    nt = psu.note(ws, node)
                    if nt:
                        put(group, s["label"], "Material", "Note", nt)
                else:
                    basis, mrows = psu.material_rows(ws, node, dual=True)
                    put(group, s["label"], "Material", "Basis", basis)
                    for r in mrows:
                        if len(r) == 3:
                            put(group, s["label"],
                                "Composition (mole % / mass %)", r[0],
                                f"{r[1]} / {r[2]}")
                        else:
                            put(group, s["label"], "Material", r[0], r[1])
        for c_iid, c in self.containers.items():
            for s in sorted((s for s in self.staged if s["group"] == c_iid),
                            key=lambda s: s["label"].lower()):
                obj_rows(f"Study: {c['label']}", s)
        for grp in ("Pures", "Mixtures", "Global Weathers", "Parameters"):
            for s in sorted((s for s in self.staged if s["group"] == grp),
                            key=lambda s: s["label"].lower()):
                obj_rows(grp, s)
        return rows

    def export_csv(self):
        """Write the staged New File to a CSV (utf-8 BOM so Excel opens the
        °C/m² symbols correctly)."""
        if not (self.staged or self.containers):
            messagebox.showinfo("Export CSV", "Nothing staged yet.")
            return
        path = filedialog.asksaveasfilename(
            title="Export New File as CSV", defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), ("All", "*.*")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            wr = csv.writer(f)
            wr.writerow(("Group", "Object", "Section", "Field", "Value", "Edited"))
            wr.writerows(self.export_rows())
        messagebox.showinfo("Export CSV", f"Wrote {path}")

    def _source_display(self, s: dict, label: str) -> str:
        """A field's source value rendered like the field views (the 'was'
        side of the change log)."""
        node = s["ws"].nodes[s["ids"][0]]
        spec = psu.edit_spec(s["ws"], node, label)
        if spec is None:
            return "-"
        target, attr, kind, elem = spec
        if kind == "note":
            return psu.note(s["ws"], node) or "-"
        raw = (target.arrays[attr][elem] if elem is not None
               else target.attrs.get(attr))
        if raw is None:
            return "-"
        v = int(float(raw)) if kind in psu.EDIT_ENUMS else float(raw)
        return psu.edit_display(v, kind, self.units)

    def _obj_changes(self, s: dict) -> list[str]:
        """Human-readable change lines for one staged object (edits as
        old -> new, rename, result removal) — the change log's detail."""
        node = s["ws"].nodes[s["ids"][0]]
        out = []
        if s["label"] != node.name:
            out.append(f'renamed from "{node.name}"')
        for label, val in (s.get("edits") or {}).items():
            spec = psu.edit_spec(s["ws"], node, label)
            if spec is None:
                continue
            kind = spec[2]
            new = psu.edit_display(val, kind, self.units)
            if kind == "note":
                out.append(f'Note: "{new}"')
            else:
                out.append(f"{label}: {self._source_display(s, label)} -> {new}")
        if s.get("strip_results"):
            out.append("saved results removed")
        if s.get("strip_results_weather"):
            out.append("saved results removed file-wide for this weather case")
        if s.get("clear_location"):
            has, east, north = psu.model_location(s["ws"], node)
            conv, ul = self.units["height"]
            out.append(f"location cleared (was {conv(east):.4g}, "
                       f"{conv(north):.4g} {ul})")
        return out

    def change_log(self, name: str) -> str:
        """The detail behind the status bar: staged counts + every edit,
        rename and result removal, written next to the saved PSU as a .log."""
        n_models = sum(1 for s in self.staged if s["group"] in self.containers)
        n_mat = sum(1 for s in self.staged if s["group"] in ("Pures", "Mixtures"))
        n_wx = sum(1 for s in self.staged if s["group"] == "Global Weathers")
        uname = next((k for k, v in psu.UNIT_SYSTEMS.items()
                      if v is self.units), "?")
        L = [f"Change log for {name}.PSU",
             f"Generated {datetime.now():%Y-%m-%d %H:%M:%S}",
             f"Display units: {uname}",
             f"Staged: {n_models} model(s) in {len(self.containers)} study(ies), "
             f"{n_mat} material(s), {n_wx} weather(s)", "",
             "CHANGES", "-------"]
        any_change = False
        for iid, c in self.containers.items():
            hdr = f'Study "{c["label"]}"'
            if c["ws"] is None:
                hdr += " (new)"
            models = sorted((s for s in self.staged if s["group"] == iid),
                            key=lambda s: s["label"].lower())
            blocks = [(s, self._obj_changes(s)) for s in models]
            blocks = [(s, ch) for s, ch in blocks if ch]
            if not blocks and not c["ws"] is None:
                continue
            L.append(hdr)
            any_change = True
            for s, ch in blocks:
                L.append(f'  {s["ws"].nodes[s["ids"][0]].cls} "{s["label"]}":')
                L += [f"    - {x}" for x in ch]
        wx_blocks = [(s, self._obj_changes(s)) for s in self.staged
                     if s["group"] == "Global Weathers"]
        wx_blocks = [(s, ch) for s, ch in wx_blocks if ch]
        if wx_blocks:
            any_change = True
            L.append("Weathers")
            for s, ch in wx_blocks:
                L.append(f'  Weather "{s["label"]}":')
                L += [f"    - {x}" for x in ch]
        forced = [s for s in self.staged
                  if s["group"] == "Pures" and s.get("unfreeze")]
        if forced:
            any_change = True
            L.append("Materials")
            for s in forced:
                L.append(f'  Pure "{s["label"]}": forced to Unfrozen '
                         "(uses PHAST database defaults)")
        if not any_change:
            L.append("(no edits, renames or result removals)")
        return "\n".join(L) + "\n"

    def _fix_bund_header(self, s: dict):
        """The Bund section row's Yes/No: an edited area on a bund-less model
        means the saved file WILL have a bund."""
        node = s["ws"].nodes[s["ids"][0]]
        if node.cls not in ("Vessel", "Source"):
            return
        bd = f"{s['iid'].partition('|')[0]}|BD{node.id}"
        if self.tree.exists(bd):
            has = psu.model_bund(s["ws"], node)[0] \
                or "Bund Area" in (s.get("edits") or {})
            self.tree.set(bd, "cls", "Yes" if has else "No")

    def _edit(self):
        """Modal editor for one staged field: numeric entry in the current
        unit system, enum dropdown, or note text. OK stores the value on the
        staged item (applied by write_psu on save); Revert drops it. With a
        multi-selection of staged models/weathers it's the bulk editor."""
        if self._bulk_ctx is not None:
            self._bulk_edit(self._bulk_ctx)
            return
        if self._edit_ctx is None:
            return
        s, node, label = self._edit_ctx
        ws = s["ws"]
        target, attr, kind, elem = psu.edit_spec(ws, node, label)
        cur = (s.get("edits") or {}).get(label)
        raw = (target.arrays[attr][elem] if target is not None
               and elem is not None else None)
        win = tk.Toplevel(self)
        win.title(f"Edit: {label} — {node.name}")
        frm = ttk.Frame(win, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=label).grid(row=0, column=0, sticky="nw", padx=(0, 8))
        var = txt = None
        if kind in psu.EDIT_ENUMS:
            src = int(float(raw if raw is not None else target.attrs[attr]))
            var = tk.StringVar(value=psu.edit_display(
                cur if cur is not None else src, kind, self.units))
            w = ttk.Combobox(frm, textvariable=var, state="readonly", width=24,
                             values=list(psu.EDIT_ENUMS[kind].values()))
        elif kind == "note":
            w = txt = tk.Text(frm, width=48, height=4, wrap="word")
            txt.insert("1.0", cur if cur is not None else psu.note(ws, node))
        else:
            num, unit = psu.edit_entry(
                cur if cur is not None
                else float(raw if raw is not None
                           else target.attrs.get(attr, 0)),   # e.g. DikeArea
                kind, self.units)                             # absent: no bund yet
            var = tk.StringVar(value=num)
            w = ttk.Entry(frm, textvariable=var, width=16, justify="right")
            ttk.Label(frm, text=unit).grid(row=0, column=2, sticky="w", padx=(4, 0))
        w.grid(row=0, column=1, sticky="w")
        bar = ttk.Frame(frm)
        bar.grid(row=1, column=0, columnspan=3, pady=(10, 0))

        def ok():
            try:
                v = (txt.get("1.0", "end").rstrip("\n") if kind == "note"
                     else psu.edit_to_si(var.get(), kind, self.units))
            except ValueError:
                messagebox.showerror("Edit", f"Not a valid value: {var.get()!r}",
                                     parent=win)
                return
            win.destroy()
            self._set_edit(s, label, v)
        ttk.Button(bar, text="OK", command=ok).pack(side="left", padx=4)
        if cur is not None:
            ttk.Button(bar, text="Revert to source", command=lambda: (
                win.destroy(), self._clear_edit(s, label))).pack(side="left", padx=4)
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side="left", padx=4)
        if kind != "note":   # Enter = OK (a note's text field needs Enter)
            win.bind("<Return>", lambda e: ok())
        w.focus_set()
        win.grab_set()
        win.wait_window()

    def _remove(self):
        cur = self.tree.focus()
        sel = self.tree.selection()
        for iid in (sel if cur in sel else (cur,)):   # multi-selection removes
            if not self.tree.exists(iid):   # went with its container already
                continue
            if iid in self.containers:
                self.remove_container(iid)
                continue
            rm = self._param_rm(iid)   # a parameter-tree level (group row /
            if rm is not None:         # LP row / a staged field row)
                if rm[0] == "items":
                    for s in rm[1]:
                        if s in self.staged:
                            self.remove_staged(s)
                else:
                    self._remove_param_attr(rm[1], rm[2])
                continue
            s = next((s for s in self.staged if s["iid"] == iid), None)
            if s is not None:
                group = s["group"]   # (tree parent may be an LP display row)
                self.remove_staged(s)
                if group == "newstudy" and not self.tree.get_children(group):
                    self.remove_container(group)   # emptied generated study

    def remove_container(self, iid):
        """Remove a study container and every model staged inside it."""
        for s in [s for s in self.staged if s["group"] == iid]:
            self.staged.remove(s)
            self.views.pop(s["iid"], None)
        del self.containers[iid]
        self.tree.delete(iid)
        self._recount("Studies")

    def remove_staged(self, s: dict):
        parent = self.tree.parent(s["iid"])
        self.staged.remove(s)
        self.views.pop(s["iid"], None)
        self.tree.delete(s["iid"])
        if parent.startswith(("LP", "LW")) \
                and not self.tree.get_children(parent):
            self.tree.delete(parent)   # emptied Local Params/Weathers row
        self._recount(s["group"])
        self._mark_container(s["group"])  # may unmark once modified children go

    def _param_rm(self, iid):
        """What Remove means on a parameter/weather-tree row that isn't
        itself a staged item: the Global Parameters group row or a study's
        Local Parameters / Local Weathers display row -> every item under
        it; a field row inside a staged category -> that one staged attr.
        None otherwise."""
        if iid == "Parameters":
            items = [s for s in self.staged if s["group"] == "Parameters"]
            return ("items", items) if items else None
        if iid.startswith("LP") and iid[2:] in self.containers:
            items = [s for s in self.staged
                     if s["group"] == iid[2:] and _is_param(s)]
            return ("items", items) if items else None
        if iid.startswith("LW") and iid[2:] in self.containers:
            items = [s for s in self.staged if s["group"] == iid[2:]
                     and s["ws"].nodes[s["ids"][0]].cls == "Weather"]
            return ("items", items) if items else None
        if not self.tree.exists(iid):
            return None
        parent = self.tree.parent(iid)
        s = next((s for s in self.staged if s["iid"] == parent), None)
        if s is not None and _is_param(s):
            lab = self.tree.item(iid, "text")
            node = s["ws"].nodes[s["ids"][0]]
            attr = next((a for a, l, _ in
                         psu.modified_param_attrs(s["ws"], node)
                         if l == lab), None)
            if attr is not None:
                return ("attr", s, attr)
        return None

    def _remove_param_attr(self, s: dict, attr: str):
        """Un-stage one attr of a staged parameter category; the last one
        removes the category item itself."""
        node = s["ws"].nodes[s["ids"][0]]
        mods = [a for a, _, _ in psu.modified_param_attrs(s["ws"], node)]
        attrs = set(mods) if s.get("attrs") is None else set(s["attrs"])
        attrs.discard(attr)
        if not attrs:
            self.remove_staged(s)
            return
        s["attrs"] = attrs
        self.tree.set(s["iid"], "cls", f"{len(attrs)} modified")
        kids = self.tree.get_children(s["iid"])
        if kids:                       # re-render the remaining fields lazily
            self.tree.delete(*kids)
            self.tree.insert(s["iid"], "end", iid=s["iid"] + ".__", text="…")
        self.on_change()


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

        # one-line status bar: staged-work summary; progress bar during loads
        row = ttk.Frame(self)
        row.pack(fill="x")
        self.status = ttk.Label(row, text="Open a PSU to begin.", anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=6, pady=2)
        self.pbar = ttk.Progressbar(row, length=220)   # packed while loading
        self._loading = False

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

    def _run_bg(self, verb: str, fn):
        """Run fn(progress_callback) on a worker thread while the main thread
        pumps events, so the window stays live and the status bar shows real
        progress ("<verb> — n of t objects…"). Synchronous to the caller:
        returns fn's result, re-raising its exception. `_loading` guards
        against re-entrant loads/saves while events are being pumped."""
        self._loading = True
        self.pbar.pack(side="right", padx=6)
        prog, box = {"n": 0, "t": 0}, {}

        def work():
            try:
                box["out"] = fn(lambda n, t: prog.update(n=n, t=t))
            except Exception as e:   # re-raised on the main thread below
                box["err"] = e
        th = threading.Thread(target=work, daemon=True)
        th.start()
        while th.is_alive():
            t = prog["t"]
            self.pbar.configure(maximum=t or 1, value=prog["n"] if t else 0)
            self.status.config(text=f"{verb} — {prog['n']:,} of {t:,} objects…"
                               if t else f"{verb}…")
            self.update()
            th.join(0.05)
        self.pbar.pack_forget()
        self._loading = False
        if "err" in box:
            raise box["err"]
        return box["out"]

    def load(self, path: str):
        if self._loading:
            return
        fname = path.split("\\")[-1].split("/")[-1]
        try:
            ws = self._run_bg(f"Loading {fname}",
                              lambda p: psu.parse(path, progress=p))
        except Exception as e:
            self.status.config(text=f"Failed to load {fname}: {e}")
            messagebox.showerror("Open PSU", f"Could not load {fname}:\n{e}")
            return
        col = FileColumn(self.paned, ws, psu.UNIT_SYSTEMS[self.units_name.get()],
                         on_close=self.close_column, on_move=self.move_column,
                         on_compare=self.compare, on_copy=self.copy_to_new,
                         on_copy_deps=self.copy_with_deps)
        if self.newcol is not None:   # keep the New File column pinned far right
            self.paned.insert(len(self.columns), col)
        else:
            self.paned.add(col, weight=1)
        self.columns.append(col)
        DragCopy(col, self)   # drag rows onto the New File column to copy
        self.update_status()

    # --- New File staging (the writer's input; nothing hits disk yet) ---
    def new_file(self):
        if self.newcol is None:
            self.newcol = NewFileColumn(self.paned, psu.UNIT_SYSTEMS[self.units_name.get()],
                                        on_close=self.close_new,
                                        on_save=self.save_new,
                                        on_change=self.update_status,
                                        on_retrieve=self.retrieve_deps)
            self.paned.add(self.newcol, weight=1)

    def save_new(self, _col=None):
        """Write the staged New File to disk (save dialog -> psu.write_psu).
        The template scaffolding comes from the most common source workspace
        among the staged items. Only PHAST can prove the output valid."""
        nc = self.newcol
        template = nc.template_ws() if nc else None
        if template is None:
            messagebox.showinfo("Save New File", "Nothing staged yet.")
            return
        path = filedialog.asksaveasfilename(
            title="Save New File", defaultextension=".PSU",
            filetypes=[("PHAST workspace", "*.PSU"), ("All", "*.*")])
        if not path:
            return
        name = path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
        studies, materials, weathers, params = [], [], [], None
        for iid, c in nc.containers.items():
            models = [(s["ws"], s["ids"][0]) for s in nc.staged
                      if s["group"] == iid and not _non_model(s)]
            studies.append((c["label"], c["ws"],
                            c["ids"][0] if c["ids"] else None, models))
        # parameter/weather items staged INTO a study container become that
        # study's LOCAL parameters / local weathers
        local_specs, local_wx = {}, {}
        for s in nc.staged:
            if s["group"] not in nc.containers:
                continue
            lbl = nc.containers[s["group"]]["label"]
            if _is_param(s):
                local_specs.setdefault(lbl, []).append(
                    (s["ws"], s["ids"][0],
                     set(s["attrs"]) if s.get("attrs") is not None else None))
            elif s["ws"].nodes[s["ids"][0]].cls == "Weather":
                local_wx.setdefault(lbl, []).append((s["ws"], s["ids"][0]))
        for s in nc.staged:
            if s["group"] in ("Pures", "Mixtures"):
                materials.append((s["ws"], s["ids"][0]))
            elif s["group"] == "Global Weathers":
                weathers.append((s["ws"], s["ids"][0]))
            # (whole-set copies fold into category items on staging, so the
            # Parameters group holds only RefData items -> edits below; the
            # writer's params= swap stays API-only)
        # staged renames: a model whose label differs from its source name gets
        # its -XO line rewritten; a renamed study flows in via its container
        # label (the writer's graft-rename path, same as New Study)
        renames = {}
        for s in nc.staged:
            if (s["group"] in nc.containers or s["group"] == "Global Weathers") \
                    and s["label"] != s["ws"].nodes[s["ids"][0]].name:
                renames[(id(s["ws"]), s["ids"][0])] = s["label"]
        # stale results: which models lose which wrappers — nc.strip_plan is
        # the single source of truth (it also drives the results-icon
        # preview); see its docstring for the full PHAST-validated rules
        plan = nc.strip_plan(template)
        strip = {}
        for s in nc.staged:
            spec = plan.get(id(s))
            if spec:
                strip[(id(s["ws"]), s["ids"][0])] = spec
        granular = [s for s in nc.staged if s["group"] == "Parameters"
                    and s["ws"].nodes[s["ids"][0]].cls.endswith("RefData")]
        # Pures forced to Unfrozen: drop their registry DataItems (by chemical
        # name — registry data is shared by name)
        unfreeze = {s["ws"].nodes[s["ids"][0]].name for s in nc.staged
                    if s["group"] == "Pures" and s.get("unfreeze")}
        # staged edits -> per-node attr substitutions (+ synthesized notes)
        edits, new_notes = {}, []
        for s in nc.staged:
            for label, val in (s.get("edits") or {}).items():
                sws = s["ws"]
                node = sws.nodes[s["ids"][0]]
                spec = psu.edit_spec(sws, node, label)
                if spec is None:
                    continue
                target, attr, kind, elem = spec
                if kind == "note":
                    lines = str(val).splitlines() or [""]
                    if target is None:
                        new_notes.append((sws, node.id, lines))
                    else:
                        edits.setdefault((id(sws), target.id), {})[attr] = lines
                elif elem is not None:   # one array element (a Segment field)
                    edits.setdefault((id(sws), target.id), {}) \
                         .setdefault(attr, {})[elem] = val
                else:
                    edits.setdefault((id(sws), target.id), {})[attr] = val
                    # adding a bund to a bund-less model: flip Dike -> 1 on
                    # LocationData (DikeArea itself is inserted by the writer)
                    if label in ("Bund Area", "Bund Height"):
                        loc = psu.edit_spec(sws, node, "Bund Area")[0]
                        if loc.attrs.get("Dike") != "1":
                            edits.setdefault((id(sws), loc.id), {})["Dike"] = 1
            # dependent values (user decision 2026-07-11): mark what a Vessel
            # edit invalidates null/stale (state 1 + sentinel; the
            # null-sample shape) so neither PHAST nor a reopen of the file
            # here reads them as real. P/T -> the stored phase + the
            # PHAST-computed one of Mass/Volume; an edited Mass/Volume is
            # the new user-entered basis -> the other goes stale, plus the
            # discharge Duration (inventory/rate) inside the kept discharge
            # wrappers. Leak Size/Height/Direction/Bund stale nothing.
            node = s["ws"].nodes[s["ids"][0]]
            labs = set(s.get("edits") or {})
            mv = {"Mass": "Inventory", "Volume": "VolumeInventory"}
            edited_mv = {mv[l] for l in labs & mv.keys()}
            if node.cls == "Vessel" and \
                    (edited_mv or {"Pressure", "Temperature"} & labs):
                disc = psu._child(s["ws"], node.id, "Discharge")
                if disc is not None:
                    dep = edits.setdefault((id(s["ws"]), disc.id), {})
                    if {"Pressure", "Temperature"} & labs:
                        dep.setdefault("PhaseCode", psu.STALE)
                    stale_mv = (set(mv.values()) - edited_mv if edited_mv
                                else {a for a in mv.values()
                                      if disc.aflags.get(a) != "7"})
                    for a in stale_mv:
                        dep.setdefault(a, psu.STALE)
                if edited_mv:
                    for i in s["ws"].subtree(node.id):
                        if s["ws"].nodes[i].cls == "DischargeResults":
                            edits.setdefault((id(s["ws"]), i), {})[
                                "AvgReleaseDurations"] = psu.STALE
            # clear map location: zero the Geometry Xcoords/Ycoords (the
            # VesselNoLocation shape — arrays stay, values -> 0, state kept)
            if s.get("clear_location"):
                geom = psu._child(s["ws"], node.id, "Geometry")
                if geom is not None:
                    ge = edits.setdefault((id(s["ws"]), geom.id), {})
                    ge["Xcoords"] = {0: 0.0}
                    ge["Ycoords"] = {0: 0.0}
        # granular parameter transfers: a staged category applies all its
        # modified values, a staged single param just that one — as value
        # edits (state 7) on the matching category of the destination global
        # set (the staged whole set if present, else the template's own);
        # categories match by class, the writer applies on kept and graft
        # paths alike
        if granular:
            dest_ws, dest_set = (params[0], params[0].nodes[params[1]]) \
                if params is not None else \
                (template, next(n for n in template.nodes.values()
                                if n.cls == "ParameterSet"
                                and n.parent == template.root))
            dest_cats = {c.cls: c for c in psu.param_categories(dest_ws, dest_set)}
            for s in granular:
                src_cat = s["ws"].nodes[s["ids"][0]]
                dest_cat = dest_cats.get(src_cat.cls)
                if dest_cat is None:
                    continue
                allowed = s.get("attrs")   # None = the whole category
                for attr, _, _ in psu.modified_param_attrs(s["ws"], src_cat):
                    if allowed is not None and attr not in allowed:
                        continue
                    edits.setdefault((id(dest_ws), dest_cat.id), {})[attr] = \
                        float(src_cat.attrs[attr])
        if self._loading:
            return
        try:
            warns = self._run_bg(
                f"Saving {name}.PSU",
                lambda p: psu.write_psu(path, name, template, studies,
                                        materials, weathers, params,
                                        edits=edits, new_notes=new_notes,
                                        renames=renames, strip_results=strip,
                                        unfreeze=unfreeze,
                                        local_params=local_specs,
                                        local_weathers=local_wx, progress=p))
        except Exception as e:   # surface it; don't take the GUI down
            self.status.config(text=f"Save failed: {e}")
            messagebox.showerror("Save New File", f"Write failed: {e}")
            return
        log_note = ""
        if nc.save_log.get():
            log_path = os.path.splitext(path)[0] + ".log"
            try:
                with open(log_path, "w", encoding="utf-8") as f:
                    f.write(nc.change_log(name))
                log_note = f"\n\nChange log: {log_path}"
            except OSError as e:
                log_note = f"\n\nChange log NOT written: {e}"
        self.status.config(text=f"Wrote {name}.PSU"
                           + (f" — {len(warns)} warning(s)" if warns else "")
                           + " · validate it in PHAST")
        msg = (f"Wrote {path}\n\nOpen it in PHAST to validate — "
               "that is the only real check.")
        if strip:
            msg += (f"\n\nSaved results removed from {len(strip)} model(s) "
                    "(edited inputs and/or explicit removal) — PHAST deletes "
                    "results when inputs change; re-run them to regenerate.")
        msg += log_note
        if warns:
            msg += "\n\nWarnings:\n" + "\n".join(f"• {x}" for x in warns)
        messagebox.showinfo("Save New File", msg)

    def close_new(self, col):
        self.paned.forget(col)
        col.destroy()
        self.newcol = None
        self.update_status()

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
                    self._stage_weather(ws, n, fname, "Global Weathers")
            return
        if kind == "study":   # a named container; models staged into it one by one
            c_iid = nc.add_study(ws, obj, fname)
            for m in psu.study_models(ws, obj.real_id):
                self._stage_model(ws, m, fname, c_iid)
            return
        if kind in ("Vessel", "Source"):
            # drop target (drag) wins; else the study selected in the New File
            # column; else the generated New Study
            group = (target if target in nc.containers
                     else nc.selected_study() or nc.default_study())
            self._stage_model(ws, obj, fname, group, quiet=False)
            return
        if kind in ("params", "params_set", "params_cat", "params_val"):
            # destination: the drop target (drag) or the study highlighted in
            # the New File column -> that study's LOCAL parameters; with
            # neither, the new file's Global Parameters group
            pgroup = (target if target in nc.containers
                      else nc.selected_study() or "Parameters")
        if kind in ("params", "params_set"):
            # a whole set (global view or a study's Local Parameters) folds
            # into the destination as its modified categories — no nested
            # set row (user call: mirror the new file's own tree structure)
            ps_node = ws.nodes[obj.real_id] if kind == "params" else obj
            cats = [c for c in psu.param_categories(ws, ps_node)
                    if psu.modified_param_attrs(ws, c)]
            if not cats:
                messagebox.showinfo("Copy to new file",
                                    "No modified parameters to copy.")
                return
            for c in cats:
                nc.stage_params(ws, "cat", c, fname, pgroup)
            return
        if kind == "params_cat":
            ok, label = nc.stage_params(ws, "cat", obj, fname, pgroup), obj.name
        elif kind == "params_val":
            ok = nc.stage_params(ws, "val", obj, fname, pgroup)
            label = obj[1]
        else:   # Weather — same targeting as parameters: a drop target or the
            # highlighted study makes it that study's LOCAL weather (a direct
            # Project child on save, the Sample_LocalWeathers shape); with
            # neither it stays a Global Weather
            wgroup = (target if target in nc.containers
                      else nc.selected_study() or "Global Weathers")
            self._stage_weather(ws, obj, fname, wgroup, quiet=False)
            return
        if not ok:
            messagebox.showinfo("Copy to new file", f"{label!r} is already staged.")

    def _stage_model(self, ws, node, fname, group, quiet=True) -> bool:
        """Stage a Vessel/Source into a study container; a name clash within
        that study runs the deep-equality check (psu.deep_signature — the full
        on-disk subtree, not just the curated fields): identical content
        dedups silently (the staged item and its edits stay), a real
        difference opens the modal duel with one red row per deep difference.
        Its material travels too. The already-staged notices only show for
        direct copies (quiet=False)."""
        nc = self.newcol
        prev = nc.find_staged(group, node.name)
        if prev is not None:
            if prev["ws"] is ws and prev["ids"][0] == node.id:
                if not quiet:
                    messagebox.showinfo("Copy to new file",
                                        f"{node.name!r} is already staged.")
                return False   # the same node again (e.g. a re-copied study)
            rows = psu.deep_rows(
                psu.deep_signature(prev["ws"], prev["ws"].nodes[prev["ids"][0]]),
                psu.deep_signature(ws, node))
            if not rows:       # same content -> silent dedup
                if not quiet:
                    messagebox.showinfo(
                        "Copy to new file",
                        f"{node.name!r} is already staged (same content).")
                return False
            if not self._model_duel(prev, ws, node, fname, rows):
                return False   # user kept the staged one (or closed the dialog)
            nc.remove_staged(prev)   # its material stays staged; remove by hand
        nc.stage_node(ws, node, fname, group)
        self._stage_material(ws, node, fname)
        return True

    def _model_duel(self, prev, ws, node, fname, rows=()) -> bool:
        """Two same-named Vessels/Sources want the same staged slot: modal
        side-by-side compare (the Compare window + a pick button per column),
        the curated cells plus one red row per deep-signature difference
        (`rows` from psu.deep_rows — differences outside the curated views
        would otherwise be invisible). True if the incoming model should
        replace the staged one."""
        units = psu.UNIT_SYSTEMS[self.units_name.get()]
        pm = prev["ws"].nodes[prev["ids"][0]]
        ca = self._model_cells(prev["ws"], pm, units)
        cb = self._model_cells(ws, node, units)
        for label, av, bv in rows:
            ca[label], cb[label] = av, bv
        per_file = [(f"Staged — {prev['src']}", ca), (f"New — {fname}", cb)]
        choice = self._show_compare(f"Name clash: {node.name} — pick the winner",
                                    self._ordered_labels(per_file, model=True),
                                    per_file,
                                    pick=("Keep staged", "Use new"))
        return choice == 1

    @staticmethod
    def _collision(a, b):
        """(conflicts, verifies, notes) that should drive a material duel. Two
        benign cases are cleared so they dedup silently: a 'unfrozen in both'
        verify (all stored content equal → both resolve identically in the
        destination), and — when both materials are *fully* unfrozen — the
        method/property notes too (install/version artifacts the destination
        install governs; see psu.signature_diff). Genuine conflicts
        (composition, frozen-coefficient differences) always remain."""
        conflicts, verifies, notes = psu.signature_diff(a, b)
        verifies = [v for v in verifies if "unfrozen in both" not in v]
        if psu._all_unfrozen(a) and psu._all_unfrozen(b):
            notes = []
        return conflicts, verifies, notes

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
            conflicts, verifies, notes = self._collision(a, b)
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

    def copy_with_deps(self, col: FileColumn, iid):
        """Right-click "Copy with dependencies": the normal copy (material,
        study targeting, name-clash duels), then stage whatever its saved
        results still need (missing_deps: weather cases + source-study
        local parameters; Global Parameters deliberately excluded). If a
        name-clash duel kept a previously staged rival, the retrieval runs
        for that survivor instead."""
        n = col.ws.nodes[int(iid)]
        self.copy_to_new(col, iid)
        nc = self.newcol
        if nc is None:
            return
        s = next((x for x in nc.staged if x["ws"] is col.ws and x["ids"]
                  and x["ids"][0] == n.id
                  and x["group"] in nc.containers), None)
        if s is None:   # the duel kept the staged rival — fetch deps for it
            low = n.name.lower()
            s = next((x for x in nc.staged if x["group"] in nc.containers
                      and not _non_model(x)
                      and x["label"].lower() == low), None)
        if s is not None:
            self.retrieve_deps([s])

    def retrieve_deps(self, items: list[dict]):
        """Stage what each staged model's saved results still need
        (missing_deps): global weather cases (clashes with a different-file
        same-named staged weather open the pick-a-winner duel), source-study
        local weathers into the container, and the source study's local
        parameter categories (the effective-locals match). The glyphs fill
        in as the dependencies land."""
        nc = self.newcol
        for s in items:
            for kind, node in nc.missing_deps(s):
                if kind == "lp":
                    nc.stage_params(s["ws"], "cat", node, s["src"],
                                    group=s["group"])
                elif kind == "lwx":
                    self._stage_weather(s["ws"], node, s["src"], s["group"])
                else:   # "gwx"
                    self._stage_weather(s["ws"], node, s["src"], "Global Weathers")

    def _stage_weather(self, ws, wnode, fname, group, quiet=True) -> bool:
        """Stage a Weather (into Global Weathers or a study container — the
        dependency retrieval and every copy path share this). A same-name
        collision runs the deep-equality check (psu.deep_signature — the
        whole on-disk subtree, so uncurated WeatherParameters differences
        count too): identical content dedups silently; a real difference
        opens the modal duel (curated fields + one red row per deep
        difference, Keep staged / Use new — the material/model clash
        pattern). True if the incoming weather ends up staged. The
        already-staged notices only show for direct copies (quiet=False)."""
        nc = self.newcol
        prev = nc.find_staged(group, wnode.name)
        if prev is None:
            return nc.stage_node(ws, wnode, fname, group)
        if prev["ws"] is ws and prev["ids"][0] == wnode.id:
            if not quiet:
                messagebox.showinfo("Copy to new file",
                                    f"{wnode.name!r} is already staged.")
            return False   # the very node — already staged
        rows = psu.deep_rows(
            psu.deep_signature(prev["ws"], prev["ws"].nodes[prev["ids"][0]]),
            psu.deep_signature(ws, wnode))
        if not rows:
            if not quiet:
                messagebox.showinfo(
                    "Copy to new file",
                    f"{wnode.name!r} is already staged (same content).")
            return False   # same content -> silent dedup
        units = psu.UNIT_SYSTEMS[self.units_name.get()]
        ca = self._weather_cells(prev["ws"], prev["ws"].nodes[prev["ids"][0]],
                                 units)
        cb = self._weather_cells(ws, wnode, units)
        for label, av, bv in rows:
            ca[label], cb[label] = av, bv
        per_file = [(f"Staged — {prev['src']}", ca), (f"New — {fname}", cb)]
        choice = self._show_compare(
            f"Weather conflict: {wnode.name} — pick the winner",
            self._ordered_labels(per_file, model=False), per_file,
            pick=("Keep staged", "Use new"))
        if choice == 1:
            nc.remove_staged(prev)
            return nc.stage_node(ws, wnode, fname, group)
        return False

    def close_column(self, col: FileColumn):
        self.paned.forget(col)
        self.columns.remove(col)
        col.destroy()
        self.update_status()

    def move_column(self, col: FileColumn, delta: int):
        i = self.columns.index(col)
        j = i + delta
        if 0 <= j < len(self.columns):
            self.paned.insert(j, col)   # repositions an already-managed pane
            self.columns.insert(j, self.columns.pop(i))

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
            messagebox.showinfo("Compare", "Right-click a Vessel/Source, "
                                "Pure/Mixture, or Weather row to compare it "
                                "across files.")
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
            elif kind == "weather":
                title = f"{obj} — weather"
                w = psu.find_weather(col.ws, obj)
                cells = self._weather_cells(col.ws, w, units) if w is not None else None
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
            cells["Frozen"] = ("Frozen" if st.name in psu.frozen_chemicals(ws)
                               else "Unfrozen (PHAST Default)")
        cells["Note"] = rows[-1][1]
        return cells

    @staticmethod
    def _weather_cells(ws, w, units):
        """The compare-window rows for one Weather: its curated field list."""
        return {f.label: f.value for f in psu.weather_fields(ws, w, units)}

    @staticmethod
    def _model_cells(ws, m, units):
        """The compare-window rows for one Vessel/Source: Study, Input +
        Discharge fields, its material as normalized mole % (Note stays text).
        A Source's discharge is one row group per segment."""
        cells = {"Study": psu.study_of(ws, m)}
        for f in psu.model_inputs(ws, m, units):
            cells[f"Input · {f.label}"] = f.value
        segs = psu.source_segments(ws, m, units)
        if segs:
            for k, seg in enumerate(segs):
                for f in seg:
                    cells[f"Discharge · Segment {k + 1} · {f.label}"] = f.value
        else:
            for f in psu.model_discharge(ws, m, units):
                cells[f"Discharge · {f.label}"] = f.value
        cells["Note"] = psu.note(ws, m) or "-"   # own row, no longer an Input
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
        hsb = ttk.Scrollbar(win, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        hsb.pack(side="bottom", fill="x")
        tv.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        CellTip(tv)   # full text on hover when a column truncates it
        if pick:   # modal: block until a button is clicked or the window closes
            win.grab_set()
            win.wait_window()
            return choice[0] if choice else None
        return tv

    def update_status(self):
        """The status bar's idle text: what's staged (the writer's actual
        input — unlike the old closure preview, which undercounted)."""
        nc = self.newcol

        def n(count, word, plural=None):
            return f"{count} {plural or word + 's' if count != 1 else word}"
        if nc is None or not (nc.staged or nc.containers):
            k = len(self.columns)
            self.status.config(text=f"{n(k, 'file')} loaded — right-click or "
                               "drag rows to stage a New File." if k
                               else "Open a PSU to begin.")
            return
        models = sum(1 for s in nc.staged
                     if s["group"] in nc.containers and not _non_model(s))
        mats = sum(1 for s in nc.staged if s["group"] in ("Pures", "Mixtures"))
        wx = sum(1 for s in nc.staged if s["group"] == "Global Weathers"
                 or (s["group"] in nc.containers
                     and s["ws"].nodes[s["ids"][0]].cls == "Weather"))
        prm = sum(1 for s in nc.staged
                  if s["group"] == "Parameters" or _is_param(s))
        edits = sum(len(s.get("edits") or {}) for s in nc.staged)
        renames = sum(1 for s in nc.staged if s["group"] in nc.containers
                      and not _non_model(s)
                      and s["label"] != s["ws"].nodes[s["ids"][0]].name)
        renames += sum(1 for c in nc.containers.values()
                       if c["ws"] is not None and c["ids"]
                       and c["label"] != c["ws"].nodes[c["ids"][0]].name)
        parts = [f"Staged: {n(models, 'model')} in "
                 f"{n(len(nc.containers), 'study', 'studies')}",
                 n(mats, 'material'), n(wx, 'weather')]
        if prm:
            parts.append(n(prm, 'parameter item'))
        if edits:
            parts.append(n(edits, 'edit'))
        if renames:
            parts.append(n(renames, 'rename'))
        self.status.config(text=" · ".join(parts))


if __name__ == "__main__":
    App(sys.argv[1:]).mainloop()
