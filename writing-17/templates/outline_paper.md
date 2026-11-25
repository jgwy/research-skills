<!-- PAPER-STRUCTURE MAP. Replace every <...>. One idea per node. Each content node: @SOURCE_ID + short "verbatim quote" (copy exact words, <= 25 words).
     Roles: [Q] question [B] background [K] concept [M] method [E] setup/sample/variable [D] metric [R] result [C] conclusion [L] limitation [G] gap/future [X] conflict [S] heading
     Basis: (F) quote-verified fact (default when a quote is given) (S) summary of cited paragraphs (I) your inference -> add "|| reason". Give {ids} to nodes you link below. -->
- <one-line core contribution of the paper> [ROOT] {root} @<id> "<quote>"
  - <研究背景与问题 / Background & problem> [S] {bg}
    - <specific problem> [Q] {q1} @<id> "<quote>"
  - <方法 / Method> [S] {m}
    - <method idea> [M] {m1} @<id> "<quote>"
  - <实验设计 / Experimental setup> [S] {e}
    - <sample / condition / variable> [E] {e1} @<id> "<quote>"
  - <关键结果 / Key results (keep numbers + units exactly)> [S] {r}
    - <result with number> [R] {r1} @<id> "<quote>"
  - <结论 / Conclusions> [S] {c}
    - <conclusion> [C] {c1} @<id> "<quote>"
  - <局限与待解问题 / Limitations & gaps> [S] {l}
    - <limitation stated by the authors> [L] {l1} @<id> "<quote>"
    - <open question> [G](I) {g1} @<id> || <why this is a gap>
  - <使用要点 / How the named audience should use it> [S] {use}
    - <how to cite a key result correctly / what it must not be read as> [K] {u1} @<id> "<quote>"

## relations
{m1} -> {q1} : addresses @<id> "<quote stating the link>"
{r1} -> {c1} : supports @<id> "<quote>"
{m1} -> {r1} : increases|decreases|no_effect @<id> "<quote with the statistic>"

## gaps
- <what the task asks for but the material does not report> | kind=missing
- <two sources that disagree> | kind=conflict @<id>

## confirm
- <item a human must check before use>

## requirements
- <each explicit requirement of the case, one per line> => {r1},{c1} | min=1
