# Schema: entity types, relation types, evidence fields

Version 1.3.0 (literature-kg-evidence). Used by `scripts/kg_spec.py` (vocabulary) and `scripts/kg_check.py` (rules).
Chinese aliases in brackets are accepted in the spec and normalised to the English name.

## Node (entity) types

| type | what it is | scope across papers |
|---|---|---|
| Paper | one supplied paper (auto-added from the corpus manifest: DOI, title, license, hash) | per paper |
| Researcher [研究者/作者] | an author (auto-added from the manifest) | name-only matches are reported, never merged |
| Organization [机构] | institution, funder, hospital | generic |
| Task [任务/问题] | research question, prediction task, problem addressed | generic |
| Method [方法] | technique, procedure, analysis method, statistical test | generic (mergeable) |
| Intervention [干预] | treatment / exposure applied to a population | generic protocol; delivered dose is a condition |
| Model [模型/算法] | named computational / theoretical model or algorithm | generic name; trained instances are paper-specific |
| Dataset [数据集] | named dataset | mergeable only when name and version/source agree |
| Instrument [仪器/工具/软件] | device, software, scale, questionnaire | generic |
| Material [材料] | substance, chemical species, material class | generic |
| Sample [样品] | the physical specimens of one study | paper-specific (never merged across papers) |
| Population [人群/样本] | the participants / cohort of one study, with n | paper-specific |
| Metric [指标/结局] | outcome, metric, measured variable (blood pressure, accuracy, tensile strength) | generic (mergeable) |
| Property [属性] | measured property of a sample/material | generic name, values paper-specific |
| Condition [条件/参数] | setting under which a result holds (temperature, dose, time point) | paper-specific |
| Finding [结果/发现] | one reported result, numbers verbatim | paper-specific |
| Conclusion [结论] | the authors' conclusion | paper-specific |
| Limitation [局限] | limitation stated by the authors | paper-specific |
| Hypothesis [假设] | stated hypothesis | paper-specific |
| Concept [概念] | other named concept / phenomenon | generic |

## Relation types (directed A -> B unless marked symmetric)

| relation | use when the source says ... | example |
|---|---|---|
| uses / applied_to | A employs B / A is applied to B | method -> sample |
| measures / measured_by | A quantifies B / B is quantified by A | instrument -> metric |
| trained_on / validated_on / tested_on / evaluated_on | the explicitly stated data role; preserve the subset/split in conditions | model -> dataset |
| studies / addresses | paper/method targets a task or question | method -> task |
| compared_with | A and B are compared (no winner stated) | model -> baseline |
| outperforms / underperforms | A is better/worse than B on a stated metric (put metric + dataset in cond=) | model -> baseline |
| increases / decreases / no_effect | experimental factor changes / does not change an outcome (statistic in quote) | intervention -> metric |
| no_significant_effect / no_significant_difference / no_detected_association | a test did not detect the specified effect/difference/association; keep estimates and test details | factor -> outcome or group -> comparator |
| associated_with | observational association (never causal wording) | exposure -> outcome |
| causes / affects / predicts | only when the paper states it | |
| supports / contradicts / consistent_with | evidence relation between findings and conclusions | finding -> conclusion |
| part_of / has_part / has_property | named structural composition, attributes | sample -> property |
| input_to | data or a preprocessing step supplies a model or analysis (not composition) | feature table -> model |
| produces / reports / defines | output, reporting, definitional statements | method -> metric |
| depends_on / limits / extends / derived_from / cites / is_a / related_to | as named | |
| authored_by | paper -> researcher (auto, from the manifest) | |
| related_to / distinct_from | alignment decisions (auto from `related` / `distinct` lines) | |

Cross-paper relations are restricted to compared_with, consistent_with, contradicts, related_to, extends, cites, is_a;
they must be `(I)` with `reason=` and quote both papers. Effect relations (increases, decreases, no_effect,
outperforms, underperforms, causes, affects, predicts) need a verbatim quote that states the effect.

## Evidence fields (every node and edge)

| field | meaning |
|---|---|
| source / source_id | paper alias (S1, S2) and the organizer's source id from the manifest |
| paragraph_id | the organizer's paragraph id (JATS paragraph id), not a PDF page |
| quote | verbatim words from that paragraph |
| verification | exact, ellipsis (exact fragments joined by ...), formula-tolerant (same letters/digits; linearised formula), fuzzy (>= 0.90 similarity), publisher-xml (only in the original XML), manifest (metadata), not-found / wrong-source (errors) |
| voice | author (the paper's own statement) or cited (the paper reports other work: [n], et al., previous studies) |

## Evidence strength (edges)

| strength | assigned when |
|---|---|
| direct-quantitative | the paper's own result, quote carries a statistic, %, CI, p, +/- |
| direct | the paper's own statement without statistics |
| hedged | the quote uses may / might / suggest / likely / 可能 |
| secondary-report | voice = cited (literature reported by the authors, not their evidence) |
| cross-paper-comparison | edge links nodes of two papers (always (I) with reason) |
| inferred | basis (I): the agent's inference, with the reason recorded |
| alignment-decision / metadata | related/distinct lines; manifest authorship |

## Curator basis
F: a proposition the curator confirmed is directly stated. S: a faithful source summary. I: an inference with an
explicit reason. Location matching establishes text provenance; scientific support is assessed against the full
quoted proposition and conditions. Graph construction has no arbitrary entity, edge or merge target.
