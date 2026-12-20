# HealthOS module plan: from the dental system to a hospital platform

Status on 20 December 2026. This is a plan, written after reviewing the code. The 21-module list below is my proposal,
because the repository did not contain Tell's own list. Swap any module for one he names. "Exists" means found in the
Dental OS 0.75 README and covered by its tests. Nothing here has run in a real clinic.

## The honest starting point

Dental OS is a dental practice system. The parts every health system needs (patients, diary, record, billing, claims,
messages, consent, audit, stock, reports, FHIR read API, multi-clinic) are built and tested. The parts that make a hospital
different (wards, theatres, emergency, laboratory orders, pharmacy dispensing, maternity) are not started.
My estimate of the full HealthOS vision built: about 5 percent. Of the shared foundation: about 60 percent.

## Build order

| # | Module | In Dental OS today | Gap | Phase |
|---|---|---|---|---|
| 1 | Patient registry and identity | Exists: patients, duplicate warning, merge, family link | National ID and NHIS number fields, wider demographics | 1 |
| 2 | Scheduling and queues | Exists: diary, waiting list, check-in board | Walk-in queue, multi-department rooms | 1 |
| 3 | Outpatient clinical record | Partly: signed notes, history, alerts, vitals | General (non-dental) problem list, diagnosis codes (ICD-10) | 1 |
| 4 | Billing, invoices, payments | Exists: invoices, receipts, mobile money, instalments | Package and bed charges | 1 |
| 5 | Insurance and NHIS claims | Exists: claims, Ghana claims screen, payers | Verify against live NHIA rules with a Ghanaian biller | 1 |
| 6 | Consent, privacy, audit | Exists: consent forms, access log, locked audit rows, data rights | Lawyer's confirmation of periods | 1 |
| 7 | Patient portal and messaging | Exists: private link, WhatsApp, SMS, email. Built (v0.79): released lab results the clinic shares, and dispensed medicines, on the private link; share can be withdrawn with a reason | Secure two-way chat, imaging on the link | 1 |
| 8 | Pharmacy and prescribing | Prescriptions, pharmacy check page, and (0.77) stock-linked dispensing: FEFO and expiry checks, allergy re-check, controlled-drug second check, labels, returns, sealed record | Barcode scanning, supplier orders, full drug interaction data, e-prescribing to outside pharmacies | 2 |
| 9 | Laboratory (LIS) | Started on branch feat/lab-module-2026-12-20: test catalogue, orders, specimen, typed results with range flags, release, locked corrections. Version 0.78 adds Code 128 specimen labels, scan to find an order, scan to confirm the tube, and quality control (control targets, Westgard 1-2s, 1-3s, 2-2s, R-4s, 4-1s and 10x rules, Levey-Jennings chart, results held when QC is missing or rejected). Version 0.80 adds analyser result-file import (CSV): preview first, only safe rows applied, nothing overwritten, QC holds respected, locked import log. Version 0.81 adds reagent lots (expiry holds results, lot recorded per result, earliest expiry first) and calibration records (failed or overdue holds results), all locked. Still no live instrument connection (HL7 or ASTM). | Orders, specimens, results, reference ranges, instrument links | 2 |
| 10 | Radiology and imaging (PACS-lite) | Partly: DICOM viewer, imaging bridge, compare over time | Orders, reports, worklists | 2 |
| 11 | Inventory and procurement | Exists: stock, expiry, reorder, suppliers | Purchase orders, multi-store | 2 |
| 12 | Interoperability (FHIR, HL7) | Partly: FHIR read API, webhooks | Write APIs, HL7 v2 for lab machines | 2 |
| 13 | Analytics and executive reports | Exists: key numbers, goals, group view | Clinical quality indicators | 2 |
| 14 | Inpatient (admission, discharge, transfer) | Not started | Beds, wards, nursing notes, medication rounds | 3 |
| 15 | Emergency department | Not started | Triage, tracking board | 3 |
| 16 | Theatre and anaesthesia | Not started | Lists, checklists, consumables | 3 |
| 17 | Maternity and child health | Not started | Antenatal, delivery, immunisation | 3 |
| 18 | Human resources and payroll | Partly: staff registration, CPD, time clock, associate pay | Rosters, payroll rules | 3 |
| 19 | Finance and general ledger | Partly: accountant exports, close the books | Full ledger, fixed assets | 3 |
| 20 | Telehealth | Not started | Video visits, remote prescribing rules | 4 |
| 21 | Clinical AI assistants | Partly: rule-based helper (replies, risk, briefs). No-show risk and reply drafting only | Real models need patient-data agreements and clinical safety review | 4 |

## Phases and what proves each one

- Phase 1 (now): finish the outpatient base. Proof: one real clinic passes `docs/PILOT.md`.
- Phase 2: a small general clinic or diagnostic centre, with lab, pharmacy and imaging. Proof: one lab result and one dispensed drug traced end to end on real work.
- Phase 3: a small hospital ward. Proof only after a clinical safety officer reviews it. Do not sell this before then.
- Phase 4: telehealth and real AI. Proof: a clinical safety review and a signed data agreement.

## Opinion and recommendation

Do not market this as an Epic or MEDITECH rival. Those systems took thousands of people and decades. A strong, believable path is:
the best dental and outpatient system for West Africa that works through outages, then add laboratory and pharmacy for
diagnostic centres, then wards. Each phase should pay for the next. Every module needs one real user before the next one starts.

## Rules that stay fixed

- Nothing is called complete until it has run for a real user.
- Each module gets its own tests, its own audit rows and its own clinic separation tests, as the dental parts do.
- Clinical modules (inpatient, emergency, theatre, maternity) need a named clinician reviewer before any use on real patients.
- Wording about laws (Data Protection Act, NHIA rules) is a starting point until a Ghanaian lawyer or biller confirms it.
