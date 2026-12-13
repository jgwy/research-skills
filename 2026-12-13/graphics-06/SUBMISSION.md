# Good task — publish measured cycling results with traceable denominators

This workflow takes an existing cycling-data CSV and a plotting specification, and produces a scientific figure with a per-cycle table. It covers absolute and mass-normalized capacity, selected voltage curves, cycle retention and the declared efficiency convention. A direction can be absent or interrupted, and missing voltages have a different consequence from missing counter endpoints.

# Good work — reconstruct the ledger from declared acquisition semantics

Run plot_cycles.py with the CSV, requirements JSON and output directory. conventions.py interprets declared column roles, units, acquisition order, target branches and nested figure choices. The program preserves separate cell/cycle/direction histories. It subtracts measured offsets when requested, accumulates resetting blocks in acquisition order, validates terminal status, and carries the required reference and numerator/denominator into the calculation. The shared cycling.py renderer exports native SVG text, individual visible voltage observations and only available cycle metrics. The result includes a numerical table and notes tied to source rows.

# Good effect — executable and rendered comparisons

On an already supplied split-counter table, the earlier entry point failed to interpret the declared counter column. The revised program produced the expected endpoints and available ratios, kept interrupted observations separate and preserved the missing-voltage gap. Independent artifact inspection found no fabricated markers and verified the requested physical width. Reprocessing the older three-cycle table with its original configuration preserved every existing cycle result. These are direct software measurements; no new model score is claimed. Unrecognized column or unit definitions still require a documented mapping from the source.
