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
from tkinter import ttk, filedialog

from phast import psu

# Top-level classes the user thinks in terms of, mapped to friendly labels.
FRIENDLY = {
    "Project": "Study/Folder",
    "Vessel": "Model",
    "Source": "Model",
    "WeatherFolder": "Weather folder",
    "Weather": "Weather",
    "ModelMaterial": "Material",
    "component": "Material",
    "stream": "Mixture",
    "ParameterSet": "Parameters",
    "system": "Material database",
}


class FileColumn(ttk.Frame):
    """One loaded workspace shown as a lazily-populated tree."""

    def __init__(self, master, ws: psu.Workspace, on_select):
        super().__init__(master)
        self.ws = ws
        self.on_select = on_select

        ttk.Label(self, text=ws.path.split("\\")[-1].split("/")[-1],
                  font=("", 9, "bold")).pack(anchor="w")
        self.tree = ttk.Treeview(self, columns=("cls",), selectmode="extended", height=30)
        self.tree.heading("#0", text="Name")
        self.tree.heading("cls", text="Type")
        self.tree.column("cls", width=130, anchor="w")
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewOpen>>", self._expand)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())

        self._insert(str(ws.root), ws.root)

    def _label(self, nid: int) -> tuple[str, str]:
        n = self.ws.nodes[nid]
        return n.name or "(unnamed)", FRIENDLY.get(n.cls, n.cls)

    def _insert(self, iid: str, nid: int):
        name, cls = self._label(nid)
        self.tree.insert("", "end", iid=iid, text=name, values=(cls,))
        self._add_placeholder(iid, nid)

    def _add_placeholder(self, iid: str, nid: int):
        if self.ws.child_ids(nid):
            self.tree.insert(iid, "end", iid=iid + ".__", text="…")

    def _expand(self, _event):
        iid = self.tree.focus()
        nid = int(iid)
        # replace placeholder with real children (once)
        kids = self.tree.get_children(iid)
        if kids == (iid + ".__",):
            self.tree.delete(kids[0])
            for cid in self.ws.child_ids(nid):
                name, cls = self._label(cid)
                self.tree.insert(iid, "end", iid=str(cid), text=name, values=(cls,))
                self._add_placeholder(str(cid), cid)

    def selected_ids(self) -> list[int]:
        return [int(i) for i in self.tree.selection() if not i.endswith(".__")]


class App(tk.Tk):
    def __init__(self, paths):
        super().__init__()
        self.title("PHAST File Operations")
        self.geometry("1100x700")
        self.columns: list[FileColumn] = []

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="Open PSU…", command=self.open_file).pack(side="left")

        self.paned = ttk.PanedWindow(self, orient="horizontal")
        self.paned.pack(fill="both", expand=True)

        self.info = tk.Text(self, height=10, wrap="word")
        self.info.pack(fill="x")
        self.info.insert("1.0", "Select objects in any column to preview the transfer set.")

        for p in paths:
            self.load(p)

    def open_file(self):
        p = filedialog.askopenfilename(filetypes=[("PHAST workspace", "*.PSU"), ("All", "*.*")])
        if p:
            self.load(p)

    def load(self, path: str):
        ws = psu.parse(path)
        col = FileColumn(self.paned, ws, self.refresh)
        self.paned.add(col, weight=1)
        self.columns.append(col)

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
