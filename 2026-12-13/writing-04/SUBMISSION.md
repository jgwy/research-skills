# Judging a flagged expression in context

## Good task

A language checker can flag the same hedge in a claim about an uncertain estimate and in a paragraph padded with formulaic caution. An editor needs a decision for each marked expression, with the surrounding text that explains it. This is an editorial judgment task within the supplied candidate list. The wording of a manuscript cannot establish how it was authored.

## Good work

Load SKILL.md and pass the case manifest to scripts/extract_candidates.py. Read the numbered manuscript and the native comments, including grouped candidates and any author instructions. Record a keep-or-revise judgment for each ID with a verbatim excerpt, its location and a contextual reason. scripts/finalize.py checks ID coverage, label validity and quoted text before producing the structured result. A reviewer can revisit a disputed decision in the original paragraph.

## Good effect

In a synthetic Word replay, the published release returned the expected decisions for all eight marked items in 104 seconds and nine requests. That run measured label agreement; the explanations were not independently scored on that draw. The public P01 Word file was unavailable for its requested reproduction. The official December attempt scored 70.33/100. [Platform record](https://play.bohrium.com/api/attempts/146379)

The revised extractor gives a uniquely placed Word comment priority over a repeated group prefix. In a separate optical-calibration manuscript, the earlier program selected a parallel inventory instead of the marked two-step measurement procedure. The revised output isolated the two ordinal spans and surfaced the later sentence that explains the dependency. A quote appearing at two places without a usable locator and a phrase assembled from adjacent paragraphs were both sent back for review. Giving the actual paragraph and an intact quotation restored successful delivery. These checks establish the location and scope of the editorial decision. The final judgment of a particular expression still requires reading its context.

The designated public development Word file was absent from the available public materials. The bundled example is a separate demonstration. A source-specific P01 run must use the original file and preserve its native comments and highlights.
