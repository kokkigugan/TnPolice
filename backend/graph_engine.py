"""Intelligent Multi-Hop Investigation Graph Engine (INVESTIGATE-AI).

Builds a unified entity-relationship graph connecting CASE, PHONE, SUBSCRIBER,
IMEI, IP, and BANK_ACCOUNT nodes across all cases accessible to the officer, and
uses BFS shortest-path discovery to uncover non-obvious *indirect* multi-hop
connections between separate investigations.
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from sqlalchemy.orm import Session

from backend.models import (
    BankTransaction,
    CafRecord,
    Case,
    CdrRecord,
    EvidenceFile,
    IpdrRecord,
)


def _node_id(ntype: str, val: str) -> str:
    return f"{ntype}:{val.strip().lower()}"


def build_investigation_graph(
    db: Session,
    accessible_case_ids: list[int],
    focus_case_id: int | None = None,
    max_nodes: int = 120,
) -> dict[str, Any]:
    """Construct nodes, edges, and discovered indirect multi-hop cross-case paths."""
    if not accessible_case_ids:
        return {"nodes": [], "edges": [], "indirect_paths": [], "stats": {"node_count": 0, "edge_count": 0, "cross_case_bridges": 0}}

    cases = db.query(Case).filter(Case.id.in_(accessible_case_ids)).all()
    case_map = {c.id: c for c in cases}
    fmap = {
        f.id: f.file_name
        for f in db.query(EvidenceFile.id, EvidenceFile.file_name)
        .filter(EvidenceFile.case_id.in_(accessible_case_ids))
        .all()
    }

    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    node_cases: dict[str, set[int]] = defaultdict(set)

    def add_node(ntype: str, raw_val: str, label: str, case_id: int) -> str | None:
        val = (raw_val or "").strip()
        if not val or val.lower() in ("unknown", "none", "nan"):
            return None
        nid = _node_id(ntype, val)
        node_cases[nid].add(case_id)
        if nid not in nodes:
            if len(nodes) >= max_nodes and ntype != "CASE":
                return None
            nodes[nid] = {
                "id": nid,
                "type": ntype,
                "value": val,
                "label": label or val,
                "case_ids": sorted(node_cases[nid]),
                "case_numbers": [case_map[cid].crime_number for cid in sorted(node_cases[nid]) if cid in case_map],
                "is_bridge": False,
            }
        else:
            nodes[nid]["case_ids"] = sorted(node_cases[nid])
            nodes[nid]["case_numbers"] = [case_map[cid].crime_number for cid in sorted(node_cases[nid]) if cid in case_map]
        return nid

    def add_edge(src: str | None, dst: str | None, rel: str, citation: str, weight: int = 1) -> None:
        if not src or not dst or src == dst:
            return
        key = (src, dst, rel) if src < dst else (dst, src, rel)
        if key not in edges:
            edges[key] = {
                "source": key[0],
                "target": key[1],
                "relation": rel,
                "weight": weight,
                "citations": [citation] if citation else [],
            }
        else:
            edges[key]["weight"] += weight
            if citation and len(edges[key]["citations"]) < 4 and citation not in edges[key]["citations"]:
                edges[key]["citations"].append(citation)

    for c in cases:
        cn = add_node("CASE", c.crime_number, c.crime_number, c.id)

        # CAF: Subscriber <-> Phone <-> IMEI
        for caf in db.query(CafRecord).filter(CafRecord.case_id == c.id).limit(200).all():
            cit = f"[{c.crime_number} | {fmap.get(caf.evidence_file_id, 'caf')} | {caf.source_row_or_page}]"
            pn = add_node("PHONE", caf.phone_number or "", caf.phone_number or "", c.id)
            sn = add_node("SUBSCRIBER", caf.subscriber_name or "", caf.subscriber_name or "", c.id)
            im = add_node("IMEI", caf.imei_at_activation or "", caf.imei_at_activation or "", c.id)
            add_edge(cn, pn, "CONTAINS", cit)
            add_edge(pn, sn, "REGISTERED_TO", cit)
            add_edge(pn, im, "ACTIVATED_ON_IMEI", cit)

        # CDR: Phone <-> Phone & Phone <-> IMEI (aggregated top edges for clean visual graph)
        cdr_rows = db.query(CdrRecord).filter(CdrRecord.case_id == c.id).limit(1000).all()
        for r in cdr_rows:
            cit = f"[{c.crime_number} | {fmap.get(r.evidence_file_id, 'cdr')} | Row {r.source_row}]"
            pa = add_node("PHONE", r.calling_number or "", r.calling_number or "", c.id)
            pb = add_node("PHONE", r.called_number or "", r.called_number or "", c.id)
            im = add_node("IMEI", r.imei or "", r.imei or "", c.id)
            add_edge(cn, pa, "CONTAINS", cit)
            add_edge(cn, pb, "CONTAINS", cit)
            add_edge(pa, pb, "CALLS", cit)
            add_edge(pa, im, "USES_IMEI", cit)

        # IPDR: Phone <-> Public IP
        for ip in db.query(IpdrRecord).filter(IpdrRecord.case_id == c.id).limit(300).all():
            cit = f"[{c.crime_number} | {fmap.get(ip.evidence_file_id, 'ipdr')} | Row {ip.source_row}]"
            pn = add_node("PHONE", ip.phone_number or "", ip.phone_number or "", c.id)
            pub = add_node("IP", ip.public_ip or ip.source_ip or "", ip.public_ip or ip.source_ip or "", c.id)
            add_edge(cn, pub, "CONTAINS", cit)
            add_edge(pn, pub, "IP_SESSION", cit)

        # Bank: Account <-> Phone / Counterparty
        for tx in db.query(BankTransaction).filter(BankTransaction.case_id == c.id).limit(300).all():
            cit = f"[{c.crime_number} | {fmap.get(tx.evidence_file_id, 'bank')} | {tx.source_row_or_page}]"
            an = add_node("BANK_ACCOUNT", tx.account_number or "", f"Acct {tx.account_number[-4:]}" if tx.account_number and len(tx.account_number) > 4 else (tx.account_number or ""), c.id)
            pn = add_node("PHONE", tx.linked_phone or "", tx.linked_phone or "", c.id)
            cp = add_node("SUBSCRIBER", tx.counterparty or "", tx.counterparty or "", c.id)
            add_edge(cn, an, "CONTAINS", cit)
            add_edge(an, pn, "UPI_PHONE_LINK", cit)
            add_edge(an, cp, "TRANSACTS_WITH", cit)

    # Mark bridge nodes that appear in >= 2 distinct cases
    bridge_count = 0
    for nid, nd in nodes.items():
        if nd["type"] != "CASE" and len(nd["case_ids"]) >= 2:
            nd["is_bridge"] = True
            bridge_count += 1

    # BFS multi-hop indirect path discovery between focus case and other cases
    indirect_paths: list[dict[str, Any]] = []
    adj: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for e in edges.values():
        adj[e["source"]].append((e["target"], e["relation"]))
        adj[e["target"]].append((e["source"], e["relation"]))

    case_nodes = [nid for nid, nd in nodes.items() if nd["type"] == "CASE"]
    start_nodes = (
        [_node_id("CASE", case_map[focus_case_id].crime_number)]
        if focus_case_id and focus_case_id in case_map
        else case_nodes
    )

    seen_pairs: set[tuple[str, str]] = set()
    for start in start_nodes:
        if start not in nodes:
            continue
        for target in case_nodes:
            if target == start:
                continue
            pair = tuple(sorted((start, target)))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)

            # BFS shortest path excluding jumping through intermediate CASE nodes
            q: deque[list[tuple[str, str]]] = deque([[(start, "START")]])
            visited = {start}
            found_path: list[tuple[str, str]] | None = None
            while q:
                path = q.popleft()
                curr = path[-1][0]
                if len(path) > 6:
                    continue
                for nxt, rel in adj[curr]:
                    if nxt == target:
                        found_path = path + [(nxt, rel)]
                        break
                    if nxt not in visited and nodes[nxt]["type"] != "CASE":
                        visited.add(nxt)
                        q.append(path + [(nxt, rel)])
                if found_path:
                    break

            if found_path:
                hops = len(found_path) - 1
                indirect_paths.append({
                    "from_case": nodes[start]["label"],
                    "to_case": nodes[target]["label"],
                    "hops": hops,
                    "path_nodes": [
                        {"id": nid, "type": nodes[nid]["type"], "label": nodes[nid]["label"], "relation_in": rel}
                        for nid, rel in found_path
                    ],
                    "summary": " → ".join(
                        f"{nodes[nid]['label']} ({nodes[nid]['type']})" for nid, _ in found_path
                    ),
                })

    # Assign deterministic layered layout coordinates (for crisp offline SVG rendering)
    type_order = {"CASE": 0, "SUBSCRIBER": 1, "PHONE": 2, "IMEI": 3, "IP": 4, "BANK_ACCOUNT": 5}
    by_col: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for nd in nodes.values():
        by_col[type_order.get(nd["type"], 3)].append(nd)
    for col, col_nodes in by_col.items():
        x = 90 + col * 165
        n = len(col_nodes)
        for idx, nd in enumerate(sorted(col_nodes, key=lambda x: (not x["is_bridge"], x["label"]))):
            y = 70 + (idx * (460 // max(1, n))) if n > 1 else 280
            nd["x"] = x
            nd["y"] = y

    return {
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
        "indirect_paths": indirect_paths,
        "stats": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "cross_case_bridges": bridge_count,
            "indirect_path_count": len(indirect_paths),
        },
    }
