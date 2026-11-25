# EXAMPLE ONLY — synthetic interface demo, not a real publication

- `input/` — a made-up case.json + material.json (6 paragraphs about a fictitious coating study).
- `work/ledger.json`, `work/draft.md` — what the agent writes (claim ledger and tagged manuscript).
- `output_excerpt.md` — a short, truncated excerpt of what `build --no-render` produces from them (claim list,
  evidence table, result.json keys, verification summary). Full outputs are not shipped; regenerate them with the
  commands in `docs/USAGE.md` (`init` also writes `work/evidence/`: sources.md, case_brief.md, source_index.jsonl ...).
  A real run additionally produces .docx/.pdf/.png previews.
