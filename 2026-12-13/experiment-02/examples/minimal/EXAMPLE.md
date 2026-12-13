# Can six optical tiles fit into two available bookings?

This constructed example uses only the [facility offer](offer.md) and [work order](case.example.json). The same six readings, control and delivery condition apply to all three versions. The question is which schedule the coordinator should request.

## Run both calculations

From the skill root, run the following commands with Python 3.8 or newer. The first produces the dated arithmetic sheet. The second generates a cost ledger and dependency schedule for measurement day, conditional on supplies having arrived.

```sh
D=examples/minimal
python3 scripts/calc.py "$D/calc.example.txt" --work demo/work --out demo/output
python3 scripts/plan_calc.py --model "$D/model.example.json" --work demo/work --out demo/output
```

Open `demo/output/calc_sheet.md` and `demo/output/plan_ledger.md`. The ledger uses hours from 09:00 and lists session occupancy separately from purchased half-hours. The arithmetic sheet uses minutes and dated supply requirements. Both calculations should give the following results.

| Schedule | Occupied minutes | Billed half-hours | Total including strips | Decision |
| --- | ---: | ---: | ---: | --- |
| V1, six together | 115 | 4 | CNY 240 | Infeasible under the current offer |
| V2, three then three | 64 + 64 | 3 + 3 | CNY 332 | Conditional, 26 minutes of morning slack |
| V3, four then two | 81 + 47 | 3 + 2 | CNY 286 | Conditional, 9 minutes of morning slack |

**Request V3 if start times hold.** The scan desk would use 09:00–10:21 and 13:00–13:47. V1 would require a continuous 115-minute opening. The longest offer is 90 minutes. Both split schedules use 128 minutes. Separate billing ceilings make V3 cheaper by CNY 46 and leave CNY 64 under budget.

**When the choice changes.** If the morning opening shifts ten minutes later with a fixed closing time, only 80 minutes remain. Choose V2 before assigning tiles. Its 64-minute session still fits. Recheck both bookings and notify the coordinator. If a window disappears, seek a new written offer. In the supplied offer, no remaining window accommodates all six.

**What still needs confirmation.** The purchasing lead must confirm the price and place the order for two packs by noon on 7 January. Two of six required strips are already usable. The remaining four require two packs of three. Exclude stock expiring before the measurement date. The projected arrival at 17:00 on 9 January precedes the run. A delivery on measurement day at the same hour would miss it. The coordinator should secure both bookings by noon on 8 January. These are prospective conditions.

**What cannot be traded away.** Check the reference at the beginning of both sessions. If it leaves the specified tolerance, stop and refer the session to the metrology lead. Retain all six separate readings and the original flagging criterion. A failed control needs a new decision about time and cost.

## Adapt to a different facility

Replace the offer and work order. Update the sheet first, then use its occupancy values and rounded purchase quantities in the ledger model. The two files are independent, so carry a changed slot, fee or setup time into both. A booking that bills rounded time may also reserve rounded time at another facility. Check that rule before using the measured minutes to assess fit. For the full narrative review, follow SKILL.md with a working copy of the work order named `case.json` alongside the offer.
