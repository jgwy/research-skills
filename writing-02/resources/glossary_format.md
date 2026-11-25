# Glossary format accepted by the scripts

Version 1.0 (2026-11-06). Supply the glossary as CSV (comma or tab separated), a JSON list of objects, or a Markdown
table. The first column is the concept; the scripts look for these header words (case-insensitive, English or Chinese):

| meaning | header words recognised |
|---|---|
| preferred form | preferred, standard, target, use, 推荐, 标准, 统一, 规范, 译 |
| forbidden variants (separated by ; or 、 or "| ") | forbid, avoid, variant, 禁用, 不用, 避免, 错误 |
| counterpart in the other language | english, 英文, en |

Example (synthetic):

```
term,preferred,forbidden_variants,note
blood flow,blood flow,blood-flow,noun form unhyphenated
cell viability,cell viability,cell vitality; cell activity,team rule 2026
```

Conflicts are detected when two rows give different preferred forms for one term, or when one row's preferred form is
another row's forbidden variant. The skill never resolves a conflict silently: it applies one form consistently,
states why, and lists the conflict as a human-confirmation item.

The output `glossary.csv` reports for every term: preferred form, source file, occurrences of the preferred form before
-> after polishing, forbidden variants before -> after, and conflict notes. Terms added during polishing
(`/app/work/pl/terms.csv`, header `term,preferred_form,variants_found,note`) are appended.
