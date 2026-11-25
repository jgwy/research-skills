# citekit - reference and citation management for agent-written manuscripts

Version 1.6.0 (2026-11-20). Python 3.8+ standard library only; optional tools are probed at run time
(`pdftotext`/PyMuPDF for PDF input, LibreOffice or PyMuPDF for the PDF preview, `pdftoppm` for PNG). License: CC BY 4.0
for the documentation, MIT for the code. Maintainer: the skill author (issues: describe the input file and the command).

## What it solves

A manuscript plus one or more reference sources (its own numbered list, BibTeX/RIS/EndNote/RefWorks/NoteExpress/CNKI
exports, CSL-JSON, CSV, a list pasted in the case) must become a submission version in a target style, with every
in-text citation pointing at exactly one real record. Base agents typically renumber by hand (and skip a marker),
merge duplicates silently or not at all, lose DOIs/volume/pages in conversion, and never prove that the final text and
list agree. citekit makes those steps mechanical and checkable, and leaves the judgement calls (which source supports
which sentence; is this really the same work) to the agent, recorded in one `decisions.json`.

| problem | what citekit does | evidence it leaves |
|---|---|---|
| 挂得对 insertion/placement | lists every citing sentence with the titles it resolves to; flags placeholders, paragraph-end clusters, claim-like sentences without citation; inserts markers at sentence level (`end` or `after:<words>`) | `citation_map.csv` (sentence -> marker -> record -> verdict) |
| 编得顺 numbering | token-based renumbering by first appearance after deletions/moves/merges; ranges compressed (`[3-5]`), numbers ascending; superscript or bracket; author-year with a/b suffixes | `renumber_map.csv`; consistency proof (rendered text re-parsed) |
| 收得净 dedup | union-find over explicit rules D1-D7 with a guard G1; field completion with provenance | `dedup_log.csv` (rule + evidence per pair) |
| 格式转换 | GB/T 7714-2015 (numeric / author-year), APA 7, Vancouver, IEEE; BibTeX + RIS export | `references_<style>.md`, `references.bib`, `references.ris` |
| 对得上 verification | offline syntax + cross-source conflicts; Crossref DOI lookup and title search (time-boxed, skipped if the case forbids the web); claim-level verdicts by the agent | `verification.csv`, `report.md` |

## Commands

```
python3 scripts/citekit.py init            # parse /input, audit, automatic pre-build of /app/output (status partial until your build)
python3 scripts/citekit.py show [N] [--all] # citing (or all) sentences, paged <= 6500 chars
python3 scripts/citekit.py refs [N]        # records: R<n> = manuscript list entry n, L<k> = library record k
python3 scripts/citekit.py issues [KIND]   # audit findings
python3 scripts/citekit.py find TEXT       # search sentences and records
python3 scripts/citekit.py verify [--offline|--force]   # Crossref check (<= ~45 s)
python3 scripts/citekit.py build [--quick] # apply /app/work/decisions.json and write all outputs
```
Paths can be redirected for local use: `CK_INPUT` (default `/input`), `CK_OUTPUT` (`/app/output`), `CK_WORK`
(`/app/work`; state in `$CK_WORK/ck/`, decisions in `$CK_WORK/decisions.json`).

## Inputs recognised

- `case.json`: `task_instruction` and any of `revision_request`, `edits`, `style`, `constraints`; manuscript text
  under `manuscript`/`draft`/`text`/...; reference lists under `references`/`bibliography`/`library` (strings or
  objects); `output_contract` keys are all filled in `result.json`.
- Manuscript: `material.json` (`paragraphs[]` with `paragraph_id`, `section`, `kind`, `text`; kind
  `reference` = list entries), Markdown/plain text (a `References`/`参考文献` heading starts the list), LaTeX
  (`\cite`, `thebibliography`), DOCX (superscript runs kept), PDF (text layer).
- Markers: `[1]`, `[1, 3-5]`, `［1］`, `^[1]^`, `<sup>1,2</sup>`, Unicode superscripts, `\cite{key}`, `[@key]`,
  `(Smith et al., 2019; Lee & Kim, 2020a)`, `Smith et al. (2019)`, `(张三等, 2020)`, placeholders
  `[CITATION NEEDED]`, `[?]`, `[待引]`, `【需引用】`.
- Reference strings: Vancouver/ICMJE (PLOS, PubMed), APA, GB/T 7714 (incl. Chinese), IEEE; type, authors (incl.
  corporate authors, particles, messy name orders), title, container, year, volume(issue),
  pages/article number, DOI, URL, PMID, arXiv id, place/publisher for books, reports and chapters (editors).

## Method

1. **Parsing** (`ck_parse.py`): format sniffing, one record schema for all sources, every record keeps `src` + `loc`
   (file and line / paragraph id) for traceability.
2. **Audit** (`ck_audit.py`): list gaps and duplicate numbers, dangling and ambiguous citations, uncited entries,
   first-appearance order, mixed marker styles and separators, uncompressed ranges, citations in captions/tables,
   paragraph-end clusters, uncited claim-like sentences, missing fields per type, implausible years/pages, malformed
   DOIs, truncated author lists, cross-source metadata conflicts, near-miss author-year citations (spelling or year
   off by one, e.g. `Haldone 2012` vs record `Haldane 2012`).
3. **Dedup** (`ck_cite.py`, rules in `reference/dedup_rules.md`): D1 same DOI; D2 same arXiv id; D3 preprint +
   published version (title similarity >= 0.7, same first author, years within 2; published record kept, preprint
   noted); D4 normalised title similarity >= 0.88 + same first author + year within 1; D6 Chinese/English title
   variants with equal year, volume and first page; candidates only (D5 similar titles, D6b, D7 same title with
   different DOIs) are left to the agent; guard G1 never merges same-author same-year different-title works. The
   canonical record is the most complete non-preprint member (or the one agreeing with Crossref); empty fields are
   filled from other members, each fill recorded with its source.
4. **Edits and renumbering** (`ck_build.py`, `ck_output.py`): markers become tokens holding record ids, so deleting,
   moving, inserting, replacing or removing citations never touches numbers; numbers are assigned afterwards by
   first appearance over the final paragraph order (captions/tables included at their position), duplicate members
   collapse to one number, and the rendered text is parsed again to prove: order 1..N ascending, every list entry
   cited, unresolved citations counted.
5. **Formatting** (`ck_style.py`, rules in `reference/style_rules.md`): GB/T 7714-2015 type codes ([J] [M] [C] [D]
   [R] [S] [P] [N] [EB/OL] [DS] [Z]), first three authors + `et al`/`等`, uppercase Western surnames, `DOI:`; APA 7
   (up to 20 authors, sentence-case titles with proper-noun protection, italics in Markdown, `https://doi.org/`);
   Vancouver; IEEE.
6. **Verification** (`ck_verify.py`): Crossref `works/{doi}` and `query.bibliographic` with a 40 s budget; verdicts
   verified / metadata_mismatch / doi_points_to_other_work / doi_not_found / found_by_title / not_found_by_title.

## Outputs

See SKILL.md "Outputs". `result.json` maps every `output_contract` key to the matching piece (deliverable,
evidence/citation map, change log, preserved facts, dedup, verification, renumber map, format, uncertainty) by key
name, and adds `status`, `status_reason`, `summary` (counts + consistency proof), `human_confirmation`, `files`,
`method`, `input_snapshot`.

## Limits (read before relying on it)

- Claim-citation matching is title/abstract level unless the case supplies full texts; the agent's verdicts are
  recorded as such, and unreviewed weak-overlap citations are counted, not hidden.
- Reference-string parsing is heuristic; unusual layouts may misplace a field. `refs` shows every parsed field and
  `missing fields`, and nothing missing is ever invented.
- APA journal titles: abbreviations are expanded only from Crossref; otherwise they are kept and flagged.
- Chinese author-year lists are ordered by Unicode, not pinyin (flag for the editor when it matters).
- No network: verification is offline only and every record is reported as "not verified online".
- DOCX input keeps text and superscripts, not tracked changes or fields (EndNote/Zotero field codes are read as text).

## Exception handling

| situation | behaviour |
|---|---|
| no input material at all | init warns; build writes result.json with `status: failed` and the reason |
| manuscript but no / empty / unparsable reference list | citations kept, flagged unresolved; `status: partial` |
| scanned PDF without text layer | init lists `no text layer (scanned?) - OCR with tesseract`; no invented text |
| no network | `verify` detects it, every record "not verified online: network unavailable" |
| case forbids web access (不得联网 / no web) | `verify` is skipped and says so |
| unsupported target style (Chicago, MLA, publisher styles; recognised by name) | formatted in a supported style, `status: partial` also when decisions.json sets that style; status_reason and an open item name the gap |
| conflicting exports (year/volume differ) | merged by DOI, conflict listed for confirmation; Crossref-agreeing member preferred when online |
| dangling or ambiguous citation | kept visible (`[?]` / highlighted), never guessed |
| Chinese or English case | Chinese headings (参考文献), 等 for Chinese authors, manuscript language kept |
| edit that does not apply | logged as EDIT ERROR, `status: partial`; agent told to retry once then report |

## Further documentation

Checks, limits and known failure modes in `docs/VALIDATION.md`; design and boundaries in `docs/METHOD.md`.

## 中文快速上手

适用于"参考文献与引用管理"类任务：稿件 + 文献库 -> 插入引用、编号重排、文献去重、格式转换（GB/T 7714—2015、APA 7、
Vancouver、IEEE）、来源核验与正文-文献一致性。步骤：`citekit.py init` 读取 /input 并给出审计；`show`/`refs` 查看引用句与条目；
`verify` 用 Crossref 核验（无网络时自动标注"未在线核验"）；把判断写入 `/app/work/decisions.json`（编辑、合并、字段修正、
论断-文献核查、人工确认项；改写任务用 `draft`，只处理某一节用 `scope`）；`build` 生成修订稿、同步的参考文献表、引用映射、
去重记录、核验表、修改记录和 result.json（首项为可读审计报告）。中文稿件输出中文"参考文献"标题，中文作者超过 3 人用"等"。

## Self-check

`bash tests/selftest.sh` runs the synthetic example end to end and checks: consistency PASS, two merges (D3, D4),
unsupported style requests partial, supported ones complete,
placeholder filled, deleted paragraph's citation gone, result.json keys present. Expected: `SELFTEST PASS`.

## Changelog

- 1.6.0 (2026-11-20): offline reference-integrity audit (impossible DOI structure, DOI-year and volume-year conflicts, PLOS DOI on another journal, one DOI on different titles) reported as open items and marked UNVERIFIED in the list; build flags LOW-overlap citations judged `partial` for a second look; result.json kept under ~88 KB (changed paragraphs inline, full text in the files); `init` writes an automatic pre-build (rules only, status partial) so a timeout never leaves an empty output; one claim verdict per record when a group mixes fits.

- 1.5.0 (2026-11-06): draft-mode sentence evidence map (one row per sentence, verbatim material sentence + id + check),
  EVIDENCE FLAGS (number not in material, work not cited by the material sentence, numbers from different sources under
  one citation group, long sentence), draft-mode product without process lines, pages without volume ("year; pages").
- 1.4.0 (2026-11-06): material-only metadata in draft mode (or `"metadata": "material"`): input reference fields kept
  verbatim, Crossref differences of cited works listed as human_confirmation, no enrichment of uncited works.
- 1.3.0 (2026-11-06): draft rules (exact form, claim strength, cite what the material cites), no extra markers outside
  requested slots; e-locator pages (year;volume: e-number); no '?.' in titles; verification.csv shows input DOI + final status;
  no-op field fixes not logged; draft-mode audit lines describe the source, not the product.
- 1.2.1 (2026-11-06): honest status for missing material (failed) / no records or many unresolved citations /
  unsupported target style (partial); docs/METHOD.

- 1.2.0 (2026-11-06): product shapes: `scope` (process only the requested part) and `draft` mode (agent-written
  text citing record ids `[R5]`, resolved, numbered and audited by the kit); readable `audit_report` first in
  result.json; draft-mode claim checks keyed by sentence text.

- 1.1.0 (2026-11-06): result.json carries the full revised manuscript (by paragraph), the full formatted reference
  list, a per-sentence citation audit (sentence -> marker -> reference -> input record -> check) and a per-reference
  audit inline; Crossref field fills summarised instead of listed; explicit "not verified online" status when the
  network is unavailable; edit_text accepts original text with markers; scoped remove_citation; duplicates folded
  in `refs`; low-overlap citations tagged in `show`; wording-preservation proof.
- 1.0.0 (2026-11-06): first release.
