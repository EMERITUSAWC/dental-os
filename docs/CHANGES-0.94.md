# Changes in 0.94: hospital billing by tariff group (G-DRG)

Bed days (0.82), medicines (0.83), lab tests (0.84) and imaging (0.85) could already be charged, but a whole visit or a whole operation
could not. Payers that pay hospitals by diagnosis-related groups set one price for a kind of visit or operation. Ghana's NHIS does this
with its G-DRG list. This version lets a clinic charge that way.

## What a clinic can do

- **Keep a list of tariff groups** (managers): a code, a name, what the group applies to (outpatient visit, day case, inpatient stay,
  emergency visit or theatre case) and the clinic's own price. A payer's price for a group goes in that payer's price list, so estimates,
  claims, ICD-10 diagnoses and monthly batches (0.52) use it unchanged.
- **Import a list** from a CSV or Excel file with four columns: code, name, applies to and price. A check shows rows read, new, changed and
  every row that could not be read, by line, and saves nothing. Ticking "Import for real" saves it. The file is not kept. Common column names
  are understood (G-DRG, description, type, tariff), and common words for the visit type (OPD, IPD, A&E, surgery). The list can be
  downloaded again as a CSV in the same layout, checked, edited and brought back.
- **Charge a finished visit** with one group that applies to its type, from the person's new Hospital charges page (clinical staff), with
  an optional diagnosis. It goes on the account as finished work dated the day the visit ended.
- **Charge a theatre case** with one theatre group once the person has left the theatre.
- **Keep the payer's attendance code on a visit** (for example the code the NHIS gives to show a member attended). It is printed as the
  last column of the batch CSV for that visit's charge.
- **Void a charge** (managers), with a reason. The visit or case can then be charged again.
- **See what is left to charge** across the clinic (managers): finished visits, finished theatre cases and finished bed stays with nothing
  live on the account, oldest first.

## Rules the code keeps

- No tariff list or price is shipped. The NHIA publishes and changes its own (Joy Online reports a phased 50 per cent rise from August 2026, and the NHIA trained
  providers on a new claims manual in late 2025), so a clinic imports the list it has been given.
- A group code is 1 to 20 letters, numbers, dots, dashes or slashes, and cannot be a code the clinic already uses for a treatment. Group
  codes are kept out of the dental treatment picker.
- A visit and a theatre case each have one live charge. The price is copied onto the charge, so a later price change does not alter it.
- A closed accounting period refuses a charge dated inside it.
- Anonymising a person clears the attendance codes of their visits.
- Audit entries say what happened (`tariff.save`, `tariff.import` with counts, `visit.charge`, `theatre.charge`, `visit.charge_void`,
  `theatre.charge_void`, `visit.payer_ref` with "set" or "cleared") and never carry anything typed.

## Not in this version

- The NHIA's electronic claim format and its attendance checks (biometric, one-time code) are not connected. Their published specifications
  could not be read from here. The attendance code is kept as typed.
- No grouper: staff pick the group. Picking it from the diagnoses and procedures is not built.
- Medicines on the NHIS medicines list are still priced per unit, as in 0.83.
- Sources read on 13 December 2026: the NHIA news page on the new claims manual (1 December 2025) and a Joy Online report on the phased
  50 per cent tariff rise and the one-time attendance code pilot.
- Tests: `tests/test_v94.py`.
