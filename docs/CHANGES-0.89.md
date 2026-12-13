# Changes in 0.89: ready for clinics outside Ghana

Tell asked for Dental OS and HealthOS to be ready for clinics anywhere in the world, with Ghana still the first market. Much was already
built per clinic (country, currency, time zone, languages, tax, SMS and payment companies, data-rights tools). This version fills the
gaps that code can fill, and `docs/GLOBAL.md` sets out what is built and what the business, the host and a lawyer must do per market.

## What changed

- **29 more countries**, so a clinic can be set up in Spain, Portugal, the Netherlands, Belgium, Switzerland, Mexico, Brazil, Australia,
  New Zealand, India, Pakistan, Singapore, Malaysia, the Philippines, Japan, the United Arab Emirates, Saudi Arabia, Qatar, Egypt, Morocco,
  Rwanda, Ethiopia, Zambia, Cameroon, Togo, Burkina Faso, Mali, The Gambia and Sierra Leone. 43 in all. Each has its calling code, trunk
  prefix and number lengths (checked against Google's libphonenumber data, version 9.0.45), its capital's time zone (a clinic can pick
  another) and its currency.
- **18 more currencies**, 33 in all, each with its ISO 4217 decimals (checked with the Babel library). Yen, Rwandan franc and the CFA
  francs have none.
- Mobile money is offered by default in nine more African countries where it is common.
- **A view line for every patient page.** Before, 12 pages logged a view of a patient's record. Now every page that shows something from one
  patient's record does: a `record.view` line with who, when, which patient and which page (its endpoint). A page that already logs its own
  view is not logged twice. Only a page that worked, by a signed-in person, for a patient of that person's clinic, is logged. Pages where
  the number is not a patient (HQ projects) and pages reached with a key (API, FHIR) are left out. The lines show in the patient's
  access log under Privacy.
- **Where the data is kept.** A new setting `DATA_REGION`, set by the host (for example "AWS eu-west-2 (London)"). The Privacy page shows it,
  and says plainly when nobody has set it.

## Rules the code keeps

- No calling code in the table is the start of another (the United States and Canada share 1).
- The audit line names the page, never anything the page shows.
- The data region is shown as plain text.

## Not in this version

- Times stay in each clinic's own wall-clock time, not UTC. That is safe for one clinic in one time zone. Reports across clinics in several
  time zones would need UTC.
- No full phone-number library, no local number and date formats beyond the decimal comma, no staff screens in languages other than
  English and French, and no field-level encryption of patient details.
- Tests: `tests/test_v89.py`.
