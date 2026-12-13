# Reproducing a reported measurement across implementations

## Research task

A researcher comparing two implementations needs to know whether a numerical discrepancy comes from the code, the experimental setting or the reporting unit. The workflow records which published claims can be checked with the materials at hand and which depend on missing data or software.

## Using the work

Read the case and supplied source materials. Freeze settings and tolerances before execution. For a prescribed output table, run each supplied program and calculate the reference independently. For a larger evidence package, use the full workflow to link each comparison to its source, execution record and any controlled change. Both paths preserve raw measurements and evaluate comparable quantities in a common unit.

## Measured effect

A synthetic pulse example used a 37.5 ms reference. The earlier magnitude-only check rejected 0.0375 s and accepted both 37.5 s and 37.5 m. The unit-aware comparator converted 0.0375 s to 37.5 ms, reported a 37,462.5 ms discrepancy for 37.5 s and withheld a verdict for the length measurement. The example demonstrates error detection for supported scalar units. More complex transformations require a documented calculation.

On a separate paired implementation comparison, two previous outputs contained the right numerical decision but put a tolerance inside an extra wrapper. The new path returns that tolerance as the required numeric type. Local agreement between implementations is reported separately from the status of a published reference.
