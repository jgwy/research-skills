"""Query engine over the canonical graph. Every answer is computed from the graph, never written by hand.

Expressions (one per query):
  shared [type=Metric]            nodes supported by two or more papers (merged concepts)
  node <ID> [depth=1|2]           neighbourhood subgraph of a node
  from <ID> [rel=a,b]             outgoing edges (e.g. what a method/intervention affects)
  to <ID> [rel=a,b]               incoming edges
  rel=<type[,type]> [source=S2]   all edges of given types
  type=<Type> [source=S1]         all nodes of a type
  path <ID> <ID>                  shortest undirected path (how two concepts connect)
  route <ID> <ID>                 directed path following only the requested evidence
  text <words>                    name / alias / quote search
  compare <ID>                    per-paper evidence for a merged node, conditions kept apart
  conflicts                       contradicts edges, explicitly qualified source conflicts, conflict gaps
  added <S2>                      incremental update: what this paper added, merged or kept apart
"""
import re
from collections import deque

from kg_io import norm


def _ev_list(items, limit=6):
    out = []
    for e in items[:limit]:
        out.append({"source_id": e.get("source_id"), "paragraph_id": e.get("paragraph_id"),
                    "quote": (e.get("quote") or ""), "match": e.get("match")})
    return out


class Engine:
    def __init__(self, G, gaps, sources, align):
        self.G, self.gaps, self.align = G, gaps, align
        self.sources = {s["alias"]: s for s in sources}
        self.N = G["nodes"]
        self.E = G["edges"]
        self.idx = {}
        for nid, n in self.N.items():
            for m in n["members"]:
                self.idx[m.lower()] = nid
            self.idx[nid.lower()] = nid

    def node(self, ref):
        return self.idx.get((ref or "").strip().lower())

    def nview(self, nid):
        n = self.N[nid]
        return {"id": nid, "type": n["type"], "name": n["name"], "aliases": n["aliases"][:6], "sources": n["sources"],
                "members": n["members"], "evidence": _ev_list(n["evidence"], 3)}

    def eview(self, e):
        return {"id": e["id"], "src": e["src"], "src_name": self.N[e["src"]]["name"], "type": e["type"], "dst": e["dst"],
                "dst_name": self.N[e["dst"]]["name"], "cond": e.get("cond", ""), "source": e["source"],
                "strength": e["strength"], "basis": e["basis"], "voice": e.get("voice", ""), "reason": e.get("reason", ""),
                "evidence": _ev_list(e["evidence"], 4)}

    def run(self, q):
        expr = re.sub(r"[\[\]`]", " ", q["expr"]).strip()
        expr = re.sub(r"\s+", " ", expr)
        res = {"id": q["id"], "question": q["question"], "expr": expr, "status": "answered", "nodes": [], "edges": [],
               "undetermined": [], "note": ""}
        try:
            nodes, edges, notes, misses = [], [], [], []
            for part in [p.strip() for p in expr.split(";") if p.strip()] or [expr]:
                ns, es, nt = self._dispatch(part)
                if not ns and not es:
                    misses.append(part)
                nodes += [n for n in ns if n not in nodes]
                edges += [e for e in es if all(e is not x for x in edges)]
                if nt:
                    notes.append(nt)
            note = " | ".join(notes)
        except Exception as ex:  # a malformed expression is reported, not fatal
            res.update(status="error", note="query could not be executed: %s" % ex)
            return res
        res["nodes"] = [self.nview(n) for n in nodes]
        res["edges"] = [self.eview(e) for e in edges]
        res["note"] = note
        if len(self.sources) > 1 and re.search(r"both|each paper|two papers|either paper|across (the )?papers|per paper|两篇|各自|分别|每篇", q["question"], re.I):
            got = {p for e in res["edges"] for p in e["source"].split("+")} | {p for n in res["nodes"] for p in n["sources"]}
            if len(got & set(self.sources)) < 2:
                res["scope_warning"] = "question covers several papers but the result contains only %s; join one expression per paper with ';'" % (",".join(sorted(got)) or "none")
        if misses:
            res["unmatched_expressions"] = misses
        if not nodes and not edges:
            res["status"] = "no_result"
            res["note"] = (note + " " if note else "") + "No node or edge in the extracted graph satisfies this query. Check the source before drawing a conclusion about whether the papers report it."
        und = [e for e in edges if e["strength"] in ("inferred", "hedged", "secondary-report", "cross-paper-comparison", "source-conflict")]
        res["undetermined"] = ["%s %s %s %s: %s" % (e["src"], e["type"], e["dst"], e["strength"], e.get("reason") or "see evidence")
                               for e in und]
        ids = {n["id"] for n in res["nodes"]} | {e["src"] for e in edges} | {e["dst"] for e in edges}
        members = set()
        for i in ids:
            if i in self.N:
                members |= {m.lower() for m in self.N[i]["members"]}
        for g in self.gaps:
            if any(m in norm(g["text"]) for m in members) or g["kind"] in ("conflict",) and expr.startswith("conflicts"):
                res["undetermined"].append("gap (%s): %s" % (g["kind"], g["text"][:200]))
        return res

    def _kv(self, expr):
        return dict(re.findall(r"(\w+)=([^\s]+)", expr))

    def _filter_rel(self, edges, kv):
        if "rel" in kv:
            want = set(kv["rel"].split(","))
            edges = [e for e in edges if e["type"] in want]
        if "source" in kv:
            edges = [e for e in edges if kv["source"] in e["source"].split("+")]
        for key in ("voice", "strength"):
            if key in kv:
                edges = [e for e in edges if e.get(key) in kv[key].split(",")]
        if "cond" in kv:
            term = norm(kv["cond"].replace("_", " "))
            edges = [e for e in edges if term in norm(e.get("cond", ""))]
        return edges

    def _dispatch(self, expr):
        kv = self._kv(expr)
        head = expr.split()[0].lower() if expr.split() else ""
        args = [a for a in expr.split()[1:] if "=" not in a]
        if head == "shared":
            ns = [n for n, v in self.N.items() if len(v["sources"]) > 1 and ("type" not in kv or v["type"] == kv["type"])]
            es = [e for e in self.E if e["src"] in ns or e["dst"] in ns]
            return ns, es, "%d node(s) are supported by more than one paper; edges keep their own paper, sample and conditions" % len(ns)
        if head in ("node", "from", "to", "compare"):
            nid = self.node(args[0] if args else "")
            if not nid:
                return [], [], "unknown node %s" % (args[0] if args else "")
            if head == "from":
                es = self._filter_rel([e for e in self.E if e["src"] == nid or (e["symmetric"] and e["dst"] == nid)], kv)
                if not es:
                    return [], [], "No matching outgoing relation for %s." % nid
                return [nid] + sorted({e["dst"] if e["src"] == nid else e["src"] for e in es}), es, ""
            if head == "to":
                es = self._filter_rel([e for e in self.E if e["dst"] == nid or (e["symmetric"] and e["src"] == nid)], kv)
                if not es:
                    return [], [], "No matching incoming relation for %s." % nid
                return [nid] + sorted({e["src"] if e["dst"] == nid else e["dst"] for e in es}), es, ""
            if head == "compare":
                n = self.N[nid]
                es = self._filter_rel([e for e in self.E if nid in (e["src"], e["dst"])], kv)
                by = {}
                for e in es:
                    by.setdefault(e["source"], []).append(e["id"])
                note = "per-paper edges: " + "; ".join("%s: %s" % (k, ",".join(v)) for k, v in sorted(by.items()))
                note += ". Values and conditions are reported per paper and are not pooled."
                if len(n["sources"]) < 2:
                    note = "node is supported by one paper only (%s). " % ",".join(n["sources"]) + note
                return [nid] + sorted({x for e in es for x in (e["src"], e["dst"]) if x != nid}), es, note
            depth = int(kv.get("depth", 1))
            seen, frontier, es = {nid}, {nid}, []
            for _ in range(max(1, min(depth, 3))):
                nxt = set()
                for e in self._filter_rel(self.E, kv):
                    if e["src"] in frontier or e["dst"] in frontier:
                        if e not in es:
                            es.append(e)
                        nxt |= {e["src"], e["dst"]}
                frontier = nxt - seen
                seen |= nxt
            return sorted(seen), es, ""
        if head in ("path", "route"):
            a, b = self.node(args[0]), self.node(args[1]) if len(args) > 1 else None
            if not a or not b:
                return [], [], "unknown node"
            adj = {}
            for e in self._filter_rel(self.E, kv):
                if head == "route" and e.get("alignment"):
                    continue
                adj.setdefault(e["src"], []).append((e["dst"], e))
                if head == "path" or e["symmetric"]:
                    adj.setdefault(e["dst"], []).append((e["src"], e))
            prev = {a: None}
            dq = deque([a])
            while dq:
                x = dq.popleft()
                if x == b:
                    break
                for y, e in adj.get(x, []):
                    if y not in prev:
                        prev[y] = (x, e)
                        dq.append(y)
            if b not in prev:
                return [], [], "No path between %s and %s in the selected evidence." % (a, b)
            ns, es, x = [b], [], b
            while prev[x]:
                x, e = prev[x]
                ns.append(x)
                es.append(e)
            mode = "directed" if head == "route" else "undirected"
            return ns[::-1], es[::-1], "%s path length %d" % (mode, len(es))
        if head == "text" or (not head.startswith(("rel=", "type=")) and head not in ("conflicts", "added")):
            words = norm(expr[4:] if head == "text" else expr).strip('"\' ')
            ns = [n for n, v in self.N.items() if words in norm(" ".join([v["name"]] + v["aliases"]))]
            ns += [n for n, v in self.N.items() if n not in ns and any(words in norm(x.get("quote", "")) for x in v["evidence"])]
            es = [e for e in self.E if e["src"] in ns and e["dst"] in ns]
            return ns, es, ""
        if head.startswith("rel="):
            es = self._filter_rel(self.E, kv)
            return sorted({x for e in es for x in (e["src"], e["dst"])}), es, ""
        if head.startswith("type="):
            ns = [n for n, v in self.N.items() if v["type"] == kv["type"] and ("source" not in kv or kv["source"] in v["sources"])]
            return ns, [e for e in self.E if e["src"] in ns and e["dst"] in ns], ""
        if head == "conflicts":
            es = [e for e in self.E if e["type"] == "contradicts" or e["strength"] == "source-conflict"]
            gaps = [g for g in self.gaps if g["kind"] == "conflict"]
            return sorted({x for e in es for x in (e["src"], e["dst"])}), es, "%d conflict gap(s) recorded: %s" % (
                len(gaps), " || ".join("%s (%s)" % (g["text"], ",".join("%s:%s" % (x["source"], x["paragraph_id"]) for x in g["evidence"])) for g in gaps))
        if head == "added":
            S = args[0] if args else "S2"
            aliases = list(self.sources)
            if S not in aliases:
                return [], [], "Unknown paper %s" % S
            prior = set(aliases[:aliases.index(S)])
            ns = [n for n, v in self.N.items() if S in v["sources"]]
            new = [n for n in ns if not prior.intersection(self.N[n]["sources"])]
            merged = [n for n in ns if prior.intersection(self.N[n]["sources"])]
            es = [e for e in self.E if S in e["source"].split("+")
                  and set(e["source"].split("+")) <= prior | {S}]
            return ns, es, "%s adds %d new node(s), merges into %d existing node(s), adds %d edge(s)" % (S, len(new), len(merged), len(es))
        return [], [], "unrecognised expression"

