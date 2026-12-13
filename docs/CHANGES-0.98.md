# Changes in 0.98: referral letters and letters back to the referrer

A referral to a specialty clinic (0.96) carried a short reason, and the clinic had no way to write back once the person was seen. This
version adds the two letters that usually go with a referral, kept with the person's other letters.

## What a clinic can do

- **Write the referral letter** (clinical staff) from the person's Specialty clinics page, any time before the referral is closed,
  declined or cancelled. The draft names the person and date of birth, the clinic, the day of the referral, the priority and the reason,
  and leaves a line for history and findings.
- **Write the letter back to the referrer** once the person was seen and the outcome recorded. The draft names the person, the clinic,
  the day they were seen and the outcome, and leaves a line for findings and advice.
- **Change any word** before saving, and pick the clinician whose signature line goes on it.
- **Print it** from the person's letters, where it is kept with the words as saved.

## Rules the code keeps

- One referral letter and one letter back per referral. A saved letter is never changed.
- Front desk staff cannot write these letters.
- A letter needs at least 20 characters and at most 8,000.
- Anonymising a person clears the letters, as it does for every letter.
- Audit entries say which letter was written (`specialty.letter` with "referral" or "outcome") and never carry its words.

## Not in this version

- The drafts are in English. The clinician can rewrite them, but they are not yet translated.
- Letters are printed, not sent. No email, fax or electronic referral.
- Tests: `tests/test_v98.py`.
