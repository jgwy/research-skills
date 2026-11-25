# Minimal example (illustrative, not a formal case result)

Run from the skill root:

    python3 scripts/figkit.py render examples/minimal/spec.json --out /tmp/example_out
    echo '{"status": "completed", "summary": "example"}' > /tmp/notes.json
    python3 scripts/finalize.py --case examples/minimal/case.json --reports /tmp/example_out/report.json --notes /tmp/notes.json --out /tmp/example_out/result.json

Expected console summary (example output, figkit 1.3.0 + matplotlib 3.10; the spec's data path is relative to the spec file):

    example_bar  status=ok  elements=2  readback_ok=2/2  svg_text=10  png=708x590@300dpi RGBA  pdf_fonts_embedded=True
    marks inside elements (replicate points, box parts): 6 mapped, 6 read back ok

`example_bar_content_map.csv` then holds 8 rows, one per drawn mark (2 bars, 6 replicate points), e.g.
`a-bar-1, Drug X, value 2.2867, error 0.1960/0.1960, mean_sd of 3 rows, data.csv, rows 5;6;7, readback_ok True`.
