# Changes in 0.196: a daily rate for one bed

Since 0.82 a stay in a bed is charged at the daily rate of its ward, and since 0.132 that rate can start on a day. A ward has one rate, so
every bed in it costs the same. A private room, a bed with a monitor or a side room costs more than the bed next to it. This version lets a
manager give a single bed its own rate, with a start day.

Intensive care needed no change: an intensive care ward already has its own rate. The gap was a different price for one bed inside a ward.

## What a clinic can do

- **Give a bed its own daily rate from a day** (managers, on the ward setup page, under the bed). The same day again changes that rate.
- **A stay is charged at its bed's rate in force on the day the stay ended.** A bed with no rate of its own, or a day before its first one,
  uses the ward's rate, as before. A late charge for an old stay still gets the rate of the day it ended.
- **A bed with its own rate does not follow a later change to the ward's rate.** Its own latest rate stays until a manager gives it another
  or removes it. This is deliberate: a private room is priced on its own.
- **A zero rate on a bed is real.** It means the stay cannot be charged, the same as a ward with no rate (the same error is shown). Removing
  the bed's rate puts the bed back on the ward's rate.
- **A rate in the future** is shown with a Not yet label and changes nothing until its day.
- **Moving between beds** works: each stay is charged at the rate of the bed it was in.
- The setup page shows, for each bed, the rate today or "Uses the ward's rate", the bed's own rate list and a form.

## Rules the code keeps

- Managers only. A dentist, assistant or front desk gets 403. A bed or rate of another clinic, or one that does not exist, is a 404.
- A charge already made never changes. The rate and days are copied when charged (0.82).
- The day is checked as in 0.131: a real calendar day from 2000-01-01 to 2100-12-31. The amount may be zero but not negative.
- The database refuses a negative rate and refuses two rates for the same bed on the same day.
- The audit trail says `bed.rate_change` (new or changed) and `bed.rate_change_remove`, against the bed. It never holds an amount or words
  typed by anyone.
- The new table `bed_rate_changes` holds no patient data and is listed in `privacy.NOT_RECORDS`. It has a `clinic_id` and code filters by it.
- Charging many stays at once (`hospitalbill.charge_clear`) uses `bedcharges.charge`, so it prices stays by bed too.
- New French file `i18n_fr_staff196.py`.

## What it does not do

- A bed cannot be given a class or a category name, only a price. There is no list of bed types.
- The ward's rate list and the bed's rate list are separate. Changing the ward's rate does not change a bed that has its own rate.
- There is no way to copy one rate to several beds at once.
- It does not look at the day of the week or the hour, or at what the person's payer covers for a bed.

## What was checked

