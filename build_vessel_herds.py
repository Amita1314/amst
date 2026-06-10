"""
Build vessel herds from CoML spoken database.

A "herd" is a cluster of whaling vessels that were in regular contact with
each other at sea, as recorded in CoML logbooks. We use the speaking records
to build a network where nodes are voyages and edges are speaking events.
Connected components of that network are the herds.

Three tiers of herd membership:
  - primary: the 196 CoML diary voyages (vessels that left logbooks)
  - linked:  voyages identified (VIDSpo) in CoML logbooks but not themselves
             CoML diarists
  - unlinked: vessels named but not given a VoyageID

Outputs
-------
vessel_herds.tsv   : one row per (herd, voyage), with herd stats
herd_network.tsv   : one row per (VoyageID_A, VoyageID_B, n_events) edge list
"""

import csv
import sys
from collections import defaultdict

SPOKEN  = "/root/.claude/uploads/db8bc8ef-ad5f-565b-9a94-8c59137c2ab0/6a88c905-coml_spoken_download_20180104.txt"
AOWL1   = "/root/.claude/uploads/db8bc8ef-ad5f-565b-9a94-8c59137c2ab0/f0effc43-aowl_20250916_part1.txt"
VOYAGES = "/root/.claude/uploads/db8bc8ef-ad5f-565b-9a94-8c59137c2ab0/cfad78d2-voyages_20240911.txt"

OUT_HERDS   = "/home/user/amst/vessel_herds.tsv"
OUT_NETWORK = "/home/user/amst/herd_network.tsv"


# ── 1. Identify CoML diary voyages from AOWL ──────────────────────────────
print("Loading CoML voyage IDs from AOWL part1 …", file=sys.stderr)
coml_voyages: set[str] = set()
with open(AOWL1, newline="", encoding="utf-8") as fh:
    reader = csv.DictReader(fh, delimiter="\t")
    for row in reader:
        if row["Source"] == "CoML":
            coml_voyages.add(row["VoyageID"])
print(f"  {len(coml_voyages):,} unique CoML diary voyages", file=sys.stderr)


# ── 2. Load voyage metadata (vessel name, years, port) ───────────────────
print("Loading voyage metadata …", file=sys.stderr)
voyage_meta: dict[str, dict] = {}
with open(VOYAGES, newline="", encoding="utf-8") as fh:
    reader = csv.DictReader(fh, delimiter="\t")
    for row in reader:
        vid = row["voyageID"].strip()
        if vid:
            voyage_meta[vid] = {
                "vessel":    row.get("vessel", "").strip(),
                "rig":       row.get("rig", "").strip(),
                "port":      row.get("port", "").strip(),
                "yearOut":   row.get("yearOut", "").strip(),
                "yearIn":    row.get("yearIn", "").strip(),
                "ground":    row.get("sailingFrom", "").strip(),
                "master":    row.get("master", "").strip(),
            }


# ── 3. Parse spoken records and build edge list ───────────────────────────
print("Parsing spoken records …", file=sys.stderr)

# edge_weight[(A, B)] = count of speaking events between A and B
# We only keep edges where A (the diary vessel) is a CoML voyage and
# B (VIDSpo) is an identified voyage (starts with AV).
edge_weight: dict[tuple[str, str], int] = defaultdict(int)

# also track "in company" and "shared oil" flags per edge
in_company_edges: set[tuple[str, str]] = set()
shared_oil_edges:  set[tuple[str, str]] = set()

# named-only connections: diary voyage → list of vessel names without VIDSpo
named_only: dict[str, list[str]] = defaultdict(list)

YES_VALS = {"yes", "y", "1"}

with open(SPOKEN, newline="", encoding="utf-8") as fh:
    reader = csv.DictReader(fh, delimiter="\t")
    for row in reader:
        diary   = row["VoyageID"].strip()
        vidspo  = row["VIDSpo"].strip()
        vesnm   = row["VesselSpo"].strip()
        ico_raw = row["InCoWith"].strip().lower()
        shd_raw = row["SharedWith"].strip().lower()

        ico = ico_raw in YES_VALS
        shd = shd_raw in YES_VALS

        if diary not in coml_voyages:
            continue  # only process CoML diary vessels as the source node

        if vidspo.startswith("AV"):
            key = (diary, vidspo)
            edge_weight[key] += 1
            if ico:
                in_company_edges.add(key)
            if shd:
                shared_oil_edges.add(key)
        else:
            if vesnm:
                named_only[diary].append(vesnm)

total_edges = len(edge_weight)
print(f"  {total_edges:,} edges between identified voyages", file=sys.stderr)
print(f"  {sum(len(v) for v in named_only.values()):,} named-only contacts (no VIDSpo)", file=sys.stderr)


# ── 4. Build undirected graph and find connected components (herds) ────────
print("Finding connected components (herds) …", file=sys.stderr)

# Union-Find
parent: dict[str, str] = {}

def find(x: str) -> str:
    if parent.setdefault(x, x) != x:
        parent[x] = find(parent[x])
    return parent[x]

def union(a: str, b: str) -> None:
    ra, rb = find(a), find(b)
    if ra != rb:
        parent[ra] = rb

for (a, b) in edge_weight:
    union(a, b)

# Group into herds
herd_members: dict[str, set[str]] = defaultdict(set)
for vid in parent:
    herd_members[find(vid)].add(vid)

# Rename herd roots to sequential IDs sorted by herd size desc
sorted_roots = sorted(herd_members, key=lambda r: -len(herd_members[r]))
herd_id: dict[str, str] = {root: f"H{i+1:04d}" for i, root in enumerate(sorted_roots)}

# Build node → herd lookup
node_herd: dict[str, str] = {}
for root, members in herd_members.items():
    hid = herd_id[root]
    for vid in members:
        node_herd[vid] = hid

print(f"  {len(herd_members):,} herds found", file=sys.stderr)
sizes = sorted([len(m) for m in herd_members.values()], reverse=True)
print(f"  Largest herds: {sizes[:10]}", file=sys.stderr)


# ── 5. Write herd_network.tsv ──────────────────────────────────────────────
print(f"Writing {OUT_NETWORK} …", file=sys.stderr)
with open(OUT_NETWORK, "w", newline="", encoding="utf-8") as fh:
    writer = csv.writer(fh, delimiter="\t")
    writer.writerow([
        "herd", "voyageID_A", "voyageID_B",
        "n_speaking_events", "in_company", "shared_oil",
        "vessel_A", "port_A", "yearOut_A",
        "vessel_B", "port_B", "yearOut_B",
    ])
    for (a, b), n in sorted(edge_weight.items(), key=lambda kv: -kv[1]):
        herd = node_herd.get(a, node_herd.get(b, "?"))
        ma = voyage_meta.get(a, {})
        mb = voyage_meta.get(b, {})
        writer.writerow([
            herd, a, b, n,
            "Y" if (a, b) in in_company_edges else "N",
            "Y" if (a, b) in shared_oil_edges else "N",
            ma.get("vessel", ""), ma.get("port", ""), ma.get("yearOut", ""),
            mb.get("vessel", ""), mb.get("port", ""), mb.get("yearOut", ""),
        ])


# ── 6. Write vessel_herds.tsv ──────────────────────────────────────────────
print(f"Writing {OUT_HERDS} …", file=sys.stderr)

# For each herd compute stats
herd_stats: dict[str, dict] = {}
for root, members in herd_members.items():
    hid = herd_id[root]
    coml_count = sum(1 for v in members if v in coml_voyages)
    n_events = sum(
        n for (a, b), n in edge_weight.items()
        if node_herd.get(a) == hid
    )
    # year range across all members
    years = []
    for v in members:
        for y_field in ("yearOut", "yearIn"):
            y = voyage_meta.get(v, {}).get(y_field, "")
            if y.isdigit():
                years.append(int(y))
    yr_min = min(years) if years else ""
    yr_max = max(years) if years else ""
    herd_stats[hid] = {
        "n_voyages": len(members),
        "n_coml_diarists": coml_count,
        "n_speaking_events": n_events,
        "year_min": yr_min,
        "year_max": yr_max,
    }

with open(OUT_HERDS, "w", newline="", encoding="utf-8") as fh:
    writer = csv.writer(fh, delimiter="\t")
    writer.writerow([
        "herd", "voyageID", "is_coml_diarist",
        "vessel", "rig", "port", "yearOut", "yearIn", "ground", "master",
        "herd_size", "n_coml_diarists_in_herd",
        "n_speaking_events_in_herd", "herd_year_min", "herd_year_max",
    ])
    for root in sorted_roots:
        hid = herd_id[root]
        hs  = herd_stats[hid]
        for vid in sorted(herd_members[root]):
            m = voyage_meta.get(vid, {})
            writer.writerow([
                hid, vid,
                "Y" if vid in coml_voyages else "N",
                m.get("vessel", ""), m.get("rig", ""),
                m.get("port", ""), m.get("yearOut", ""), m.get("yearIn", ""),
                m.get("ground", ""), m.get("master", ""),
                hs["n_voyages"], hs["n_coml_diarists"],
                hs["n_speaking_events"], hs["year_min"], hs["year_max"],
            ])

# ── 7. Append isolated CoML voyages (no identified speaking partner) ───────
print("Appending isolated CoML voyages …", file=sys.stderr)
networked = set(node_herd.keys())
isolated = coml_voyages - networked
print(f"  {len(isolated):,} CoML diary voyages with no identified speaking partner", file=sys.stderr)

with open(OUT_HERDS, "a", newline="", encoding="utf-8") as fh:
    writer = csv.writer(fh, delimiter="\t")
    for i, vid in enumerate(sorted(isolated)):
        m = voyage_meta.get(vid, {})
        # Assign singleton herd IDs starting after the connected herds
        hid = f"S{i+1:04d}"
        writer.writerow([
            hid, vid, "Y",
            m.get("vessel", ""), m.get("rig", ""),
            m.get("port", ""), m.get("yearOut", ""), m.get("yearIn", ""),
            m.get("ground", ""), m.get("master", ""),
            1, 1, 0, m.get("yearOut", ""), m.get("yearIn", ""),
        ])

print("Done.", file=sys.stderr)
