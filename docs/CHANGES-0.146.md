# Changes in 0.146: birth and death notices to the registry

Ghana's Registration of Births and Deaths Act, 2020 (Act 1027) puts a duty on the person in charge of a health facility: notify the District
Registrar of each birth in the facility within seven days (section 16), and record each death and notify the District Registrar within seven days
(section 23). A stillbirth is not a birth under the Act; it is registered as a foetal death on a certificate signed by a doctor or midwife (sections
24 and 25). Until now Dental OS recorded the births and deaths but did not track whether the registry had been told.

## What changes

- **Birth and death notices** (`/registers/civil`, linked from Registers and the death register): every live birth and stillbirth recorded with a
  delivery, and every death recorded as at this facility, with the date the notice is due (seven days after the event). The ones still to notify
  are listed oldest first, with the overdue ones marked, and each has a short form: the registry office, the date notified and the registry's
  reference if one was given.
- **Notices given** for any dates up to two years: for births, stillbirths and deaths, how many were notified on time, late, or not yet, and the
  list of notices, with a way to strike a wrong one out.

## Rules the code keeps

- One standing notice per birth, stillbirth or death; the database refuses a second. A wrong notice is struck out with a reason from the list
  (by a dentist or a manager) and kept, and the event goes back on the list.
- A notice cannot be dated in the future or before the event. A birth notice is only for a live birth and a foetal death notice only for a
  stillbirth. A death notice is only for a standing death recorded at this facility; a death recorded at home or elsewhere is not the facility's
  to notify and is not listed.
- A notice on the seventh day after the event counts as on time.
- Any clinical user can record a notice: in many clinics the records clerk gives it.
- The audit trail records what kind of notice was given, never the registry's reference. Anonymising clears the reference.

## Source

- Registration of Births and Deaths Act, 2020 (Act 1027), sections 16, 17, 23 to 26 and 48, as published on GhaLII.

## Not in this version

- No electronic link to the Births and Deaths Registry and no printed notification form: the Act leaves the particulars to regulations.
- The seven days are Ghana's; other countries' limits are not set per clinic yet.
- Births at home brought in afterwards are not listed, because a delivery recorded here is taken to be a birth in the facility.

Tests: `tests/test_v146.py` (6). All 34 deliberate breaks of the new code are caught (two only after a test was added for struck death notices).
