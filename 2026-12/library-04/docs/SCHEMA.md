# Plan and output schema (libkit 1.0.0)

## /app/work/plan.json (written by the agent from plan.template.json)
```
{
 "summary": "2-4 sentences, case language",
 "rules": {"layout": "{project}/{year}/{doc_type}", "naming": "{first_author}_{year}_{short_title}{version_suffix}{ext}",
           "rules_source": "case sentence or 'default'"},
 "documents": [{"doc_id": "D01",
   "files": [{"file": "F03", "version_label": "published|preprint|v1|v2|supplement|duplicate_copy|...",
              "role": "canonical|superseded|duplicate|supplement|alias|withheld", "year": "own year (optional)", "superseded_by": "F05", "basis": "why"}],
   "title": "", "authors": "A; B", "year": "2020", "doi": "", "venue": "", "doc_type": "", "project": "",
   "field_sources": {"title": "records_table.csv row 3"}, "field_conflicts": ["..."], "missing_fields": [],
   "category": "", "tags": [], "classification_basis": "", "notes": ""}],
 "index_repairs": [{"src": "index file", "ref": "path", "action": "repoint|restore|remove|keep", "target_file": "F05",
                    "basis": ""}],
 "answers": [{"id": "Q1", "question": "", "status": "answered|partial|not_in_library|conflict|filter_unsatisfiable",
              "answer": "", "filters": "", "checked": "", "confidence": "high|medium|low",
              "claims": [{"text": "", "evidence": [{"chunk": "F03-p2-c4", "quote": "verbatim <= 40 words"}]}],
              "excluded": [{"chunk": "", "reason": ""}], "uncertainty": ""}],
 "notes": [{"note_id": "N1", "kind": "question|method|finding|reusable_point|to_verify", "text": "",
            "from_annotations": ["A01"], "evidence": [{"chunk": "", "quote": ""}], "tags": [],
            "links": [{"to": "N2|D02", "relation": "", "basis": ""}]}],
 "annotation_edits": [{"annotation": "A01", "meaning": "", "tags": [], "anchor_fix": ""}],
 "tag_synonyms": {"variant": "canonical"},
 "archive": {"retention": "", "access_scope": "", "provenance": ""},
 "exceptions": [{"file": "", "type": "", "detail": "", "handling": ""}]
}
```
Identifiers: `F01..` files (inventory order), `D01..` works, `A01..` annotations, chunk ids `F03-p2-c4` = file F03,
page 2, paragraph 4.

## Field dictionary (manifest.csv; no `library_path` in this read-only mode)
| field | meaning |
|---|---|
| file_id, source_path | inventory id and path relative to /input (`archive.zip!member` for archive members) |
| sha256, size, permissions, readable, kind | content hash, bytes, octal mode, read check, type by content |
| doc_id, role, version_label, superseded_by, version_basis | work and version relation |
| title, authors, year, doi, venue, doc_type, project, category, tags | metadata |
| field_sources, missing_fields | provenance per field; fields with no source |
| library_path, status | path under /app/work; copied_verified / already_present_verified / deduplicated_not_copied / skipped_unreadable / copy_failed |

## Evidence record (result.json `evidence`, cited by answers and notes as E ids)
`id, file, version` (when the work has several files), `at` (path, page with printed label, section, paragraph), `quote`,
`note` (the cited copy is a duplicate), `check` (only when the match is not exact: `relocated`, `spans_next_chunk`, `fuzzy(r)`, or `NOT VERIFIED`).

## Status
`completed` (or the case's equivalent) only when every file is accounted for and readable, nothing is withheld, read by
OCR, hash-mismatched or referenced but absent, no quote failed and every question has a full answer; otherwise `partial` with `status_reasons`; `input_error` when nothing readable exists.

## Annotate-mode output additions (libkit 1.1)
- `annotations[].version_check`: for a mark on a non-canonical version of a document: `status`
  (`carried_over` | `carried_over_context_changed` | `changed_wording` | `changed_numbers` | `changed_or_removed`), `current_file`, `current_chunk` /
  `nearest_current_chunk`, `basis`; `current_version_nearest_text` shows the current passage.
- `retrieval.retrieval[]`: `notes_cited_by_answer`, `keyword_hits` (BM25 over notes), `keyword_recall`, `query`.
- `search_index`: `by_tag`, `by_document`, `by_kind`, `by_annotation_type`, `query`, `recall_policy`.
- `operations.rerun`: the commands that rebuild every output from `/app/work/plan.json`.
- plan `extra_annotations[]`: `file`, `page`, `type` (default `handwritten_note`), `text` (verbatim from the page
  text, verified), `content`, `meaning`, `tags`, `basis`; delivered as annotations `X01`... with `anchor_check`.
- text-source marks carry `position` = "line N, char M" in the source file.
