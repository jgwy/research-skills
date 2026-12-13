# Finding the booking or cost constraint that makes a proposed experiment infeasible

## The task

A materials researcher can reserve enough instrument minutes on paper and still miss the available calendar window, a required accessory or the purchase deadline. The practical question is which constraint changes the decision and what evidence would remove it.

## Using the work

Pass in the candidate plan versions, resource inventory, dated bookings, price sheets and acceptance criteria. `scripts/exp_prepare.py` inventories sources. Use `scripts/exp_find.py` to locate disputed entries, and `scripts/calc.py` for source-linked quantity, cost and calendar calculations. Complete the plan-specific checklist and run `scripts/exp_finalize.py --profile feasibility --render`. The resulting verdict distinguishes a feasible plan from one contingent on a named purchase, booking or confirmation. An unspecified capacity or rate remains an open condition.

## Reusable application

The [optical tile example](examples/minimal/EXAMPLE.md) supplies the facility offer and two independently readable calculation files. A continuous 115-minute run exceeds the longest available 90-minute booking. Two split schedules each occupy 128 minutes. Rounding each reservation separately gives CNY 332 for the even split and CNY 286 for the four-plus-two split. A ten-minute delay to the morning start changes the preferred option. Both feasible versions still require supply and reservation confirmations.

## Earlier observations

The earlier release averaged 27.8/40 on the internal comparison, versus 25.6/40 for the unassisted agent. One difficult case produced widely varying completeness, so the internal result gives limited evidence of general gain. The published package, with its examples cleaned before release, received 89.00/100 on the December platform. [Platform result 146203](https://play.bohrium.com/api/attempts/146203)
