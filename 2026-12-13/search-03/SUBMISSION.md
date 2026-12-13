# Research task

A literature subscription must alert a researcher in the right calendar window without re-sending the same item, losing a late-indexed publication or treating an eponymous study as already read. The inputs are a saved search snapshot, the prior import state, topic and subscription boundaries.

# Reusable workflow

Run the preparation and delta commands in SKILL.md. The parser consolidates source records before separating old and current identities. Tracking resolves offset-bearing event timestamps into the requested time zone and checks the current record's own time fields. A title collision alone cannot suppress two records with distinct persistent identifiers. The grouped decision, explanation, delivery list and reusable state file keep the source and local date traceable. Future and imprecisely dated entries do not enter the next state's consumed keys.

# Observed effect

An offline two-day replay used constructed astronomy records with one valid prior work, a different study using the same title, and two timestamps at opposite sides of the local date boundary. The previous workflow missed two valid updates, alerted a future item early, and suppressed it the next day. The revision delivered both in-window updates, retained the future record for its actual day and suppressed the previously imported work. Replay preserves the stable identifiers and supporting dates. Missing time information, poorly identified records and disputed version links still require review.

A cursor-based subscription also depends on transport history. Use the portable page functions in SKILL.md to derive per-source checkpoints before computing publication changes. An apparently successful page may depend on an unavailable predecessor. Filtering at intake keeps its records out of both the outgoing digest and the future queue while letting other sources advance. In a replay of a local subscription, this change removed an unsupported citation and a buffered event from a disconnected page. With intact transport, the same replay preserved every original notice and citation.
