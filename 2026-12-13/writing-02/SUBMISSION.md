# Compile an editable research manuscript with its supplied assets

## Research task

A change in one number or figure can leave a manuscript that compiles but tells a different story, or a PDF whose sources no longer rebuild. The author needs both the final document and a portable, editable project.

## Method and use

Use the work order to choose writing, repair or format migration. Build in a fresh directory with the detected TeX engine, preserve the author's source and dependencies, check citations and cross-references, then hand over the PDF, editable project and reproducibility record.

## Observed effect

In a constructed multi-file instrument report, a nested vector PDF had the same basename as the main job. Its author also supplied a final bibliography file referenced explicitly by the manuscript. The original released tool omitted both during clean staging. The revised builder preserves them at the original relative paths while still excluding the job's own old output. It recorded two successful TeX passes, a rendered scientific figure, a resolved figure reference and citation, and the actual bibliography entry. This is a local tool observation.

A separate multichapter delivery preserved a case-sensitive source tree, an unchanged document class, the approved vector figure, four editable measurement rows, an equation and both bibliography references. Its PDF and source archive were inspected independently. Fonts and ligatures can change text extraction, so the definitive check uses the actual projected page and its source.
