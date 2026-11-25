# Figure spec format (`/app/work/spec.json`)

One JSON object. Only `entities` and `edges` are required; everything else has defaults. The `//` comments below
are documentation only: the real file is plain JSON without comments.

```json
{
  "figure_id": "figure03",                       // output file stem
  "title": "...", "subtitle": "...", "footnote": "...",
  "species": "human",                            // default species for naming checks (human | mouse | rat | ...)
  "compartments": [                              // top -> bottom order; kind: membrane | nucleus | (none)
    {"id": "extracellular", "label": "Extracellular space"},
    {"id": "membrane", "label": "Plasma membrane", "kind": "membrane"},
    {"id": "cytoplasm", "label": "Cytoplasm"},
    {"id": "nucleus", "label": "Nucleus", "kind": "nucleus"}
  ],
  "entities": [{
    "id": "RCX",                                // [A-Za-z0-9_.:-], unique; SVG ids node-RCX / label-RCX
    "label": "RCX",                             // as drawn; "\n" wraps
    "type": "receptor",                          // protein|receptor|ligand|gene|rna|complex|family|small_molecule|drug|process|cell (+ synonyms: kinase, tf, channel, mirna, metabolite, ion, inhibitor, phenotype ...)
    "compartment": "membrane",
    "aliases": ["RCX-1", "old name"], "identifier": "HGNC:<id>", "species": "human",
    "members": ["..."],                          // complexes / families
    "states": ["pY100"],                        // modification badges drawn on the node
    "log2fc": 1.2,                               // any numeric field named by data_encoding.node_fill.field
    "data_ref": {"file": "data/x.csv", "match": {"name": "RCX"}, "column": "log2fc"},
    "uncertain": false,                          // dashed outline
    "source": {"file": "source/paper.pdf", "locator": "p3, Results", "quote": "exact clause from the text"},
    "row": 0, "col": 0, "dx": 0, "dy": 0         // optional layout hints (row = level inside the band, col = order in the row)
  }],
  "edges": [{
    "id": "e1", "from": "LGX", "to": "RCX",
    "type": "binding",                           // see RULES.md vocabulary; unknown -> dashed "?"
    "evidence": "direct",                        // direct | indirect | proposed | hypothesis -> dashed
    "feedback": false,                           // true: drawn as an outer loop, legend gets the feedback item
    "route": "right",                            // feedback side: right | left
    "label": "",                                 // overrides the badge (e.g. "+P S123")
    "weight": 0.8,                               // used if data_encoding.edge_width is set
    "source": {"file": "...", "locator": "...", "quote": "..."}
  }],
  "data_encoding": {
    "node_fill": {"field": "log2fc", "scale": "diverging", "domain": [-3, 0, 3],
                  "label": "log2 FC (treated vs control)", "source": "data/x.csv (Table V)"},
    "edge_width": {"field": "weight", "domain": [0, 1], "range": [1.2, 5], "label": "confidence"}
  },
  "panels": [                                    // optional data panels drawn from the case's CSV
    {"type": "bar", "title": "Table V", "data": "/input/data/x.csv", "x": "name", "y": "log2fc", "err": "sd"},
    {"type": "heatmap", "title": "...", "data": "/input/data/t.csv", "x": "condition", "y": "feature", "value": "score", "xlabel": "condition", "value_label": "score", "row_italic": false}
  ],
  "requirements": {"required_entities": ["LGX", "RCX"], "required_edges": [["LGX", "RCX"]]},
  "export": {"formats": ["svg", "png", "pdf"], "dpi": 300, "width_mm": 180},
  "style": {"flow": "vertical", "font_size": 13, "col_gap": 44},
  "decisions": ["why a choice was made"], "notes": ["..."],
  "exceptions": [{"type": "missing_direction", "detail": "...", "handling": "..."}],
  "uncertainty": ["..."], "change_record": [{"time": "...", "action": "..."}]
}
```

`source.quote` may be omitted: `check` then auto-locates the first sentence that names the entity (for an edge:
both ends, preferring a sentence with the matching verb) and marks it "auto-located" in content_map. Give an explicit
verbatim quote whenever the stating sentence does not name both ends.

`source.basis`: instead of a quote, `"basis": "workorder" | "data" | "convention"` plus a `locator` (e.g. the
workorder key, the CSV row) for elements that come from the workorder or the data rather than the prose.
