# Reusable query templates (copy into `## queries`, replace the ids)

| need | expression | reads as |
|---|---|---|
| What do both papers share? | `shared` / `shared type=Metric` | merged concepts and their per-paper edges |
| What does an intervention/method change? | `from S1.i1 rel=increases,decreases,no_effect` | effect edges with statistic and conditions |
| What affects an outcome, in which paper? | `to S1.o1 rel=increases,decreases,no_effect,associated_with` | per-paper effects on a (merged) outcome |
| How is one concept evidenced in each paper? | `compare S1.o1` | per-paper edges; values never pooled |
| Which model beats which baseline? | `rel=outperforms,underperforms,compared_with` | comparisons with metric + dataset in conditions |
| How are two objects connected? | `path S1.m1 S2.m2` | shortest chain; cross-paper links are (I) |
| Where do papers disagree / what was kept apart? | `conflicts` | contradicts + distinct_from edges, conflict gaps |
| What did the new paper add? | `added S2` | new nodes, merges into existing ids, new edges |
| Everything about a term | `text tensile strength` | name / alias / quote search |
| All results of one paper | `type=Finding source=S2` | finding nodes of that paper |
| Neighbourhood | `node S1.m1 depth=2` | ego subgraph |

Domain patterns: clinical trial (intervention -> outcome effects, population n, time points, adverse events);
materials/experiment (sample -> property under condition, method measures property, model fits data);
machine learning (model evaluated_on dataset, outperforms baseline with metric, ablation part_of model).
