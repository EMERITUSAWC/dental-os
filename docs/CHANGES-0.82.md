# Changes in 0.82: bed charges

Wards and beds (0.81) say who is in which bed. Now the bed can be paid for. A ward has a daily rate, and a stay that has ended can be charged to the
person's account. This is the third step from a dental clinic towards a hospital, and the first hospital money step.

## What a clinic can do

- **Set a daily rate for each ward** (managers only), on the ward set-up page. A rate of 0 means "no charge"; a ward with no rate cannot be charged.
- **Charge a finished stay** (clinical staff, from the new Bed charges tab on the patient). The stay becomes finished work called "Bed day" on the
  person's account. It appears in their balance and statement and can be put on an invoice like any other finished work.
- **Void a charge** (managers only, with a reason). The money comes off the account and the stay can be charged again.

## How the days are counted

The nights spent in the bed: the midnights between going in and leaving, and never fewer than one. In at 10:00 and out at 09:00 the next morning is one
day. In on 8 December and out on 10 December is two days. The amount is days times the ward's daily rate.

## Rules the code keeps

- Only a stay that has ended can be charged. Someone still in the bed is refused.
- The rate and the number of days are copied onto the charge. Changing a ward's rate later never changes a charge already made.
- A stay has one live charge at a time. A second try is refused. If the work is voided, here or on the treatment screen, the stay can be charged again.
  The database refuses a charge whose amount is not days times rate, fewer than one day, or a rate of 0.
- The charge is dated the day the person left. A closed accounting period refuses it, like any other work.
- Another clinic's stays and charges are never found. Front desk staff cannot open the page or charge.
- Audit trail: `ward.rate`, `bed.charge`, `bed.charge_void`. They say what happened (and the number of days), never words typed by anyone.

## Privacy and records

- `ward_rates` holds a clinic's prices and nothing about any patient (listed in `privacy.NOT_RECORDS`).
- `bed_stay_charges` is part of the full copy of a person's record through their bed stay (`privacy.CHILD`) and follows the visit in a patient merge. The
  money itself is the finished work on the account, which was already covered.

## Not in this version

- Only the daily bed rate. No fixed charges for admission, emergency or day case, and no charges for nursing, theatre, drugs or tests.
- The invoice line says "Bed day" and the amount. The number of days is on the Bed charges page, not on the invoice line.
- No automatic daily charging while someone is still in the bed, and no charging by the part of a day.
- No different rate by bed (a side room, say), by time of year, or by who pays. No payer or NHIS tariff for beds.
- Voiding needs the work to be finished, so the usual rules of the treatment screen apply to it.
- "Bed day" is a procedure code created the first time it is needed (code BEDDAY, category Hospital, not offered in the dental pick lists).
- Tests: `tests/test_v82.py`.
