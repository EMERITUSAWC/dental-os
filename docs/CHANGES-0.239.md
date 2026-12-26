# Dental OS 0.239: claims from the old system still waiting for payment

A clinic that changes system usually has claims out with the NHIS and other payers that have not been paid yet. If they are left in the old system, the money is easy to lose track of. This step brings them across as sent claims.

## What it adds

- A new kind of file on the Move in page: claims waiting for payment. A claims file (CSV or Excel, columns such as claim ID, patient ID, payer, sent on, claimed, expected, paid, status, treatment) or FHIR R4 `Claim` resources, with `Organization` for the payer's name and `ClaimResponse` for what the payer has said.
- A claim still waiting comes in as a sent claim (or part paid, when the payer has paid some). It shows on the Claims page and in what payers still owe, and the payer's money is recorded against it in the usual way when it arrives.
- Money the payer already paid stays with the old system. It is written on the claim, and no payment is made here, so a balance brought in from a balances file is not changed twice.
- The payer is found by name, whatever the case. "NHIS", "NHIA" and "National Health Insurance (Scheme)" all mean the NHIS, and a new one is set up as the NHIS starter does (government, contracted, a diagnosis on every line). Any other new payer comes in as an insurer, with a note to check its details.
- Treatment that the claim names, brought in from the treatment file, goes on the claim, and the amount expected is shared over the lines by fee. Treatment that is not found, or is already on another claim, is left off and counted, with a line on the preview to check those claims.
- A claim brought in has no cover. Treatment on it still cannot be claimed again to the same payer: the check for work already claimed now also looks at claims with no cover to the same payer.
- Left out and counted: claims paid in full, claims never sent, claims rejected, cancelled or entered in error, pre-authorisations and estimates, and (from FHIR) claims the payer has answered in full. Not read, with the reason: a status that is not known, no payer, no day sent, an amount that is not a number or below zero, more expected than claimed, and another currency.
- The demo pack now has one NHIS claim, part paid, and the demo script shows it on the Claims page.

## What a status means

From FHIR (hl7.org/fhir/R4/claim.html, claimresponse.html and codesystem-remittance-outcome.html, read 26 December 2026): a Claim with use other than claim is left out; a Claim not active is left out. For an active claim, the payer's ClaimResponse decides: none, queued or partial means still waiting (partial with a payment is part paid); complete means the payer has finished with it, so it is left out; error means rejected. FHIR has no element for the amount still owed, so a claim from FHIR is expected to be paid its total.

From a file: sent, submitted, waiting, pending, open or partly paid means still waiting. Open Dental's letters are read too: S sent; U, H, W and I never sent; R received.

## Not built

- Covers (member number and share) do not come in with the claims. Add the patient's NHIS cover by hand before raising a new claim.
- Claims in another currency come in by hand.
- What the payer already paid is not checked against the payments file.

## Tests

`tests.test_v239` (6 tests), and `tests.test_v238` for the demo pack's claim. What was run: see the pull request.
