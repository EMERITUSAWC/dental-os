# Dental OS 0.175: implants and consumables used in theatre

Theatre cases could be charged as a whole (0.94 tariff groups), but nothing recorded what went into the person: the hip stem, the mesh, the packs of swabs. That loses money and, for an implant, loses the lot number a recall needs. This step adds both.

## What it does

- A manager keeps a theatre price list (`/theatre/item-prices`): a stock item, whether it is an implant or a consumable, the price of one unit (0 when it is part of the operation's price), and whether it is in use.
- On a case's Items used page (`/theatre/case/<id>/items`, linked beside the anaesthetic record and the counts), a clinician records what was used while the person is in theatre. The stock goes down and the price goes on the person's account as done work, as with medicines.
- An implant is recorded one unit at a time, from the delivery (lot) the clinician picks. Only deliveries in date, not recalled and with stock left can be picked, so the lot on the record is the one on the label. When the delivery was received without a batch number, the clinician types the lot from the label. A serial number, a device identifier (UDI) and the site (for example, left hip) can be added.
- A consumable comes out of the soonest-expiring batches in date, as for medicines, and each batch is kept.
- A manager can take a use back with a reason: the stock returns to the batches it came from and the charge is voided.
- The person's theatre page lists their implants with lot and serial. The Find implants by lot page (`/theatre/implants`) lists everyone given an implant from a lot, for a recall or a safety notice.
- A closed accounting period refuses a charge dated inside it.
- The audit trail says `theatre.item_price`, `theatre.item_use` (the kind and how many) and `theatre.item_return`; never a lot, a serial or a reason. The charge is voided with the fixed words "Taken back from theatre", so the manager's own words stay on the use.

## Sources

- UK government response to the consultation on the future regulation of medical devices, chapter 11 (implantable devices): the government intends "requiring that health institutions log the implant identification information, such as the UDI number (if any), onto the records of the patient implanted with the device", and to make it available to the patient. https://www.gov.uk/government/consultations/consultation-on-the-future-regulation-of-medical-devices-in-the-united-kingdom/outcome/chapter-11-implantable-devices
- EU Medical Device Regulation 2017/745, article 27(9): health institutions "shall store and keep preferably by electronic means the UDI" of the class III implantable devices they were supplied with (as summarised by GS1). https://support.gs1.org/support/solutions/articles/43000734361-what-are-the-obligations-of-economic-operators-and-health-institutions-in-relation-to-udi-under-eu-md

## Database

- `theatre_item_prices`: one row per stock item per clinic; kind implant or consumable; a price of 0 or more.
- `theatre_item_uses`: the case, the person, the item, the quantity (1 to 999), the price copied, the amount (quantity times price), the charge; an implant has a quantity of 1 and a lot; a consumable has no lot, serial or device identifier; a taken-back use has a time and a reason.
- `theatre_use_batches`: the deliveries each use came from.
- Privacy: `theatre_item_uses` is in `DIRECT`, `theatre_use_batches` is its child. Anonymising replaces the reason a use was taken back with `[removed]`. The lot, serial and site stay, because a recall needs them.

## Not built

- No barcode or GS1 scanning of the device identifier; it is typed.
- No implant card or leaflet printed for the person.
- No national registry submission (such as a joint registry).
- No list of what an operation usually uses (a preference card).

## Tests

`tests.test_v175` (12 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v87 tests.test_v94 tests.test_v107 tests.test_v174 tests.test_v175`, 315 tests, OK.
- PostgreSQL 16: the same modules, 317 tests, OK (2 skipped). After the last test was added, `tests.test_v175 tests.test_v57` again on PostgreSQL, 21 tests, OK (4 skipped).
- Deliberate breaks: 57 changes to the new code, one at a time. 56 are caught. The one that survives is the check that an empty lot finds nobody in `by_lot`: an empty lot already matches no implant, because every implant has a lot, so nothing a user can see changes.
- The whole suite was not run for this step, and it has not been tried in a real browser.
