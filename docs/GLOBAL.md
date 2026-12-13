# Using Dental OS outside Ghana: what is built, and what the business, the host and a lawyer must do

Dental OS is built to be sold first in Ghana and West Africa, and then anywhere. This note says what in the software already works for a
clinic in another country, and what cannot be done in code. It is not legal advice. Each new market needs a local lawyer.

## What the software already does for each clinic (built and tested)

| Need | How Dental OS does it |
|---|---|
| The clinic's own country, currency and time | Each clinic has a country, an ISO 4217 currency (amounts stored in minor units, with the right number of decimals) and an IANA time zone. Times are kept as the clinic's own wall-clock time. 43 countries in the table (29 added in 0.89), 33 currencies |
| Phone numbers | Local numbers become international (E.164) numbers using each country's calling code, trunk prefix and lengths, checked against Google's libphonenumber data |
| Languages | Every staff screen in English and French. Patient pages and messages also in Spanish, Portuguese and Arabic. A clinic, a member of staff and each patient can have their own language |
| Tax | A default tax per clinic and other named rates per procedure. What applies is for the clinic's accountant |
| Messages | SMS through Hubtel (Ghana), Africa's Talking (Africa) or Twilio (worldwide), chosen per clinic (0.33). WhatsApp with patient consent |
| Online payments | Paystack (Ghana, Nigeria, Kenya, South Africa) or Stripe (UK, Europe, US and many other countries), chosen per clinic (0.20) |
| Data rights (GDPR, UK GDPR, Ghana's Act 843 and similar laws) | Requests register with a reply clock, a full copy of one patient's record, anonymising, a retention review, an incident register with a 72-hour clock, consent flags |
| Who looked at a record (HIPAA audit controls and similar) | Every change is logged. From 0.89 every page that shows a patient's record leaves a line: who, when, which patient, which page. The log cannot be changed or deleted, and is sealed every night |
| Sign-in safety | Strong password rules, lock-out after 5 wrong tries, two-step login (a clinic can require it), sign-out after 60 idle minutes, roles that limit what each person can open |
| Where the data is kept | The host sets `DATA_REGION` (for example "AWS eu-west-2 (London)"). The privacy page shows it, and says so when nobody has set it |

## What cannot be done in code

1. **Hosting close to the customers, and in the right country.** Some countries require health records to stay inside the country. The
   business chooses a host and region per market, and sets `DATA_REGION` there.
2. **Encryption at rest.** Dental OS encrypts its stored keys and secrets. The disk and the backups must be encrypted by the host. Off-site
   copies are already locked with a passphrase before they leave.
3. **HTTPS.** The host must put the site behind HTTPS and set `COOKIE_SECURE=1`.
4. **United States (HIPAA).** A clinic in the US will ask the business to sign a business associate agreement (BAA). The US Department of
   Health and Human Services says a cloud company that stores health records for a clinic is a business associate and must sign a BAA too,
   even if it only holds encrypted data without the key. Storing records outside the US is allowed, but the risk must be assessed.
5. **European Union and United Kingdom (GDPR and UK GDPR).** These laws reach a business outside Europe that offers its service to people
   there. The business usually needs a representative in the EU or the UK, a data processing agreement with each clinic, and a lawful way to
   move data between countries. A lawyer must confirm each of these.
6. **Ghana (Data Protection Act, 2012, Act 843).** The Act expects those who control personal data to register with the Data Protection
   Commission. A lawyer should confirm who registers: the business, each clinic, or both.
7. **Security certificates.** Larger buyers in the US and UK often ask for SOC 2 or ISO/IEC 27001 before buying. `docs/SECURITY.md` is the
   starting point for that audit.
8. **Local codes and claims.** US CDT codes need the clinic's own licence. Other countries' claim formats are built market by market.

## Not built yet (on the roadmap)

- A full phone-number library instead of the table (the table covers the 43 countries listed).
- Local number formats beyond "12,50" for a decimal comma, and local date formats.
- Times stored in UTC. Each clinic keeps one time zone, so wall-clock time is safe for one clinic. A group with clinics in several time
  zones would need UTC for reports across them.
- More languages for staff screens beyond English and French.
- Field-level encryption of patient details in the database.

## Sources

- US Department of Health and Human Services, "Guidance on HIPAA and Cloud Computing" (read 13 December 2026):
  https://www.hhs.gov/hipaa/for-professionals/special-topics/cloud-computing
- European Data Protection Board, Guidelines 3/2018 on the territorial scope of the GDPR (Article 3), not opened from here on 13 December 2026:
  https://edpb.europa.eu/sites/edpb/files/files/file1/edpb_guidelines_3_2018_territorial_scope_en.pdf
- Ghana Data Protection Commission (its old site was under maintenance on 13 December 2026 and points to dpc.gov.gh):
  https://dataprotection.org.gh/for-organisations/
- Phone number data: Google libphonenumber metadata, version 9.0.45 (checked with the Python `phonenumbers` package).
- Currency decimals: ISO 4217 minor units, checked with the Babel library's currency data.
