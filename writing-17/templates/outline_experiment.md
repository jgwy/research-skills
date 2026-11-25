<!-- EXPERIMENT / RESEARCH-PLAN MAP: objective -> variables/controls -> steps (precedes links) -> metrics & decision criteria -> risks. Planned items are (I) or (S) unless the material states them. -->
- <study objective> [ROOT] {root}
  - <objective & hypothesis> [S] {obj}
    - <hypothesis> [H] {h1} @<id> "<quote>"
  - <variables & controls> [S] {var}
    - <independent variable> [E] {v1} @<id> "<quote>"
    - <control group> [E] {ctl} @<id> "<quote>"
  - <procedure> [S] {proc}
    - <step 1> [T] {s1} @<id> "<quote>"
    - <step 2> [T] {s2} @<id> "<quote>"
  - <metrics & decision criteria> [S] {met}
    - <metric with threshold> [D] {d1} @<id> "<quote>"
  - <risks & fallbacks> [S] {risk}
    - <risk> [X] {x1} @<id> "<quote>"

## relations
{s1} -> {s2} : precedes @<id> "<quote>"
{d1} -> {h1} : measures @<id> "<quote>"

## gaps

## confirm

## requirements
