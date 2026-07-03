# PHAST File Operations

GUI tool to inspect PHAST 6.7 workspace files (`*.PSU`) and transfer/merge
objects (Studies, Models, Folders, Materials, Mixtures, Weathers) between them,
carrying their hidden references along.

`*.PSU` files are git-ignored (they are large; the sample is 532 MB).

## Run

```
python phast/psu.py [file.PSU]   # parser self-check + inventory (defaults to examples/)
python gui.py [file.PSU ...]     # browse workspaces, preview a transfer set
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
<subtype>                          flags/subtype code
<value>                            scalar: one value line; arrays add a count + N values
*                                closes the object (nesting is flat, depth 1)
*                                extra * closes the -XT group
```

Attribute TYPEs: `IS/DS/SS/PS` scalars (int/double/string/**pointer**),
`IA/DA/SA` arrays. **`PS` = a pointer to another node's id** — these are the
cross references. Every node except root (id 1) has a `Parent` PS attribute, so
`Parent` pointers fully define the tree.

Tree shape a Phast user recognizes:
`Workspace → Project (Study/Folder) → Vessel/Source (Model) → parameter/result
sub-nodes`; plus `WeatherFolder` (weathers) and `system` (the shared
component/phase/stream material + thermo-property database — the bulk of the
file: ~23k `Method`, ~5k `Property`, ~1.3k `component`).

## Status

- [x] Streaming parser → node index, tree, references (`phast/psu.py`, ~1.5s / 532 MB)
- [x] Reference **closure** (`subtree ∪ transitive PS refs`) — "pick up hidden references"
- [x] Minimal read-only GUI: multi-file columns, lazy tree, transfer-set preview
- [ ] **Writer** (merge into existing / transfer to new file) — the hard part

### Writer notes (next milestone)

- Round-trip must be byte-faithful enough that Phast re-opens the file; this can
  only be validated by opening the output in Phast (not automatable here).
- Node `id`s are global; transferring into an existing file needs id
  renumbering, remapping every `PS` pointer (including `Parent`) consistently.
- The material/thermo database is shared and huge. Merging a Model drags the
  whole DB in via references — the writer must **dedupe** materials/parameters
  already present in the target (by name/identity) instead of duplicating.
- Some material links appear to be **name-based** (string), not pointer-based;
  those need the referenced material to exist by name in the target.
- Results nodes (`*Results`, `Success`, history) are excluded from input-only
  transfers; results transfer is a later task.

Open product question: on merge, dedupe shared materials/parameters by name
(default assumption) vs. always copy? Affects the writer design.
