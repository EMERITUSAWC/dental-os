# Changes in 0.111: fluid balance

Nursing (0.90) recorded readings, notes and a care plan, but not what a person drank, was given into a vein, or passed. A fluid balance chart is one of
the most used records on a ward, so this version adds it.

## What a clinic can do

- **Record an amount in or out** (clinical staff), on the person's nursing page, while they are here as an inpatient, a day case or an emergency:
  in or out, the route, the amount in whole millilitres (1 to 5000) and the time (now if left empty, never before they arrived or in the future).
  Routes in: by mouth, into a vein (drip), feeding tube, blood or blood products, other. Routes out: urine, vomit, drain, stool, stomach tube, other.
- **See the balance.** The nursing page shows today's totals in and out and the balance (in minus out), the same for the last 24 hours, the balance
  since the person arrived, when urine was last recorded and how many whole hours ago, and a row per day (midnight to midnight, clinic time) with
  the urine total.
- **Strike a wrong entry out** with a reason from the usual list. It is kept, shown as struck out, and no longer counts. Only the person who
  recorded it, a dentist or a manager can strike it out.
- **See today's balance on the ward board,** with how long ago urine was last recorded.

## Rules the code keeps

- Children can have fluids recorded (the early warning score is still adults only).
- Each visit has its own chart. Amounts from an earlier visit are not added in.
- The database itself refuses a route on the wrong side, an amount outside 1 to 5000 ml, and a struck-out entry with no reason or time.
- The activity log says the side and the route (for example `out:urine`), never the amount.
- The table is in the person's record copy and moves with a record merge.

## Not in this version

- No fluid limit or target per person, and no alert for low urine output. Urine per kilogram per hour needs a weight on the visit, which is not
  kept yet. The chart is a record and a prompt; what to do about a balance is the clinician's decision.
- No drip rates or running infusions: an amount is recorded once it has gone in.
- The day runs midnight to midnight. Wards that run their chart from 07:00 to 07:00 cannot change that yet.

Tests: `tests/test_v111.py`.
