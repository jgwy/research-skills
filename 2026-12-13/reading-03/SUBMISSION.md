# Translating academic text with sentence-aligned evidence

## Research task

Changing the attachment of a citation can misattribute a measurement even when every number and reference number survives translation. Editors also need to identify omitted paragraphs when a long paper spans several model responses.

## Using the work

Supply the source paper, target language, required scope and any locked terminology. `python3 scripts/bt.py prepare` inventories source units. Follow the glossary, batch translation, checking and rendering steps in `SKILL.md`. The bilingual output carries paragraph and sentence identifiers throughout, enabling a reviewer to move from a translated claim back to its exact source. The example under `examples/minimal/` includes a batch, glossary and correction. Inspect difficult equations, reference titles and page breaks in the final editable file.

The [conductivity example](docs/TRANSLATION_STYLE.md#two-measurements-with-a-shared-term) shows how to prepare compound glossary entries and preserve each measurement’s unit and reference when reordering a sentence.

## Measured effect

In a controlled citation-swap exercise, the previous checker accepted a translation with two displaced citation attachments. This release found both and accepted correct clause reordering. Full-document comparisons were mixed: on one held-out PDF it scored 37.5 and 35.5 out of 40, versus 38 and an empty return for the unaided agent. The release did not outperform unaided translation on the two structured-text development cases.

The published implementation received 82/100 in its December replay. [Public evaluation record](https://play.bohrium.com/api/attempts/146324).
