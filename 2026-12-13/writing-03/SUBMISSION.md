# Good task · Deliver an editable research passage

An editor has marked specific paragraphs in a Word manuscript for clearer prose. The research author needs usable replacements, evidence that numbers and study status survived the edit, and a Word copy that preserves scientific references as active document objects. Supply the numbered manuscript and its editing instructions. The skill identifies the target, its highlighted defect, native comments and supporting context. It returns the complete replacement and a passage-specific fidelity checklist. Passages outside the editing scope remain in place.

## Good work · Trace each edit to the source

Start with SKILL.md. scripts/extract_targets.py reads the document, figures out which paragraphs the editor marked and collects citations, measurements and scientific qualifiers. Draft into the documented edits.json format. scripts/build_result.py compares protected facts, flags changed links between individual citations and measurements, and builds structured and readable results. scripts/word_revision.py applies the edits within the original Word XML. It retains hyperlink targets, displayed fields and note references, and keeps unaffected package parts. When an anchor is ambiguous, the output identifies the passage that needs a narrower edit.

## Good effect · Measured on a synthetic calibration manuscript

A two-paragraph Word example contained a measurement with a native footnote, a linked bibliography entry and a cross-reference field. With identical replacements, the previous native export removed the note anchor, displayed a citation twice and left a target paragraph unchanged. The revised export applied both replacements, preserved the single citation, retained the active cross-reference and displayed the scientific footnote in the rendered PDF. A separate reciprocal reassignment of two cited measurements was detected in the JSON fidelity checks.

These runs evaluate document construction and evidence checking on original material. Performance on official cases and the missing organizer-specified public Word reproduction remain to be established.

A later measurement-note comparison used the same numbered Word text and deliberately flawed revision proposals with the released and revised commands. Retaining all the original numeric tokens while exchanging measurements between two cited clauses was previously accepted. The new checker grouped multiple observations under each reference, detected two changed threshold directions and two swapped unit assignments in separate paragraphs, and identified a fabricated checklist quotation. It marked the erroneous delivery partial and the corrected version successful. The checks are reliable only for directly resolvable links. Cases with a shared citation, intervening source or a genuinely ambiguous paraphrase need the author's judgment.

The original public development Word document named in the work order was absent from the supplied public material inventory. The example observations above use a separate instrument manuscript. The source-specific P01 run record requires that original file.
