# Narrative patterns, audience adaptation, evidence strength, Q&A types

Reusable rules for turning a paper into a talk. The deck is organised for the occasion, not in paper-section order.

## 1. Storyline by occasion (slide roles in order; adjust counts to the fixed total)

| occasion | goal the talk must reach | storyline (roles) | emphasis |
|---|---|---|---|
| group meeting / journal club (组会) | the group can judge whether to use or build on the work | title, problem, key idea, method (1-2), main evidence (2-3), caveats/limits, what it means for us, (discussion) | method at working depth, assumptions, reproducibility |
| progress report (进展汇报/中期) | supervisors see progress, risk and next steps | title, goal recap, what was done, evidence of progress, problems/risks, plan | honest status, risk, decisions needed |
| thesis defense (答辩) | the committee accepts the contributions and sees the boundaries | title, background+gap, contributions (list), method, evidence per contribution, boundaries/limitations, summary of contributions | novelty vs prior work, evidence strength, limitations stated before asked |
| project / funding review (评审) | reviewers believe the claim and its strength, understand risk | title, claim + why it matters, approach in one slide, key evidence (2), evidence strength & risks, next step / ask | plain language, few numbers, explicit strength labels |
| conference talk | the audience remembers one result | title, hook/problem, approach, headline results, take-away | one message, clean figures |
| teaching / outreach | listeners understand the idea | title, everyday question, intuition, one result, why it matters | intuition over detail |

Transitions carry the story: every slide's notes end with a bridge to the next ("This yield gain matters only if it
lasts — next slide shows the stability test.").

## 2. Audience adaptation
- Prior knowledge high: skip definitions, show controls, baselines, error bars, failure cases.
- Prior knowledge low: one background slide; define each technical term once (in notes); one number per slide.
- Mixed: headline in plain words, technical detail in notes and backup answers.
- Concerns: reviewers -> risk, evidence strength; committee -> originality, own contribution; collaborators -> what
  they need to do, timeline; group -> how to use it.
- Likely objections are turned into Q&A entries with the slide that answers them.

## 3. Slide-level rules (assertion-evidence)
- Title = one full-sentence claim, not a topic label ("The coated electrode keeps more capacity than the bare one", not "Results").
- Body = evidence for that claim: a figure/table crop or <= 4 short bullets. No paragraphs.
- Notes = what you say: why it matters, how to read the figure, the caveat, the transition. Never a copy of the bullets.
- Numbers exactly as in the source with units and condition (dataset, setting). Derived values only in notes, with formula.
- One figure per slide; the caption must support the claim. Prefer the figure the paper itself uses for that claim.

## 4. Evidence strength
| label | use when | wording on slide |
|---|---|---|
| strong | direct quantitative result, controlled comparison, replicated across settings in the source | "X reduces Y by Z on D" |
| moderate | qualitative/visual agreement, single dataset/setting, indirect support, no uncertainty given | "X matches Y on D (visual comparison)" |
| weak | authors' hypothesis, interpretation, extrapolation beyond tested range | "Authors suggest ..." / "may" |
Never upgrade the source's hedging. A result reported without error bars or on one setting is at most moderate.

## 5. Time budget
- Title 20-40 s; agenda (only for talks >= 12 min) 20-30 s; content 50-90 s; key result slides up to 120 s; closing 15-30 s.
- Total = 90-100% of the slot (leave buffer, never overrun). Slides ~ minutes x 0.8-1.2 when the count is free.

## 6. Q&A preparation (6-8 questions)
Types: mechanism (why does it work), data (size, source, splits, leakage), control/baseline (fair comparison?),
limitation (where does it fail), scope/generalisation (other systems/settings), reproducibility/cost (code, compute,
parameters). Each answer: 2-3 sentences at the evidence's strength, the slide that supports it, a verbatim quote.
When the paper does not report something, the answer says so and what would be needed.
