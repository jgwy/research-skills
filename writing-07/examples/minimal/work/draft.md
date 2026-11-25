## Background
(SYNTHETIC EXAMPLE) Gauge records mix short spikes with slow drifts, and a cleaning filter has to handle both [B1].

## Related Work
### Rule-based filters
Threshold filters remove spikes but miss drifts [W1], while median filters handle drifts at the cost of blurring short storms [W2].
### Learning-based filters
Learned filters depend on labelled storms that small networks rarely have [W3].

## Research Gap
Among the works cited here, none handles spikes and drifts without labels [GAP1, W1, W2, W3].

## Contributions
1. On 12 synthetic storms the toy filter lowered the mean absolute error from 4.0 mm to 2.5 mm (Table 1) [K1].
2. The toy filter also beat the median filter (3.1 mm) on the same storms; the test covers synthetic storms only [K2].
