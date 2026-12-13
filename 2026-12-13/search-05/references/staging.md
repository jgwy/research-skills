# Save the assessment as it is read

The study command uses the local input only. Python 3.10 or later is sufficient for text and JSON. A PDF text layer can be read with Poppler's pdftotext or with PyMuPDF. Scans and image-only tables require independent inspection. The excerpts shown by read are selected using generic reporting vocabulary and are retrieval suggestions. Consult the original source whenever wording, sequence or page identity matters.

Use the same `--input`, `--work` and `--result` paths on each call when overriding the default locations. Begin in a clean work directory. Opening an existing case displays the index and leaves previously saved judgments intact. A changed input needs a new work directory and result path. Read by source number or relative filename. All indexed passages are available under the displayed numbered JSON path, including those that exceeded the short preview. Source-specific page statements and the published passage ID take precedence over cache positions.

Each file passed to save represents part of the actual requested object. Example only, with a fictional assessment of two reports.

- alpha.json contains `{"ratings":[{"report":"A","reason":"The abstract gives no denominator."}]}`.
- beta.json contains `{"ratings":[{"report":"B","reason":"The primary table gives the denominator."}]}`.
- decision.json contains `{"summary":"Report B permits a descriptive comparison on the recorded units.","status":"complete"}`.

Save alpha.json and beta.json separately. Then save decision.json with `--finish`. This writes a single ratings array in the order of first contribution. Replace one source by saving its corrected file under the same basename. Reapply the final fragment with `--finish` after a correction, since ordinary saves leave the document partial. Conflicting scalar values in different files are rejected. Missing required top-level fields leave a partial record. The program cannot decide whether the scientific conclusion is justified. Read the actual file and reconcile the required number of sources, evidence locations, disagreements and limitations before declaring completion.
