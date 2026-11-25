<!-- MEETING / DECISION MAP: agenda issues -> positions (who said what) -> decisions -> action items (owner, deadline) -> open disagreements. -->
- <meeting title + date> [ROOT] {root}
  - <issue 1> [Q] {i1} @<id> "<quote>"
    - <position / argument> [B] {i1a} @<id> "<quote>"
    - <decision> [C] {i1d} @<id> "<quote>"
  - <action items> [S] {ai}
    - <action: owner, deadline> [T] {t1} @<id> "<quote>"
  - <open disagreements> [S] {dis}
    - <disagreement> [X] {x1} @<id> "<quote>"

## relations
{t1} -> {i1d} : depends_on @<id> "<quote>"

## gaps

## confirm

## requirements
