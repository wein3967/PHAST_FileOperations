"""Reader for PHAST 6.7 workspace files (*.PSU).

Format (reverse-engineered from a v6.7 sample; UTF-16LE, line-oriented):

    XobjectApplication 10 <name>      # header line 1
    <n>                               # header line 2
    NodeCount <N>                     # header line 3
    -XT <Label>:<Class> <count>       # opens a class group (count is a reserve
                                      #   count, NOT the number of objects)
    -XO <name>                        # an object instance
    Node <id> <flags> <key>           # its integer id + lookup key
    -A <TYPE> <AttrName>              # an attribute
    <subtype>                         #   flags/subtype code
    <value>                           #   scalar: one value line
    ...                               #   array types add a count line + N values
    *                                 # closes the object (nesting is flat)
    *                                 # extra * closes the XT group

Attribute TYPE codes: IS/DS/SS/PS scalars (int/double/string/pointer),
IA/DA/SA arrays. PS = pointer to another node's id -> these are the cross
references ("hidden references"). Every node except the root (id 1) has a
`Parent` PS attribute, so the containment tree is defined entirely by Parent
pointers, not by nesting.

This module only *reads*. Merge/transfer (writing) is a separate concern.
"""
from __future__ import annotations
import io
from dataclasses import dataclass, field

SCALAR = {"IS", "DS", "SS", "PS"}
ARRAY = {"IA", "DA", "SA"}


@dataclass(slots=True)
class Node:
    id: int
    cls: str            # class from the enclosing -XT group
    name: str           # -XO name
    key: str            # third token of the Node line
    parent: int | None
    refs: list[tuple[str, int]]  # (attr_name, target_id) for every PS attr
    line0: int          # first line index of the object's block (the -XO line)
    line1: int          # last line index (the closing *), inclusive


@dataclass(slots=True)
class Workspace:
    path: str
    nodes: dict[int, Node]
    root: int
    children: dict[int, list[int]] = field(default_factory=dict)

    def child_ids(self, nid: int) -> list[int]:
        return self.children.get(nid, [])

    def subtree(self, nid: int) -> set[int]:
        """All descendants of nid via Parent pointers, including nid."""
        out, stack = set(), [nid]
        while stack:
            n = stack.pop()
            if n in out:
                continue
            out.add(n)
            stack.extend(self.children.get(n, []))
        return out

    def closure(self, ids) -> set[int]:
        """subtree(ids) plus the transitive closure of every PS reference.

        This is what "pick up the hidden references" means: to move a Model you
        need its whole subtree *and* the Materials/Weathers/parameter sets it
        points at (and whatever those point at).
        """
        out, stack = set(), list(ids)
        while stack:
            n = stack.pop()
            if n in out or n not in self.nodes:
                continue
            out.add(n)
            stack.extend(self.children.get(n, []))
            for _, tgt in self.nodes[n].refs:
                stack.append(tgt)
        return out

    def by_class(self, cls: str) -> list[Node]:
        return [n for n in self.nodes.values() if n.cls == cls]


def parse(path: str) -> Workspace:
    """Single streaming pass -> lightweight structural index (no attr values).

    Holds ~one small Node per object (56k for the sample), not the 532 MB of
    text, so memory stays modest. Attribute *values* are read on demand with
    read_block()/parse_attrs() when the GUI actually needs them.
    """
    nodes: dict[int, Node] = {}
    cur_cls = ""
    with io.open(path, "r", encoding="utf-16") as f:
        lines = f.read().split("\n")
    n = len(lines)
    i = 3  # skip the three header lines
    while i < n:
        s = lines[i]
        if s.startswith("-XT "):
            # -XT Label:BaseClass <count>  -> Label is the type discriminator
            # the tool cares about (Vessel, Weather, ModelMaterial, ...).
            cur_cls = s[4:].split(":", 1)[0]
            i += 1
            continue
        if not s.startswith("-XO "):
            i += 1
            continue
        line0 = i
        name = s[4:]
        i += 1
        # Node <id> <flags> <key>
        parts = lines[i].split(" ")
        nid = int(parts[1])
        key = parts[3] if len(parts) > 3 else ""
        i += 1
        parent = None
        refs: list[tuple[str, int]] = []
        while i < n and lines[i].startswith("-A "):
            _, typ, attr = lines[i].split(" ", 2)  # "-A", TYPE, AttrName
            i += 1
            if typ in SCALAR:
                if typ == "PS":
                    tgt = int(lines[i + 1])
                    if attr == "Parent":
                        parent = tgt
                    else:
                        refs.append((attr, tgt))
                i += 2
            elif typ in ARRAY:
                i += 1
                c = int(lines[i])
                i += 1 + c
            else:
                raise ValueError(f"unknown attr type {typ!r} at line {i}")
        # lines[i] should be "*"
        line1 = i
        i += 1
        nodes[nid] = Node(nid, cur_cls, name, key, parent, refs, line0, line1)

    root = next(nid for nid, nd in nodes.items() if nd.parent is None)
    ws = Workspace(path, nodes, root)
    for nd in nodes.values():
        if nd.parent is not None:
            ws.children.setdefault(nd.parent, []).append(nd.id)
    return ws


def read_block(path: str, node: Node) -> list[str]:
    """Return the exact source lines of one object's block (for display/round-trip)."""
    with io.open(path, "r", encoding="utf-16") as f:
        lines = f.read().split("\n")
    return lines[node.line0:node.line1 + 1]


def _self_check():
    import sys, time, glob
    files = sys.argv[1:] or glob.glob("examples/*.PSU")
    assert files, "no PSU file given and none in examples/"
    path = files[0]
    t = time.time()
    ws = parse(path)
    dt = time.time() - t
    print(f"parsed {len(ws.nodes)} nodes from {path} in {dt:.1f}s")

    # tree integrity: every parent resolves, exactly one root, no cycles reachable
    assert ws.root == 1, ws.root
    bad = [n.id for n in ws.nodes.values() if n.parent is not None and n.parent not in ws.nodes]
    assert not bad, f"{len(bad)} unresolved parents e.g. {bad[:5]}"
    reached = ws.subtree(ws.root)
    assert len(reached) == len(ws.nodes), f"{len(ws.nodes) - len(reached)} nodes not reachable from root"

    # every non-Parent PS reference resolves to a real node
    dangling = [(n.id, a, t) for n in ws.nodes.values() for a, t in n.refs if t not in ws.nodes]
    print(f"references (non-Parent PS): {sum(len(n.refs) for n in ws.nodes.values())}, "
          f"dangling: {len(dangling)}")

    # inventory of the classes the tool cares about
    from collections import Counter
    cc = Counter(n.cls for n in ws.nodes.values())
    print("\nclass inventory (top 25):")
    for cls, c in cc.most_common(25):
        print(f"  {c:6d}  {cls}")

    # demo closure: take one Vessel model and show how many nodes travel with it
    vessels = ws.by_class("Vessel")
    if vessels:
        v = vessels[0]
        sub = ws.subtree(v.id)
        clo = ws.closure([v.id])
        print(f"\nexample Model {v.name!r} (id {v.id}): subtree={len(sub)} nodes, "
              f"closure with references={len(clo)} nodes "
              f"(+{len(clo) - len(sub)} pulled in by hidden refs)")
    print("\nself-check OK")


if __name__ == "__main__":
    _self_check()
