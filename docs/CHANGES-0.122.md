# Changes in 0.122: the mother and child summary

Clinics send monthly figures on mothers and children to the district (in Ghana through the national health information system). Versions 0.115 to
0.121 record the work; this version adds one page that counts it for any dates, ready to copy.

## What a clinic can do

- **See the Mother and child summary** (clinical staff, linked from Antenatal care), this month by default, for any dates up to 366 days:
  - Antenatal care: pregnancies booked, how many were booked early (first contact at 12 weeks and 6 days or less), antenatal contacts, and
    deliveries after four or more contacts.
  - Deliveries and births: deliveries, babies born alive and stillborn, caesareans, low birth weight and blood loss of 500 ml or more, with a
    link to the full births report for the same dates.
  - Postnatal care: deliveries whose mother had a check within 3 days of birth (day 0 to 3), postnatal checks, and newborn checks with the number
    of babies checked.
  - Immunisation doses given, by vaccine and dose, with the total.

## Rules the code keeps

- Struck-out records never count. Each figure counts records of this clinic only.
- The meaning of each figure is written on the page, so a person copying it knows what was counted.
- Nothing is sent anywhere.

## Not in this version

- The figures are not laid out as any one country's form, and there is no file export for a national system (such as DHIMS2 in Ghana).
- Nothing is split by age group or by area.

Tests: `tests/test_v122.py`.
