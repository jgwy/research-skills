# Research task

An instrument operator choosing the next measurement setting needs both a good response and a justified comparison. Repeated scans from the same mount, an unmeasured parameter combination or a missing secondary measurement can alter which setting should be booked.

# Reusable method

Start with SKILL.md. Input an authorized finite grid, measurement history, objective, additional limits and available resources. The measured-setting path groups readings by each parameter tuple and, when supplied, a physically independent unit identifier. It reports individual source rows, dispersion, missing data and the lowest-cost or highest-response options allowed by the supplied rule. Selection uses original precision. Additional scripts support a parameterized uncertainty target and separate the effects of remounts and repeated readings. All predictions and their assumptions must remain distinguishable from measurements.

# Observed effect

In a synthetic optical integration-time task, repeated scans of one high-response mount had distorted the comparison. Equal weighting of the independent mounts selected the second measured setting. A setting missing its own offset check remained unqualified, and an unobserved point stayed unmeasured. In a second calculation only one of two close predictions exceeded the target. The old rounded ranking missed it. The measurements are small constructed examples, with no independent claim of out-of-sample instrument performance. Unreported acquisition dependence or a change of sample population can invalidate a pooled estimate.
