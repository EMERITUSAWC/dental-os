-- Dental OS schema. Written for SQLite now, kept simple so it ports to PostgreSQL.
-- Every business table carries clinic_id. Code always filters by it.
-- Times are clinic-local wall clock text ("YYYY-MM-DD HH:MM"), in the clinic's own timezone.
-- Deliberately absent: national ID, SSN, insurance numbers. Add them only if a clinic needs them.

CREATE TABLE IF NOT EXISTS clinics (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  phone TEXT,
  whatsapp TEXT,                -- number patients message, E.164
  country TEXT NOT NULL,        -- ISO 3166 two-letter code, for example GH, NG, GB, US
  currency TEXT NOT NULL,       -- ISO 4217 code, for example GHS, NGN, GBP, USD
  timezone TEXT NOT NULL,       -- IANA name, for example Africa/Accra
  payment_methods TEXT NOT NULL DEFAULT 'cash,card,bank_transfer,insurance',  -- ways of paying this clinic accepts
  open_time TEXT NOT NULL DEFAULT '08:00',
  close_time TEXT NOT NULL DEFAULT '17:00',
  slot_minutes INTEGER NOT NULL DEFAULT 30 CHECK (slot_minutes IN (10,15,20,30,60)),
  working_days TEXT NOT NULL DEFAULT '1,2,3,4,5,6',   -- ISO weekday numbers, Monday = 1
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  display_name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('manager','front_desk','dentist','assistant')),
  password_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS providers (            -- people who treat patients
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS chairs (               -- surgeries / operatories
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS patients (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL,
  dob TEXT,                                       -- YYYY-MM-DD
  gender TEXT NOT NULL DEFAULT '' CHECK (gender IN ('','Female','Male')),
  phone TEXT NOT NULL,                            -- E.164
  email TEXT,
  address TEXT,
  guarantor_id INTEGER REFERENCES patients(id),   -- family head, who pays
  preferred_contact TEXT NOT NULL DEFAULT 'whatsapp' CHECK (preferred_contact IN ('whatsapp','call','email')),
  reminders_ok INTEGER NOT NULL DEFAULT 0,        -- patient agreed to appointment messages
  offers_ok INTEGER NOT NULL DEFAULT 0,           -- patient agreed to birthday and seasonal offers
  notes TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_patients_clinic_name ON patients(clinic_id, last_name, first_name);
CREATE INDEX IF NOT EXISTS idx_patients_clinic_phone ON patients(clinic_id, phone);

CREATE TABLE IF NOT EXISTS appointments (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  provider_id INTEGER REFERENCES providers(id),
  chair_id INTEGER REFERENCES chairs(id),
  start_at TEXT,                                  -- NULL while on the waiting list
  duration_min INTEGER NOT NULL DEFAULT 30 CHECK (duration_min BETWEEN 5 AND 480),
  status TEXT NOT NULL DEFAULT 'scheduled'
    CHECK (status IN ('planned','unscheduled','asap','scheduled','complete','broken')),
  confirmation TEXT NOT NULL DEFAULT 'none'
    CHECK (confirmation IN ('none','sent','confirmed','declined','failed')),
  category TEXT NOT NULL DEFAULT 'Consultation',
  notes TEXT,
  break_reason TEXT CHECK (break_reason IN ('missed','cancelled') OR break_reason IS NULL),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (status NOT IN ('scheduled','complete') OR (start_at IS NOT NULL AND provider_id IS NOT NULL AND chair_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_appt_clinic_start ON appointments(clinic_id, start_at);
CREATE INDEX IF NOT EXISTS idx_appt_patient ON appointments(clinic_id, patient_id);

-- Every message we send or prepare. Reports on confirmations and no-shows are measured from this.
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  appointment_id INTEGER REFERENCES appointments(id),
  channel TEXT NOT NULL DEFAULT 'whatsapp',
  direction TEXT NOT NULL DEFAULT 'out' CHECK (direction IN ('out','in')),
  kind TEXT NOT NULL,                             -- confirmation, reminder
  body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'opened',          -- opened = staff opened WhatsApp with the text ready
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_messages_patient ON messages(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER,
  user_id INTEGER,
  action TEXT NOT NULL,
  object_type TEXT,
  object_id INTEGER,
  detail TEXT,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_audit_clinic_at ON audit_log(clinic_id, at);

CREATE TABLE IF NOT EXISTS login_attempts (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL COLLATE NOCASE,
  ok INTEGER NOT NULL,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_login_username_at ON login_attempts(username, at);

-- ===================== v0.2: treatment, money, recalls =====================
-- Money is stored in minor units (whole numbers) so there are never rounding surprises: pesewas, kobo, cents, pence.
-- The clinic's currency says what the unit is. Columns ending _p hold minor units.
-- Procedure codes are our own short codes, not the American Dental Association's CDT codes (those are licensed).

CREATE TABLE IF NOT EXISTS procedure_codes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'General',
  fee_p INTEGER NOT NULL DEFAULT 0 CHECK (fee_p >= 0),
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (clinic_id, code)
);

CREATE TABLE IF NOT EXISTS procedures (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  appointment_id INTEGER REFERENCES appointments(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  tooth INTEGER,                                   -- FDI number, for example 36
  surfaces TEXT,                                   -- any of M O D B L I
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','done','cancelled','voided')),
  fee_p INTEGER NOT NULL DEFAULT 0 CHECK (fee_p >= 0),
  provider_id INTEGER REFERENCES providers(id),
  planned_on TEXT NOT NULL,
  done_on TEXT,
  notes TEXT,
  void_reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_proc_patient ON procedures(clinic_id, patient_id, status);

CREATE TABLE IF NOT EXISTS payments (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  amount_p INTEGER NOT NULL CHECK (amount_p > 0),
  method TEXT NOT NULL CHECK (method IN ('cash','mobile_money','card','bank_transfer','insurance')),
  reference TEXT,
  note TEXT,
  receipt_no INTEGER NOT NULL,
  received_on TEXT NOT NULL,
  received_by INTEGER REFERENCES users(id),
  voided INTEGER NOT NULL DEFAULT 0,
  void_reason TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, receipt_no)
);
CREATE INDEX IF NOT EXISTS idx_pay_clinic_day ON payments(clinic_id, received_on);

CREATE TABLE IF NOT EXISTS adjustments (            -- negative = discount, positive = extra charge
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  amount_p INTEGER NOT NULL CHECK (amount_p != 0),
  reason TEXT NOT NULL CHECK (reason IN ('birthday_offer','seasonal_offer','discount','write_off','correction')),
  note TEXT,
  adjusted_on TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_adj_patient ON adjustments(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS recall_types (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  interval_months INTEGER NOT NULL CHECK (interval_months BETWEEN 1 AND 60),
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS recalls (                 -- one per patient per type
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  type_id INTEGER NOT NULL REFERENCES recall_types(id),
  due_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'due' CHECK (status IN ('due','contacted','disabled')),
  contacted_on TEXT,
  snoozed_until TEXT,
  UNIQUE (clinic_id, patient_id, type_id)
);
CREATE INDEX IF NOT EXISTS idx_recalls_due ON recalls(clinic_id, due_on);

-- ===================== v0.4: the clinical record =====================
-- Nothing clinical is ever deleted. Alerts are resolved, conditions are removed with a date, notes are signed and then
-- only added to, files are archived, consents are withdrawn.

CREATE TABLE IF NOT EXISTS medical_history (          -- one current form per patient
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  conditions TEXT,
  medications TEXT,
  allergies TEXT,
  pregnant TEXT NOT NULL DEFAULT '' CHECK (pregnant IN ('','yes','no')),
  smoker TEXT NOT NULL DEFAULT '' CHECK (smoker IN ('','never','former','current')),
  blood_thinners INTEGER NOT NULL DEFAULT 0,
  notes TEXT,
  reviewed_on TEXT,
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, patient_id)
);

CREATE TABLE IF NOT EXISTS patient_alerts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  kind TEXT NOT NULL CHECK (kind IN ('allergy','medical','medication','behaviour','other')),
  severity TEXT NOT NULL DEFAULT 'warning' CHECK (severity IN ('info','warning','critical')),
  text TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','history')),
  active INTEGER NOT NULL DEFAULT 1,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  resolved_by INTEGER REFERENCES users(id),
  resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_alerts_patient ON patient_alerts(clinic_id, patient_id, active);

CREATE TABLE IF NOT EXISTS tooth_conditions (         -- what is in the mouth already (FDI tooth numbers)
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  tooth INTEGER NOT NULL,
  surfaces TEXT,
  condition TEXT NOT NULL,
  note TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','removed')),
  recorded_by INTEGER REFERENCES users(id),
  recorded_on TEXT NOT NULL,
  removed_by INTEGER REFERENCES users(id),
  removed_on TEXT
);
CREATE INDEX IF NOT EXISTS idx_conditions_patient ON tooth_conditions(clinic_id, patient_id, status);

CREATE TABLE IF NOT EXISTS perio_charts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  charted_on TEXT NOT NULL,
  charted_by INTEGER REFERENCES users(id),
  notes TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_perio_patient ON perio_charts(clinic_id, patient_id, charted_on);

CREATE TABLE IF NOT EXISTS perio_readings (           -- six sites per tooth
  id INTEGER PRIMARY KEY,
  chart_id INTEGER NOT NULL REFERENCES perio_charts(id),
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  tooth INTEGER NOT NULL,
  site TEXT NOT NULL CHECK (site IN ('DB','B','MB','DL','L','ML')),
  pocket_mm INTEGER CHECK (pocket_mm BETWEEN 0 AND 15),
  recession_mm INTEGER CHECK (recession_mm BETWEEN -5 AND 15),
  bleeding INTEGER NOT NULL DEFAULT 0,
  UNIQUE (chart_id, tooth, site)
);

CREATE TABLE IF NOT EXISTS clinical_notes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  appointment_id INTEGER REFERENCES appointments(id),
  tooth INTEGER,
  template TEXT NOT NULL DEFAULT 'free',
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','signed','discarded')),
  addendum_of INTEGER REFERENCES clinical_notes(id),
  author_id INTEGER REFERENCES users(id),
  signed_by INTEGER REFERENCES users(id),
  signed_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_notes_patient ON clinical_notes(clinic_id, patient_id, created_at);

CREATE TABLE IF NOT EXISTS consent_templates (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  body TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, name)
);

CREATE TABLE IF NOT EXISTS consents (                  -- a snapshot of the exact wording that was agreed to
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  template_id INTEGER REFERENCES consent_templates(id),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  procedure_id INTEGER REFERENCES procedures(id),
  signer_name TEXT NOT NULL,
  signer_relation TEXT NOT NULL DEFAULT 'self' CHECK (signer_relation IN ('self','parent','guardian','other')),
  method TEXT NOT NULL DEFAULT 'typed' CHECK (method IN ('typed','paper')),
  signed_at TEXT NOT NULL,
  recorded_by INTEGER REFERENCES users(id),
  note TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','withdrawn')),
  withdrawn_on TEXT,
  withdrawn_by INTEGER REFERENCES users(id),
  withdrawn_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_consents_patient ON consents(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS patient_files (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  kind TEXT NOT NULL DEFAULT 'other' CHECK (kind IN ('xray','photo','document','referral','consent','other')),
  original_name TEXT NOT NULL,
  stored_name TEXT NOT NULL UNIQUE,
  mime TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  note TEXT,
  taken_on TEXT,
  uploaded_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  archived INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_files_patient ON patient_files(clinic_id, patient_id, archived);

CREATE TABLE IF NOT EXISTS import_batches (            -- a preview of a patient list import waiting to be confirmed
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  created_by INTEGER REFERENCES users(id),
  kind TEXT NOT NULL DEFAULT 'patients',
  payload TEXT NOT NULL,
  summary TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'preview' CHECK (status IN ('preview','done','cancelled')),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---- v0.5: treatment plans, memberships and instalment plans -------------------------------------------------
CREATE TABLE IF NOT EXISTS treatment_plans (            -- one plan = one option. A patient can have several.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','presented','accepted','declined')),
  presented_on TEXT,
  decided_on TEXT,
  signer_name TEXT,
  signer_relation TEXT CHECK (signer_relation IN ('self','parent','guardian','other')),
  accept_method TEXT CHECK (accept_method IN ('typed','paper')),
  decline_reason TEXT,
  owner_id INTEGER REFERENCES users(id),               -- who follows this plan up
  follow_up_on TEXT,
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS plans_by_patient ON treatment_plans(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS plans_by_status ON treatment_plans(clinic_id, status, follow_up_on);
CREATE TABLE IF NOT EXISTS plan_items (                 -- lines on a plan. They become real planned work when the plan is accepted.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  plan_id INTEGER NOT NULL REFERENCES treatment_plans(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  tooth INTEGER,
  surfaces TEXT,
  fee_p INTEGER NOT NULL DEFAULT 0 CHECK (fee_p >= 0),
  phase INTEGER NOT NULL DEFAULT 1 CHECK (phase BETWEEN 1 AND 9),
  note TEXT,
  procedure_id INTEGER REFERENCES procedures(id),
  removed INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS items_by_plan ON plan_items(clinic_id, plan_id);
CREATE TABLE IF NOT EXISTS plan_events (                -- the history of a plan: created, presented, chased, accepted, declined
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  plan_id INTEGER NOT NULL REFERENCES treatment_plans(id),
  kind TEXT NOT NULL,
  note TEXT,
  by_user INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS membership_plans (           -- what a clinic sells: a fee, a billing cycle, included services, a discount
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  description TEXT,
  fee_p INTEGER NOT NULL CHECK (fee_p > 0),
  cycle TEXT NOT NULL CHECK (cycle IN ('monthly','quarterly','yearly')),
  discount_pct INTEGER NOT NULL DEFAULT 0 CHECK (discount_pct BETWEEN 0 AND 100),
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (clinic_id, name)
);
CREATE TABLE IF NOT EXISTS membership_benefits (        -- included services, a number of times in each membership year
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  plan_id INTEGER NOT NULL REFERENCES membership_plans(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  qty_per_year INTEGER NOT NULL CHECK (qty_per_year BETWEEN 1 AND 99),
  UNIQUE (plan_id, code_id)
);
CREATE TABLE IF NOT EXISTS memberships (                -- a patient's membership. Fee, cycle and discount are copied at enrolment.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  plan_id INTEGER NOT NULL REFERENCES membership_plans(id),
  plan_name TEXT NOT NULL,
  fee_p INTEGER NOT NULL,
  cycle TEXT NOT NULL,
  discount_pct INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','lapsed','cancelled')),
  started_on TEXT NOT NULL,
  next_due_on TEXT NOT NULL,
  cancelled_on TEXT,
  cancel_reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_membership ON memberships(patient_id) WHERE status IN ('active','lapsed');
CREATE TABLE IF NOT EXISTS membership_charges (         -- each fee that falls due
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  membership_id INTEGER NOT NULL REFERENCES memberships(id),
  due_on TEXT NOT NULL,
  amount_p INTEGER NOT NULL CHECK (amount_p > 0),
  status TEXT NOT NULL DEFAULT 'due' CHECK (status IN ('due','paid','failed','waived')),
  payment_id INTEGER REFERENCES payments(id),
  paid_on TEXT,
  note TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS mcharges_open ON membership_charges(clinic_id, status, due_on);
CREATE TABLE IF NOT EXISTS membership_uses (            -- when a member's benefit was applied to finished work
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  membership_id INTEGER NOT NULL REFERENCES memberships(id),
  procedure_id INTEGER NOT NULL UNIQUE REFERENCES procedures(id),
  kind TEXT NOT NULL CHECK (kind IN ('included','discount')),
  amount_p INTEGER NOT NULL,
  adjustment_id INTEGER REFERENCES adjustments(id),
  used_on TEXT NOT NULL,
  reversed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS payment_plans (              -- a balance paid in instalments
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  treatment_plan_id INTEGER REFERENCES treatment_plans(id),
  total_p INTEGER NOT NULL CHECK (total_p > 0),
  instalment_count INTEGER NOT NULL CHECK (instalment_count BETWEEN 2 AND 36),
  frequency TEXT NOT NULL CHECK (frequency IN ('weekly','fortnightly','monthly')),
  start_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','completed','cancelled')),
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS instalments (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  payment_plan_id INTEGER NOT NULL REFERENCES payment_plans(id),
  due_on TEXT NOT NULL,
  amount_p INTEGER NOT NULL CHECK (amount_p > 0),
  status TEXT NOT NULL DEFAULT 'due' CHECK (status IN ('due','paid','waived')),
  payment_id INTEGER REFERENCES payments(id),
  paid_on TEXT
);
CREATE INDEX IF NOT EXISTS instalments_open ON instalments(clinic_id, status, due_on);

-- ---- v0.6: insurance and other payers, claims, invoices -------------------------------------------------------
CREATE TABLE IF NOT EXISTS payers (                    -- insurers, employers, schemes: anyone who pays part of a bill
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'insurer' CHECK (kind IN ('insurer','employer','government','other')),
  contracted INTEGER NOT NULL DEFAULT 0,               -- 1: the clinic accepts the payer's allowed fee, and writes off the difference
  phone TEXT,
  email TEXT,
  notes TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (clinic_id, name)
);
CREATE TABLE IF NOT EXISTS payer_fees (                -- the payer's own price for a procedure. No row means the clinic's price.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  payer_id INTEGER NOT NULL REFERENCES payers(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  fee_p INTEGER NOT NULL CHECK (fee_p >= 0),
  UNIQUE (payer_id, code_id)
);
CREATE TABLE IF NOT EXISTS patient_cover (             -- a patient's cover with a payer
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  payer_id INTEGER NOT NULL REFERENCES payers(id),
  member_no TEXT,
  holder_name TEXT,
  coverage_pct INTEGER NOT NULL DEFAULT 80 CHECK (coverage_pct BETWEEN 0 AND 100),
  annual_max_p INTEGER CHECK (annual_max_p IS NULL OR annual_max_p > 0),
  valid_from TEXT,
  valid_to TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS cover_by_patient ON patient_cover(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS claims (                    -- a request to a payer to pay for finished work, or to approve planned work first
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  claim_no INTEGER NOT NULL,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  payer_id INTEGER NOT NULL REFERENCES payers(id),
  cover_id INTEGER REFERENCES patient_cover(id),
  kind TEXT NOT NULL DEFAULT 'claim' CHECK (kind IN ('claim','preauth')),
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','submitted','partly_paid','paid','approved','rejected','cancelled')),
  submitted_on TEXT,
  total_fee_p INTEGER NOT NULL DEFAULT 0,
  estimate_p INTEGER NOT NULL DEFAULT 0,               -- what the payer is expected to pay (or approved, for a pre-authorisation)
  paid_p INTEGER NOT NULL DEFAULT 0,
  writeoff_p INTEGER NOT NULL DEFAULT 0,
  payer_ref TEXT,
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, claim_no)
);
CREATE INDEX IF NOT EXISTS claims_open ON claims(clinic_id, status, submitted_on);
CREATE TABLE IF NOT EXISTS claim_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  claim_id INTEGER NOT NULL REFERENCES claims(id),
  procedure_id INTEGER NOT NULL REFERENCES procedures(id),
  fee_p INTEGER NOT NULL,
  allowed_p INTEGER NOT NULL,
  estimate_p INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS claim_items_by_proc ON claim_items(clinic_id, procedure_id);
CREATE TABLE IF NOT EXISTS invoices (                  -- a numbered bill for finished work. Prices and tax are copied when it is issued.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  invoice_no INTEGER NOT NULL,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  issued_on TEXT NOT NULL,
  due_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'issued' CHECK (status IN ('issued','void')),
  subtotal_p INTEGER NOT NULL,
  tax_p INTEGER NOT NULL DEFAULT 0,
  total_p INTEGER NOT NULL,
  tax_name TEXT,
  tax_rate_bp INTEGER NOT NULL DEFAULT 0,
  tax_inclusive INTEGER NOT NULL DEFAULT 1,
  tax_number TEXT,
  note TEXT,
  void_reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, invoice_no)
);
CREATE TABLE IF NOT EXISTS invoice_lines (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  invoice_id INTEGER NOT NULL REFERENCES invoices(id),
  procedure_id INTEGER REFERENCES procedures(id),
  description TEXT NOT NULL,
  service_date TEXT,
  amount_p INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS invoice_lines_by_proc ON invoice_lines(clinic_id, procedure_id);

-- ===================== v0.7: messaging, campaigns, online booking, patient link =====================
-- Messages are prepared here and sent by a person pressing send in WhatsApp (no official API yet). Everything that goes out is
-- logged in `messages`. `outbox` is the list of messages waiting for a person to send.

CREATE TABLE IF NOT EXISTS message_templates (          -- one editable wording per kind of message, per clinic
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL,
  body TEXT NOT NULL,
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, kind)
);

CREATE TABLE IF NOT EXISTS reminder_rules (             -- "remind N days before the visit"
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  days_before INTEGER NOT NULL CHECK (days_before BETWEEN 0 AND 14),
  skip_confirmed INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (clinic_id, days_before)
);

CREATE TABLE IF NOT EXISTS clinic_comms (               -- one row per clinic: which automatic messages are on, and online booking
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  auto_recall INTEGER NOT NULL DEFAULT 0,
  auto_review INTEGER NOT NULL DEFAULT 0,
  auto_birthday INTEGER NOT NULL DEFAULT 0,
  auto_plan INTEGER NOT NULL DEFAULT 0,
  review_link TEXT,
  booking_on INTEGER NOT NULL DEFAULT 0,
  booking_token TEXT UNIQUE,
  booking_days_ahead INTEGER NOT NULL DEFAULT 14 CHECK (booking_days_ahead BETWEEN 1 AND 60),
  booking_notice_hours INTEGER NOT NULL DEFAULT 12 CHECK (booking_notice_hours BETWEEN 0 AND 168),
  booking_minutes INTEGER NOT NULL DEFAULT 30,
  booking_note TEXT
);

CREATE TABLE IF NOT EXISTS campaigns (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('overdue_recall','lapsed','unaccepted_plans')),
  param_days INTEGER NOT NULL DEFAULT 30 CHECK (param_days BETWEEN 1 AND 1500),
  purpose TEXT NOT NULL DEFAULT 'care' CHECK (purpose IN ('care','offer')),   -- care needs "appointment messages" consent, offer needs "offers" consent
  body TEXT NOT NULL,
  min_gap_days INTEGER NOT NULL DEFAULT 14 CHECK (min_gap_days BETWEEN 0 AND 365),
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active','closed')),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  built_at TEXT
);

CREATE TABLE IF NOT EXISTS outbox (                     -- messages waiting for a person to send, and what became of them
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  kind TEXT NOT NULL,                                   -- reminder, recall, review_request, birthday, plan_followup, campaign
  purpose TEXT NOT NULL DEFAULT 'care' CHECK (purpose IN ('care','offer')),
  appointment_id INTEGER REFERENCES appointments(id),
  recall_id INTEGER REFERENCES recalls(id),
  plan_id INTEGER REFERENCES treatment_plans(id),
  campaign_id INTEGER REFERENCES campaigns(id),
  dedupe_key TEXT NOT NULL,
  due_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','sent','skipped')),
  skip_reason TEXT,
  message_id INTEGER REFERENCES messages(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  done_at TEXT,
  done_by INTEGER REFERENCES users(id),
  UNIQUE (clinic_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS outbox_by_status ON outbox(clinic_id, status, due_on);

CREATE TABLE IF NOT EXISTS booking_requests (           -- asked for on the public booking page. Not a booking until staff accept it.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL,
  phone TEXT NOT NULL,
  email TEXT,
  reason TEXT NOT NULL,
  wanted_start TEXT NOT NULL,                           -- YYYY-MM-DD HH:MM
  provider_id INTEGER REFERENCES providers(id),         -- NULL means first available
  note TEXT,
  agrees_messages INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','accepted','declined')),
  patient_id INTEGER REFERENCES patients(id),
  appointment_id INTEGER REFERENCES appointments(id),
  decline_reason TEXT,
  decided_by INTEGER REFERENCES users(id),
  decided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS booking_by_status ON booking_requests(clinic_id, status);

CREATE TABLE IF NOT EXISTS patient_links (              -- a private link for one patient. Only a hash of the secret is stored.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  token_hash TEXT NOT NULL UNIQUE,
  expires_on TEXT NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  last_used_at TEXT
);
CREATE INDEX IF NOT EXISTS links_by_patient ON patient_links(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS intake_submissions (         -- a health form the patient filled in. It does not touch the record until a clinician accepts it.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  link_id INTEGER REFERENCES patient_links(id),
  answers TEXT NOT NULL,                                -- JSON
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','dismissed')),
  submitted_at TEXT NOT NULL DEFAULT (datetime('now')),
  reviewed_by INTEGER REFERENCES users(id),
  reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS intake_by_status ON intake_submissions(clinic_id, status);

CREATE TABLE IF NOT EXISTS throttle (                   -- counts hits from the public pages, to slow down abuse. Keys are hashed.
  id INTEGER PRIMARY KEY,
  bucket TEXT NOT NULL,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS throttle_by_bucket ON throttle(bucket, at);

-- ===================== v0.8: organisations, labs, stock, API and webhooks =====================
CREATE TABLE IF NOT EXISTS organisations (              -- a group that owns several clinics. Each clinic stays separate.
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS org_members (                -- who may see the group view. Read only: it never opens another clinic's records.
  id INTEGER PRIMARY KEY,
  org_id INTEGER NOT NULL REFERENCES organisations(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  UNIQUE (org_id, user_id)
);

CREATE TABLE IF NOT EXISTS labs (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  phone TEXT,
  email TEXT,
  notes TEXT,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS lab_cases (                  -- one job sent to a dental laboratory
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  lab_id INTEGER NOT NULL REFERENCES labs(id),
  procedure_id INTEGER REFERENCES procedures(id),
  provider_id INTEGER REFERENCES providers(id),
  kind TEXT NOT NULL,                                   -- crown, bridge, denture, night guard ...
  tooth TEXT,
  shade TEXT,
  instructions TEXT,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','sent','received','fitted','cancelled')),
  due_on TEXT,
  sent_on TEXT,
  received_on TEXT,
  fitted_on TEXT,
  cost_p INTEGER NOT NULL DEFAULT 0 CHECK (cost_p >= 0),
  remake_of INTEGER REFERENCES lab_cases(id),
  fit_appointment_id INTEGER REFERENCES appointments(id),
  cancel_reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS lab_by_status ON lab_cases(clinic_id, status, due_on);
CREATE INDEX IF NOT EXISTS lab_by_patient ON lab_cases(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS lab_events (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES lab_cases(id),
  kind TEXT NOT NULL,
  note TEXT,
  by_user INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS suppliers (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  phone TEXT,
  email TEXT,
  notes TEXT,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS stock_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  sku TEXT,
  unit TEXT NOT NULL DEFAULT 'each',
  category TEXT NOT NULL DEFAULT 'General',
  supplier_id INTEGER REFERENCES suppliers(id),
  reorder_level INTEGER NOT NULL DEFAULT 0 CHECK (reorder_level >= 0),
  reorder_qty INTEGER NOT NULL DEFAULT 0 CHECK (reorder_qty >= 0),
  cost_p INTEGER NOT NULL DEFAULT 0 CHECK (cost_p >= 0),     -- cost of one unit, last known
  location TEXT,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS stock_items_by_clinic ON stock_items(clinic_id, name);

CREATE TABLE IF NOT EXISTS stock_moves (                -- the level is the sum of these. Nothing is edited or deleted.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  qty INTEGER NOT NULL CHECK (qty != 0),                -- positive: stock came in. Negative: stock went out.
  kind TEXT NOT NULL CHECK (kind IN ('receive','use','waste','adjust','count')),
  unit_cost_p INTEGER NOT NULL DEFAULT 0,
  expires_on TEXT,
  note TEXT,
  moved_on TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS stock_moves_by_item ON stock_moves(clinic_id, item_id, id);

CREATE TABLE IF NOT EXISTS api_keys (                   -- a key lets another program read or write one clinic's data. Only a hash is kept.
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  key_prefix TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  access TEXT NOT NULL DEFAULT 'read' CHECK (access IN ('read','write')),
  revoked INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  last_used_at TEXT
);

CREATE TABLE IF NOT EXISTS webhook_endpoints (          -- an address we tell when something happens
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  url TEXT NOT NULL,
  secret TEXT NOT NULL,
  events TEXT NOT NULL DEFAULT '*',
  active INTEGER NOT NULL DEFAULT 1,
  note TEXT,
  format TEXT NOT NULL DEFAULT 'json',                   -- 0.77: 'json', or 'hl7v2' for patient and appointment events as HL7 messages
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  endpoint_id INTEGER NOT NULL REFERENCES webhook_endpoints(id),
  event TEXT NOT NULL,
  payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','dead')),
  attempts INTEGER NOT NULL DEFAULT 0,
  next_try_at TEXT NOT NULL DEFAULT (datetime('now')),
  response_code INTEGER,
  error TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  delivered_at TEXT
);
CREATE INDEX IF NOT EXISTS webhook_due ON webhook_deliveries(status, next_try_at);
CREATE INDEX IF NOT EXISTS webhook_by_endpoint ON webhook_deliveries(clinic_id, endpoint_id, id);

-- ===================== v0.9: tax rates, two-step login, data rights, incidents =====================
-- Tax: the clinic still has one default rate (clinics.tax_*). A clinic can add other named rates (reduced, zero, exempt) and give
-- each procedure code one of them. An invoice copies the rates it used, so changing settings later never changes an old invoice.

CREATE TABLE IF NOT EXISTS tax_rates (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'rate' CHECK (kind IN ('rate','zero','exempt')),
  rate_bp INTEGER NOT NULL DEFAULT 0 CHECK (rate_bp BETWEEN 0 AND 10000),
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (clinic_id, name)
);

CREATE TABLE IF NOT EXISTS invoice_tax (                -- one row per tax rate used on an invoice
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  invoice_id INTEGER NOT NULL REFERENCES invoices(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  rate_bp INTEGER NOT NULL,
  net_p INTEGER NOT NULL,
  tax_p INTEGER NOT NULL,
  gross_p INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS invoice_tax_by_invoice ON invoice_tax(invoice_id);

CREATE TABLE IF NOT EXISTS recovery_codes (             -- one-time codes for when a phone is lost. Only hashes are kept.
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  code_hash TEXT NOT NULL,
  used_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS recovery_by_user ON recovery_codes(user_id);

-- Data rights and incidents. A request is someone asking about their data (see it, fix it, erase it). An incident is a loss, leak
-- or wrong disclosure of patient data. Both are records the clinic keeps to show it handled things properly.
CREATE TABLE IF NOT EXISTS data_requests (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER REFERENCES patients(id),
  requester TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('access','correction','erasure','restriction','objection','portability','other')),
  received_on TEXT NOT NULL,
  due_on TEXT NOT NULL,
  identity_checked INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','refused')),
  details TEXT,
  outcome TEXT,
  closed_on TEXT,
  created_by INTEGER REFERENCES users(id),
  handled_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS data_requests_by_clinic ON data_requests(clinic_id, status, due_on);

CREATE TABLE IF NOT EXISTS incidents (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  title TEXT NOT NULL,
  occurred_on TEXT,
  found_at TEXT NOT NULL,                               -- UTC, when the clinic found out. Reporting clocks usually start here.
  what_happened TEXT NOT NULL,
  data_involved TEXT,
  people_affected INTEGER,
  risk TEXT NOT NULL DEFAULT 'low' CHECK (risk IN ('low','medium','high')),
  regulator_told INTEGER NOT NULL DEFAULT 0,
  regulator_on TEXT,
  patients_told INTEGER NOT NULL DEFAULT 0,
  patients_on TEXT,
  actions TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  closed_on TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS incidents_by_clinic ON incidents(clinic_id, status);

-- The official WhatsApp Business API (version 0.11). One row per clinic. The token and the secret are stored encrypted.
CREATE TABLE IF NOT EXISTS wa_account (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  enabled INTEGER NOT NULL DEFAULT 0,
  phone_number_id TEXT UNIQUE,
  access_token TEXT,
  app_secret TEXT,
  api_version TEXT NOT NULL DEFAULT 'v22.0',
  auto_send INTEGER NOT NULL DEFAULT 0,                 -- 1: the scheduled command sends the send list by itself
  hook_key TEXT UNIQUE,                                 -- part of the address Meta calls
  verify_token TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS wa_templates (               -- which template approved at Meta goes with which message, per language
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL,
  lang TEXT NOT NULL,
  template_name TEXT NOT NULL,
  language_code TEXT NOT NULL,
  params TEXT NOT NULL DEFAULT '',                      -- the fields, in the order the template's {{1}}, {{2}} expect them
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (clinic_id, kind, lang)
);

CREATE TABLE IF NOT EXISTS wa_events (                  -- what Meta has told us, so a repeat is ignored, and messages from numbers we do not know
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  event_key TEXT NOT NULL,
  kind TEXT NOT NULL,                                   -- status, message, unmatched
  detail TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, event_key)
);

-- Optional AI help for drafting clinical notes (version 0.13). Off by default. One row per clinic. The key is stored encrypted.
CREATE TABLE IF NOT EXISTS ai_account (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  enabled INTEGER NOT NULL DEFAULT 0,
  api_key TEXT,
  model TEXT NOT NULL DEFAULT 'claude-sonnet-5-5',
  updated_at TEXT
);

-- Version 0.16: diary depth. Each dentist's own hours, time off, blocked time and appointment types.
CREATE TABLE IF NOT EXISTS provider_hours (            -- a dentist's working hours. No rows: the dentist works the clinic's opening hours
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  provider_id INTEGER NOT NULL REFERENCES providers(id),
  weekday INTEGER NOT NULL CHECK (weekday BETWEEN 1 AND 7),   -- ISO weekday, Monday = 1
  start_time TEXT NOT NULL,                             -- HH:MM
  end_time TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_provider_hours ON provider_hours(clinic_id, provider_id, weekday);

CREATE TABLE IF NOT EXISTS provider_time_off (         -- holidays, courses, sick days. A whole day unless times are given
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  provider_id INTEGER NOT NULL REFERENCES providers(id),
  start_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  start_time TEXT,                                      -- empty: from the start of the day
  end_time TEXT,                                        -- empty: to the end of the day
  reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  removed_at TEXT,
  removed_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_time_off ON provider_time_off(clinic_id, provider_id, start_date);

CREATE TABLE IF NOT EXISTS blockouts (                 -- time held in the diary: lunch, meetings, time kept for emergencies
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  provider_id INTEGER REFERENCES providers(id),         -- empty: every dentist
  chair_id INTEGER REFERENCES chairs(id),               -- empty: no particular chair
  kind TEXT NOT NULL,                                   -- see services/scheduling.py BLOCK_KINDS
  label TEXT,
  start_date TEXT NOT NULL,
  end_date TEXT NOT NULL,                               -- the same as start_date for a one-off
  start_time TEXT NOT NULL,
  end_time TEXT NOT NULL,
  repeat TEXT NOT NULL DEFAULT 'once' CHECK (repeat IN ('once','daily','weekly')),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  removed_at TEXT,
  removed_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_blockouts ON blockouts(clinic_id, start_date, end_date);

CREATE TABLE IF NOT EXISTS appointment_types (         -- for example New patient exam, 60 minutes, blue, with these treatments
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  duration_min INTEGER NOT NULL,
  colour TEXT NOT NULL DEFAULT 'blue',
  category TEXT NOT NULL DEFAULT 'Consultation',
  block_kind TEXT,                                      -- held-back time of this kind may be used by this type, for example emergency
  procedure_ids TEXT NOT NULL DEFAULT '',               -- comma-separated procedure_codes ids, planned when booked
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (clinic_id, name)
);

-- Version 0.17: clinical depth. Prescriptions, referrals, vital signs, letters, a contact log and X-ray layouts.
CREATE TABLE IF NOT EXISTS drugs (                       -- the clinic's own list of medicines it prescribes
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,                                    -- generic name, for example Amoxicillin
  strength TEXT NOT NULL DEFAULT '',                     -- for example 500 mg
  form TEXT NOT NULL DEFAULT '',                         -- capsules, tablets, mouthwash
  dose TEXT NOT NULL DEFAULT '',                         -- the label wording, for example 1 capsule three times daily
  days INTEGER,                                          -- usual length of the course
  quantity TEXT NOT NULL DEFAULT '',                     -- how much to supply, for example 15 capsules
  drug_class TEXT NOT NULL DEFAULT 'other',              -- used for allergy checks, see services/prescriptions.py
  controlled INTEGER NOT NULL DEFAULT 0,                 -- 1: a controlled drug with extra legal rules
  warnings TEXT NOT NULL DEFAULT '',
  source TEXT,                                           -- where a starter regimen came from
  active INTEGER NOT NULL DEFAULT 1,
  aware TEXT NOT NULL DEFAULT '' CHECK (aware IN ('','none','access','watch','reserve'))   -- 0.163: WHO AWaRe group, 'none' if not an antibiotic
);

CREATE TABLE IF NOT EXISTS prescriptions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  provider_id INTEGER NOT NULL REFERENCES providers(id),
  appointment_id INTEGER REFERENCES appointments(id),
  issued_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'issued' CHECK (status IN ('issued','cancelled')),
  notes TEXT,
  override_reason TEXT,                                  -- why it was written despite a warning
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  cancelled_by INTEGER REFERENCES users(id),
  cancelled_at TEXT,
  cancel_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_rx_patient ON prescriptions(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS prescription_items (           -- copied from the drug list when written, so later edits never change a prescription
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  prescription_id INTEGER NOT NULL REFERENCES prescriptions(id),
  drug_id INTEGER REFERENCES drugs(id),
  name TEXT NOT NULL,
  strength TEXT NOT NULL DEFAULT '',
  form TEXT NOT NULL DEFAULT '',
  dose TEXT NOT NULL,
  days INTEGER,
  quantity TEXT NOT NULL DEFAULT '',
  controlled INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS referrers (                    -- people and places that send patients to us or that we send patients to
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'dentist',                   -- see services/referrals.py KINDS
  specialty TEXT,
  practice TEXT,
  phone TEXT,
  email TEXT,
  address TEXT,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS referrals_out (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  referrer_id INTEGER NOT NULL REFERENCES referrers(id),
  provider_id INTEGER REFERENCES providers(id),           -- our dentist who is referring
  urgency TEXT NOT NULL DEFAULT 'routine' CHECK (urgency IN ('routine','soon','urgent')),
  reason TEXT NOT NULL,
  teeth TEXT,
  history TEXT,                                           -- relevant history and findings for the letter
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','sent','booked','seen','report','closed','cancelled')),
  sent_on TEXT,
  report_note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_refout_clinic ON referrals_out(clinic_id, status);

CREATE TABLE IF NOT EXISTS vitals (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  appointment_id INTEGER REFERENCES appointments(id),
  taken_at TEXT NOT NULL,
  bp_systolic INTEGER,
  bp_diastolic INTEGER,
  pulse INTEGER,
  temperature_c REAL,
  spo2 INTEGER,
  glucose_mmol REAL,
  note TEXT,
  recorded_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  resp_rate INTEGER,                                               -- 0.92: breaths a minute
  on_oxygen INTEGER CHECK (on_oxygen IN (0, 1)),                   -- 0.92: 1 when on supplemental oxygen
  consciousness TEXT CHECK (consciousness IN ('A','C','V','P','U')),   -- 0.92: ACVPU
  news2 INTEGER CHECK (news2 >= 0),                                -- 0.92: only when all seven readings were taken
  news2_red INTEGER CHECK (news2_red IN (0, 1))                    -- 0.92: 1 when one reading scored 3
);
CREATE INDEX IF NOT EXISTS idx_vitals_patient ON vitals(clinic_id, patient_id, taken_at);

CREATE TABLE IF NOT EXISTS letter_templates (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  body TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE (clinic_id, name)
);

CREATE TABLE IF NOT EXISTS letters (                      -- every letter printed for a patient, with the words as printed
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  template_id INTEGER REFERENCES letter_templates(id),
  title TEXT NOT NULL,
  addressee TEXT,
  body TEXT NOT NULL,
  provider_id INTEGER REFERENCES providers(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_letters_patient ON letters(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS contact_log (                  -- calls, visits to the desk, letters and emails that happen outside the system
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  kind TEXT NOT NULL,                                     -- see services/contactlog.py KINDS
  summary TEXT NOT NULL,
  outcome TEXT,
  follow_up_on TEXT,
  follow_up_done INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_contact_patient ON contact_log(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS image_mounts (                 -- X-rays arranged in a standard layout, for example a full mouth series
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  layout TEXT NOT NULL,
  title TEXT,
  taken_on TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS image_mount_slots (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  mount_id INTEGER NOT NULL REFERENCES image_mounts(id),
  slot INTEGER NOT NULL,
  file_id INTEGER NOT NULL REFERENCES patient_files(id),
  UNIQUE (mount_id, slot)
);

-- Version 0.18: insurance depth. Cover by category, waiting periods, how-often limits, a second insurer, and one payment from a
-- payer split across many claims.
CREATE TABLE IF NOT EXISTS cover_benefits (              -- what share the payer pays for one category of treatment. No row: the cover's own share
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  cover_id INTEGER NOT NULL REFERENCES patient_cover(id),
  category TEXT NOT NULL,                                -- a procedure category, for example Preventive or Prosthetics
  pct INTEGER NOT NULL CHECK (pct BETWEEN 0 AND 100),
  waiting_months INTEGER NOT NULL DEFAULT 0 CHECK (waiting_months BETWEEN 0 AND 60),
  UNIQUE (cover_id, category)
);

CREATE TABLE IF NOT EXISTS cover_limits (                -- how often the payer pays for one treatment, for example 2 scale and polish in 12 months
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  cover_id INTEGER NOT NULL REFERENCES patient_cover(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  times INTEGER NOT NULL CHECK (times BETWEEN 1 AND 50),
  months INTEGER NOT NULL CHECK (months BETWEEN 1 AND 120),
  UNIQUE (cover_id, code_id)
);

CREATE TABLE IF NOT EXISTS payer_payments (              -- one payment from a payer, for example a bank transfer, that pays several claims
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  payer_id INTEGER NOT NULL REFERENCES payers(id),
  received_on TEXT NOT NULL,
  amount_p INTEGER NOT NULL CHECK (amount_p >= 0),
  reference TEXT NOT NULL,
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Version 0.19: running the practice. Staff tasks, the time clock, end-of-day cash-up.
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  title TEXT NOT NULL,
  detail TEXT,
  patient_id INTEGER REFERENCES patients(id),
  assigned_to INTEGER REFERENCES users(id),
  due_on TEXT,
  priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal','high','urgent')),
  repeat TEXT NOT NULL DEFAULT 'none' CHECK (repeat IN ('none','daily','weekly','monthly')),
  repeat_of INTEGER REFERENCES tasks(id),               -- the first task in a repeating series
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','cancelled')),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  closed_by INTEGER REFERENCES users(id),
  closed_at TEXT,
  close_note TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_open ON tasks(clinic_id, status, assigned_to);

CREATE TABLE IF NOT EXISTS time_entries (                -- one shift: clocked in, clocked out, minutes of break
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  clock_in TEXT NOT NULL,                                -- clinic time, YYYY-MM-DD HH:MM
  clock_out TEXT,
  break_minutes INTEGER NOT NULL DEFAULT 0,
  edited_by INTEGER REFERENCES users(id),               -- a manager who corrected it, with the reason
  edited_at TEXT,
  edit_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_time_user ON time_entries(clinic_id, user_id, clock_in);

CREATE TABLE IF NOT EXISTS day_closes (                  -- an end-of-day cash-up. A reopened day keeps its earlier close
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  day TEXT NOT NULL,
  lines TEXT NOT NULL,                                   -- JSON: {method: {expected, counted, difference}} in minor units
  note TEXT,
  status TEXT NOT NULL DEFAULT 'closed' CHECK (status IN ('closed','reopened')),
  closed_by INTEGER REFERENCES users(id),
  closed_at TEXT NOT NULL,
  reopened_by INTEGER REFERENCES users(id),
  reopened_at TEXT,
  reopen_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_day_closes ON day_closes(clinic_id, day);

-- Version 0.20: online payments through the clinic's own account with a payment company (Paystack or Stripe).
CREATE TABLE IF NOT EXISTS pay_accounts (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  provider TEXT NOT NULL DEFAULT 'paystack',
  secret_key TEXT,                                       -- encrypted. Never shown again
  key_hint TEXT,                                         -- the first and last few characters, so staff can tell which key is saved
  webhook_secret TEXT,                                   -- encrypted. Stripe's signing secret
  enabled INTEGER NOT NULL DEFAULT 0,
  hook_key TEXT NOT NULL UNIQUE,                         -- the secret part of the address the company calls
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS pay_links (                   -- a link a patient opens to pay
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  ref TEXT NOT NULL UNIQUE,                              -- our reference, sent to the company. Also the secret part of the link
  provider TEXT NOT NULL,
  amount_p INTEGER NOT NULL CHECK (amount_p > 0),
  currency TEXT NOT NULL,
  description TEXT,
  purpose TEXT NOT NULL DEFAULT 'treatment',
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','paid','cancelled','expired','failed')),
  checkout_url TEXT,
  provider_ref TEXT,
  channel TEXT,                                          -- card or mobile_money, as the company reports it
  error TEXT,
  payment_id INTEGER REFERENCES payments(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  expires_at TEXT NOT NULL,
  paid_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_pay_links ON pay_links(clinic_id, patient_id, status);

-- Version 0.21: phone calls through the clinic's own Twilio account.
CREATE TABLE IF NOT EXISTS voice_accounts (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  account_sid TEXT,
  auth_token TEXT,                                       -- encrypted. Never shown again
  twilio_number TEXT,
  desk_number TEXT,
  missed_task_to INTEGER REFERENCES users(id),
  enabled INTEGER NOT NULL DEFAULT 0,
  hook_key TEXT NOT NULL UNIQUE,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS calls (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  call_sid TEXT NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('in','out')),
  from_number TEXT,
  to_number TEXT,
  patient_id INTEGER REFERENCES patients(id),
  user_id INTEGER REFERENCES users(id),
  status TEXT NOT NULL,
  ref TEXT,
  duration_s INTEGER,
  task_id INTEGER REFERENCES tasks(id),
  started_at TEXT NOT NULL,
  ended_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_calls_sid ON calls(call_sid);
CREATE INDEX IF NOT EXISTS idx_calls ON calls(clinic_id, id);
CREATE INDEX IF NOT EXISTS idx_calls_patient ON calls(clinic_id, patient_id);

-- Version 0.22: sterilisation and instrument tracking.
CREATE TABLE IF NOT EXISTS steri_settings (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  require_daily INTEGER NOT NULL DEFAULT 1,              -- no cycle until today's tests have passed
  shelf_days INTEGER NOT NULL DEFAULT 90                 -- how long a wrapped pack may be stored. The clinic sets it from its own guidance
);

CREATE TABLE IF NOT EXISTS sterilisers (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  serial TEXT,
  validated_on TEXT,                                     -- last yearly validation
  status TEXT NOT NULL DEFAULT 'in' CHECK (status IN ('in','out')),
  out_since TEXT,
  out_test TEXT,                                         -- the kind of test that failed
  out_reason TEXT,
  spore_fails INTEGER NOT NULL DEFAULT 0,                -- failed spore tests in a row
  passes_since INTEGER NOT NULL DEFAULT 0,               -- passes of the failed test since it went out of service
  retired INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS steri_cycles (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  steriliser_id INTEGER NOT NULL REFERENCES sterilisers(id),
  cycle_no INTEGER NOT NULL,
  machine_cycle_no TEXT,                                 -- the number the machine prints, if it has one
  program TEXT,
  temp_tenths INTEGER,                                   -- 1345 = 134.5 °C
  pressure_kpa INTEGER,
  hold_seconds INTEGER,
  mechanical_ok INTEGER NOT NULL DEFAULT 0,              -- the machine reached its time, temperature and pressure
  indicator_ok INTEGER NOT NULL DEFAULT 0,               -- the chemical indicator changed as it should
  implants INTEGER NOT NULL DEFAULT 0,
  result TEXT NOT NULL CHECK (result IN ('pass','fail','held')),
  notes TEXT,
  started_at TEXT NOT NULL,
  done_by INTEGER REFERENCES users(id),
  UNIQUE (steriliser_id, cycle_no)
);
CREATE INDEX IF NOT EXISTS idx_steri_cycles ON steri_cycles(clinic_id, steriliser_id, started_at);

CREATE TABLE IF NOT EXISTS steri_tests (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  steriliser_id INTEGER NOT NULL REFERENCES sterilisers(id),
  kind TEXT NOT NULL,
  result TEXT NOT NULL CHECK (result IN ('pass','fail','pending')),
  lot TEXT,
  notes TEXT,
  cycle_id INTEGER REFERENCES steri_cycles(id),
  done_at TEXT NOT NULL,
  done_by INTEGER REFERENCES users(id),
  read_at TEXT,
  read_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_steri_tests ON steri_tests(steriliser_id, kind, done_at);

CREATE TABLE IF NOT EXISTS steri_recalls (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  steriliser_id INTEGER NOT NULL REFERENCES sterilisers(id),
  test_id INTEGER NOT NULL REFERENCES steri_tests(id),
  since TEXT,                                            -- the last passing spore test before the failure. Empty: all packs
  opened_at TEXT NOT NULL,
  opened_by INTEGER REFERENCES users(id),
  closed_at TEXT,
  closed_by INTEGER REFERENCES users(id),
  note TEXT
);

CREATE TABLE IF NOT EXISTS steri_packs (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code TEXT NOT NULL,
  cycle_id INTEGER NOT NULL REFERENCES steri_cycles(id),
  contents TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('stored','held','used','recalled','failed','reprocessed')),
  packed_by INTEGER REFERENCES users(id),
  packed_at TEXT NOT NULL,
  expires_on TEXT NOT NULL,
  used_on INTEGER REFERENCES patients(id),
  used_appointment INTEGER REFERENCES appointments(id),
  used_at TEXT,
  used_by INTEGER REFERENCES users(id),
  recall_id INTEGER REFERENCES steri_recalls(id),
  back_reason TEXT,
  back_at TEXT,
  UNIQUE (clinic_id, code)
);
CREATE INDEX IF NOT EXISTS idx_steri_packs ON steri_packs(clinic_id, status, expires_on);
CREATE INDEX IF NOT EXISTS idx_steri_packs_patient ON steri_packs(clinic_id, used_on);

CREATE TABLE IF NOT EXISTS steri_service_log (           -- each time a steriliser goes back into service, and why
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  steriliser_id INTEGER NOT NULL REFERENCES sterilisers(id),
  note TEXT NOT NULL,
  by_user INTEGER REFERENCES users(id),
  at TEXT NOT NULL
);

-- Version 0.23: US electronic claims (X12 5010).
CREATE TABLE IF NOT EXISTS edi_settings (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  submitter_id TEXT,                                     -- the ID the clearinghouse gave the clinic
  submitter_name TEXT,
  contact_name TEXT,
  contact_phone TEXT,
  receiver_id TEXT,                                      -- the clearinghouse's own ID
  receiver_name TEXT,
  billing_npi TEXT,
  tax_id TEXT,                                           -- EIN, 9 digits
  taxonomy TEXT,
  billing_address TEXT,
  billing_city TEXT,
  billing_state TEXT,
  billing_zip TEXT,                                      -- ZIP+4, 9 digits
  usage TEXT NOT NULL DEFAULT 'T' CHECK (usage IN ('T','P')),   -- T: test files, P: live
  next_control INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS edi_files (                   -- every claim file made and every remittance, answer or receipt read
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL,                                    -- 837D, 270, 835, 271, 999
  direction TEXT NOT NULL CHECK (direction IN ('out','in')),
  control_no INTEGER,
  body TEXT NOT NULL,
  claim_ids TEXT NOT NULL DEFAULT '[]',
  cover_id INTEGER REFERENCES patient_cover(id),
  status TEXT NOT NULL DEFAULT 'made',                   -- made, accepted, rejected, posted
  summary TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_edi_files ON edi_files(clinic_id, id);

-- Version 0.24: NHS dentistry in England.
CREATE TABLE IF NOT EXISTS nhs_settings (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  enabled INTEGER NOT NULL DEFAULT 0,
  contract_no TEXT,
  charges TEXT,                                          -- JSON: band charges in pence, the date they apply from, and the source
  udas TEXT                                              -- JSON: UDAs per kind of course, when the clinic changes them
);

CREATE TABLE IF NOT EXISTS nhs_years (                   -- the contract for one NHS year (1 April to 31 March)
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  year INTEGER NOT NULL,
  udas INTEGER NOT NULL,
  uda_value_p INTEGER NOT NULL,
  PRIMARY KEY (clinic_id, year)
);

CREATE TABLE IF NOT EXISTS nhs_courses (                 -- one NHS course of treatment, and its FP17
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  provider_id INTEGER NOT NULL REFERENCES providers(id),
  opened_on TEXT NOT NULL,
  closed_on TEXT,
  course_type TEXT,
  exemption TEXT NOT NULL DEFAULT 'none',
  evidence TEXT NOT NULL DEFAULT 'na',
  hc3_amount_p INTEGER,
  charge_p INTEGER,
  charge_proc_id INTEGER REFERENCES procedures(id),      -- the account line for the patient's charge
  uda REAL,
  declaration_on TEXT,                                   -- the patient signed the NHS declaration
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed','submitted','accepted','rejected','withdrawn')),
  fp17_due TEXT,
  fp17_ref TEXT,
  fp17_sent_on TEXT,
  outcome_note TEXT,
  notes TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_nhs_courses ON nhs_courses(clinic_id, status, fp17_due);
CREATE INDEX IF NOT EXISTS idx_nhs_courses_patient ON nhs_courses(clinic_id, patient_id);

-- Version 0.25: the imaging bridge.
CREATE TABLE IF NOT EXISTS imaging_stations (            -- a computer with an X-ray sensor and the imaging agent on it
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  last_seen TEXT,                                        -- UTC. When the agent last asked for work
  PRIMARY KEY (clinic_id, name)
);

CREATE TABLE IF NOT EXISTS imaging_requests (            -- "the next X-rays on this computer are for this patient"
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  station TEXT NOT NULL,
  requested_by INTEGER REFERENCES users(id),
  requested_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  done_at TEXT,
  files INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_imaging_requests ON imaging_requests(clinic_id, station, done_at);

-- Version 0.26: orthodontics.
CREATE TABLE IF NOT EXISTS ortho_cases (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  provider_id INTEGER NOT NULL REFERENCES providers(id),
  appliance TEXT NOT NULL,
  arches TEXT NOT NULL DEFAULT 'both',
  molar_class TEXT,
  overjet_tenths INTEGER,                                -- 45 = 4.5 mm
  overbite_tenths INTEGER,
  crowding TEXT,
  est_months INTEGER NOT NULL,
  notes TEXT,
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','active','retention','finished','stopped')),
  started_on TEXT,
  debonded_on TEXT,
  retention TEXT,
  closed_on TEXT,
  close_reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ortho_cases ON ortho_cases(clinic_id, patient_id, status);

CREATE TABLE IF NOT EXISTS ortho_visits (                -- one line of the ortho chart
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES ortho_cases(id),
  visit_on TEXT NOT NULL,
  appointment_id INTEGER REFERENCES appointments(id),
  upper_wire TEXT,
  lower_wire TEXT,
  elastics TEXT,
  aligner_no TEXT,
  repairs TEXT,
  notes TEXT,
  next_weeks INTEGER,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ortho_visits ON ortho_visits(case_id, visit_on);

CREATE TABLE IF NOT EXISTS ortho_contracts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES ortho_cases(id),
  total_p INTEGER NOT NULL,
  deposit_p INTEGER NOT NULL DEFAULT 0,
  months INTEGER NOT NULL,
  monthly_p INTEGER NOT NULL,
  first_due TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','finished','cancelled','replaced')),
  stop_reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS ortho_charges (               -- the contract's schedule. A posted amount points at its line on the account
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  contract_id INTEGER NOT NULL REFERENCES ortho_contracts(id),
  kind TEXT NOT NULL CHECK (kind IN ('deposit','monthly')),
  due_on TEXT NOT NULL,
  amount_p INTEGER NOT NULL,
  procedure_id INTEGER REFERENCES procedures(id),
  posted_on TEXT,
  cancelled INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ortho_charges ON ortho_charges(clinic_id, due_on, procedure_id);

-- Version 0.27: statement runs and late fees.
CREATE TABLE IF NOT EXISTS statement_settings (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  late_on INTEGER NOT NULL DEFAULT 0,
  late_kind TEXT NOT NULL DEFAULT 'fixed' CHECK (late_kind IN ('fixed','percent')),
  late_value INTEGER NOT NULL DEFAULT 0,                 -- minor units, or basis points for a percentage (150 = 1.5%)
  late_after_days INTEGER NOT NULL DEFAULT 60,
  late_min_p INTEGER NOT NULL DEFAULT 0,
  late_gap_days INTEGER NOT NULL DEFAULT 30,
  late_cap_p INTEGER
);

CREATE TABLE IF NOT EXISTS statement_runs (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  made_on TEXT NOT NULL,
  min_balance_p INTEGER NOT NULL,
  older_than_days INTEGER NOT NULL DEFAULT 0,
  fees_added INTEGER NOT NULL DEFAULT 0,
  made_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS statement_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  run_id INTEGER NOT NULL REFERENCES statement_runs(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  balance_p INTEGER NOT NULL,
  fee_p INTEGER NOT NULL DEFAULT 0,
  fee_proc_id INTEGER REFERENCES procedures(id),
  sent_at TEXT,
  sent_by INTEGER REFERENCES users(id),
  sent_how TEXT
);
CREATE INDEX IF NOT EXISTS idx_statement_items ON statement_items(clinic_id, patient_id);

-- Version 0.28: saved reports from the report builder.
CREATE TABLE IF NOT EXISTS saved_reports (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  spec TEXT NOT NULL,                                    -- JSON: data set, columns, filters, grouping. Never SQL
  shared INTEGER NOT NULL DEFAULT 1,
  archived INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT
);

-- Version 0.29: messages between staff, and the equipment register.
CREATE TABLE IF NOT EXISTS staff_messages (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  from_user INTEGER NOT NULL REFERENCES users(id),
  to_user INTEGER REFERENCES users(id),                  -- empty: to everyone
  patient_id INTEGER REFERENCES patients(id),
  body TEXT NOT NULL,
  reply_to INTEGER REFERENCES staff_messages(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_staff_messages ON staff_messages(clinic_id, to_user, id);

CREATE TABLE IF NOT EXISTS staff_message_reads (
  message_id INTEGER NOT NULL REFERENCES staff_messages(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  read_at TEXT NOT NULL,
  PRIMARY KEY (message_id, user_id)
);

CREATE TABLE IF NOT EXISTS equipment (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  maker TEXT,
  model TEXT,
  serial TEXT,
  location TEXT,
  bought_on TEXT,
  warranty_until TEXT,
  service_months INTEGER,
  last_service_on TEXT,
  supplier TEXT,
  notes TEXT,
  fault_open INTEGER NOT NULL DEFAULT 0,
  retired INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS equipment_events (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  equipment_id INTEGER NOT NULL REFERENCES equipment(id),
  kind TEXT NOT NULL,
  done_on TEXT NOT NULL,
  done_by TEXT,
  cost_p INTEGER,
  notes TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Version 0.30: permission groups that narrow what a role allows.
CREATE TABLE IF NOT EXISTS perm_groups (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  areas TEXT NOT NULL,                                   -- JSON list of the areas people in the group may use
  UNIQUE (clinic_id, name)
);

-- Version 0.31: email through the clinic's own mail account.
CREATE TABLE IF NOT EXISTS mail_accounts (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  host TEXT,
  port INTEGER NOT NULL DEFAULT 587,
  security TEXT NOT NULL DEFAULT 'starttls' CHECK (security IN ('starttls','ssl','none')),
  username TEXT,
  password TEXT,                                         -- encrypted. Never shown again
  from_addr TEXT,
  from_name TEXT,
  reply_to TEXT,
  enabled INTEGER NOT NULL DEFAULT 0,
  auto_send INTEGER NOT NULL DEFAULT 0                   -- 1: the scheduled job emails the send list for patients who prefer email
);

-- Version 0.32: saved cards (a token from the payment company, never the card) and every charge tried on them.
CREATE TABLE IF NOT EXISTS saved_cards (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  provider TEXT NOT NULL,
  token TEXT NOT NULL,                                   -- encrypted: Paystack authorization code, or Stripe customer|payment method
  brand TEXT,
  last4 TEXT,
  exp_month INTEGER,
  exp_year INTEGER,
  email TEXT,                                            -- Paystack charges need the email the card was saved with
  auto_ok INTEGER NOT NULL DEFAULT 0,
  consent_text TEXT NOT NULL,
  consent_at TEXT,
  link_id INTEGER REFERENCES pay_links(id),
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','removed')),
  removed_at TEXT,
  removed_reason TEXT,
  last_used_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_saved_cards ON saved_cards(clinic_id, patient_id, status);

CREATE TABLE IF NOT EXISTS card_charges (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  card_id INTEGER NOT NULL REFERENCES saved_cards(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  ref TEXT NOT NULL UNIQUE,
  amount_p INTEGER NOT NULL,
  currency TEXT NOT NULL,
  purpose TEXT NOT NULL DEFAULT 'treatment',
  what TEXT,
  status TEXT NOT NULL CHECK (status IN ('trying','paid','failed')),
  error TEXT,
  provider_ref TEXT,
  payment_id INTEGER REFERENCES payments(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Version 0.33: SMS through the clinic's own SMS account.
CREATE TABLE IF NOT EXISTS sms_accounts (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  provider TEXT NOT NULL DEFAULT 'hubtel',
  sender TEXT,                                           -- the sender name (up to 11 characters), number or short code
  api_user TEXT,                                         -- Hubtel client ID, Africa's Talking user name, or Twilio Account SID
  api_secret TEXT,                                       -- encrypted. Never shown again
  sandbox INTEGER NOT NULL DEFAULT 0,                    -- Africa's Talking test system
  enabled INTEGER NOT NULL DEFAULT 0,
  auto_send INTEGER NOT NULL DEFAULT 0
);

-- Version 0.34: the form builder.
CREATE TABLE IF NOT EXISTS custom_forms (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  title TEXT NOT NULL,
  intro TEXT,
  fields TEXT NOT NULL,                                  -- JSON: the questions
  version INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS form_responses (              -- one form sent to one patient, and their answers
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  form_id INTEGER NOT NULL REFERENCES custom_forms(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  version INTEGER NOT NULL,
  fields TEXT NOT NULL,                                  -- the questions exactly as the patient saw them
  answers TEXT,
  token_hash TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'sent' CHECK (status IN ('sent','submitted','filed','expired','cancelled')),
  expires_at TEXT NOT NULL,                              -- UTC
  sent_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  submitted_at TEXT,
  reviewed_by INTEGER REFERENCES users(id),
  reviewed_at TEXT,
  review_note TEXT
);
CREATE INDEX IF NOT EXISTS idx_form_responses ON form_responses(clinic_id, patient_id, status);

-- 0.35: the implant and materials register, and makers' recalls
CREATE TABLE IF NOT EXISTS implant_items (               -- one traceable item put in a patient: an implant, abutment, graft, membrane ...
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  tooth INTEGER,                                         -- FDI number; empty for an item not tied to one tooth
  kind TEXT NOT NULL CHECK (kind IN ('implant','abutment','crown','bone_graft','membrane','screw','other')),
  maker TEXT NOT NULL,
  product TEXT,
  ref_code TEXT,                                         -- the maker's catalogue or reference code
  lot TEXT NOT NULL,                                     -- the lot or batch number on the label
  size TEXT,
  expires_on TEXT,
  placed_on TEXT NOT NULL,
  provider_id INTEGER REFERENCES providers(id),
  notes TEXT,
  removed_on TEXT,
  removed_reason TEXT,
  removed_note TEXT,
  removed_by INTEGER REFERENCES users(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_implant_items_patient ON implant_items(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_implant_items_lot ON implant_items(clinic_id, lot);

CREATE TABLE IF NOT EXISTS material_recalls (            -- a maker's or regulator's recall the clinic is working through
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  maker TEXT,
  product TEXT,
  lot TEXT,
  reason TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  closed_at TEXT,
  closed_by INTEGER REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS material_recall_patients (    -- each patient found when the recall was opened, and whether they were told
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  recall_id INTEGER NOT NULL REFERENCES material_recalls(id),
  item_id INTEGER NOT NULL REFERENCES implant_items(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  contacted_at TEXT,
  contacted_by INTEGER REFERENCES users(id),
  note TEXT
);

-- 0.36: paying dentists and hygienists their share
CREATE TABLE IF NOT EXISTS provider_pay_terms (          -- how one provider is paid, from a date; a change adds a row
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  provider_id INTEGER NOT NULL REFERENCES providers(id),
  basis TEXT NOT NULL CHECK (basis IN ('gross_production','net_production','collections')),
  percent_bp INTEGER NOT NULL DEFAULT 0,                 -- 4500 is 45.00 per cent
  lab_bp INTEGER NOT NULL DEFAULT 0,                     -- the share of lab bills the provider bears
  daily_p INTEGER NOT NULL DEFAULT 0,                    -- a fixed amount per day worked, in minor units
  effective_from TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS pay_runs (                    -- one provider's pay for one period, with the figures as worked out
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  provider_id INTEGER NOT NULL REFERENCES providers(id),
  period_from TEXT NOT NULL,
  period_to TEXT NOT NULL,
  basis TEXT NOT NULL,
  percent_bp INTEGER NOT NULL,
  lab_bp INTEGER NOT NULL,
  base_p INTEGER NOT NULL,
  share_p INTEGER NOT NULL,
  lab_fees_p INTEGER NOT NULL,
  lab_deduction_p INTEGER NOT NULL,
  daily_p INTEGER NOT NULL,
  extras TEXT NOT NULL DEFAULT '[]',                     -- JSON: lines added by hand
  total_p INTEGER NOT NULL,
  figures TEXT NOT NULL,                                 -- JSON: every figure the pay was worked out from
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','paid','cancelled')),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  approved_by INTEGER REFERENCES users(id),
  approved_at TEXT,
  paid_on TEXT,
  paid_ref TEXT,
  paid_by INTEGER REFERENCES users(id),
  cancel_reason TEXT
);

-- 0.37: complaints and patient safety incidents
CREATE TABLE IF NOT EXISTS complaints (                  -- kept apart from the clinical record
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER REFERENCES patients(id),            -- empty when the person is not a patient
  complainant TEXT,                                      -- who complained, if not the patient (a parent, for example)
  contact TEXT,
  channel TEXT NOT NULL,
  category TEXT NOT NULL,
  about_staff TEXT,
  summary TEXT NOT NULL,
  wanted TEXT,                                           -- what the person would like to happen
  received_on TEXT NOT NULL,
  ack_due TEXT NOT NULL,                                 -- three working days after it came in
  acknowledged_on TEXT,
  response_due TEXT,                                     -- agreed with the person
  responded_on TEXT,
  outcome TEXT,
  learning TEXT,
  escalated_to TEXT,                                     -- an ombudsman or council, if the person took it further
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','acknowledged','responded','closed')),
  owner_id INTEGER REFERENCES users(id),
  closed_on TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS complaint_steps (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  complaint_id INTEGER NOT NULL REFERENCES complaints(id),
  what TEXT NOT NULL,
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS safety_incidents (            -- anything that went wrong or nearly did
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER REFERENCES patients(id),
  kind TEXT NOT NULL,
  harm TEXT NOT NULL,
  occurred_on TEXT NOT NULL,
  place TEXT,
  people TEXT,                                           -- staff or others involved, as written
  what_happened TEXT NOT NULL,
  immediate_action TEXT,
  cause TEXT,
  actions TEXT,
  reported_to TEXT,
  report_ref TEXT,
  candour_told_on TEXT,
  candour_told_by TEXT,
  candour_apology INTEGER NOT NULL DEFAULT 0,
  candour_written_on TEXT,
  candour_note TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','reviewed','closed')),
  reviewed_by INTEGER REFERENCES users(id),
  reviewed_at TEXT,
  closed_at TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.38: staff registration, indemnity and CPD
CREATE TABLE IF NOT EXISTS staff_registrations (         -- each save adds a row; the newest is the one in force
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  body TEXT,
  reg_number TEXT,
  title TEXT NOT NULL,
  reg_expires_on TEXT,
  indemnity_by TEXT,
  indemnity_ref TEXT,
  indemnity_expires_on TEXT,
  scheme TEXT NOT NULL CHECK (scheme IN ('gdc','yearly','none')),
  cycle_start TEXT,
  yearly_target_tenths INTEGER,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS cpd_records (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  done_on TEXT NOT NULL,
  title TEXT NOT NULL,
  provider TEXT,
  hours_tenths INTEGER NOT NULL CHECK (hours_tenths > 0),
  verifiable INTEGER NOT NULL DEFAULT 0,
  outcomes TEXT,                                         -- GDC development outcomes, for example 'AC'
  certificate_ref TEXT,
  notes TEXT,
  struck INTEGER NOT NULL DEFAULT 0,
  struck_reason TEXT,
  struck_by INTEGER REFERENCES users(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.39: fee schedules (price lists other than the standard one)
CREATE TABLE IF NOT EXISTS fee_schedules (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  discount_bp INTEGER NOT NULL DEFAULT 0,                -- off the standard price where the schedule names no price; 1000 is 10 per cent
  notes TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS fee_schedule_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  schedule_id INTEGER NOT NULL REFERENCES fee_schedules(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  fee_p INTEGER NOT NULL CHECK (fee_p >= 0),
  UNIQUE (schedule_id, code_id)
);

-- 0.40: merging duplicate patient records
CREATE TABLE IF NOT EXISTS patient_merges (              -- one duplicate merged into the record kept, and exactly what moved
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  keep_id INTEGER NOT NULL REFERENCES patients(id),
  dup_id INTEGER NOT NULL REFERENCES patients(id),
  moved TEXT NOT NULL,                                   -- JSON: table and number of rows
  left_behind TEXT NOT NULL,                             -- JSON: what stayed on the old record, for a person to look at
  filled TEXT NOT NULL,                                  -- JSON: details copied to the kept record because it had none
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS patient_not_duplicates (      -- two records that look alike but are different people
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  a_id INTEGER NOT NULL REFERENCES patients(id),
  b_id INTEGER NOT NULL REFERENCES patients(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.41: patients not seen for a while
CREATE TABLE IF NOT EXISTS reactivation_holds (          -- a patient left off the list until a date, and why
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  reason TEXT NOT NULL,
  note TEXT,
  until_on TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.42: refunds of credit a patient holds
CREATE TABLE IF NOT EXISTS refunds (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  refund_no INTEGER NOT NULL,
  amount_p INTEGER NOT NULL CHECK (amount_p > 0),
  method TEXT NOT NULL CHECK (method IN ('cash','mobile_money','card','bank_transfer')),
  reason TEXT NOT NULL,
  reference TEXT,
  note TEXT,
  refunded_on TEXT NOT NULL,
  voided INTEGER NOT NULL DEFAULT 0,
  void_reason TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, refund_no)
);

-- 0.43: the date the books are closed up to; each change adds a row
CREATE TABLE IF NOT EXISTS period_locks (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  locked_to TEXT,                                        -- empty: nothing is closed
  reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.44: aftercare sheets, approved by a dentist, printed for patients
CREATE TABLE IF NOT EXISTS aftercare_sheets (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  title_fr TEXT,
  body_fr TEXT,
  codes TEXT NOT NULL DEFAULT '[]',                      -- JSON: the treatments on the clinic's list this sheet goes with
  source TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  approved_by INTEGER REFERENCES users(id),              -- cleared whenever the wording changes
  approved_at TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS aftercare_given (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  sheet_id INTEGER NOT NULL REFERENCES aftercare_sheets(id),
  given_by INTEGER REFERENCES users(id),
  given_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.45: treatment kits, the stock each treatment uses
CREATE TABLE IF NOT EXISTS kit_lines (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  qty INTEGER NOT NULL CHECK (qty > 0),
  UNIQUE (code_id, item_id)
);

CREATE TABLE IF NOT EXISTS kit_uses (                    -- what one finished treatment took off the shelf
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  procedure_id INTEGER NOT NULL REFERENCES procedures(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  wanted INTEGER NOT NULL,
  taken INTEGER NOT NULL,
  cost_p INTEGER NOT NULL DEFAULT 0,
  move_id INTEGER REFERENCES stock_moves(id),
  returned INTEGER NOT NULL DEFAULT 0,                   -- 1: the treatment was voided and the stock put back
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.46: auto codes, a treatment picked by type with the code chosen from the tooth and surfaces
CREATE TABLE IF NOT EXISTS autocode_groups (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS autocode_rules (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  group_id INTEGER NOT NULL REFERENCES autocode_groups(id),
  surfaces INTEGER NOT NULL DEFAULT 0,                   -- 0: any number of surfaces
  region TEXT NOT NULL DEFAULT 'any' CHECK (region IN ('any','front','back')),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  UNIQUE (group_id, surfaces, region)
);

-- 0.47: days the clinic is closed (public holidays and its own closures)
CREATE TABLE IF NOT EXISTS closed_days (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  day TEXT NOT NULL,
  name TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  removed_at TEXT,
  removed_by INTEGER REFERENCES users(id)
);

-- 0.48: moving records in from another system
CREATE TABLE IF NOT EXISTS migration_runs (              -- one upload; the file itself is deleted once the import is done or cancelled
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  file_name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'preview' CHECK (status IN ('preview','done','cancelled')),
  overrides TEXT NOT NULL DEFAULT '{}',                  -- JSON: what kind each file is, and columns matched by hand
  notation TEXT NOT NULL DEFAULT 'universal',            -- how the old system numbers teeth
  summary TEXT,                                          -- JSON: the counts, once done
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  finished_at TEXT,
  file_sha256 TEXT,                                      -- 0.91: the SHA-256 of the file as uploaded, checked again before each run
  file_bytes INTEGER                                     -- 0.91: its size
);

CREATE TABLE IF NOT EXISTS migration_links (             -- a record's number in the old system, and what it became here
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL,
  source_id TEXT NOT NULL,
  new_id INTEGER NOT NULL,
  UNIQUE (clinic_id, kind, source_id)
);

-- 0.50: the copy kept off site, and whether the internet is there (for the whole server, not one clinic)
CREATE TABLE IF NOT EXISTS offsite_log (
  id INTEGER PRIMARY KEY,
  ok INTEGER NOT NULL,
  detail TEXT,
  size_bytes INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS net_status (
  id INTEGER PRIMARY KEY,                                -- always 1
  ok INTEGER NOT NULL,
  checked_at TEXT NOT NULL,                              -- UTC
  failing_since TEXT
);

-- 0.52: diagnoses on claims, what a payer covers, and monthly claim batches
CREATE TABLE IF NOT EXISTS clinic_diagnoses (            -- codes a clinic adds to the starter ICD-10 list
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code TEXT NOT NULL,
  title TEXT NOT NULL,
  UNIQUE (clinic_id, code)
);

CREATE TABLE IF NOT EXISTS payer_covered (               -- the treatments a payer pays for; none listed means the payer's usual rules
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  payer_id INTEGER NOT NULL REFERENCES payers(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  UNIQUE (payer_id, code_id)
);

CREATE TABLE IF NOT EXISTS claim_batches (               -- one payer's claims for one month, sent together
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  payer_id INTEGER NOT NULL REFERENCES payers(id),
  month TEXT NOT NULL,                                   -- YYYY-MM
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','sent')),
  sent_on TEXT,
  payer_ref TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.53: running the service for many clinics: operators, their log, and support access a clinic grants
CREATE TABLE IF NOT EXISTS operators (                   -- the people who run the service; not clinic staff
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS operator_log (
  id INTEGER PRIMARY KEY,
  operator_id INTEGER REFERENCES operators(id),
  clinic_id INTEGER REFERENCES clinics(id),
  action TEXT NOT NULL,
  detail TEXT,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS support_grants (              -- a clinic letting support look, for a few hours
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  granted_by INTEGER REFERENCES users(id),
  until_at TEXT NOT NULL,                                -- UTC
  why TEXT,
  ended_at TEXT,
  ended_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.54: plans and the service's bills to clinics
CREATE TABLE IF NOT EXISTS plans (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  prices TEXT NOT NULL,                                  -- JSON: {currency: minor units a month}
  max_dentists INTEGER,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS platform_invoices (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  number INTEGER NOT NULL UNIQUE,
  plan_name TEXT NOT NULL,
  period_from TEXT NOT NULL,
  period_to TEXT NOT NULL,
  amount_p INTEGER NOT NULL,
  currency TEXT NOT NULL,
  due_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','paid','void')),
  pay_provider TEXT,
  pay_ref TEXT,
  paid_on TEXT,
  paid_method TEXT,
  paid_ref TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---- v0.57: speed with a large clinic --------------------------------------------------------------------------------------
-- "Has this patient got a booking coming up?" is asked for every row on the recall, reactivation and campaign lists.
-- Without this index a clinic with 20,000 patients waited almost a minute for the recall list.
CREATE INDEX IF NOT EXISTS idx_appt_patient_status ON appointments(clinic_id, patient_id, status, start_at);
-- Every table that holds a patient's records is looked up by clinic and patient. tests.test_v57 checks no table is missed.
CREATE INDEX IF NOT EXISTS idx_payments_patient ON payments(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_payment_plans_patient ON payment_plans(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_claims_patient ON claims(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_invoices_patient ON invoices(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_outbox_patient ON outbox(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_booking_requests_patient ON booking_requests(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_intake_submissions_patient ON intake_submissions(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_data_requests_patient ON data_requests(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_referrals_out_patient ON referrals_out(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_image_mounts_patient ON image_mounts(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_tasks_patient ON tasks(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_imaging_requests_patient ON imaging_requests(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_staff_messages_patient ON staff_messages(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_card_charges_patient ON card_charges(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_material_recall_patients_patient ON material_recall_patients(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_complaints_patient ON complaints(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_safety_incidents_patient ON safety_incidents(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_reactivation_holds_patient ON reactivation_holds(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_refunds_patient ON refunds(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_aftercare_given_patient ON aftercare_given(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_proc_code ON procedures(clinic_id, code_id, status);

-- ---- v0.58: restore drills are written down, so the copies page can say when the last one was and whether it passed ----------
CREATE TABLE IF NOT EXISTS restore_drills (
  id INTEGER PRIMARY KEY,
  ok INTEGER NOT NULL,
  copy_name TEXT,
  made_at TEXT,                                          -- when the copy that was checked had been made
  patients INTEGER,
  live_patients INTEGER,
  files INTEGER,
  detail TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---- v0.59: getting ready to go live, and running next to the old system ------------------------------------------------
CREATE TABLE IF NOT EXISTS golive_ticks (                -- the checklist items only a person can confirm
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  item TEXT NOT NULL,
  done_by INTEGER REFERENCES users(id),
  done_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, item)
);
CREATE TABLE IF NOT EXISTS problem_reports (             -- staff write down what went wrong; no patient details, the form says so
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  user_id INTEGER REFERENCES users(id),
  page TEXT,                                             -- the screen's address without its search words
  what TEXT NOT NULL,
  urgency TEXT NOT NULL DEFAULT 'annoying' CHECK (urgency IN ('blocking','annoying','idea')),
  shared INTEGER NOT NULL DEFAULT 0,                     -- 1: the clinic lets Dental OS support read it
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','fixed','not_a_fault','later')),
  note TEXT,
  closed_by INTEGER REFERENCES users(id),
  closed_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_problems_clinic ON problem_reports(clinic_id, status);
CREATE TABLE IF NOT EXISTS error_log (                   -- a page that broke: which screen, what kind, when. Never form contents
  id INTEGER PRIMARY KEY,
  ref TEXT NOT NULL,
  clinic_id INTEGER,
  user_id INTEGER,
  method TEXT,
  endpoint TEXT,
  kind TEXT,
  at_line TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_error_log_at ON error_log(created_at);
CREATE TABLE IF NOT EXISTS parallel_checks (             -- the old system's figures for a day, typed in to compare
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  day TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('takings','appointments','new_patients')),
  old_value INTEGER NOT NULL,
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, day, kind)
);

-- ---- v0.60: a quality check on every X-ray, and a second look from an X-ray AI company the clinic chooses ---------------
CREATE TABLE IF NOT EXISTS xray_checks (                 -- sharpness, brightness and contrast of one X-ray. Says nothing about the teeth
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  file_id INTEGER NOT NULL REFERENCES patient_files(id),
  ok INTEGER NOT NULL,
  issues TEXT,
  sharpness REAL, dark REAL, bright REAL, contrast REAL, width INTEGER, height INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, file_id)
);
CREATE TABLE IF NOT EXISTS xray_ai_account (             -- one per clinic. The key is stored encrypted
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  enabled INTEGER NOT NULL DEFAULT 0,
  vendor TEXT,
  endpoint TEXT,
  api_key TEXT,
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS xray_ai_reads (               -- one X-ray sent once
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  file_id INTEGER NOT NULL REFERENCES patient_files(id),
  vendor TEXT,
  model TEXT,
  status TEXT NOT NULL CHECK (status IN ('done','failed')),
  detail TEXT,
  findings INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_xray_ai_reads_patient ON xray_ai_reads(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_xray_ai_reads_file ON xray_ai_reads(clinic_id, file_id);
CREATE TABLE IF NOT EXISTS xray_ai_findings (            -- a suggestion until a dentist agrees or rejects it
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  read_id INTEGER NOT NULL REFERENCES xray_ai_reads(id),
  tooth INTEGER,
  kind TEXT NOT NULL,
  label TEXT,
  confidence REAL,
  box TEXT,                                              -- JSON [x, y, width, height] as fractions of the picture
  status TEXT NOT NULL DEFAULT 'suggested' CHECK (status IN ('suggested','agreed','rejected')),
  note TEXT,
  decided_by INTEGER REFERENCES users(id),
  decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_xray_ai_findings_read ON xray_ai_findings(clinic_id, read_id);

-- ---- v0.62: prescriptions a pharmacy can check, and sending to an e-prescribing network ----------------------------------
CREATE TABLE IF NOT EXISTS rx_links (                    -- one per prescription. The link is made from this salt and the server's secret
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  prescription_id INTEGER NOT NULL UNIQUE REFERENCES prescriptions(id),
  salt TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  dispensed_at TEXT,
  pharmacy TEXT,
  pharmacist TEXT,
  licence TEXT
);
CREATE TABLE IF NOT EXISTS erx_network (                 -- one per clinic. The key is stored encrypted
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  enabled INTEGER NOT NULL DEFAULT 0,
  name TEXT,
  endpoint TEXT,
  api_key TEXT,
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS erx_sends (                   -- each try to send a prescription to the network, with its answer
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  prescription_id INTEGER NOT NULL REFERENCES prescriptions(id),
  network TEXT,
  status TEXT NOT NULL CHECK (status IN ('accepted','refused')),
  network_ref TEXT,
  detail TEXT,
  sent_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_erx_sends_patient ON erx_sends(clinic_id, patient_id);

-- ---- v0.63: a live clearinghouse connection -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS clearinghouse_account (       -- one per clinic. The key is stored encrypted
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  enabled INTEGER NOT NULL DEFAULT 0,
  provider TEXT NOT NULL DEFAULT 'stedi',
  api_key TEXT,
  poll_token TEXT,                                       -- where the last fetch stopped
  last_poll_at TEXT,
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS clearinghouse_log (           -- each send, check and fetch, with the clearinghouse's reason when it said no
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL,
  ok INTEGER NOT NULL,
  detail TEXT,
  ref TEXT,
  user_id INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_clearinghouse_log ON clearinghouse_log(clinic_id, id);
CREATE TABLE IF NOT EXISTS clearinghouse_seen (          -- transactions already fetched, so none is read twice
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  transaction_id TEXT NOT NULL,
  kind TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, transaction_id)
);

-- ---- v0.67: the security and compliance pack ---------------------------------------------------------------------------------
-- The activity log is locked: the database refuses to change or delete a row (triggers made in db.py). A seal is a keyed hash of
-- every row up to a point, chained to the seal before it, so a row changed or removed behind the database's back shows up.
CREATE TABLE IF NOT EXISTS audit_seals (
  id INTEGER PRIMARY KEY,
  upto_id INTEGER NOT NULL,                              -- the last activity row this seal covers
  rows_sealed INTEGER NOT NULL,                          -- how many rows this seal added
  chain TEXT NOT NULL,                                   -- HMAC-SHA256 over every row so far, in id order
  sealed_at TEXT NOT NULL DEFAULT (datetime('now')),
  sealed_by INTEGER REFERENCES users(id),
  key_id TEXT NOT NULL DEFAULT ''                        -- which SECRET_KEY made it (a short fingerprint), so a new key is not taken for tampering
);
CREATE INDEX IF NOT EXISTS idx_audit_user_action ON audit_log(user_id, action, at);

-- A manager looks at every staff login, decides keep, change or remove for each, and the review is kept.
CREATE TABLE IF NOT EXISTS access_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  reviewed_by INTEGER NOT NULL REFERENCES users(id),
  reviewed_at TEXT NOT NULL DEFAULT (datetime('now')),
  logins INTEGER NOT NULL,
  kept INTEGER NOT NULL,
  changed INTEGER NOT NULL,
  removed INTEGER NOT NULL,
  note TEXT
);
CREATE INDEX IF NOT EXISTS idx_access_reviews_clinic ON access_reviews(clinic_id, reviewed_at);
CREATE TABLE IF NOT EXISTS access_review_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  review_id INTEGER NOT NULL REFERENCES access_reviews(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  decision TEXT NOT NULL CHECK (decision IN ('keep','change','remove')),
  role TEXT NOT NULL,                                    -- as it was on the day
  two_step INTEGER NOT NULL,
  last_sign_in TEXT,
  note TEXT
);
CREATE INDEX IF NOT EXISTS idx_access_review_items ON access_review_items(review_id);

-- ---- v0.71: Dental OS HQ, the company's own departments and their work -------------------------------------------------------
-- These tables are about clinics as customers (names, contacts, bills), never about patients. Nothing here has a patient_id.
CREATE TABLE IF NOT EXISTS hq_members (                  -- which departments a person works in, and whether they lead it
  id INTEGER PRIMARY KEY,
  operator_id INTEGER NOT NULL REFERENCES operators(id),
  dept TEXT NOT NULL,                                    -- support, finance, sales, onboarding, engineering, compliance
  is_head INTEGER NOT NULL DEFAULT 0,
  added_by INTEGER REFERENCES operators(id),
  added_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (operator_id, dept)
);
CREATE TABLE IF NOT EXISTS hq_tickets (                  -- customer support: one question or fault from a clinic
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER REFERENCES clinics(id),
  contact TEXT,                                          -- who at the clinic asked, and how to reach them
  channel TEXT NOT NULL DEFAULT 'phone' CHECK (channel IN ('problem_report','whatsapp','phone','email','visit','other')),
  subject TEXT NOT NULL,
  body TEXT,
  priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('urgent','high','normal','low')),
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','open','waiting','solved','closed')),
  assigned_to INTEGER REFERENCES operators(id),
  problem_report_id INTEGER UNIQUE REFERENCES problem_reports(id),
  reply_due TEXT NOT NULL,                               -- UTC: first answer to the clinic by then
  solve_due TEXT NOT NULL,                               -- UTC
  replied_at TEXT,
  solved_at TEXT,
  created_by INTEGER REFERENCES operators(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_hq_tickets_status ON hq_tickets(status, priority);
CREATE TABLE IF NOT EXISTS hq_ticket_notes (
  id INTEGER PRIMARY KEY,
  ticket_id INTEGER NOT NULL REFERENCES hq_tickets(id),
  operator_id INTEGER REFERENCES operators(id),
  kind TEXT NOT NULL DEFAULT 'internal' CHECK (kind IN ('reply','internal')),
  body TEXT NOT NULL,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_articles (                 -- the help library: for clinics (shown inside the app) or for the team only
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  audience TEXT NOT NULL DEFAULT 'clinic' CHECK (audience IN ('clinic','team')),
  published INTEGER NOT NULL DEFAULT 0,
  updated_by INTEGER REFERENCES operators(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_leads (                    -- sales: a clinic we are talking to
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  contact TEXT,
  phone TEXT,
  email TEXT,
  city TEXT,
  country TEXT,
  source TEXT,
  stage TEXT NOT NULL DEFAULT 'new' CHECK (stage IN ('new','contacted','demo_booked','demo_done','trial','won','lost')),
  value_p INTEGER NOT NULL DEFAULT 0,                    -- expected monthly subscription, minor units
  currency TEXT NOT NULL DEFAULT 'GHS',
  owner_id INTEGER REFERENCES operators(id),
  next_step TEXT,
  next_on TEXT,
  lost_reason TEXT,
  clinic_id INTEGER REFERENCES clinics(id),              -- once they have a clinic on the service
  won_at TEXT,
  created_by INTEGER REFERENCES operators(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_hq_leads_stage ON hq_leads(stage, owner_id);
CREATE TABLE IF NOT EXISTS hq_lead_notes (
  id INTEGER PRIMARY KEY,
  lead_id INTEGER NOT NULL REFERENCES hq_leads(id),
  operator_id INTEGER REFERENCES operators(id),
  body TEXT NOT NULL,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_projects (                 -- onboarding: getting one clinic live
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  clinic_id INTEGER REFERENCES clinics(id),
  lead_id INTEGER REFERENCES hq_leads(id),
  owner_id INTEGER REFERENCES operators(id),
  old_system TEXT,
  go_live_on TEXT,
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','in_progress','live','paused','cancelled')),
  created_by INTEGER REFERENCES operators(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_project_steps (
  id INTEGER PRIMARY KEY,
  project_id INTEGER NOT NULL REFERENCES hq_projects(id),
  step TEXT NOT NULL,
  done_by INTEGER REFERENCES operators(id),
  done_at TEXT NOT NULL DEFAULT (datetime('now')),
  note TEXT,
  UNIQUE (project_id, step)
);
CREATE TABLE IF NOT EXISTS hq_trainings (
  id INTEGER PRIMARY KEY,
  project_id INTEGER NOT NULL REFERENCES hq_projects(id),
  on_date TEXT NOT NULL,
  topic TEXT NOT NULL,
  people INTEGER,
  done INTEGER NOT NULL DEFAULT 0,
  trainer_id INTEGER REFERENCES operators(id)
);

-- ---- v0.72: HQ engineering and compliance -------------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS hq_requests (                 -- features clinics ask for, ranked by how many clinics want them
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  detail TEXT,
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','planned','building','done','declined')),
  version TEXT,                                          -- the version it shipped in
  created_by INTEGER REFERENCES operators(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_request_clinics (          -- one row per clinic that wants it
  id INTEGER PRIMARY KEY,
  request_id INTEGER NOT NULL REFERENCES hq_requests(id),
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ticket_id INTEGER REFERENCES hq_tickets(id),
  added_by INTEGER REFERENCES operators(id),
  added_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (request_id, clinic_id)
);
CREATE TABLE IF NOT EXISTS hq_releases (                 -- what changed in each version; published notes show to clinics under Help
  id INTEGER PRIMARY KEY,
  version TEXT NOT NULL UNIQUE,
  released_on TEXT NOT NULL,
  notes TEXT NOT NULL,
  published INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES operators(id)
);
CREATE TABLE IF NOT EXISTS hq_installs (                 -- clinic servers that report in: version, copies and disk, never records
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER REFERENCES clinics(id),
  label TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,                         -- SHA-256 of the install key; the key itself is shown once
  active INTEGER NOT NULL DEFAULT 1,
  version TEXT,
  checked_in_at TEXT,
  last_copy_at TEXT,                                     -- the last off-site copy that worked, as the server reports it
  last_copy_failed_at TEXT,
  last_drill_at TEXT,
  disk_free_pct INTEGER,
  created_by INTEGER REFERENCES operators(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_incidents (                -- a security or data incident in the service itself
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  found_at TEXT NOT NULL,                                -- UTC
  what TEXT NOT NULL,
  severity TEXT NOT NULL DEFAULT 'medium' CHECK (severity IN ('low','medium','high')),
  clinics_affected INTEGER,
  regulator_told_at TEXT,
  clinics_told_at TEXT,
  closed_at TEXT,
  lessons TEXT,
  owner_id INTEGER REFERENCES operators(id),
  created_by INTEGER REFERENCES operators(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_data_requests (            -- a clinic asks us, as the company holding its data, for something
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER REFERENCES clinics(id),
  kind TEXT NOT NULL CHECK (kind IN ('patient_request','agreement','audit','end_of_contract','other')),
  summary TEXT NOT NULL,
  received_on TEXT NOT NULL,
  due_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','refused')),
  outcome TEXT,
  owner_id INTEGER REFERENCES operators(id),
  closed_on TEXT,
  created_by INTEGER REFERENCES operators(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_subprocessors (            -- outside companies that touch clinic data for us
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  purpose TEXT NOT NULL,
  data TEXT NOT NULL,                                    -- what kind of data reaches them
  country TEXT NOT NULL,
  safeguard TEXT,                                        -- the legal basis for sending data there
  agreement_on TEXT,                                     -- when the data processing agreement was signed
  review_on TEXT,                                        -- next check
  active INTEGER NOT NULL DEFAULT 1,
  updated_by INTEGER REFERENCES operators(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hq_registrations (            -- registrations, licences and filings the company must keep up
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  body TEXT,                                             -- who it is with
  reference TEXT,
  renews_on TEXT,
  note TEXT,
  updated_by INTEGER REFERENCES operators(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---- v0.73: goals for the morning huddle ------------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS practice_goals (              -- a month's goals for the clinic (provider_id NULL) or one dentist
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  month TEXT NOT NULL,                                   -- YYYY-MM
  provider_id INTEGER REFERENCES providers(id),
  production_p INTEGER CHECK (production_p IS NULL OR production_p >= 0),
  collections_p INTEGER CHECK (collections_p IS NULL OR collections_p >= 0),
  new_patients INTEGER CHECK (new_patients IS NULL OR new_patients >= 0),
  acceptance_pct INTEGER CHECK (acceptance_pct IS NULL OR acceptance_pct BETWEEN 0 AND 100),
  set_by INTEGER REFERENCES users(id),
  set_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_goals_month ON practice_goals(clinic_id, month);

-- ---- v0.74: guided tours a person has finished -------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_tours (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  tour TEXT NOT NULL,
  done_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (user_id, tour)
);

-- 0.78: results and orders that other systems send in as HL7 messages (ORU and ORM). They are kept as the other system sent them
-- and are never mixed into the clinic's own records. A result is found again by the sender and its own numbers, so a resend or a
-- correction changes the same row. The old value is kept when a result is corrected or withdrawn.
CREATE TABLE IF NOT EXISTS external_results (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  source TEXT NOT NULL,                                   -- the sending application and facility, MSH-3|MSH-4
  placer_number TEXT NOT NULL DEFAULT '',
  filler_number TEXT NOT NULL DEFAULT '',
  panel_code TEXT NOT NULL DEFAULT '',
  panel_name TEXT NOT NULL DEFAULT '',
  set_id TEXT NOT NULL DEFAULT '',
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  value TEXT NOT NULL DEFAULT '',
  units TEXT NOT NULL DEFAULT '',
  ref_range TEXT NOT NULL DEFAULT '',
  flag TEXT NOT NULL DEFAULT '',                          -- L, H, LL, HH, A, N and so on, as sent
  status TEXT NOT NULL CHECK (status IN ('preliminary','final','corrected','cancelled')),
  observed_at TEXT,
  note TEXT NOT NULL DEFAULT '',
  previous_value TEXT,
  received_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, source, filler_number, placer_number, panel_code, code, set_id)
);
CREATE INDEX IF NOT EXISTS idx_external_results_patient ON external_results(clinic_id, patient_id, observed_at);

CREATE TABLE IF NOT EXISTS external_orders (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  source TEXT NOT NULL,
  placer_number TEXT NOT NULL,
  filler_number TEXT NOT NULL DEFAULT '',
  service_code TEXT NOT NULL DEFAULT '',
  service_name TEXT NOT NULL DEFAULT '',
  priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal','high','urgent')),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','cancelled')),
  ordered_by TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  ordered_at TEXT,
  requested_for TEXT,
  task_id INTEGER REFERENCES tasks(id),                   -- the job the front desk was given for this order
  received_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, source, placer_number)
);
CREATE INDEX IF NOT EXISTS idx_external_orders_patient ON external_orders(clinic_id, patient_id, received_at);

-- 0.80: visit types. One row is one visit, of one of four kinds, each with its own rules (see services/visits.py). A visit is planned,
-- then the person is here ('in'), then it is finished; or it is cancelled or missed. The words (reason, place, note) are free text and
-- are cleared when a person is anonymised. An emergency visit always has a triage level from 1 (immediate) to 5 (non-urgent).
CREATE TABLE IF NOT EXISTS visits (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_type TEXT NOT NULL CHECK (visit_type IN ('outpatient','day_case','inpatient','emergency')),
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','in','finished','cancelled','no_show')),
  appointment_id INTEGER REFERENCES appointments(id),     -- the diary booking this visit belongs to, if any
  provider_id INTEGER REFERENCES providers(id),
  from_visit_id INTEGER REFERENCES visits(id),            -- an inpatient stay that began in the emergency department points at that visit
  reason TEXT NOT NULL DEFAULT '',
  location TEXT NOT NULL DEFAULT '',                      -- a room, bay or ward, as typed
  triage_level INTEGER CHECK (triage_level IS NULL OR triage_level BETWEEN 1 AND 5),
  planned_for TEXT,                                       -- YYYY-MM-DD HH:MM, clinic time
  arrived_at TEXT,
  ended_at TEXT,
  disposition TEXT NOT NULL DEFAULT '' CHECK (disposition IN ('','home','referred','transferred','admitted','left_against_advice',
                                                               'left_without_being_seen','left_early','died')),
  note TEXT NOT NULL DEFAULT '',
  payer_ref TEXT NOT NULL DEFAULT '',                     -- 0.94: the payer's attendance code for this visit (for example the NHIS one)
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (visit_type = 'emergency' OR triage_level IS NULL),
  CHECK (visit_type != 'emergency' OR status IN ('planned','cancelled','no_show') OR triage_level IS NOT NULL),
  CHECK (status NOT IN ('in','finished') OR arrived_at IS NOT NULL),
  CHECK (status != 'finished' OR (ended_at IS NOT NULL AND disposition != '')),
  CHECK (ended_at IS NULL OR arrived_at IS NULL OR ended_at >= arrived_at)
);
CREATE INDEX IF NOT EXISTS idx_visits_patient ON visits(clinic_id, patient_id, created_at);
CREATE INDEX IF NOT EXISTS idx_visits_open ON visits(clinic_id, status, visit_type);

-- 0.81: wards and beds. A clinic sets up wards and the beds in them. A bed holds one person at a time, and one person has one bed at a time:
-- the two partial unique indexes below are what the database itself enforces (see services/wards.py for the rest). A bed_stay is one
-- person (through their visit) in one bed from started_at until ended_at; an open one has no ended_at. It holds no words typed by anyone.
CREATE TABLE IF NOT EXISTS wards (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'general' CHECK (kind IN ('general','surgical','maternity','paediatric','intensive_care','day_unit','emergency')),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, name)
);
CREATE TABLE IF NOT EXISTS beds (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  label TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  needs_cleaning INTEGER NOT NULL DEFAULT 0,             -- 0.222: let go and waiting to be cleaned (only when the clinic uses the step)
  UNIQUE (ward_id, label)
);
CREATE INDEX IF NOT EXISTS idx_beds_ward ON beds(clinic_id, ward_id);
CREATE TABLE IF NOT EXISTS bed_stays (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  bed_id INTEGER NOT NULL REFERENCES beds(id),
  started_at TEXT NOT NULL,                               -- YYYY-MM-DD HH:MM, clinic time
  ended_at TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (ended_at IS NULL OR ended_at >= started_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_stay_per_bed ON bed_stays(bed_id) WHERE ended_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS one_open_bed_per_visit ON bed_stays(visit_id) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_bed_stays_visit ON bed_stays(clinic_id, visit_id, started_at);

-- 0.82: bed charges. A ward has a daily rate. When a person has left a bed, the stay is charged: a finished piece of work ("Bed day") goes on their
-- account, and bed_stay_charges records which stay it was for, how many days and at what rate (copied, so a later rate change never changes it).
-- A stay has one live charge at a time (see services/bedcharges.py); a charge whose work was voided leaves the stay free to be charged again.
CREATE TABLE IF NOT EXISTS ward_rates (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  daily_rate_p INTEGER NOT NULL CHECK (daily_rate_p >= 0),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (ward_id)
);
CREATE TABLE IF NOT EXISTS bed_stay_charges (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  bed_stay_id INTEGER NOT NULL REFERENCES bed_stays(id),
  procedure_id INTEGER NOT NULL REFERENCES procedures(id),
  days INTEGER NOT NULL CHECK (days >= 1),
  rate_p INTEGER NOT NULL CHECK (rate_p > 0),
  amount_p INTEGER NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (amount_p = days * rate_p)
);
CREATE INDEX IF NOT EXISTS idx_bed_stay_charges_stay ON bed_stay_charges(clinic_id, bed_stay_id);

-- 0.83: pharmacy dispensing. A medicine on the clinic's drug list is linked to one stock item and given a price per unit (drug_stock).
-- Dispensing one prescription item takes stock out (stock_moves), puts the price on the person's account as finished work when the price
-- is above zero, and is recorded in dispenses with the quantity and price copied, so a later price change never changes it.
-- An item has one live dispense at a time (partial unique index); taking a dispense back returns the stock and voids the charge.
CREATE TABLE IF NOT EXISTS drug_stock (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  drug_id INTEGER NOT NULL REFERENCES drugs(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  unit_price_p INTEGER NOT NULL CHECK (unit_price_p >= 0),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (drug_id)
);
CREATE TABLE IF NOT EXISTS dispenses (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  prescription_item_id INTEGER NOT NULL REFERENCES prescription_items(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  qty INTEGER NOT NULL CHECK (qty > 0),
  unit_price_p INTEGER NOT NULL CHECK (unit_price_p >= 0),
  amount_p INTEGER NOT NULL,
  procedure_id INTEGER REFERENCES procedures(id),
  stock_move_id INTEGER REFERENCES stock_moves(id),
  status TEXT NOT NULL DEFAULT 'dispensed' CHECK (status IN ('dispensed','returned')),
  dispensed_by INTEGER REFERENCES users(id),
  dispensed_at TEXT NOT NULL DEFAULT (datetime('now')),
  returned_by INTEGER REFERENCES users(id),
  returned_at TEXT,
  safety_stops INTEGER NOT NULL DEFAULT 0 CHECK (safety_stops >= 0),   -- 0.88: stop warnings found at dispensing
  safety_reason TEXT,                                                -- 0.88: why a dentist or manager went ahead past them
  CHECK (amount_p = qty * unit_price_p)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_dispense_per_item ON dispenses(prescription_item_id) WHERE status = 'dispensed';
CREATE INDEX IF NOT EXISTS idx_dispenses_patient ON dispenses(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS lab_tests (                  -- the clinic's list of in-house tests (0.84), with a price and optional reference limits
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  specimen TEXT NOT NULL CHECK (specimen IN ('blood','urine','stool','swab','saliva','other')),
  unit TEXT NOT NULL DEFAULT '',
  ref_low TEXT,
  ref_high TEXT,
  price_p INTEGER NOT NULL DEFAULT 0 CHECK (price_p >= 0),
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  crit_low TEXT,                                          -- 0.95: critical limits, the values that need someone told at once
  crit_high TEXT,
  UNIQUE (clinic_id, code)
);
CREATE TABLE IF NOT EXISTS lab_orders (                 -- one test ordered for one person, from order to final result
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  test_id INTEGER NOT NULL REFERENCES lab_tests(id),
  test_name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ordered' CHECK (status IN ('ordered','collected','resulted','verified','cancelled')),
  priority TEXT NOT NULL DEFAULT 'routine' CHECK (priority IN ('routine','urgent')),
  price_p INTEGER NOT NULL DEFAULT 0 CHECK (price_p >= 0),
  procedure_id INTEGER REFERENCES procedures(id),
  ordered_by INTEGER REFERENCES users(id),
  ordered_at TEXT NOT NULL DEFAULT (datetime('now')),
  collected_by INTEGER REFERENCES users(id),
  collected_at TEXT,
  result_value TEXT,
  flag TEXT CHECK (flag IS NULL OR flag IN ('L','H','N')),
  ref_low TEXT,
  ref_high TEXT,
  result_unit TEXT,
  result_by INTEGER REFERENCES users(id),
  result_at TEXT,
  verified_by INTEGER REFERENCES users(id),
  verified_at TEXT,
  cancelled_by INTEGER REFERENCES users(id),
  cancelled_at TEXT,
  panel_id INTEGER,                                       -- 0.95: the panel this test was ordered as part of
  range_id INTEGER,                                       -- 0.95: the reference range used, if any (the limits are copied too)
  crit_low TEXT,                                          -- 0.95: the critical limits in force when the result was entered
  crit_high TEXT,
  critical INTEGER NOT NULL DEFAULT 0 CHECK (critical IN (0,1))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_lab_order ON lab_orders(patient_id, test_id) WHERE status IN ('ordered','collected');
CREATE INDEX IF NOT EXISTS idx_lab_orders_clinic ON lab_orders(clinic_id, status);
CREATE INDEX IF NOT EXISTS idx_lab_orders_patient ON lab_orders(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS lab_result_changes (         -- every correction of a result keeps the value it replaced
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  order_id INTEGER NOT NULL REFERENCES lab_orders(id),
  old_value TEXT NOT NULL,
  old_flag TEXT,
  new_value TEXT NOT NULL CHECK (new_value <> ''),
  new_flag TEXT,
  reason TEXT NOT NULL DEFAULT '',
  changed_by INTEGER REFERENCES users(id),
  changed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_lab_result_changes_order ON lab_result_changes(order_id);
CREATE TABLE IF NOT EXISTS imaging_exams (              -- the clinic's list of imaging exams (0.85), with a price
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  modality TEXT NOT NULL CHECK (modality IN ('xray','opg','cbct','ct','mri','ultrasound','other')),
  price_p INTEGER NOT NULL DEFAULT 0 CHECK (price_p >= 0),
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, code)
);
CREATE TABLE IF NOT EXISTS imaging_orders (             -- one exam ordered for one person, from order to final report
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  exam_id INTEGER NOT NULL REFERENCES imaging_exams(id),
  exam_name TEXT NOT NULL,
  modality TEXT NOT NULL CHECK (modality IN ('xray','opg','cbct','ct','mri','ultrasound','other')),
  status TEXT NOT NULL DEFAULT 'ordered' CHECK (status IN ('ordered','performed','reported','verified','cancelled')),
  priority TEXT NOT NULL DEFAULT 'routine' CHECK (priority IN ('routine','urgent')),
  indication TEXT NOT NULL DEFAULT '',
  price_p INTEGER NOT NULL DEFAULT 0 CHECK (price_p >= 0),
  procedure_id INTEGER REFERENCES procedures(id),
  file_id INTEGER REFERENCES patient_files(id),
  ordered_by INTEGER REFERENCES users(id),
  ordered_at TEXT NOT NULL DEFAULT (datetime('now')),
  performed_by INTEGER REFERENCES users(id),
  performed_at TEXT,
  findings TEXT,
  impression TEXT,
  reported_by INTEGER REFERENCES users(id),
  reported_at TEXT,
  verified_by INTEGER REFERENCES users(id),
  verified_at TEXT,
  cancelled_by INTEGER REFERENCES users(id),
  cancelled_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_imaging_order ON imaging_orders(patient_id, exam_id) WHERE status IN ('ordered','performed');
CREATE INDEX IF NOT EXISTS idx_imaging_orders_clinic ON imaging_orders(clinic_id, status);
CREATE INDEX IF NOT EXISTS idx_imaging_orders_patient ON imaging_orders(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS imaging_report_changes (     -- every correction of a report keeps the report it replaced
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  order_id INTEGER NOT NULL REFERENCES imaging_orders(id),
  old_findings TEXT NOT NULL,
  old_impression TEXT NOT NULL,
  new_findings TEXT NOT NULL CHECK (new_findings <> ''),
  new_impression TEXT NOT NULL CHECK (new_impression <> ''),
  reason TEXT NOT NULL DEFAULT '',
  changed_by INTEGER REFERENCES users(id),
  changed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_imaging_report_changes_order ON imaging_report_changes(order_id);
-- 0.113: report templates. A manager keeps wording per exam that a reporter starts from; the report itself is still typed and saved as before.
CREATE TABLE IF NOT EXISTS imaging_report_templates (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  exam_id INTEGER NOT NULL REFERENCES imaging_exams(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  findings TEXT NOT NULL CHECK (length(findings) BETWEEN 1 AND 2000),
  impression TEXT NOT NULL CHECK (length(impression) BETWEEN 1 AND 500),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, exam_id, name)
);

-- 0.86: emergency department depth. One episode row sits beside each emergency visit and holds what the visit row does not: how the person
-- arrived, when a clinician first saw them (and who), and the decision made (home, admit, refer, transfer) and when. It holds no typed
-- words: the complaint is the visit's own reason. A decision needs the person to have been seen first, and cannot come before that time.
-- 'unknown' is for emergency visits made before 0.86. ed_triage_changes keeps every change of triage level with a coded reason.
CREATE TABLE IF NOT EXISTS ed_episodes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL UNIQUE REFERENCES visits(id),
  arrival_mode TEXT NOT NULL DEFAULT 'unknown' CHECK (arrival_mode IN ('unknown','walk_in','ambulance','police','referred','other')),
  seen_at TEXT,
  seen_by_provider_id INTEGER REFERENCES providers(id),
  seen_recorded_by INTEGER REFERENCES users(id),
  decision TEXT NOT NULL DEFAULT '' CHECK (decision IN ('','home','admit','refer','transfer')),
  decision_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (decision = '' OR (seen_at IS NOT NULL AND decision_at IS NOT NULL)),
  CHECK (decision != '' OR decision_at IS NULL),
  CHECK (decision_at IS NULL OR seen_at IS NULL OR decision_at >= seen_at)
);
CREATE INDEX IF NOT EXISTS idx_ed_episodes_clinic ON ed_episodes(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS ed_triage_changes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  from_level INTEGER NOT NULL CHECK (from_level BETWEEN 1 AND 5),
  to_level INTEGER NOT NULL CHECK (to_level BETWEEN 1 AND 5),
  reason_code TEXT NOT NULL CHECK (reason_code IN ('worse','better','new_information','error')),
  changed_by INTEGER REFERENCES users(id),
  changed_at TEXT NOT NULL,
  CHECK (from_level != to_level)
);
CREATE INDEX IF NOT EXISTS idx_ed_triage_changes_visit ON ed_triage_changes(visit_id, id);

-- 0.107: emergency department depth, step two. ed_targets holds a clinic's own target for waiting to be seen at each triage level, in minutes;
-- a level with no row uses the Manchester target. ed_milestones holds, for one emergency visit, who gave a senior review and when, when a bed was
-- requested, and the coded reason for a stay of more than four hours. It holds no typed words and no patient_id: it is found through the visit.
CREATE TABLE IF NOT EXISTS ed_targets (
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 5),
  minutes INTEGER NOT NULL CHECK (minutes BETWEEN 0 AND 1440),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (clinic_id, level)
);
CREATE TABLE IF NOT EXISTS ed_milestones (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  visit_id INTEGER NOT NULL UNIQUE REFERENCES visits(id),
  senior_review_at TEXT,
  senior_review_provider_id INTEGER REFERENCES providers(id),
  senior_review_recorded_by INTEGER REFERENCES users(id),
  bed_requested_at TEXT,
  bed_requested_by INTEGER REFERENCES users(id),
  breach_reason TEXT NOT NULL DEFAULT '' CHECK (breach_reason IN ('','waiting_bed','waiting_specialist','waiting_results','busy','patient_delay','other')),
  breach_recorded_by INTEGER REFERENCES users(id),
  breach_recorded_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (senior_review_at IS NULL OR senior_review_provider_id IS NOT NULL),
  CHECK (breach_reason = '' OR breach_recorded_at IS NOT NULL)
);

-- 0.87 theatre: the clinic's operating theatres, and cases booked into them
CREATE TABLE IF NOT EXISTS theatres (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, name)
);
CREATE TABLE IF NOT EXISTS theatre_cases (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  theatre_id INTEGER NOT NULL REFERENCES theatres(id),
  visit_id INTEGER REFERENCES visits(id),
  procedure_name TEXT NOT NULL CHECK (procedure_name != ''),
  priority TEXT NOT NULL CHECK (priority IN ('elective','urgent','emergency')),
  surgeon_provider_id INTEGER NOT NULL REFERENCES providers(id),
  anaesthetist_provider_id INTEGER REFERENCES providers(id),
  planned_start TEXT NOT NULL,
  planned_minutes INTEGER NOT NULL CHECK (planned_minutes BETWEEN 5 AND 720),
  planned_end TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'booked' CHECK (status IN ('booked','in_theatre','operating','finished','done','cancelled')),
  patient_in_at TEXT,
  signed_in_at TEXT,
  signed_in_by INTEGER REFERENCES users(id),
  time_out_at TEXT,
  time_out_by INTEGER REFERENCES users(id),
  started_at TEXT,
  ended_at TEXT,
  signed_out_at TEXT,
  signed_out_by INTEGER REFERENCES users(id),
  patient_out_at TEXT,
  cancel_reason TEXT NOT NULL DEFAULT '' CHECK (cancel_reason IN ('','unwell','did_not_come','no_bed','theatre_unavailable','surgeon_unavailable','other')),
  cancelled_at TEXT,
  cancelled_by INTEGER REFERENCES users(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (planned_end > planned_start),
  CHECK ((status = 'cancelled' AND cancel_reason != '' AND cancelled_at IS NOT NULL) OR (status != 'cancelled' AND cancel_reason = '' AND cancelled_at IS NULL)),
  CHECK ((status = 'booked' AND patient_in_at IS NULL)
      OR (status = 'in_theatre' AND patient_in_at IS NOT NULL AND started_at IS NULL)
      OR (status = 'operating' AND started_at IS NOT NULL AND ended_at IS NULL)
      OR (status = 'finished' AND ended_at IS NOT NULL AND patient_out_at IS NULL)
      OR (status = 'done' AND patient_out_at IS NOT NULL)
      OR (status = 'cancelled' AND started_at IS NULL)),
  CHECK (signed_in_at IS NULL OR patient_in_at IS NOT NULL),
  CHECK (time_out_at IS NULL OR signed_in_at IS NOT NULL),
  CHECK (started_at IS NULL OR time_out_at IS NOT NULL),
  CHECK (ended_at IS NULL OR started_at IS NOT NULL),
  CHECK (signed_out_at IS NULL OR ended_at IS NOT NULL),
  CHECK (patient_out_at IS NULL OR signed_out_at IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_case_in_a_theatre_at_once ON theatre_cases(theatre_id) WHERE status IN ('in_theatre','operating','finished');
CREATE UNIQUE INDEX IF NOT EXISTS one_theatre_for_a_person_at_once ON theatre_cases(patient_id) WHERE status IN ('in_theatre','operating','finished');
CREATE INDEX IF NOT EXISTS idx_theatre_cases_day ON theatre_cases(clinic_id, planned_start);
CREATE INDEX IF NOT EXISTS idx_theatre_cases_patient ON theatre_cases(clinic_id, patient_id);

-- 0.88 nursing. Observations (one set of readings for one person who is here, scored with the National Early Warning Score 2 and kept with the score
-- and level at the time), nursing notes, and a nursing care plan. Nothing is ever deleted: a wrong set or note is struck out with a coded reason and
-- stays in the record. A response (who was told, or what was called) can be recorded once on a set whose level is not low. Typed words (note body and
-- care instruction) are cleared when a person is anonymised; the readings are not words and stay.
CREATE TABLE IF NOT EXISTS nursing_observations (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  taken_at TEXT NOT NULL,
  resp_rate INTEGER NOT NULL CHECK (resp_rate BETWEEN 1 AND 80),
  spo2 INTEGER NOT NULL CHECK (spo2 BETWEEN 50 AND 100),
  spo2_scale INTEGER NOT NULL DEFAULT 1 CHECK (spo2_scale IN (1,2)),
  on_oxygen INTEGER NOT NULL DEFAULT 0 CHECK (on_oxygen IN (0,1)),
  systolic INTEGER NOT NULL CHECK (systolic BETWEEN 40 AND 300),
  diastolic INTEGER,
  pulse INTEGER NOT NULL CHECK (pulse BETWEEN 20 AND 300),
  consciousness TEXT NOT NULL CHECK (consciousness IN ('alert','confusion','voice','pain','unresponsive')),
  temp_tenths INTEGER NOT NULL CHECK (temp_tenths BETWEEN 300 AND 450),
  pain_score INTEGER CHECK (pain_score IS NULL OR pain_score BETWEEN 0 AND 10),
  news_score INTEGER NOT NULL CHECK (news_score BETWEEN 0 AND 20),
  news_level TEXT NOT NULL CHECK (news_level IN ('low','low_medium','medium','high')),
  response TEXT NOT NULL DEFAULT '' CHECK (response IN ('','nurse_in_charge','doctor','urgent_review','emergency_team')),
  responded_at TEXT,
  responded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  recorded_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (diastolic IS NULL OR (diastolic BETWEEN 20 AND 200 AND diastolic < systolic)),
  CHECK ((news_score >= 7 AND news_level = 'high') OR (news_score BETWEEN 5 AND 6 AND news_level = 'medium')
         OR (news_score <= 4 AND news_level IN ('low','low_medium'))),
  CHECK ((response = '' AND responded_at IS NULL) OR (response != '' AND responded_at IS NOT NULL AND news_level != 'low' AND responded_at >= taken_at)),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_nursing_obs_visit ON nursing_observations(clinic_id, visit_id, taken_at);
CREATE INDEX IF NOT EXISTS idx_nursing_obs_patient ON nursing_observations(clinic_id, patient_id, taken_at);
CREATE TABLE IF NOT EXISTS nursing_notes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  kind TEXT NOT NULL CHECK (kind IN ('general','handover','wound','medicines','family')),
  body TEXT NOT NULL DEFAULT '',
  noted_at TEXT NOT NULL,
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_nursing_notes_visit ON nursing_notes(clinic_id, visit_id, noted_at);
CREATE INDEX IF NOT EXISTS idx_nursing_notes_patient ON nursing_notes(clinic_id, patient_id, noted_at);
CREATE TABLE IF NOT EXISTS nursing_care_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  need TEXT NOT NULL CHECK (need IN ('hygiene','mobility','pressure_care','falls_risk','nutrition','wound_care','pain','infection_control','other')),
  instruction TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','stopped')),
  started_at TEXT NOT NULL,
  started_by INTEGER REFERENCES users(id),
  stopped_at TEXT,
  stopped_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((status = 'active' AND stopped_at IS NULL) OR (status = 'stopped' AND stopped_at IS NOT NULL AND stopped_at >= started_at))
);
CREATE INDEX IF NOT EXISTS idx_nursing_care_visit ON nursing_care_items(clinic_id, visit_id, status);
CREATE INDEX IF NOT EXISTS idx_nursing_care_patient ON nursing_care_items(clinic_id, patient_id);
-- 0.111: fluid balance. One row is one amount in or out, in whole millilitres, by route. A wrong row is struck out and kept.
CREATE TABLE IF NOT EXISTS nursing_fluids (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  direction TEXT NOT NULL CHECK (direction IN ('in','out')),
  route TEXT NOT NULL,
  ml INTEGER NOT NULL CHECK (ml BETWEEN 1 AND 5000),
  measured_at TEXT NOT NULL,
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((direction = 'in' AND route IN ('oral','iv','tube','blood','other_in'))
         OR (direction = 'out' AND route IN ('urine','vomit','drain','stool','gastric','other_out'))),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_nursing_fluids_visit ON nursing_fluids(clinic_id, visit_id, measured_at);
CREATE INDEX IF NOT EXISTS idx_nursing_fluids_patient ON nursing_fluids(clinic_id, patient_id, measured_at);

-- 0.94: hospital billing by tariff group (for example the NHIS G-DRG list). The group is a treatment code with its own category.
CREATE TABLE IF NOT EXISTS tariff_groups (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code_id INTEGER NOT NULL UNIQUE REFERENCES procedure_codes(id),
  applies_to TEXT NOT NULL CHECK (applies_to IN ('outpatient','day_case','inpatient','emergency','theatre')),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_tariff_groups_clinic ON tariff_groups(clinic_id, applies_to);

CREATE TABLE IF NOT EXISTS visit_charges (              -- a whole visit charged as one group; live while its work is still done
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  procedure_id INTEGER NOT NULL UNIQUE REFERENCES procedures(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  amount_p INTEGER NOT NULL CHECK (amount_p >= 0),       -- the price when charged, kept so a later price change does not alter it
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_visit_charges_visit ON visit_charges(clinic_id, visit_id);

CREATE TABLE IF NOT EXISTS theatre_case_charges (       -- a whole theatre case charged as one group
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  procedure_id INTEGER NOT NULL UNIQUE REFERENCES procedures(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  amount_p INTEGER NOT NULL CHECK (amount_p >= 0),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_theatre_case_charges_case ON theatre_case_charges(clinic_id, case_id);

-- 0.95: lab reference ranges by sex and age, panels of tests ordered together, and alerts for critical results
CREATE TABLE IF NOT EXISTS lab_test_ranges (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  test_id INTEGER NOT NULL REFERENCES lab_tests(id),
  sex TEXT NOT NULL DEFAULT 'any' CHECK (sex IN ('any','male','female')),
  age_from INTEGER NOT NULL DEFAULT 0 CHECK (age_from >= 0 AND age_from <= 130),   -- years, counted in
  age_to INTEGER CHECK (age_to IS NULL OR (age_to > age_from AND age_to <= 131)),    -- years, not counted in; empty means no upper age
  ref_low TEXT,
  ref_high TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (ref_low IS NOT NULL OR ref_high IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_lab_test_ranges_test ON lab_test_ranges(clinic_id, test_id);
CREATE TABLE IF NOT EXISTS lab_panels (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, code)
);
CREATE TABLE IF NOT EXISTS lab_panel_tests (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  panel_id INTEGER NOT NULL REFERENCES lab_panels(id),
  test_id INTEGER NOT NULL REFERENCES lab_tests(id),
  position INTEGER NOT NULL DEFAULT 0,
  UNIQUE (panel_id, test_id)
);
CREATE TABLE IF NOT EXISTS lab_alerts (                -- a critical result, open until a clinician records who was told
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  order_id INTEGER NOT NULL REFERENCES lab_orders(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  value TEXT NOT NULL,
  raised_at TEXT NOT NULL DEFAULT (datetime('now')),
  told TEXT NOT NULL DEFAULT '',                         -- who was told, as typed; never in the activity log
  acknowledged_by INTEGER REFERENCES users(id),
  acknowledged_at TEXT,
  CHECK ((acknowledged_at IS NULL AND acknowledged_by IS NULL AND told = '') OR (acknowledged_at IS NOT NULL AND acknowledged_by IS NOT NULL AND told != ''))
);
CREATE INDEX IF NOT EXISTS idx_lab_alerts_open ON lab_alerts(clinic_id, acknowledged_at);
CREATE INDEX IF NOT EXISTS idx_lab_alerts_patient ON lab_alerts(clinic_id, patient_id);

-- 0.96: specialty clinics, the referrals sent to them and their waiting lists (services/specialty.py)
CREATE TABLE IF NOT EXISTS specialty_clinics (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  specialty TEXT NOT NULL,
  routine_days INTEGER NOT NULL CHECK (routine_days BETWEEN 1 AND 365),       -- target from referral to being seen
  urgent_days INTEGER NOT NULL CHECK (urgent_days BETWEEN 1 AND 365),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, code),
  CHECK (urgent_days <= routine_days)
);
CREATE TABLE IF NOT EXISTS clinic_referrals (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  specialty_clinic_id INTEGER NOT NULL REFERENCES specialty_clinics(id),
  priority TEXT NOT NULL CHECK (priority IN ('routine','urgent')),
  reason TEXT NOT NULL,                                  -- as typed by the referrer; never in the activity log
  status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','accepted','booked','closed','declined','cancelled')),
  referred_by INTEGER REFERENCES users(id),
  referred_at TEXT NOT NULL,                             -- clinic time
  decided_by INTEGER REFERENCES users(id),
  decided_at TEXT,
  visit_id INTEGER REFERENCES visits(id),                -- the planned outpatient visit, once booked
  session_id INTEGER,                                    -- 0.97: the clinic session the visit was booked into, if any
  slot_time TEXT,                                        -- 0.97: and its slot, HH:MM
  referral_letter_id INTEGER REFERENCES letters(id),     -- 0.98: the referral letter, once written
  outcome_letter_id INTEGER REFERENCES letters(id),      -- 0.98: the letter back to the referrer, once written
  booked_at TEXT,
  bookings INTEGER NOT NULL DEFAULT 0,
  outcome TEXT NOT NULL DEFAULT '' CHECK (outcome IN ('','follow_up','discharged','admitted','referred_on')),
  end_reason TEXT NOT NULL DEFAULT '',                   -- a code from the decline or cancel list
  seen_at TEXT,
  closed_by INTEGER REFERENCES users(id),
  closed_at TEXT,
  CHECK (status != 'booked' OR visit_id IS NOT NULL),
  CHECK ((session_id IS NULL) = (slot_time IS NULL)),
  CHECK ((status = 'closed') = (outcome != '')),
  CHECK (status != 'closed' OR seen_at IS NOT NULL),
  CHECK ((status IN ('declined','cancelled')) = (end_reason != ''))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_clinic_ref_open ON clinic_referrals(clinic_id, patient_id, specialty_clinic_id)
  WHERE status IN ('waiting','accepted','booked');
CREATE INDEX IF NOT EXISTS idx_clinic_ref_list ON clinic_referrals(clinic_id, specialty_clinic_id, status);

-- 0.97: clinic sessions of the specialty clinics: a day, a start and end time and a slot length, which give its slots
CREATE TABLE IF NOT EXISTS specialty_sessions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  specialty_clinic_id INTEGER NOT NULL REFERENCES specialty_clinics(id),
  day TEXT NOT NULL,                                     -- YYYY-MM-DD, clinic time
  start_time TEXT NOT NULL,                              -- HH:MM
  end_time TEXT NOT NULL,                                -- HH:MM, after the start
  slot_minutes INTEGER NOT NULL CHECK (slot_minutes BETWEEN 5 AND 240),
  provider_id INTEGER REFERENCES providers(id),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','cancelled')),
  cancel_reason TEXT NOT NULL DEFAULT '',
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (end_time > start_time),
  CHECK ((status = 'cancelled') = (cancel_reason != '')),
  UNIQUE (specialty_clinic_id, day, start_time)
);
CREATE INDEX IF NOT EXISTS idx_specialty_sessions_day ON specialty_sessions(clinic_id, specialty_clinic_id, day);

-- 0.99: problem list and disease registers (services/problems.py)
CREATE TABLE IF NOT EXISTS patient_problems (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  code TEXT NOT NULL,                                    -- ICD-10, for example E11.9
  title TEXT NOT NULL,
  onset TEXT,                                            -- YYYY-MM-DD, when it began, if known
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','resolved')),
  resolved_on TEXT,
  recorded_by INTEGER REFERENCES users(id),
  recorded_at TEXT NOT NULL,                             -- clinic time
  CHECK ((status = 'resolved') = (resolved_on IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_patient_problems_patient ON patient_problems(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_patient_problems_code ON patient_problems(clinic_id, code, status);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_problem_per_code ON patient_problems(clinic_id, patient_id, code) WHERE status = 'active';
CREATE TABLE IF NOT EXISTS register_settings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  register TEXT NOT NULL CHECK (register IN ('diabetes','hypertension','asthma','copd')),
  months INTEGER NOT NULL CHECK (months BETWEEN 1 AND 60),
  bp_sys_target INTEGER CHECK (bp_sys_target BETWEEN 80 AND 220),      -- 0.100: the clinic's own targets; none are built in
  bp_dia_target INTEGER CHECK (bp_dia_target BETWEEN 40 AND 140),
  hba1c_target INTEGER CHECK (hba1c_target BETWEEN 20 AND 200),        -- mmol/mol (IFCC)
  UNIQUE (clinic_id, register)
);
CREATE TABLE IF NOT EXISTS register_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  register TEXT NOT NULL CHECK (register IN ('diabetes','hypertension','asthma','copd')),
  reviewed_on TEXT NOT NULL,
  reviewed_by INTEGER REFERENCES users(id),
  systolic INTEGER CHECK (systolic BETWEEN 50 AND 300),                -- 0.100: readings taken at the review, all optional
  diastolic INTEGER CHECK (diastolic BETWEEN 20 AND 200),
  hba1c INTEGER CHECK (hba1c BETWEEN 15 AND 250),                      -- mmol/mol (IFCC)
  peak_flow INTEGER CHECK (peak_flow BETWEEN 30 AND 1000),             -- litres a minute
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((systolic IS NULL) = (diastolic IS NULL)),
  CHECK (systolic IS NULL OR systolic > diastolic),
  UNIQUE (clinic_id, patient_id, register, reviewed_on)
);
CREATE INDEX IF NOT EXISTS idx_register_reviews_patient ON register_reviews(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS drg_rules (                   -- 0.105: the clinic's own rules, a diagnosis (ICD-10 code or category) to a tariff group
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  dx TEXT NOT NULL,
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, dx, code_id)
);
CREATE INDEX IF NOT EXISTS idx_drg_rules_dx ON drg_rules(clinic_id, dx);

-- 0.106 ward medicine rounds. A medicine from an issued prescription is put on the round for a person who is here in a bed visit, with the times of day it
-- is due. Each due dose is recorded once as given, held, refused or missed (the last three with a coded reason). A controlled medicine given has a
-- witness. Nothing is deleted: a wrong dose is struck out with a coded reason and stays. Nothing typed is stored here.
CREATE TABLE IF NOT EXISTS ward_med_orders (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  prescription_item_id INTEGER NOT NULL REFERENCES prescription_items(id),
  schedule TEXT NOT NULL DEFAULT 'times' CHECK (schedule IN ('times','prn')),   -- 0.108: at set times of day, or as needed
  times TEXT NOT NULL DEFAULT '',
  max_per_day INTEGER,                                    -- 0.108: as needed: the most doses in any 24 hours
  min_gap_minutes INTEGER,                                -- 0.108: as needed: the least time between two doses
  starts_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','stopped')),
  started_by INTEGER REFERENCES users(id),
  stopped_at TEXT,
  stopped_by INTEGER REFERENCES users(id),
  stop_reason TEXT NOT NULL DEFAULT '' CHECK (stop_reason IN ('','course_done','changed','doctor_stopped','reaction','entered_wrongly','visit_ended','rx_cancelled')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((schedule = 'times' AND length(times) BETWEEN 5 AND 35 AND max_per_day IS NULL AND min_gap_minutes IS NULL)
         OR (schedule = 'prn' AND times = '' AND max_per_day IS NOT NULL AND min_gap_minutes IS NOT NULL
             AND max_per_day BETWEEN 1 AND 24 AND min_gap_minutes BETWEEN 15 AND 1440)),
  CHECK ((status = 'active' AND stopped_at IS NULL AND stop_reason = '')
         OR (status = 'stopped' AND stopped_at IS NOT NULL AND stopped_at >= starts_at AND stop_reason != ''))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_round_per_item ON ward_med_orders(prescription_item_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_ward_med_orders_patient ON ward_med_orders(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_ward_med_orders_visit ON ward_med_orders(clinic_id, visit_id, status);
CREATE TABLE IF NOT EXISTS ward_med_doses (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  order_id INTEGER NOT NULL REFERENCES ward_med_orders(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  due_at TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('given','held','refused','missed')),
  reason TEXT NOT NULL DEFAULT '' CHECK (reason IN ('','nil_by_mouth','asleep','away','unwell','not_available','clinical_hold','declined','other')),
  given_at TEXT NOT NULL,
  prn_reason TEXT NOT NULL DEFAULT '' CHECK (prn_reason IN ('','pain','nausea','fever','agitation','breathlessness','sleep','other')),  -- 0.108
  recorded_by INTEGER REFERENCES users(id),
  witness_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((outcome = 'given' AND reason = '') OR (outcome != 'given' AND reason != '')),
  CHECK (prn_reason = '' OR outcome = 'given'),
  CHECK (witness_by IS NULL OR (outcome = 'given' AND witness_by != recorded_by)),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_dose ON ward_med_doses(order_id, due_at) WHERE void_reason = '';
CREATE INDEX IF NOT EXISTS idx_ward_med_doses_patient ON ward_med_doses(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_ward_med_doses_order ON ward_med_doses(clinic_id, order_id, due_at);

-- 0.107 medicine batches. Which delivery (batch) each dispense was taken from, with the batch number and expiry copied, so a recall can find who
-- received a batch. A dispense taken from two batches has two rows.
CREATE TABLE IF NOT EXISTS dispense_batches (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  dispense_id INTEGER NOT NULL REFERENCES dispenses(id),
  batch_move_id INTEGER NOT NULL REFERENCES stock_moves(id),
  use_move_id INTEGER NOT NULL REFERENCES stock_moves(id),
  qty INTEGER NOT NULL CHECK (qty > 0),
  batch_no TEXT,
  expires_on TEXT,
  UNIQUE (dispense_id, batch_move_id)
);
CREATE INDEX IF NOT EXISTS idx_dispense_batches_batch ON dispense_batches(clinic_id, batch_move_id);

-- 0.114: the waiting list for surgery. One row is one person waiting for one procedure, with a priority (FSSA clinical guide: P1a within 24
-- hours, P1b within 72 hours, P2 within a month, P3 within three months, P4 can wait longer), until a theatre case is booked or the entry is removed.
CREATE TABLE IF NOT EXISTS surgery_waiting (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  procedure_name TEXT NOT NULL CHECK (length(procedure_name) BETWEEN 1 AND 120),
  priority TEXT NOT NULL CHECK (priority IN ('p1a','p1b','p2','p3','p4')),
  priority_set_on TEXT NOT NULL,
  surgeon_provider_id INTEGER REFERENCES providers(id),
  note TEXT NOT NULL DEFAULT '',
  listed_on TEXT NOT NULL,
  listed_by INTEGER REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','booked','removed')),
  case_id INTEGER REFERENCES theatre_cases(id),
  booked_at TEXT,
  removed_reason TEXT NOT NULL DEFAULT '' CHECK (removed_reason IN ('','done','no_longer_needed','declined','elsewhere','died','other')),
  removed_at TEXT,
  removed_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (priority_set_on >= listed_on),
  CHECK ((status = 'waiting' AND case_id IS NULL AND booked_at IS NULL AND removed_reason = '' AND removed_at IS NULL)
      OR (status = 'booked' AND case_id IS NOT NULL AND booked_at IS NOT NULL AND removed_reason = '' AND removed_at IS NULL)
      OR (status = 'removed' AND case_id IS NULL AND removed_reason != '' AND removed_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_surgery_waiting_clinic ON surgery_waiting(clinic_id, status, priority);
CREATE INDEX IF NOT EXISTS idx_surgery_waiting_patient ON surgery_waiting(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_surgery_waiting_case ON surgery_waiting(case_id);

-- 0.115: antenatal care. One pregnancy per row, with its expected date of delivery (from the first day of the last period, plus 280 days, or from a
-- scan), and one row per antenatal contact with its readings. A wrong contact is struck out and kept.
CREATE TABLE IF NOT EXISTS pregnancies (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  lmp TEXT,
  edd TEXT NOT NULL,
  edd_source TEXT NOT NULL CHECK (edd_source IN ('lmp','scan')),
  gravida INTEGER NOT NULL CHECK (gravida BETWEEN 1 AND 30),
  para INTEGER NOT NULL CHECK (para BETWEEN 0 AND 29 AND para < gravida),
  risk_note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'ongoing' CHECK (status IN ('ongoing','ended')),
  outcome TEXT NOT NULL DEFAULT '' CHECK (outcome IN ('','live_birth','stillbirth','miscarriage','termination','ectopic','other')),
  ended_on TEXT,
  booked_on TEXT NOT NULL,
  booked_by INTEGER REFERENCES users(id),
  ended_by INTEGER REFERENCES users(id),
  on_cotrimoxazole INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((edd_source = 'lmp' AND lmp IS NOT NULL) OR edd_source = 'scan'),
  CHECK ((status = 'ongoing' AND outcome = '' AND ended_on IS NULL) OR (status = 'ended' AND outcome != '' AND ended_on IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_pregnancies_patient ON pregnancies(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_pregnancies_clinic ON pregnancies(clinic_id, status, edd);
CREATE TABLE IF NOT EXISTS anc_contacts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  pregnancy_id INTEGER NOT NULL REFERENCES pregnancies(id),
  seen_on TEXT NOT NULL,
  gestation_days INTEGER NOT NULL CHECK (gestation_days BETWEEN 0 AND 315),
  systolic INTEGER NOT NULL CHECK (systolic BETWEEN 50 AND 260),
  diastolic INTEGER NOT NULL CHECK (diastolic BETWEEN 30 AND 180 AND diastolic < systolic),
  weight_tenths INTEGER CHECK (weight_tenths IS NULL OR weight_tenths BETWEEN 300 AND 2500),
  fundal_cm INTEGER CHECK (fundal_cm IS NULL OR fundal_cm BETWEEN 10 AND 50),
  fetal_heart INTEGER CHECK (fetal_heart IS NULL OR fetal_heart BETWEEN 60 AND 220),
  urine_protein TEXT NOT NULL DEFAULT '' CHECK (urine_protein IN ('','negative','trace','plus1','plus2','plus3')),
  note TEXT NOT NULL DEFAULT '',
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_anc_contacts_patient ON anc_contacts(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_anc_contacts_pregnancy ON anc_contacts(clinic_id, pregnancy_id, seen_on);

-- 0.116: the delivery and birth record. One delivery per pregnancy, with the babies born at it. Recording it ends the pregnancy.
CREATE TABLE IF NOT EXISTS deliveries (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  pregnancy_id INTEGER NOT NULL UNIQUE REFERENCES pregnancies(id),
  delivered_at TEXT NOT NULL,
  gestation_days INTEGER NOT NULL CHECK (gestation_days BETWEEN 140 AND 315),
  mode TEXT NOT NULL CHECK (mode IN ('vaginal','vacuum','forceps','breech','caesarean_planned','caesarean_emergency')),
  blood_loss_ml INTEGER NOT NULL CHECK (blood_loss_ml BETWEEN 0 AND 10000),
  perineum TEXT NOT NULL DEFAULT '' CHECK (perineum IN ('','intact','first','second','third','fourth','episiotomy')),
  attendant_provider_id INTEGER REFERENCES providers(id),
  note TEXT NOT NULL DEFAULT '',
  recorded_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (mode NOT IN ('caesarean_planned','caesarean_emergency') OR perineum IN ('','intact'))
);
CREATE INDEX IF NOT EXISTS idx_deliveries_patient ON deliveries(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_deliveries_clinic ON deliveries(clinic_id, delivered_at);
CREATE TABLE IF NOT EXISTS births (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  delivery_id INTEGER NOT NULL REFERENCES deliveries(id),
  baby_order INTEGER NOT NULL CHECK (baby_order BETWEEN 1 AND 6),
  sex TEXT NOT NULL CHECK (sex IN ('female','male','unknown')),
  outcome TEXT NOT NULL CHECK (outcome IN ('live','stillbirth')),
  weight_g INTEGER NOT NULL CHECK (weight_g BETWEEN 300 AND 7000),
  apgar1 INTEGER CHECK (apgar1 IS NULL OR apgar1 BETWEEN 0 AND 10),
  apgar5 INTEGER CHECK (apgar5 IS NULL OR apgar5 BETWEEN 0 AND 10),
  resuscitated INTEGER NOT NULL DEFAULT 0 CHECK (resuscitated IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (delivery_id, baby_order),
  CHECK ((outcome = 'live' AND apgar1 IS NOT NULL AND apgar5 IS NOT NULL) OR (outcome = 'stillbirth' AND apgar1 IS NULL AND apgar5 IS NULL AND resuscitated IN (0,1)))
);
CREATE INDEX IF NOT EXISTS idx_births_patient ON births(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_births_delivery ON births(clinic_id, delivery_id);

-- 0.117: immunisations. A clinic keeps its own schedule (each dose of each vaccine and the age it is due at), because national schedules differ and
-- change; nothing is shipped. Each dose given is recorded with its batch, and a wrong one is struck out and kept.
CREATE TABLE IF NOT EXISTS vaccine_doses (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  vaccine TEXT NOT NULL CHECK (length(vaccine) BETWEEN 1 AND 60),
  dose_label TEXT NOT NULL CHECK (length(dose_label) BETWEEN 1 AND 30),
  due_age_days INTEGER NOT NULL CHECK (due_age_days BETWEEN 0 AND 36500),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, vaccine, dose_label)
);
CREATE TABLE IF NOT EXISTS immunisations (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  dose_id INTEGER NOT NULL REFERENCES vaccine_doses(id),
  given_on TEXT NOT NULL,
  batch_no TEXT NOT NULL DEFAULT '' CHECK (length(batch_no) <= 40),
  site TEXT NOT NULL DEFAULT '' CHECK (site IN ('','left_arm','right_arm','left_thigh','right_thigh','oral','other')),
  given_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_immunisations_patient ON immunisations(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_immunisations_dose ON immunisations(clinic_id, dose_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_immunisations_live ON immunisations(clinic_id, patient_id, dose_id) WHERE void_reason = '';

-- 0.119: postnatal care. Contacts after a delivery recorded here, checked against the WHO 2022 schedule (first 24 hours, 48 to 72 hours, 7 to 14
-- days, week six). A wrong contact is struck out and kept.
CREATE TABLE IF NOT EXISTS postnatal_contacts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  delivery_id INTEGER NOT NULL REFERENCES deliveries(id),
  seen_on TEXT NOT NULL,
  day_after_birth INTEGER NOT NULL CHECK (day_after_birth BETWEEN 0 AND 42),
  systolic INTEGER NOT NULL CHECK (systolic BETWEEN 50 AND 260),
  diastolic INTEGER NOT NULL CHECK (diastolic BETWEEN 30 AND 180 AND diastolic < systolic),
  temp_tenths INTEGER CHECK (temp_tenths IS NULL OR temp_tenths BETWEEN 340 AND 430),
  bleeding TEXT NOT NULL DEFAULT '' CHECK (bleeding IN ('','normal','heavy')),
  feeding TEXT NOT NULL DEFAULT '' CHECK (feeding IN ('','exclusive','mixed','formula','none')),
  mood_concern INTEGER NOT NULL DEFAULT 0 CHECK (mood_concern IN (0,1)),
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 300),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_postnatal_patient ON postnatal_contacts(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_postnatal_delivery ON postnatal_contacts(clinic_id, delivery_id, seen_on);

-- 0.120: newborn checks. Checks of a baby in its first 28 days, with the signs of severe illness in young infants used in WHO guidance.
CREATE TABLE IF NOT EXISTS newborn_checks (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  seen_on TEXT NOT NULL,
  day_of_life INTEGER NOT NULL CHECK (day_of_life BETWEEN 0 AND 28),
  weight_g INTEGER CHECK (weight_g IS NULL OR weight_g BETWEEN 300 AND 7000),
  temp_tenths INTEGER CHECK (temp_tenths IS NULL OR temp_tenths BETWEEN 340 AND 430),
  resp_rate INTEGER CHECK (resp_rate IS NULL OR resp_rate BETWEEN 10 AND 150),
  feeding TEXT NOT NULL CHECK (feeding IN ('well','difficult','not_feeding')),
  jaundice TEXT NOT NULL DEFAULT '' CHECK (jaundice IN ('','none','face','body')),
  cord TEXT NOT NULL DEFAULT '' CHECK (cord IN ('','clean','red')),
  convulsions INTEGER NOT NULL DEFAULT 0 CHECK (convulsions IN (0,1)),
  lethargy INTEGER NOT NULL DEFAULT 0 CHECK (lethargy IN (0,1)),
  chest_indrawing INTEGER NOT NULL DEFAULT 0 CHECK (chest_indrawing IN (0,1)),
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 300),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_newborn_checks_patient ON newborn_checks(clinic_id, patient_id, seen_on);

-- 0.123: family planning. Each visit records the client type, the method chosen, continued or stopped, any supply given and the return date.
CREATE TABLE IF NOT EXISTS fp_visits (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  seen_on TEXT NOT NULL,
  client_type TEXT NOT NULL CHECK (client_type IN ('new','continuing','restart')),
  method TEXT NOT NULL CHECK (method IN ('pill_combined','pill_progestogen','injectable','implant','patch','vaginal_ring','iud_copper','iud_hormonal',
                                         'condom_male','condom_female','emergency','lam','fertility_awareness','withdrawal','sterilisation_female',
                                         'vasectomy')),
  stopped INTEGER NOT NULL DEFAULT 0 CHECK (stopped IN (0,1)),
  stop_reason TEXT NOT NULL DEFAULT '' CHECK (stop_reason IN ('','side_effects','wants_pregnancy','pregnant','switching','other')),
  quantity INTEGER CHECK (quantity IS NULL OR quantity BETWEEN 1 AND 1000),
  return_on TEXT,
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 300),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((stopped = 1 AND stop_reason != '' AND quantity IS NULL AND return_on IS NULL) OR (stopped = 0 AND stop_reason = '')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_fp_visits_patient ON fp_visits(clinic_id, patient_id, seen_on);
-- 0.131 hospital billing: a tariff group's price from a given day. No row means the group's own price.
CREATE TABLE IF NOT EXISTS tariff_prices (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  effective_from TEXT NOT NULL,
  fee_p INTEGER NOT NULL CHECK (fee_p >= 0),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (code_id, effective_from)
);
CREATE INDEX IF NOT EXISTS idx_tariff_prices_code ON tariff_prices(clinic_id, code_id, effective_from);

-- 0.132 bed charges: a ward's daily rate from a given day. No row means the ward's own rate (ward_rates).
CREATE TABLE IF NOT EXISTS ward_rate_changes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  effective_from TEXT NOT NULL,
  daily_rate_p INTEGER NOT NULL CHECK (daily_rate_p >= 0),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (ward_id, effective_from)
);
CREATE INDEX IF NOT EXISTS idx_ward_rate_changes_ward ON ward_rate_changes(clinic_id, ward_id, effective_from);

-- 0.196 bed charges: a rate for one bed from a given day (a private room, a bed with a monitor). No row means the ward's rate applies.
CREATE TABLE IF NOT EXISTS bed_rate_changes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  bed_id INTEGER NOT NULL REFERENCES beds(id),
  effective_from TEXT NOT NULL,
  daily_rate_p INTEGER NOT NULL CHECK (daily_rate_p >= 0),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (bed_id, effective_from)
);
CREATE INDEX IF NOT EXISTS idx_bed_rate_changes_bed ON bed_rate_changes(clinic_id, bed_id, effective_from);

-- 0.134 hospital billing: a payer's price for a tariff group from a given day. No row means the payer's single price (payer_fees).
CREATE TABLE IF NOT EXISTS payer_fee_changes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  payer_id INTEGER NOT NULL REFERENCES payers(id),
  code_id INTEGER NOT NULL REFERENCES procedure_codes(id),
  effective_from TEXT NOT NULL,
  fee_p INTEGER NOT NULL CHECK (fee_p >= 0),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (payer_id, code_id, effective_from)
);
CREATE INDEX IF NOT EXISTS idx_payer_fee_changes_lookup ON payer_fee_changes(clinic_id, payer_id, code_id, effective_from);


-- 0.124: supplies from stock. A family planning method can be linked to the stock item it is given from; a supply given at a visit is taken
-- from stock (soonest expiry first, never expired or recalled), and each move is kept against the visit so a struck-out visit can put it back.
CREATE TABLE IF NOT EXISTS fp_method_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  method TEXT NOT NULL,
  stock_item_id INTEGER NOT NULL REFERENCES stock_items(id),
  UNIQUE (clinic_id, method)
);
CREATE TABLE IF NOT EXISTS fp_visit_moves (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  visit_id INTEGER NOT NULL REFERENCES fp_visits(id),
  move_id INTEGER NOT NULL REFERENCES stock_moves(id),
  UNIQUE (move_id)
);
CREATE INDEX IF NOT EXISTS idx_fp_visit_moves_visit ON fp_visit_moves(clinic_id, visit_id);

-- 0.125: child welfare (under-five) visits: weight, length or height, arm circumference (MUAC) for 6 to 59 months, oedema, vitamin A, deworming.
CREATE TABLE IF NOT EXISTS cwc_visits (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  seen_on TEXT NOT NULL,
  age_days INTEGER NOT NULL CHECK (age_days BETWEEN 0 AND 1825),
  weight_g INTEGER CHECK (weight_g IS NULL OR weight_g BETWEEN 300 AND 40000),
  length_mm INTEGER CHECK (length_mm IS NULL OR length_mm BETWEEN 300 AND 1300),
  muac_mm INTEGER CHECK (muac_mm IS NULL OR muac_mm BETWEEN 50 AND 250),
  oedema INTEGER NOT NULL DEFAULT 0 CHECK (oedema IN (0,1)),
  vitamin_a INTEGER NOT NULL DEFAULT 0 CHECK (vitamin_a IN (0,1)),
  deworming INTEGER NOT NULL DEFAULT 0 CHECK (deworming IN (0,1)),
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 300),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_cwc_visits_patient ON cwc_visits(clinic_id, patient_id, seen_on);

-- 0.126: the TB treatment register. One case per course of treatment, with how it is classified (site, whether a test confirmed it, history of
-- treatment before, HIV status), the bacteriological tests during it, and one outcome from the WHO list. One open case per person at a time.
CREATE TABLE IF NOT EXISTS tb_cases (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  registered_on TEXT NOT NULL,
  started_on TEXT NOT NULL,
  site TEXT NOT NULL CHECK (site IN ('pulmonary','extrapulmonary')),
  confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0,1)),
  history TEXT NOT NULL CHECK (history IN ('new','relapse','after_failure','after_lost','other_previous')),
  hiv TEXT NOT NULL DEFAULT 'unknown' CHECK (hiv IN ('positive','negative','unknown')),
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 300),
  outcome TEXT NOT NULL DEFAULT '' CHECK (outcome IN ('','cured','completed','failed','died','lost','not_evaluated')),
  outcome_on TEXT,
  outcome_by INTEGER REFERENCES users(id),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((outcome = '' AND outcome_on IS NULL) OR (outcome != '' AND outcome_on IS NOT NULL)),
  CHECK (outcome != 'cured' OR (confirmed = 1 AND site = 'pulmonary')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_tb_cases_patient ON tb_cases(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_tb_cases_registered ON tb_cases(clinic_id, registered_on);
CREATE UNIQUE INDEX IF NOT EXISTS uq_tb_cases_open ON tb_cases(clinic_id, patient_id) WHERE outcome = '' AND void_reason = '';

CREATE TABLE IF NOT EXISTS tb_tests (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES tb_cases(id),
  tested_on TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('microscopy','molecular','culture','lf_lam')),
  result TEXT NOT NULL CHECK (result IN ('positive','negative')),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_tb_tests_case ON tb_tests(clinic_id, case_id, tested_on);

-- 0.127: the TB treatment card. One row per day a dose was taken on a case, with how it was taken (seen by a health worker, by a treatment
-- supporter, on video, or taken alone). One standing dose per case per day.
CREATE TABLE IF NOT EXISTS tb_doses (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES tb_cases(id),
  given_on TEXT NOT NULL,
  how TEXT NOT NULL CHECK (how IN ('staff','supporter','video','self')),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_tb_doses_case ON tb_doses(clinic_id, case_id, given_on);
CREATE UNIQUE INDEX IF NOT EXISTS uq_tb_doses_day ON tb_doses(clinic_id, case_id, given_on) WHERE void_reason = '';

-- 0.128: TB contact tracing. The household contacts of a TB case: name, age in years, the screening result, and TB preventive treatment.
-- A contact may also be linked to a patient record here.
CREATE TABLE IF NOT EXISTS tb_contacts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES tb_cases(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
  age_years INTEGER NOT NULL CHECK (age_years BETWEEN 0 AND 120),
  contact_patient_id INTEGER REFERENCES patients(id),
  screened_on TEXT,
  screen TEXT NOT NULL DEFAULT '' CHECK (screen IN ('','no_signs','signs_referred','active_tb')),
  preventive TEXT NOT NULL DEFAULT '' CHECK (preventive IN ('','started','completed','declined','contraindicated','not_given')),
  preventive_on TEXT,
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((screen = '' AND screened_on IS NULL) OR (screen != '' AND screened_on IS NOT NULL)),
  CHECK ((preventive = '' AND preventive_on IS NULL) OR (preventive != '' AND preventive_on IS NOT NULL)),
  CHECK (preventive = '' OR screen != ''),
  CHECK (preventive NOT IN ('started','completed') OR screen = 'no_signs'),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_tb_contacts_case ON tb_contacts(clinic_id, case_id);

-- 0.129: the malaria test-and-treat register. One row per suspected case seen on a day: the test (RDT, microscopy or none), the result, how
-- severe, the treatment and whether the person was referred. One standing case per person per day.
CREATE TABLE IF NOT EXISTS malaria_cases (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  seen_on TEXT NOT NULL,
  age_years INTEGER CHECK (age_years IS NULL OR age_years BETWEEN 0 AND 130),
  pregnant INTEGER NOT NULL DEFAULT 0 CHECK (pregnant IN (0,1)),
  test TEXT NOT NULL CHECK (test IN ('rdt','microscopy','none')),
  result TEXT NOT NULL CHECK (result IN ('positive','negative','not_done')),
  severity TEXT NOT NULL DEFAULT '' CHECK (severity IN ('','uncomplicated','severe')),
  treatment TEXT NOT NULL CHECK (treatment IN ('act','artesunate_injection','artemether_injection','rectal_artesunate','other_antimalarial','none')),
  referred INTEGER NOT NULL DEFAULT 0 CHECK (referred IN (0,1)),
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 300),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((test = 'none') = (result = 'not_done')),
  CHECK ((result = 'negative') = (severity = '')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_malaria_cases_seen ON malaria_cases(clinic_id, seen_on);
CREATE INDEX IF NOT EXISTS idx_malaria_cases_patient ON malaria_cases(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_malaria_cases_day ON malaria_cases(clinic_id, patient_id, seen_on) WHERE void_reason = '';

-- 0.139: intermittent preventive treatment of malaria in pregnancy with sulfadoxine-pyrimethamine (IPTp-SP). One row per dose given in a pregnancy.
CREATE TABLE IF NOT EXISTS iptp_doses (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  pregnancy_id INTEGER NOT NULL REFERENCES pregnancies(id),
  given_on TEXT NOT NULL,
  gestation_days INTEGER NOT NULL CHECK (gestation_days BETWEEN 91 AND 315),
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_iptp_doses_pregnancy ON iptp_doses(clinic_id, pregnancy_id, given_on);
CREATE INDEX IF NOT EXISTS idx_iptp_doses_patient ON iptp_doses(clinic_id, patient_id);

-- 0.140: malaria supplies from stock. A manager links each kind of malaria supply (the RDT kit, each antimalarial, SP for IPTp) to a stock item
-- and how many units one use takes. Recording a case or an SP dose then takes them from stock, soonest expiry first, and the moves are kept.
CREATE TABLE IF NOT EXISTS malaria_stock_links (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL CHECK (kind IN ('rdt','act','artesunate_injection','artemether_injection','rectal_artesunate','sp')),
  stock_item_id INTEGER NOT NULL REFERENCES stock_items(id),
  quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 100),
  UNIQUE (clinic_id, kind)
);
CREATE TABLE IF NOT EXISTS malaria_case_moves (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES malaria_cases(id),
  move_id INTEGER NOT NULL REFERENCES stock_moves(id),
  kind TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_malaria_case_moves_case ON malaria_case_moves(clinic_id, case_id);
CREATE TABLE IF NOT EXISTS iptp_dose_moves (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  dose_id INTEGER NOT NULL REFERENCES iptp_doses(id),
  move_id INTEGER NOT NULL REFERENCES stock_moves(id)
);
CREATE INDEX IF NOT EXISTS idx_iptp_dose_moves_dose ON iptp_dose_moves(clinic_id, dose_id);

-- 0.141: the maternity early warning score (MEWS). One set of six readings for a woman who is pregnant or within 42 days of a birth here, with the
-- score worked out from the national MEWS bands (antenatal, or postnatal with its own pulse bands) and whether a midwife or clinician was concerned.
CREATE TABLE IF NOT EXISTS mews_readings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  period TEXT NOT NULL CHECK (period IN ('antenatal','postnatal')),
  pregnancy_id INTEGER NOT NULL REFERENCES pregnancies(id),
  taken_at TEXT NOT NULL,
  resp_rate INTEGER NOT NULL CHECK (resp_rate BETWEEN 1 AND 80),
  spo2 INTEGER NOT NULL CHECK (spo2 BETWEEN 50 AND 100),
  temp_tenths INTEGER NOT NULL CHECK (temp_tenths BETWEEN 300 AND 450),
  pulse INTEGER NOT NULL CHECK (pulse BETWEEN 20 AND 300),
  systolic INTEGER NOT NULL CHECK (systolic BETWEEN 40 AND 300),
  diastolic INTEGER NOT NULL CHECK (diastolic BETWEEN 20 AND 200 AND diastolic < systolic),
  concern INTEGER NOT NULL DEFAULT 0 CHECK (concern IN (0,1)),
  score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 12),
  recorded_by INTEGER REFERENCES users(id),
  pulse_chart TEXT NOT NULL DEFAULT '' CHECK (pulse_chart IN ('','antenatal','postnatal')),   -- 0.212: the pulse bands it was scored on ('' before 0.212)
  chart TEXT NOT NULL DEFAULT '' CHECK (chart IN ('','clinic')),   -- 0.214: '' the built-in bands, 'clinic' the clinic's own chart
  parts TEXT NOT NULL DEFAULT '',   -- 0.214: the points of each reading as scored, such as resp_rate:0,spo2:1,...
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_mews_readings_patient ON mews_readings(clinic_id, patient_id, taken_at);

-- 0.142: the death register. One standing record of a death per person, laid out as the WHO international form of medical certificate of cause of
-- death (the fields of WHO's DORIS exchange format): Part 1, the chain of conditions from the immediate cause (line a) down to the underlying cause,
-- each with the time from onset to death; Part 2, other conditions that contributed; the manner of death; external causes; surgery; autopsy;
-- pregnancy for women of reproductive age; and details for a baby who died before age one.
CREATE TABLE IF NOT EXISTS deaths (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  died_at TEXT NOT NULL,
  place TEXT NOT NULL CHECK (place IN ('here','other_facility','home','other')),
  cause_a TEXT NOT NULL CHECK (cause_a != ''),
  interval_a TEXT NOT NULL DEFAULT '',
  cause_b TEXT NOT NULL DEFAULT '',
  interval_b TEXT NOT NULL DEFAULT '',
  cause_c TEXT NOT NULL DEFAULT '',
  interval_c TEXT NOT NULL DEFAULT '',
  cause_d TEXT NOT NULL DEFAULT '',
  interval_d TEXT NOT NULL DEFAULT '',
  other_conditions TEXT NOT NULL DEFAULT '',
  manner TEXT NOT NULL CHECK (manner IN ('disease','accident','self_harm','assault','legal_intervention','war','undetermined','pending','unknown')),
  external_on TEXT,
  external_how TEXT NOT NULL DEFAULT '',
  external_place TEXT NOT NULL DEFAULT '' CHECK (external_place IN ('','home','residential','school','sports','street','trade','industrial','farm','other','unknown')),
  surgery TEXT NOT NULL CHECK (surgery IN ('no','yes','unknown')),
  surgery_on TEXT,
  surgery_reason TEXT NOT NULL DEFAULT '',
  autopsy TEXT NOT NULL CHECK (autopsy IN ('no','yes','unknown')),
  autopsy_used TEXT NOT NULL DEFAULT '' CHECK (autopsy_used IN ('','no','yes','unknown')),
  was_pregnant TEXT NOT NULL DEFAULT '' CHECK (was_pregnant IN ('','no','yes','unknown')),
  pregnancy_timing TEXT NOT NULL DEFAULT '' CHECK (pregnancy_timing IN ('','at_death','within_42_days','43_days_to_1_year','over_1_year','unknown')),
  pregnancy_contributed TEXT NOT NULL DEFAULT '' CHECK (pregnancy_contributed IN ('','no','yes','unknown')),
  multiple_birth TEXT NOT NULL DEFAULT '' CHECK (multiple_birth IN ('','no','yes','unknown')),
  birth_weight_g INTEGER CHECK (birth_weight_g IS NULL OR birth_weight_g BETWEEN 200 AND 7000),
  birth_weeks INTEGER CHECK (birth_weeks IS NULL OR birth_weeks BETWEEN 20 AND 45),
  mother_age INTEGER CHECK (mother_age IS NULL OR mother_age BETWEEN 10 AND 70),
  age_days INTEGER CHECK (age_days IS NULL OR age_days >= 0),
  certified_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL)),
  CHECK ((was_pregnant = 'yes') = (pregnancy_timing != '')),
  CHECK (pregnancy_contributed = '' OR was_pregnant = 'yes'),
  CHECK (surgery = 'yes' OR (surgery_on IS NULL AND surgery_reason = '')),
  CHECK (autopsy = 'yes' OR autopsy_used = ''),
  CHECK (manner IN ('accident','self_harm','assault','legal_intervention','war') OR (external_on IS NULL AND external_how = '' AND external_place = ''))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_deaths_standing ON deaths(clinic_id, patient_id) WHERE void_reason = '';
CREATE INDEX IF NOT EXISTS idx_deaths_died ON deaths(clinic_id, died_at);

-- 0.143: the WHO Labour Care Guide. A labour record starts in the active first stage (from 5 cm) of a pregnancy going on here; observations are
-- recorded against it, each row holding whichever readings were taken at that time. The birth itself is still recorded as a delivery (0.116).
CREATE TABLE IF NOT EXISTS labour_records (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  pregnancy_id INTEGER NOT NULL REFERENCES pregnancies(id),
  active_from TEXT NOT NULL,
  membranes_at TEXT,
  risk_factors TEXT NOT NULL DEFAULT '',
  second_stage_from TEXT,
  stopped_at TEXT,
  stop_reason TEXT NOT NULL DEFAULT '' CHECK (stop_reason IN ('','transferred','not_in_labour','wrong_person','other')),
  started_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((stopped_at IS NULL) = (stop_reason = ''))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_labour_records_open ON labour_records(clinic_id, pregnancy_id) WHERE stop_reason = '';
CREATE INDEX IF NOT EXISTS idx_labour_records_patient ON labour_records(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS labour_observations (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  labour_id INTEGER NOT NULL REFERENCES labour_records(id),
  taken_at TEXT NOT NULL,
  companion TEXT NOT NULL DEFAULT '' CHECK (companion IN ('','Y','N','D')),
  pain_relief TEXT NOT NULL DEFAULT '' CHECK (pain_relief IN ('','Y','N','D')),
  oral_fluid TEXT NOT NULL DEFAULT '' CHECK (oral_fluid IN ('','Y','N','D')),
  posture TEXT NOT NULL DEFAULT '' CHECK (posture IN ('','SP','MO')),
  fhr INTEGER CHECK (fhr IS NULL OR fhr BETWEEN 50 AND 240),
  deceleration TEXT NOT NULL DEFAULT '' CHECK (deceleration IN ('','N','E','L','V')),
  fluid TEXT NOT NULL DEFAULT '' CHECK (fluid IN ('','I','C','M+','M++','M+++','B')),
  position TEXT NOT NULL DEFAULT '' CHECK (position IN ('','A','P','T')),
  caput INTEGER CHECK (caput IS NULL OR caput BETWEEN 0 AND 3),
  moulding INTEGER CHECK (moulding IS NULL OR moulding BETWEEN 0 AND 3),
  pulse INTEGER CHECK (pulse IS NULL OR pulse BETWEEN 20 AND 300),
  systolic INTEGER CHECK (systolic IS NULL OR systolic BETWEEN 40 AND 300),
  diastolic INTEGER CHECK (diastolic IS NULL OR (diastolic BETWEEN 20 AND 200 AND systolic IS NOT NULL AND diastolic < systolic)),
  temp_tenths INTEGER CHECK (temp_tenths IS NULL OR temp_tenths BETWEEN 300 AND 450),
  urine_protein TEXT NOT NULL DEFAULT '' CHECK (urine_protein IN ('','0','T','+','++','+++')),
  urine_acetone TEXT NOT NULL DEFAULT '' CHECK (urine_acetone IN ('','0','T','+','++','+++')),
  contractions INTEGER CHECK (contractions IS NULL OR contractions BETWEEN 0 AND 10),
  contraction_secs INTEGER CHECK (contraction_secs IS NULL OR contraction_secs BETWEEN 0 AND 300),
  cervix_cm INTEGER CHECK (cervix_cm IS NULL OR cervix_cm BETWEEN 0 AND 10),
  descent INTEGER CHECK (descent IS NULL OR descent BETWEEN 0 AND 5),
  oxytocin TEXT NOT NULL DEFAULT '',
  medicine TEXT NOT NULL DEFAULT '',
  iv_fluids TEXT NOT NULL DEFAULT '',
  assessment TEXT NOT NULL DEFAULT '',
  plan TEXT NOT NULL DEFAULT '',
  recorded_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_labour_observations_labour ON labour_observations(clinic_id, labour_id, taken_at);

-- 0.144: maternal and perinatal death review. A review of a death in the register (0.142): when the review meeting sat, a short summary, the cause
-- group of a death in pregnancy (WHO ICD-MM groups 1 to 9), the three delays (seeking care, reaching care, receiving care), whether the death was
-- avoidable and the factors that contributed; and the actions agreed, each with who owns it, when it is due and whether it is done.
CREATE TABLE IF NOT EXISTS death_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  death_id INTEGER NOT NULL REFERENCES deaths(id),
  reviewed_on TEXT NOT NULL,
  summary TEXT NOT NULL CHECK (summary != ''),
  icd_mm_group INTEGER CHECK (icd_mm_group IS NULL OR icd_mm_group BETWEEN 1 AND 9),
  delay_seeking TEXT NOT NULL CHECK (delay_seeking IN ('no','yes','unknown')),
  delay_reaching TEXT NOT NULL CHECK (delay_reaching IN ('no','yes','unknown')),
  delay_receiving TEXT NOT NULL CHECK (delay_receiving IN ('no','yes','unknown')),
  avoidable TEXT NOT NULL CHECK (avoidable IN ('no','yes','unknown')),
  factors TEXT NOT NULL DEFAULT '',
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_death_reviews_standing ON death_reviews(clinic_id, death_id) WHERE void_reason = '';

CREATE TABLE IF NOT EXISTS death_review_actions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  review_id INTEGER NOT NULL REFERENCES death_reviews(id),
  action TEXT NOT NULL CHECK (action != ''),
  owner TEXT NOT NULL CHECK (owner != ''),
  due_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','dropped')),
  closed_on TEXT,
  closed_by INTEGER REFERENCES users(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((status = 'open') = (closed_on IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_death_review_actions_review ON death_review_actions(clinic_id, review_id);

-- 0.151: perinatal death review. A review of a stillbirth recorded with a delivery (0.116) or of a baby's death in the first 28 days (0.142): the
-- timing (antepartum, intrapartum, neonatal), the cause group and the mother's condition from WHO's ICD-PM, the three delays, whether the death was
-- avoidable, and the actions agreed.
CREATE TABLE IF NOT EXISTS perinatal_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  birth_id INTEGER REFERENCES births(id),
  death_id INTEGER REFERENCES deaths(id),
  reviewed_on TEXT NOT NULL,
  summary TEXT NOT NULL CHECK (summary != ''),
  timing TEXT NOT NULL CHECK (timing IN ('antepartum','intrapartum','neonatal')),
  icd_pm TEXT NOT NULL CHECK (icd_pm IN ('A1','A2','A3','A4','A5','A6','I1','I2','I3','I4','I5','I6','I7',
                                          'N1','N2','N3','N4','N5','N6','N7','N8','N9','N10','N11')),
  maternal_condition TEXT NOT NULL CHECK (maternal_condition IN ('M1','M2','M3','M4','M5')),
  delay_seeking TEXT NOT NULL CHECK (delay_seeking IN ('no','yes','unknown')),
  delay_reaching TEXT NOT NULL CHECK (delay_reaching IN ('no','yes','unknown')),
  delay_receiving TEXT NOT NULL CHECK (delay_receiving IN ('no','yes','unknown')),
  avoidable TEXT NOT NULL CHECK (avoidable IN ('no','yes','unknown')),
  factors TEXT NOT NULL DEFAULT '',
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((birth_id IS NULL) != (death_id IS NULL)),
  CHECK ((death_id IS NOT NULL) = (timing = 'neonatal')),
  CHECK (substr(icd_pm, 1, 1) = CASE timing WHEN 'antepartum' THEN 'A' WHEN 'intrapartum' THEN 'I' ELSE 'N' END),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_perinatal_reviews_birth ON perinatal_reviews(clinic_id, birth_id) WHERE void_reason = '' AND birth_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_perinatal_reviews_death ON perinatal_reviews(clinic_id, death_id) WHERE void_reason = '' AND death_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS perinatal_review_actions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  review_id INTEGER NOT NULL REFERENCES perinatal_reviews(id),
  action TEXT NOT NULL CHECK (action != ''),
  owner TEXT NOT NULL CHECK (owner != ''),
  due_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','dropped')),
  closed_on TEXT,
  closed_by INTEGER REFERENCES users(id),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((status = 'open') = (closed_on IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_perinatal_review_actions_review ON perinatal_review_actions(clinic_id, review_id);

-- 0.152: notices to the civil registry. Ghana's Registration of Births and Deaths Act, 2020 (Act 1027) asks the person in charge of a health facility
-- to notify the District Registrar of each birth (s.16) and each death (s.23) in the facility within seven days, and a foetal death is registered
-- on a certificate signed by a medical practitioner or midwife (s.24, s.25). One standing notice per birth or death; a wrong one is struck out and kept.
CREATE TABLE IF NOT EXISTS civil_notices (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL CHECK (kind IN ('birth','foetal_death','death')),
  birth_id INTEGER REFERENCES births(id),
  death_id INTEGER REFERENCES deaths(id),
  notified_on TEXT NOT NULL,
  office TEXT NOT NULL CHECK (office != ''),
  reference TEXT NOT NULL DEFAULT '',
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((kind = 'death') = (death_id IS NOT NULL)),
  CHECK ((kind = 'death') = (birth_id IS NULL)),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_civil_notices_birth ON civil_notices(clinic_id, birth_id) WHERE void_reason = '' AND birth_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_civil_notices_death ON civil_notices(clinic_id, death_id) WHERE void_reason = '' AND death_id IS NOT NULL;

-- 0.153: blood groups and blood stock. A person's ABO and RhD group is recorded from each grouping sample; the group counts as confirmed only when two
-- standing groupings from different samples agree. A unit of blood received into the fridge is kept with its unit number, product, group and expiry,
-- and leaves stock when it is issued (0.154) or discarded with a reason.
CREATE TABLE IF NOT EXISTS blood_groupings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  abo TEXT NOT NULL CHECK (abo IN ('O','A','B','AB')),
  rhd TEXT NOT NULL CHECK (rhd IN ('pos','neg')),
  sampled_on TEXT NOT NULL,
  sample_ref TEXT NOT NULL DEFAULT '',
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '' AND voided_at IS NULL) OR (void_reason != '' AND voided_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_blood_groupings_patient ON blood_groupings(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS blood_units (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  unit_number TEXT NOT NULL CHECK (unit_number != ''),
  product TEXT NOT NULL CHECK (product IN ('red_cells','whole_blood','plasma','platelets','cryo')),
  abo TEXT NOT NULL CHECK (abo IN ('O','A','B','AB')),
  rhd TEXT NOT NULL CHECK (rhd IN ('pos','neg')),
  received_on TEXT NOT NULL,
  expires_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'stock' CHECK (status IN ('stock','issued','transfused','discarded')),
  discard_reason TEXT NOT NULL DEFAULT '' CHECK (discard_reason IN ('','expired','damaged','out_of_cold_chain','returned_late','other')),
  discarded_on TEXT,
  discarded_by INTEGER REFERENCES users(id),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, unit_number),
  CHECK (expires_on >= received_on),
  CHECK ((status = 'discarded') = (discard_reason != '')),
  CHECK ((status = 'discarded') = (discarded_on IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_blood_units_stock ON blood_units(clinic_id, status, expires_on);

-- 0.154: transfusions. A unit is issued from stock for one person, checked at the bedside by two staff (the unit number typed from the bag must match),
-- started after a baseline set of observations, observed again at about fifteen minutes and after the end, and finished or stopped (with any signs
-- of a reaction). A unit that is issued and not used is discarded, never put back into stock.
CREATE TABLE IF NOT EXISTS transfusions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  unit_id INTEGER NOT NULL REFERENCES blood_units(id),
  issued_at TEXT NOT NULL,
  issued_by INTEGER NOT NULL REFERENCES users(id),
  checked_at TEXT,
  checked_by INTEGER REFERENCES users(id),
  second_checker INTEGER REFERENCES users(id),
  started_at TEXT,
  ended_at TEXT,
  outcome TEXT NOT NULL DEFAULT '' CHECK (outcome IN ('','given','stopped_reaction','stopped_other','not_used')),
  reaction_signs TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  procedure_id INTEGER REFERENCES procedures(id),
  amount_p INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, unit_id),
  CHECK ((checked_at IS NULL) = (checked_by IS NULL) AND (checked_at IS NULL) = (second_checker IS NULL)),
  CHECK (second_checker IS NULL OR second_checker != checked_by),
  CHECK (started_at IS NULL OR checked_at IS NOT NULL),
  CHECK (ended_at IS NULL OR started_at IS NOT NULL),
  CHECK ((outcome IN ('given','stopped_reaction','stopped_other')) = (ended_at IS NOT NULL)),
  CHECK (outcome != 'not_used' OR started_at IS NULL),
  CHECK ((reaction_signs != '') <= (outcome = 'stopped_reaction'))
);
CREATE INDEX IF NOT EXISTS idx_transfusions_patient ON transfusions(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS transfusion_observations (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  transfusion_id INTEGER NOT NULL REFERENCES transfusions(id),
  taken_at TEXT NOT NULL,
  temperature REAL NOT NULL CHECK (temperature BETWEEN 30 AND 45),
  pulse INTEGER NOT NULL CHECK (pulse BETWEEN 20 AND 250),
  systolic INTEGER NOT NULL CHECK (systolic BETWEEN 40 AND 300),
  diastolic INTEGER NOT NULL CHECK (diastolic BETWEEN 20 AND 200),
  resp_rate INTEGER NOT NULL CHECK (resp_rate BETWEEN 4 AND 80),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (diastolic < systolic)
);
CREATE INDEX IF NOT EXISTS idx_transfusion_observations ON transfusion_observations(clinic_id, transfusion_id);

-- 0.155: postpartum haemorrhage, early detection and first response (WHO, FIGO and ICM, 2025; the E-MOTIVE trial, 2023). Blood loss after a birth
-- is measured, ideally with a calibrated drape; 500 mL, or 300 mL with an abnormal observation, or the clinician's judgement, starts an episode,
-- and the time each part of the MOTIVE bundle is given is kept.
CREATE TABLE IF NOT EXISTS pph_losses (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  delivery_id INTEGER NOT NULL REFERENCES deliveries(id),
  taken_at TEXT NOT NULL,
  loss_ml INTEGER NOT NULL CHECK (loss_ml BETWEEN 0 AND 10000),
  method TEXT NOT NULL CHECK (method IN ('drape','weighed','visual')),
  abnormal INTEGER NOT NULL DEFAULT 0 CHECK (abnormal IN (0,1)),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_pph_losses_delivery ON pph_losses(clinic_id, delivery_id);

CREATE TABLE IF NOT EXISTS pph_episodes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  delivery_id INTEGER NOT NULL REFERENCES deliveries(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  recognised_at TEXT NOT NULL,
  trigger_kind TEXT NOT NULL CHECK (trigger_kind IN ('500','300_abnormal','judgement')),
  massage_at TEXT,
  oxytocic_at TEXT,
  tranexamic_at TEXT,
  fluids_at TEXT,
  examination_at TEXT,
  escalation_at TEXT,
  closed_at TEXT,
  outcome TEXT NOT NULL DEFAULT '' CHECK (outcome IN ('','controlled','referred','surgery','died')),
  final_loss_ml INTEGER CHECK (final_loss_ml IS NULL OR final_loss_ml BETWEEN 0 AND 10000),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((closed_at IS NULL) = (outcome = '')),
  CHECK ((closed_at IS NULL) = (final_loss_ml IS NULL)),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_pph_episodes_delivery ON pph_episodes(clinic_id, delivery_id) WHERE void_reason = '';
CREATE INDEX IF NOT EXISTS idx_pph_episodes_patient ON pph_episodes(clinic_id, patient_id);

-- 0.156: blood charges. A manager keeps a price for each blood product; a unit given (in full or stopped after the start) puts its price on the
-- person's account as finished work, once.
CREATE TABLE IF NOT EXISTS blood_prices (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  product TEXT NOT NULL CHECK (product IN ('red_cells','whole_blood','plasma','platelets','cryo')),
  price_p INTEGER NOT NULL CHECK (price_p >= 0),
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, product)
);

-- 0.157: kangaroo mother care. WHO (15 November 2022) advises skin-to-skin care straight after birth, with no first period in an incubator, for
-- every baby born before 37 weeks or under 2.5 kg, for as many hours a day as possible. Each spell of skin-to-skin care is kept with who gave it.
CREATE TABLE IF NOT EXISTS kmc_sessions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  birth_id INTEGER NOT NULL REFERENCES births(id),
  started_at TEXT NOT NULL,
  ended_at TEXT,
  carer TEXT NOT NULL CHECK (carer IN ('mother','father','other')),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (ended_at IS NULL OR ended_at > started_at),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_kmc_sessions_birth ON kmc_sessions(clinic_id, birth_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_kmc_sessions_open ON kmc_sessions(clinic_id, birth_id) WHERE ended_at IS NULL AND void_reason = '';

-- 0.158: children with wasting or nutritional oedema (6 to 59 months). A case is opened from a measurement that shows wasting, followed at visits,
-- and closed with an outcome; recovery needs two visits in a row with the arm circumference at 125 mm or more, no oedema, and any weight-for-height
-- z-score at -2 or more (WHO guideline on the prevention and management of wasting and nutritional oedema, 2023).
CREATE TABLE IF NOT EXISTS wasting_cases (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  opened_on TEXT NOT NULL,
  category TEXT NOT NULL CHECK (category IN ('severe','moderate')),
  care TEXT NOT NULL CHECK (care IN ('outpatient','inpatient')),
  outcome TEXT NOT NULL DEFAULT '' CHECK (outcome IN ('','recovered','defaulted','referred','died','not_responding')),
  closed_on TEXT,
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((outcome = '') = (closed_on IS NULL)),
  CHECK (closed_on IS NULL OR closed_on >= opened_on),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_wasting_cases_patient ON wasting_cases(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_wasting_cases_open ON wasting_cases(clinic_id, patient_id) WHERE outcome = '' AND void_reason = '';

CREATE TABLE IF NOT EXISTS wasting_visits (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES wasting_cases(id),
  seen_on TEXT NOT NULL,
  muac_mm INTEGER NOT NULL CHECK (muac_mm BETWEEN 50 AND 250),
  whz REAL CHECK (whz IS NULL OR whz BETWEEN -6 AND 6),
  oedema TEXT NOT NULL CHECK (oedema IN ('none','+','++','+++')),
  weight_g INTEGER NOT NULL CHECK (weight_g BETWEEN 1000 AND 40000),
  rutf_sachets INTEGER NOT NULL DEFAULT 0 CHECK (rutf_sachets BETWEEN 0 AND 400),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_wasting_visits_case ON wasting_visits(clinic_id, case_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_wasting_visits_day ON wasting_visits(clinic_id, case_id, seen_on) WHERE void_reason = '';

-- 0.159: sickle cell register. Haemoglobin test results (confirmed when two tests on different days agree) and follow-up reviews for sickle cell
-- disease: penicillin, hydroxyurea and transcranial Doppler speed (NHLBI Expert Panel Report 2014).
CREATE TABLE IF NOT EXISTS sickle_tests (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  tested_on TEXT NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('newborn_screen','electrophoresis','hplc','point_of_care')),
  result TEXT NOT NULL CHECK (result IN ('AA','AS','AC','SS','SC','Sb0','Sb+','other')),
  sample_ref TEXT NOT NULL DEFAULT '' CHECK (length(sample_ref) <= 40),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_sickle_tests_patient ON sickle_tests(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sickle_tests_day ON sickle_tests(clinic_id, patient_id, tested_on, method) WHERE void_reason = '';

CREATE TABLE IF NOT EXISTS sickle_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  seen_on TEXT NOT NULL,
  penicillin TEXT NOT NULL CHECK (penicillin IN ('taking','not_taking','stopped')),
  hydroxyurea TEXT NOT NULL CHECK (hydroxyurea IN ('taking','offered','declined','not_offered')),
  tcd_cm_s INTEGER CHECK (tcd_cm_s IS NULL OR tcd_cm_s BETWEEN 1 AND 400),
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 300),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_sickle_reviews_patient ON sickle_reviews(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sickle_reviews_day ON sickle_reviews(clinic_id, patient_id, seen_on) WHERE void_reason = '';

-- 0.160: HIV care and treatment register. One case going on per person: diagnosis, start of ART, regimen, viral loads (copies a millilitre,
-- 0 = not detected), adherence counselling and how care ended. Viral load schedule and the 1,000 copies line from WHO/HIV/2017.22.
CREATE TABLE IF NOT EXISTS hiv_cases (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  diagnosed_on TEXT NOT NULL,
  art_started_on TEXT,
  regimen TEXT NOT NULL DEFAULT '' CHECK (length(regimen) <= 60),
  outcome TEXT NOT NULL DEFAULT '' CHECK (outcome IN ('','transferred_out','lost','died','stopped')),
  closed_on TEXT,
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (art_started_on IS NULL OR art_started_on >= diagnosed_on),
  CHECK ((outcome = '') = (closed_on IS NULL)),
  CHECK (closed_on IS NULL OR closed_on >= diagnosed_on),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_hiv_cases_patient ON hiv_cases(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_hiv_cases_open ON hiv_cases(clinic_id, patient_id) WHERE outcome = '' AND void_reason = '';

CREATE TABLE IF NOT EXISTS hiv_viral_loads (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES hiv_cases(id),
  sampled_on TEXT NOT NULL,
  copies INTEGER NOT NULL CHECK (copies BETWEEN 0 AND 10000000),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_hiv_viral_loads_case ON hiv_viral_loads(clinic_id, case_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_hiv_viral_loads_day ON hiv_viral_loads(clinic_id, case_id, sampled_on) WHERE void_reason = '';

CREATE TABLE IF NOT EXISTS hiv_counselling (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES hiv_cases(id),
  held_on TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 300),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_hiv_counselling_case ON hiv_counselling(clinic_id, case_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_hiv_counselling_day ON hiv_counselling(clinic_id, case_id, held_on) WHERE void_reason = '';

-- 0.161: cervical cancer screening register. One row per screen: HPV DNA, VIA or cytology, the result, a triage result for a positive HPV
-- DNA test, and the treatment of a positive screen (WHO guideline for screening and treatment of cervical pre-cancer lesions, 2021).
CREATE TABLE IF NOT EXISTS cervical_screens (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  screened_on TEXT NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('hpv_dna','via','cytology')),
  result TEXT NOT NULL CHECK (result IN ('negative','positive','suspected_cancer')),
  triage TEXT NOT NULL DEFAULT '' CHECK (triage IN ('','negative','positive')),
  treatment TEXT NOT NULL DEFAULT '' CHECK (treatment IN ('','thermal_ablation','cryotherapy','leep','referred')),
  treated_on TEXT,
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (triage = '' OR (method = 'hpv_dna' AND result = 'positive')),
  CHECK ((treatment = '') = (treated_on IS NULL)),
  CHECK (treated_on IS NULL OR (treated_on >= screened_on AND result != 'negative' AND triage != 'negative')),
  CHECK ((void_reason = '') = (voided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_cervical_screens_patient ON cervical_screens(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_cervical_screens_day ON cervical_screens(clinic_id, patient_id, screened_on) WHERE void_reason = '';

-- 0.162: the anaesthetic record for a theatre case (WHO-WFSA International Standards for a Safe Practice of Anaesthesia, 2018): assessment
-- with consent, equipment check, start, readings, drugs, end with complications, and handover to recovery with a pain score.
CREATE TABLE IF NOT EXISTS anaesthetic_records (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  asa INTEGER NOT NULL CHECK (asa BETWEEN 1 AND 6),
  emergency INTEGER NOT NULL DEFAULT 0 CHECK (emergency IN (0,1)),
  airway_difficult INTEGER NOT NULL DEFAULT 0 CHECK (airway_difficult IN (0,1)),
  consent INTEGER NOT NULL CHECK (consent = 1),
  plan TEXT NOT NULL CHECK (plan IN ('general','spinal','epidural','block','sedation','local')),
  plan_note TEXT NOT NULL DEFAULT '' CHECK (length(plan_note) <= 300),
  assessed_by INTEGER NOT NULL REFERENCES users(id),
  assessed_at TEXT NOT NULL,
  checked_by INTEGER REFERENCES users(id),
  checked_at TEXT,
  induced_at TEXT,
  induced_by INTEGER REFERENCES users(id),
  emerged_at TEXT,
  complications TEXT NOT NULL DEFAULT '' CHECK (length(complications) <= 500),
  handed_over_at TEXT,
  handed_to INTEGER REFERENCES users(id),
  handed_by INTEGER REFERENCES users(id),
  pain_score INTEGER CHECK (pain_score IS NULL OR pain_score BETWEEN 0 AND 10),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, case_id),
  CHECK ((checked_at IS NULL) = (checked_by IS NULL)),
  CHECK (induced_at IS NULL OR (checked_at IS NOT NULL AND induced_at >= assessed_at AND induced_at >= checked_at)),
  CHECK (emerged_at IS NULL OR (induced_at IS NOT NULL AND emerged_at >= induced_at)),
  CHECK ((handed_over_at IS NULL) = (handed_to IS NULL) AND (handed_over_at IS NULL) = (pain_score IS NULL)),
  CHECK (handed_over_at IS NULL OR (emerged_at IS NOT NULL AND handed_over_at >= emerged_at))
);

CREATE TABLE IF NOT EXISTS anaesthetic_readings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  record_id INTEGER NOT NULL REFERENCES anaesthetic_records(id),
  at TEXT NOT NULL,
  spo2 INTEGER NOT NULL CHECK (spo2 BETWEEN 50 AND 100),
  heart_rate INTEGER NOT NULL CHECK (heart_rate BETWEEN 20 AND 250),
  systolic INTEGER CHECK (systolic IS NULL OR systolic BETWEEN 40 AND 300),
  diastolic INTEGER CHECK (diastolic IS NULL OR diastolic BETWEEN 20 AND 200),
  etco2 INTEGER CHECK (etco2 IS NULL OR etco2 BETWEEN 0 AND 150),
  temp REAL CHECK (temp IS NULL OR temp BETWEEN 30 AND 45),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK ((systolic IS NULL) = (diastolic IS NULL)),
  CHECK (systolic IS NULL OR diastolic < systolic),
  UNIQUE (clinic_id, record_id, at)
);
CREATE INDEX IF NOT EXISTS idx_anaesthetic_readings_record ON anaesthetic_readings(clinic_id, record_id);

CREATE TABLE IF NOT EXISTS anaesthetic_drugs (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  record_id INTEGER NOT NULL REFERENCES anaesthetic_records(id),
  at TEXT NOT NULL,
  drug TEXT NOT NULL CHECK (length(drug) BETWEEN 1 AND 60),
  dose TEXT NOT NULL CHECK (length(dose) BETWEEN 1 AND 30),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  theatre_use_id INTEGER                                   -- 0.227: the theatre item use (stock and price) it was taken from, when picked
);
CREATE INDEX IF NOT EXISTS idx_anaesthetic_drugs_record ON anaesthetic_drugs(clinic_id, record_id);

-- 0.164: alerts for critical, urgent and significant unexpected imaging findings (services/imagingalerts.py)
CREATE TABLE IF NOT EXISTS imaging_alerts (              -- open until a different clinician takes responsibility for acting on the report
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  order_id INTEGER NOT NULL REFERENCES imaging_orders(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  level TEXT NOT NULL CHECK (level IN ('critical','unexpected')),
  raised_by INTEGER NOT NULL REFERENCES users(id),
  raised_at TEXT NOT NULL,
  told TEXT NOT NULL DEFAULT '',                         -- who told them and how, as typed; never in the activity log
  action TEXT NOT NULL DEFAULT '',                       -- what happens next, as typed; never in the activity log
  acknowledged_by INTEGER REFERENCES users(id),
  acknowledged_at TEXT,
  UNIQUE (clinic_id, order_id),
  CHECK (acknowledged_by IS NULL OR acknowledged_by != raised_by),
  CHECK ((acknowledged_at IS NULL AND acknowledged_by IS NULL AND told = '' AND action = '')
         OR (acknowledged_at IS NOT NULL AND acknowledged_by IS NOT NULL AND told != '' AND action != '' AND acknowledged_at >= raised_at))
);
CREATE INDEX IF NOT EXISTS idx_imaging_alerts_open ON imaging_alerts(clinic_id, acknowledged_at);
CREATE INDEX IF NOT EXISTS idx_imaging_alerts_patient ON imaging_alerts(clinic_id, patient_id);

-- 0.165: ambulance pre-alerts and handovers (services/ambulance.py)
CREATE TABLE IF NOT EXISTS ambulance_arrivals (          -- one ambulance, from the pre-alert (if any) to the handover of the person to a clinician
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  service TEXT NOT NULL,
  call_sign TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK (status IN ('expected','arrived','handed_over','cancelled')),
  prealert_at TEXT,
  prealert_by INTEGER REFERENCES users(id),
  expected_at TEXT,
  summary TEXT NOT NULL DEFAULT '',                       -- what the crew said when ringing ahead; never in the activity log
  arrived_at TEXT,                                        -- the ambulance is outside the department: the handover clock starts
  arrived_by INTEGER REFERENCES users(id),
  patient_id INTEGER REFERENCES patients(id),
  visit_id INTEGER UNIQUE REFERENCES visits(id),
  crew_name TEXT NOT NULL DEFAULT '',                     -- who handed over; never in the activity log
  handed_over_at TEXT,
  accepted_by INTEGER REFERENCES users(id),
  cancel_reason TEXT NOT NULL DEFAULT '' CHECK (cancel_reason IN ('','diverted','not_conveyed','duplicate','other')),
  cancelled_at TEXT,
  cancelled_by INTEGER REFERENCES users(id),
  CHECK ((prealert_at IS NULL) = (expected_at IS NULL)),
  CHECK (status != 'expected' OR (prealert_at IS NOT NULL AND arrived_at IS NULL)),
  CHECK (status NOT IN ('arrived','handed_over') OR arrived_at IS NOT NULL),
  CHECK ((status = 'handed_over') = (handed_over_at IS NOT NULL)),
  CHECK (status != 'handed_over' OR (patient_id IS NOT NULL AND visit_id IS NOT NULL AND accepted_by IS NOT NULL AND crew_name != ''
                                     AND handed_over_at >= arrived_at)),
  CHECK ((status = 'cancelled') = (cancel_reason != '')),
  CHECK (status != 'cancelled' OR (prealert_at IS NOT NULL AND arrived_at IS NULL AND cancelled_at IS NOT NULL)),
  CHECK (arrived_at IS NULL OR prealert_at IS NULL OR arrived_at >= prealert_at)
);
CREATE INDEX IF NOT EXISTS idx_ambulance_arrivals_open ON ambulance_arrivals(clinic_id, status);
CREATE INDEX IF NOT EXISTS idx_ambulance_arrivals_patient ON ambulance_arrivals(clinic_id, patient_id);

-- 0.166: screens for suspected sepsis in people aged 16 or over (services/sepsis.py)
CREATE TABLE IF NOT EXISTS sepsis_screens (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  news2 INTEGER NOT NULL CHECK (news2 BETWEEN 0 AND 20),
  other_high INTEGER NOT NULL DEFAULT 0 CHECK (other_high IN (0,1)),
  other_moderate INTEGER NOT NULL DEFAULT 0 CHECK (other_moderate IN (0,1)),
  concern INTEGER NOT NULL DEFAULT 0 CHECK (concern IN (0,1)),
  band TEXT NOT NULL CHECK (band IN ('high','moderate','low','very_low')),
  screened_at TEXT NOT NULL,
  screened_by INTEGER NOT NULL REFERENCES users(id),
  review_at TEXT,
  review_by INTEGER REFERENCES users(id),
  lactate_at TEXT,
  lactate_by INTEGER REFERENCES users(id),
  antibiotics_at TEXT,
  antibiotics_by INTEGER REFERENCES users(id),
  outcome TEXT NOT NULL DEFAULT '' CHECK (outcome IN ('','treated','not_sepsis')),
  closed_at TEXT,
  closed_by INTEGER REFERENCES users(id),
  CHECK (band = CASE WHEN news2 >= 7 OR other_high = 1 THEN 'high' WHEN news2 >= 5 OR other_moderate = 1 THEN 'moderate'
                     WHEN news2 >= 1 OR concern = 1 THEN 'low' ELSE 'very_low' END),
  CHECK (review_at IS NULL OR review_at >= screened_at),
  CHECK (lactate_at IS NULL OR lactate_at >= screened_at),
  CHECK (antibiotics_at IS NULL OR antibiotics_at >= screened_at),
  CHECK ((outcome = '') = (closed_at IS NULL)),
  CHECK (closed_at IS NULL OR review_at IS NOT NULL),
  CHECK (outcome != 'treated' OR antibiotics_at IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_sepsis_screen ON sepsis_screens(visit_id) WHERE closed_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_sepsis_screens_patient ON sepsis_screens(clinic_id, patient_id);

-- 0.167: venous thromboembolism risk assessment for people admitted aged 16 or over (services/vte.py)
CREATE TABLE IF NOT EXISTS vte_assessments (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  kind TEXT NOT NULL CHECK (kind IN ('admission','review')),
  vte_risk TEXT NOT NULL CHECK (vte_risk IN ('increased','not_increased')),
  bleeding_risk TEXT NOT NULL CHECK (bleeding_risk IN ('increased','not_increased')),
  plan TEXT NOT NULL CHECK (plan IN ('drug','mechanical','both','none')),
  info_given INTEGER NOT NULL DEFAULT 0 CHECK (info_given IN (0,1)),
  assessed_at TEXT NOT NULL,
  assessed_by INTEGER NOT NULL REFERENCES users(id),
  CHECK (vte_risk = 'increased' OR plan = 'none'),
  CHECK (vte_risk = 'not_increased' OR plan = 'none' OR info_given = 1)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_vte_admission_assessment ON vte_assessments(visit_id) WHERE kind = 'admission';
CREATE INDEX IF NOT EXISTS idx_vte_assessments_patient ON vte_assessments(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_vte_assessments_visit ON vte_assessments(clinic_id, visit_id);
CREATE TABLE IF NOT EXISTS vte_doses (                    -- the first dose of drug prophylaxis on a stay
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL UNIQUE REFERENCES visits(id),
  given_at TEXT NOT NULL,
  given_by INTEGER NOT NULL REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_vte_doses_patient ON vte_doses(clinic_id, patient_id);

-- 0.168: pressure ulcer prevention and care for adults admitted (services/pressure.py)
CREATE TABLE IF NOT EXISTS pressure_assessments (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  kind TEXT NOT NULL CHECK (kind IN ('admission','review')),
  risk TEXT NOT NULL CHECK (risk IN ('none','at_risk','high')),
  scale TEXT NOT NULL CHECK (scale IN ('judgement','braden','waterlow','norton')),
  score INTEGER CHECK (score IS NULL OR score BETWEEN 0 AND 99),
  skin_checked INTEGER NOT NULL DEFAULT 0 CHECK (skin_checked IN (0,1)),
  assessed_at TEXT NOT NULL,
  assessed_by INTEGER NOT NULL REFERENCES users(id),
  CHECK ((scale = 'judgement') = (score IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pressure_admission_assessment ON pressure_assessments(visit_id) WHERE kind = 'admission';
CREATE INDEX IF NOT EXISTS idx_pressure_assessments_patient ON pressure_assessments(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_pressure_assessments_visit ON pressure_assessments(clinic_id, visit_id);
CREATE TABLE IF NOT EXISTS pressure_turns (               -- each change of position
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  turned_at TEXT NOT NULL,
  turned_by INTEGER NOT NULL REFERENCES users(id),
  UNIQUE (visit_id, turned_at)
);
CREATE INDEX IF NOT EXISTS idx_pressure_turns_patient ON pressure_turns(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS pressure_ulcers (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  site TEXT NOT NULL CHECK (site != ''),                  -- where on the body, a word or two; cleared when the person is anonymised
  category TEXT NOT NULL CHECK (category IN ('1','2','3','4','unstageable','deep_tissue','mucosal')),
  on_admission INTEGER NOT NULL CHECK (on_admission IN (0,1)),
  device_related INTEGER NOT NULL DEFAULT 0 CHECK (device_related IN (0,1)),
  found_at TEXT NOT NULL,
  found_by INTEGER NOT NULL REFERENCES users(id),
  healed_at TEXT,
  healed_by INTEGER REFERENCES users(id),
  CHECK (healed_at IS NULL OR healed_at >= found_at),
  CHECK ((healed_at IS NULL) = (healed_by IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_pressure_ulcers_patient ON pressure_ulcers(clinic_id, patient_id);

-- 0.169: nursing shift handover for a ward in ISBAR order, signed by the person taking over (services/handover.py)
CREATE TABLE IF NOT EXISTS shift_handovers (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  status TEXT NOT NULL CHECK (status IN ('draft','given','accepted')),
  started_by INTEGER NOT NULL REFERENCES users(id),
  started_at TEXT NOT NULL,
  given_at TEXT,
  received_by INTEGER REFERENCES users(id),
  received_at TEXT,
  CHECK ((status = 'draft') = (given_at IS NULL)),
  CHECK ((status = 'accepted') = (received_at IS NOT NULL)),
  CHECK ((received_at IS NULL) = (received_by IS NULL)),
  CHECK (received_by IS NULL OR received_by != started_by),
  CHECK (given_at IS NULL OR given_at >= started_at),
  CHECK (received_at IS NULL OR received_at >= given_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_handover_per_ward ON shift_handovers(ward_id) WHERE status IN ('draft','given');
CREATE INDEX IF NOT EXISTS idx_shift_handovers_ward ON shift_handovers(clinic_id, ward_id);
CREATE TABLE IF NOT EXISTS handover_entries (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  handover_id INTEGER NOT NULL REFERENCES shift_handovers(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  bed TEXT NOT NULL,                                       -- the bed's label when written
  situation TEXT NOT NULL CHECK (situation != ''),        -- the words written stay here, never in the activity log
  background TEXT NOT NULL DEFAULT '',
  assessment TEXT NOT NULL CHECK (assessment != ''),
  recommendation TEXT NOT NULL CHECK (recommendation != ''),
  UNIQUE (handover_id, visit_id)
);
CREATE INDEX IF NOT EXISTS idx_handover_entries_patient ON handover_entries(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS falls_assessments (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  kind TEXT NOT NULL CHECK (kind IN ('admission','review')),
  vision INTEGER NOT NULL CHECK (vision IN (0,1)),
  blood_pressure INTEGER NOT NULL CHECK (blood_pressure IN (0,1)),
  delirium INTEGER NOT NULL CHECK (delirium IN (0,1)),
  medicines INTEGER NOT NULL CHECK (medicines IN (0,1)),
  mobility INTEGER NOT NULL CHECK (mobility IN (0,1)),
  continence INTEGER NOT NULL CHECK (continence IN (0,1)),
  reason TEXT NOT NULL DEFAULT '',                         -- for a person aged 50 to 64: the condition that raises the risk; never in the activity log
  assessed_at TEXT NOT NULL,
  assessed_by INTEGER NOT NULL REFERENCES users(id),
  CHECK (vision + blood_pressure + delirium + medicines + mobility + continence >= 1)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_falls_admission_per_visit ON falls_assessments(visit_id) WHERE kind = 'admission';
CREATE INDEX IF NOT EXISTS idx_falls_assessments_patient ON falls_assessments(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_falls_assessments_visit ON falls_assessments(clinic_id, visit_id);
CREATE TABLE IF NOT EXISTS inpatient_falls (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  fell_at TEXT NOT NULL,
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  checked_first INTEGER NOT NULL CHECK (checked_first IN (0,1)),
  injury_signs INTEGER NOT NULL CHECK (injury_signs IN (0,1)),
  moved_safely INTEGER CHECK (moved_safely IN (0,1)),
  head_injury INTEGER NOT NULL CHECK (head_injury IN (0,1)),
  fast_track INTEGER NOT NULL CHECK (fast_track IN (0,1)),
  examined_at TEXT,
  examined_by INTEGER REFERENCES users(id),
  harm TEXT CHECK (harm IN ('none','low','moderate','severe','death')),
  CHECK ((moved_safely IS NULL) = (injury_signs = 0)),
  CHECK (fast_track >= injury_signs AND fast_track >= head_injury),
  CHECK ((examined_at IS NULL) = (examined_by IS NULL) AND (examined_at IS NULL) = (harm IS NULL)),
  CHECK (examined_at IS NULL OR examined_at >= fell_at),
  UNIQUE (visit_id, fell_at)
);
CREATE INDEX IF NOT EXISTS idx_inpatient_falls_patient ON inpatient_falls(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS nutrition_screens (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  kind TEXT NOT NULL CHECK (kind IN ('admission','review')),
  weight_kg TEXT,                                          -- kept as text, one decimal place, so it reads back as written
  height_cm INTEGER CHECK (height_cm IS NULL OR height_cm BETWEEN 50 AND 250),
  bmi TEXT,
  usual_weight_kg TEXT,
  loss_percent TEXT,
  acute INTEGER NOT NULL CHECK (acute IN (0,1)),
  method TEXT NOT NULL CHECK (method IN ('measured','judged')),
  total INTEGER CHECK (total IS NULL OR total BETWEEN 0 AND 6),
  risk TEXT NOT NULL CHECK (risk IN ('low','medium','high')),
  screened_at TEXT NOT NULL,
  screened_by INTEGER NOT NULL REFERENCES users(id),
  referred_at TEXT,
  referred_by INTEGER REFERENCES users(id),
  CHECK ((method = 'judged') = (total IS NULL)),
  CHECK (method = 'judged' OR bmi IS NOT NULL OR loss_percent IS NOT NULL),
  CHECK (method = 'measured' OR (bmi IS NULL AND loss_percent IS NULL)),
  CHECK (total IS NULL OR risk = CASE WHEN total = 0 THEN 'low' WHEN total = 1 THEN 'medium' ELSE 'high' END),
  CHECK (bmi IS NULL OR (weight_kg IS NOT NULL AND height_cm IS NOT NULL)),
  CHECK (loss_percent IS NULL OR (weight_kg IS NOT NULL AND usual_weight_kg IS NOT NULL)),
  CHECK ((referred_at IS NULL) = (referred_by IS NULL)),
  CHECK (referred_at IS NULL OR (risk = 'high' AND referred_at >= screened_at))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_nutrition_admission_per_visit ON nutrition_screens(visit_id) WHERE kind = 'admission';
CREATE INDEX IF NOT EXISTS idx_nutrition_screens_patient ON nutrition_screens(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_nutrition_screens_visit ON nutrition_screens(clinic_id, visit_id);
CREATE TABLE IF NOT EXISTS delirium_screens (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  alertness TEXT NOT NULL CHECK (alertness IN ('normal','abnormal')),
  amt4 TEXT NOT NULL CHECK (amt4 IN ('none','one','two_plus','untestable')),
  months TEXT NOT NULL CHECK (months IN ('seven_plus','fewer','untestable')),
  change TEXT NOT NULL CHECK (change IN ('no','yes')),
  total INTEGER NOT NULL CHECK (total = (CASE alertness WHEN 'abnormal' THEN 4 ELSE 0 END)
                                  + (CASE amt4 WHEN 'none' THEN 0 WHEN 'one' THEN 1 ELSE 2 END)
                                  + (CASE months WHEN 'seven_plus' THEN 0 WHEN 'fewer' THEN 1 ELSE 2 END)
                                  + (CASE change WHEN 'yes' THEN 4 ELSE 0 END)),
  band TEXT NOT NULL CHECK (band = CASE WHEN total >= 4 THEN 'delirium' WHEN total >= 1 THEN 'impairment' ELSE 'unlikely' END),
  reason TEXT NOT NULL DEFAULT '',                         -- why a test could not be tried; never in the activity log
  screened_at TEXT NOT NULL,
  screened_by INTEGER NOT NULL REFERENCES users(id),
  outcome TEXT CHECK (outcome IN ('delirium','no_delirium')),
  assessed_at TEXT,
  assessed_by INTEGER REFERENCES users(id),
  CHECK ((reason != '') = (amt4 = 'untestable' OR months = 'untestable')),
  CHECK ((outcome IS NULL) = (assessed_at IS NULL) AND (outcome IS NULL) = (assessed_by IS NULL)),
  CHECK (outcome IS NULL OR (band = 'delirium' AND assessed_at >= screened_at))
);
CREATE INDEX IF NOT EXISTS idx_delirium_screens_patient ON delirium_screens(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_delirium_screens_visit ON delirium_screens(clinic_id, visit_id);
CREATE TABLE IF NOT EXISTS food_intake (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  eaten_at TEXT NOT NULL,
  meal TEXT CHECK (meal IN ('breakfast','mid_morning','lunch','afternoon','supper','evening','other')),
  portion TEXT CHECK (portion IN ('none','quarter','half','three_quarters','all')),
  supplement INTEGER NOT NULL CHECK (supplement IN (0,1)),
  drink_ml INTEGER CHECK (drink_ml IS NULL OR drink_ml BETWEEN 1 AND 3000),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  struck_reason TEXT NOT NULL DEFAULT '' CHECK (struck_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  struck_at TEXT,
  struck_by INTEGER REFERENCES users(id),
  CHECK ((meal IS NULL) = (portion IS NULL)),
  CHECK (meal IS NOT NULL OR drink_ml IS NOT NULL),
  CHECK (supplement = 0 OR meal IS NOT NULL),
  CHECK ((struck_reason = '') = (struck_at IS NULL) AND (struck_at IS NULL) = (struck_by IS NULL)),
  CHECK (struck_at IS NULL OR struck_at >= eaten_at)
);
CREATE INDEX IF NOT EXISTS idx_food_intake_patient ON food_intake(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_food_intake_visit ON food_intake(clinic_id, visit_id);
CREATE TABLE IF NOT EXISTS food_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  screen_id INTEGER NOT NULL UNIQUE REFERENCES nutrition_screens(id),
  outcome TEXT NOT NULL CHECK (outcome IN ('adequate','inadequate')),
  reviewed_at TEXT NOT NULL,
  reviewed_by INTEGER NOT NULL REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_food_reviews_patient ON food_reviews(clinic_id, patient_id);
-- 0.177 (emergency department flow): the senior review and bed request times come from 0.130's ed_milestones.

-- 0.178: repeat prescriptions, laid out like NHS England's electronic repeat dispensing. A written prescription is authorised as issue 1 of a
-- repeat of 2 to 13 issues at a fixed interval, covering at most a year; each later issue is a new prescription made after the two questions
-- are asked. One repeat per authorising prescription, one row per issue, and an issue's prescription belongs to one repeat only.
CREATE TABLE IF NOT EXISTS repeat_series (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  prescription_id INTEGER NOT NULL REFERENCES prescriptions(id),
  issues INTEGER NOT NULL CHECK (issues BETWEEN 2 AND 13),
  interval_days INTEGER NOT NULL CHECK (interval_days BETWEEN 7 AND 91),
  started_on TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','on_hold','finished','cancelled')),
  hold_reason TEXT NOT NULL DEFAULT '',
  authorised_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  ended_by INTEGER REFERENCES users(id),
  ended_at TEXT,
  end_reason TEXT NOT NULL DEFAULT '',
  CHECK (issues * interval_days <= 366),
  CHECK ((status = 'on_hold') = (hold_reason != '')),
  CHECK (status != 'cancelled' OR end_reason != ''),
  UNIQUE (clinic_id, prescription_id)
);
CREATE INDEX IF NOT EXISTS idx_repeat_series_patient ON repeat_series(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS repeat_issues (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  series_id INTEGER NOT NULL REFERENCES repeat_series(id),
  issue_no INTEGER NOT NULL CHECK (issue_no >= 1),
  due_on TEXT NOT NULL,
  prescription_id INTEGER NOT NULL REFERENCES prescriptions(id),
  still_taking INTEGER NOT NULL CHECK (still_taking = 1),
  no_concerns INTEGER NOT NULL CHECK (no_concerns = 1),
  early_reason TEXT NOT NULL DEFAULT '',
  left_out INTEGER NOT NULL DEFAULT 0 CHECK (left_out >= 0),
  issued_by INTEGER NOT NULL REFERENCES users(id),
  issued_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (series_id, issue_no),
  UNIQUE (prescription_id)
);

-- 0.179: part supply and owings. A dispense of part of an item can owe the rest: one owing per dispense, open until the rest is handed over
-- (as the same dispense, with its own charge at the first part's unit price), closed as not needed with a reason, or closed when the dispense
-- is taken back.
CREATE TABLE IF NOT EXISTS dispense_owings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  dispense_id INTEGER NOT NULL UNIQUE REFERENCES dispenses(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  owed_qty INTEGER NOT NULL CHECK (owed_qty > 0),
  unit_price_p INTEGER NOT NULL CHECK (unit_price_p >= 0),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','supplied','cancelled')),
  procedure_id INTEGER REFERENCES procedures(id),
  safety_stops INTEGER NOT NULL DEFAULT 0 CHECK (safety_stops >= 0),
  safety_reason TEXT,
  made_by INTEGER NOT NULL REFERENCES users(id),
  made_at TEXT NOT NULL DEFAULT (datetime('now')),
  closed_by INTEGER REFERENCES users(id),
  closed_at TEXT,
  close_reason TEXT NOT NULL DEFAULT '',
  CHECK ((status = 'open') = (closed_at IS NULL)),
  CHECK (status != 'cancelled' OR close_reason != ''),
  CHECK (status = 'supplied' OR procedure_id IS NULL)
);
CREATE INDEX IF NOT EXISTS idx_owings_patient ON dispense_owings(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_owings_open ON dispense_owings(clinic_id, status);
CREATE TABLE IF NOT EXISTS owing_batches (                -- 0.179: the batches the rest of an owing came from, so taking it back returns each part
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  owing_id INTEGER NOT NULL REFERENCES dispense_owings(id),
  batch_move_id INTEGER NOT NULL REFERENCES stock_moves(id),
  use_move_id INTEGER NOT NULL REFERENCES stock_moves(id),
  qty INTEGER NOT NULL CHECK (qty > 0),
  batch_no TEXT,
  expires_on TEXT,
  UNIQUE (owing_id, batch_move_id)
);
CREATE INDEX IF NOT EXISTS idx_owing_batches_batch ON owing_batches(clinic_id, batch_move_id);

-- 0.180: surgical counts. Swabs, sharps and instruments for a theatre case: one baseline, items added, and closing counts at set points, each
-- made by two people. A closing count keeps whether it matched the baseline plus what was added; a wrong one can be resolved once by a dentist
-- or a manager, found or cleared by a radiograph, with a note.
CREATE TABLE IF NOT EXISTS theatre_counts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  kind TEXT NOT NULL CHECK (kind IN ('baseline','added','closing')),
  stage TEXT NOT NULL DEFAULT '' CHECK (stage IN ('','cavity','wound','skin','handover')),
  swabs INTEGER NOT NULL CHECK (swabs BETWEEN 0 AND 9999),
  sharps INTEGER NOT NULL CHECK (sharps BETWEEN 0 AND 9999),
  instruments INTEGER NOT NULL CHECK (instruments BETWEEN 0 AND 9999),
  correct INTEGER CHECK (correct IN (0, 1)),
  counted_by INTEGER NOT NULL REFERENCES users(id),
  checked_by INTEGER NOT NULL REFERENCES users(id),
  counted_at TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (counted_by != checked_by),
  CHECK ((kind = 'closing') = (stage != '')),
  CHECK ((kind = 'closing') = (correct IS NOT NULL)),
  CHECK (kind != 'added' OR swabs + sharps + instruments > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_baseline_count_per_case ON theatre_counts(case_id) WHERE kind = 'baseline';
CREATE INDEX IF NOT EXISTS idx_theatre_counts_case ON theatre_counts(clinic_id, case_id);
CREATE INDEX IF NOT EXISTS idx_theatre_counts_patient ON theatre_counts(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS theatre_count_resolutions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  count_id INTEGER NOT NULL UNIQUE REFERENCES theatre_counts(id),
  how TEXT NOT NULL CHECK (how IN ('found','xray_clear')),
  note TEXT NOT NULL CHECK (note != ''),
  resolved_by INTEGER NOT NULL REFERENCES users(id),
  resolved_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 0.181: implants and consumables used in theatre. A price list of stock items for theatre (one row per item), and each use in a case: the
-- quantity, the price copied, the charge, and for an implant one unit with its lot (and a serial, device identifier and site when given).
CREATE TABLE IF NOT EXISTS theatre_item_prices (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  kind TEXT NOT NULL CHECK (kind IN ('implant','consumable')),
  unit_price_p INTEGER NOT NULL CHECK (unit_price_p >= 0),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, item_id)
);

CREATE TABLE IF NOT EXISTS theatre_item_uses (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  kind TEXT NOT NULL CHECK (kind IN ('implant','consumable')),
  qty INTEGER NOT NULL CHECK (qty BETWEEN 1 AND 999),
  unit_price_p INTEGER NOT NULL CHECK (unit_price_p >= 0),
  amount_p INTEGER NOT NULL,
  procedure_id INTEGER REFERENCES procedures(id),
  lot TEXT,
  serial TEXT NOT NULL DEFAULT '',
  udi TEXT NOT NULL DEFAULT '',
  site TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'used' CHECK (status IN ('used','returned')),
  used_by INTEGER NOT NULL REFERENCES users(id),
  used_at TEXT NOT NULL DEFAULT (datetime('now')),
  returned_by INTEGER REFERENCES users(id),
  returned_at TEXT,
  return_reason TEXT NOT NULL DEFAULT '',
  CHECK (amount_p = qty * unit_price_p),
  CHECK (kind != 'implant' OR (qty = 1 AND lot IS NOT NULL AND lot != '')),
  CHECK (kind = 'implant' OR (lot IS NULL AND serial = '' AND udi = '')),
  CHECK ((status = 'returned') = (returned_at IS NOT NULL AND return_reason != ''))
);
CREATE INDEX IF NOT EXISTS idx_theatre_item_uses_case ON theatre_item_uses(clinic_id, case_id);
CREATE INDEX IF NOT EXISTS idx_theatre_item_uses_lot ON theatre_item_uses(clinic_id, lot);
CREATE INDEX IF NOT EXISTS idx_theatre_item_uses_patient ON theatre_item_uses(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS theatre_use_batches (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  use_id INTEGER NOT NULL REFERENCES theatre_item_uses(id),
  batch_move_id INTEGER NOT NULL REFERENCES stock_moves(id),
  use_move_id INTEGER NOT NULL REFERENCES stock_moves(id),
  qty INTEGER NOT NULL CHECK (qty > 0),
  batch_no TEXT,
  expires_on TEXT,
  UNIQUE (use_id, batch_move_id)
);

-- 0.182: the WHO Surgical Safety Checklist questions. One answered phase (sign in, time out, sign out) per case, with an answer per question,
-- and for the time out the time an antibiotic was given.
CREATE TABLE IF NOT EXISTS theatre_checklists (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  phase TEXT NOT NULL CHECK (phase IN ('sign_in','time_out','sign_out')),
  antibiotic_at TEXT,
  answered_by INTEGER NOT NULL REFERENCES users(id),
  answered_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (phase = 'time_out' OR antibiotic_at IS NULL),
  UNIQUE (case_id, phase)
);
CREATE INDEX IF NOT EXISTS idx_theatre_checklists_patient ON theatre_checklists(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS theatre_checklist_answers (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  checklist_id INTEGER NOT NULL REFERENCES theatre_checklists(id),
  question TEXT NOT NULL CHECK (question != ''),
  answer TEXT NOT NULL CHECK (answer IN ('yes','no','na')),
  UNIQUE (checklist_id, question)
);

-- 0.183: surgeon preference cards. The consumables usually opened for an operation, for one surgeon or (surgeon left empty) for any surgeon,
-- each opened for every case or held. One card per operation and surgeon, and one for any surgeon. No patient data.
CREATE TABLE IF NOT EXISTS theatre_pref_cards (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  procedure_name TEXT NOT NULL CHECK (length(procedure_name) BETWEEN 2 AND 120),
  procedure_key TEXT NOT NULL CHECK (procedure_key != ''),
  surgeon_provider_id INTEGER REFERENCES providers(id),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  created_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, procedure_key, surgeon_provider_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_any_surgeon_pref_card ON theatre_pref_cards(clinic_id, procedure_key) WHERE surgeon_provider_id IS NULL;

CREATE TABLE IF NOT EXISTS theatre_pref_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  card_id INTEGER NOT NULL REFERENCES theatre_pref_cards(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  qty INTEGER NOT NULL CHECK (qty BETWEEN 1 AND 999),
  open_how TEXT NOT NULL CHECK (open_how IN ('open','hold')),
  UNIQUE (card_id, item_id)
);

-- 0.184: theatre sessions. A theatre open and staffed on a day from a start to an end, with the surgeon whose list it is (empty for a shared
-- list). Planned or cancelled with a reason. No patient data.
CREATE TABLE IF NOT EXISTS theatre_sessions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  theatre_id INTEGER NOT NULL REFERENCES theatres(id),
  day TEXT NOT NULL CHECK (length(day) = 10),
  starts TEXT NOT NULL CHECK (length(starts) = 5),
  ends TEXT NOT NULL CHECK (length(ends) = 5),
  surgeon_provider_id INTEGER REFERENCES providers(id),
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','cancelled')),
  cancel_reason TEXT CHECK (cancel_reason IS NULL OR cancel_reason IN ('no_surgeon','no_anaesthetist','no_staff','not_ready','closed','no_cases','other')),
  created_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  cancelled_by INTEGER REFERENCES users(id),
  cancelled_at TEXT,
  CHECK (ends > starts),
  CHECK ((status = 'planned' AND cancel_reason IS NULL AND cancelled_at IS NULL) OR (status = 'cancelled' AND cancel_reason IS NOT NULL AND cancelled_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_theatre_sessions_day ON theatre_sessions(clinic_id, day);
CREATE INDEX IF NOT EXISTS idx_theatre_sessions_theatre ON theatre_sessions(theatre_id, day);

-- 0.185: the theatre team for a case. A member of staff in a role, from a time, and when they left. Staff, not patient data: the rows follow
-- the case (privacy.CHILD). One row per person per case.
CREATE TABLE IF NOT EXISTS theatre_team (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  role TEXT NOT NULL CHECK (role IN ('scrub','circulating','anaesthetic','assistant','recovery','observer')),
  joined_at TEXT NOT NULL,
  left_at TEXT,
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  left_recorded_by INTEGER REFERENCES users(id),
  CHECK (left_at IS NULL OR left_at >= joined_at),
  UNIQUE (case_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_theatre_team_user ON theatre_team(clinic_id, user_id);

-- 0.186: the recovery room. One stay per theatre case, from arrival after the person left the theatre to where they went; scores on the five
-- Aldrete criteria (StatPearls, Table 1), 0 to 2 each, with the total kept and checked.
CREATE TABLE IF NOT EXISTS recovery_stays (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL UNIQUE REFERENCES theatre_cases(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  arrived_at TEXT NOT NULL,
  arrived_by INTEGER NOT NULL REFERENCES users(id),
  discharged_at TEXT,
  destination TEXT CHECK (destination IS NULL OR destination IN ('ward','day_unit','home','icu','theatre','other')),
  discharged_by INTEGER REFERENCES users(id),
  discharge_score INTEGER CHECK (discharge_score IS NULL OR discharge_score BETWEEN 0 AND 10),
  CHECK ((discharged_at IS NULL AND destination IS NULL) OR (discharged_at IS NOT NULL AND destination IS NOT NULL AND discharged_at >= arrived_at)),
  CHECK (destination IS NULL OR destination IN ('icu','theatre') OR discharge_score >= 8)
);
CREATE INDEX IF NOT EXISTS idx_recovery_stays_patient ON recovery_stays(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS recovery_scores (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  stay_id INTEGER NOT NULL REFERENCES recovery_stays(id),
  scored_at TEXT NOT NULL,
  activity INTEGER NOT NULL CHECK (activity BETWEEN 0 AND 2),
  respiration INTEGER NOT NULL CHECK (respiration BETWEEN 0 AND 2),
  circulation INTEGER NOT NULL CHECK (circulation BETWEEN 0 AND 2),
  consciousness INTEGER NOT NULL CHECK (consciousness BETWEEN 0 AND 2),
  oxygenation INTEGER NOT NULL CHECK (oxygenation BETWEEN 0 AND 2),
  total INTEGER NOT NULL,
  scored_by INTEGER NOT NULL REFERENCES users(id),
  CHECK (total = activity + respiration + circulation + consciousness + oxygenation)
);
CREATE INDEX IF NOT EXISTS idx_recovery_scores_stay ON recovery_scores(clinic_id, stay_id);

-- 0.187: how urgent an operation is, as the NCEPOD Classification of Intervention, and when the decision to operate was made. One row per
-- case; it follows the case (privacy.CHILD). The clinic's own target in minutes for categories 1 to 3, since NCEPOD gives none.
CREATE TABLE IF NOT EXISTS theatre_urgency (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL UNIQUE REFERENCES theatre_cases(id),
  category TEXT NOT NULL CHECK (category IN ('immediate','urgent','expedited','elective')),
  decided_at TEXT NOT NULL,
  decided_by INTEGER NOT NULL REFERENCES users(id),
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_theatre_urgency_clinic ON theatre_urgency(clinic_id, decided_at);

CREATE TABLE IF NOT EXISTS theatre_urgency_targets (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  category TEXT NOT NULL CHECK (category IN ('immediate','urgent','expedited')),
  minutes INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 20160),
  UNIQUE (clinic_id, category)
);

-- 0.188: a less urgent case moved to make room for an immediate or urgent one. Every move is kept; the rows follow the moved case
-- (privacy.CHILD).
CREATE TABLE IF NOT EXISTS theatre_bumps (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  for_case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  old_start TEXT NOT NULL CHECK (old_start != ''),
  new_start TEXT NOT NULL CHECK (new_start != ''),
  category TEXT NOT NULL CHECK (category IN ('immediate','urgent')),
  done_at TEXT NOT NULL,
  done_by INTEGER NOT NULL REFERENCES users(id),
  CHECK (for_case_id != case_id)
);
CREATE INDEX IF NOT EXISTS idx_theatre_bumps_case ON theatre_bumps(clinic_id, case_id);
CREATE INDEX IF NOT EXISTS idx_theatre_bumps_day ON theatre_bumps(clinic_id, done_at);

-- 0.189: the set of nursing readings a sepsis screen took its NEWS2 from. One per screen; it follows the screen (privacy.CHILD).
CREATE TABLE IF NOT EXISTS sepsis_screen_readings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  screen_id INTEGER NOT NULL UNIQUE REFERENCES sepsis_screens(id),
  observation_id INTEGER NOT NULL REFERENCES nursing_observations(id)
);

-- 0.190: the expected day of discharge for an inpatient stay, and when the person was ready to leave. One plan per visit; every change of
-- the day is kept with its reason. Patient data (privacy.DIRECT; the changes are its child).
CREATE TABLE IF NOT EXISTS discharge_plans (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL UNIQUE REFERENCES visits(id),
  first_day TEXT CHECK (first_day IS NULL OR length(first_day) = 10),
  day TEXT CHECK (day IS NULL OR length(day) = 10),
  ready_at TEXT,
  ready_by INTEGER REFERENCES users(id),
  CHECK ((first_day IS NULL) = (day IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_discharge_plans_patient ON discharge_plans(clinic_id, patient_id);

CREATE TABLE IF NOT EXISTS discharge_plan_changes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  plan_id INTEGER NOT NULL REFERENCES discharge_plans(id),
  old_day TEXT,
  new_day TEXT NOT NULL CHECK (length(new_day) = 10),
  reason TEXT NOT NULL CHECK (reason IN ('','clinical','tests','review','care','family','transport','other')),
  changed_at TEXT NOT NULL,
  changed_by INTEGER NOT NULL REFERENCES users(id),
  CHECK ((old_day IS NULL) = (reason = ''))
);
CREATE INDEX IF NOT EXISTS idx_discharge_plan_changes_plan ON discharge_plan_changes(clinic_id, plan_id);

-- 0.191: readings for children, checked against the clinic's own limits by age band. The bands and limits are the clinic's setting; the
-- readings are patient data (privacy.DIRECT).
CREATE TABLE IF NOT EXISTS child_obs_bands (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  label TEXT NOT NULL CHECK (label != '' AND length(label) <= 40),
  from_months INTEGER NOT NULL CHECK (from_months >= 0),
  to_months INTEGER NOT NULL CHECK (to_months <= 192),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  CHECK (to_months > from_months)
);
CREATE INDEX IF NOT EXISTS idx_child_obs_bands_clinic ON child_obs_bands(clinic_id, from_months);

CREATE TABLE IF NOT EXISTS child_obs_limits (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  band_id INTEGER NOT NULL REFERENCES child_obs_bands(id),
  measure TEXT NOT NULL CHECK (measure IN ('resp','pulse','spo2','systolic','temp')),
  low INTEGER,
  high INTEGER,
  CHECK (low IS NOT NULL OR high IS NOT NULL),
  CHECK (low IS NULL OR high IS NULL OR low < high),
  UNIQUE (band_id, measure)
);

CREATE TABLE IF NOT EXISTS child_observations (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  taken_at TEXT NOT NULL,
  resp INTEGER NOT NULL CHECK (resp BETWEEN 1 AND 150),
  pulse INTEGER NOT NULL CHECK (pulse BETWEEN 20 AND 300),
  spo2 INTEGER NOT NULL CHECK (spo2 BETWEEN 50 AND 100),
  systolic INTEGER CHECK (systolic IS NULL OR systolic BETWEEN 30 AND 250),
  temp_tenths INTEGER NOT NULL CHECK (temp_tenths BETWEEN 300 AND 450),
  consciousness TEXT NOT NULL CHECK (consciousness IN ('alert','voice','pain','unresponsive')),
  on_oxygen INTEGER NOT NULL DEFAULT 0 CHECK (on_oxygen IN (0,1)),
  concern INTEGER NOT NULL DEFAULT 0 CHECK (concern IN (0,1)),
  band_id INTEGER REFERENCES child_obs_bands(id),
  flags TEXT NOT NULL DEFAULT '',
  response TEXT NOT NULL DEFAULT '' CHECK (response IN ('','nurse_in_charge','doctor','urgent_review','emergency_team')),
  responded_at TEXT,
  responded_by INTEGER REFERENCES users(id),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_value','duplicate','other')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_child_observations_patient ON child_observations(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_child_observations_visit ON child_observations(visit_id, taken_at);

-- 0.192: ward staffing. Shifts of staff on a ward, and each ward's own targets. Staff data, not patient data.
CREATE TABLE IF NOT EXISTS ward_shifts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  role TEXT NOT NULL CHECK (role IN ('nurse','midwife','nursing_assistant','doctor','other')),
  starts_at TEXT NOT NULL,
  ends_at TEXT NOT NULL,
  created_by INTEGER NOT NULL REFERENCES users(id),
  cancel_reason TEXT NOT NULL DEFAULT '' CHECK (cancel_reason IN ('','sick','leave','moved','not_needed','other')),
  cancelled_at TEXT,
  cancelled_by INTEGER REFERENCES users(id),
  CHECK (ends_at > starts_at)
);
CREATE INDEX IF NOT EXISTS idx_ward_shifts_ward ON ward_shifts(clinic_id, ward_id, starts_at);
CREATE INDEX IF NOT EXISTS idx_ward_shifts_user ON ward_shifts(clinic_id, user_id, starts_at);

CREATE TABLE IF NOT EXISTS ward_staff_targets (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ward_id INTEGER NOT NULL UNIQUE REFERENCES wards(id),
  max_patients_per_registered INTEGER CHECK (max_patients_per_registered IS NULL OR max_patients_per_registered BETWEEN 1 AND 50),
  min_registered INTEGER CHECK (min_registered IS NULL OR min_registered BETWEEN 1 AND 50),
  CHECK (max_patients_per_registered IS NOT NULL OR min_registered IS NOT NULL)
);

-- 0.193: infection alerts and isolation. The clinic's list of alert conditions, each with the precautions it needs (CDC: contact, droplet,
-- airborne); an alert on a person; and the beds that are single rooms or airborne infection isolation rooms.
CREATE TABLE IF NOT EXISTS infection_conditions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  name TEXT NOT NULL,
  name_key TEXT NOT NULL,
  precaution TEXT NOT NULL CHECK (precaution IN ('contact','droplet','airborne')),
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  created_by INTEGER NOT NULL REFERENCES users(id),
  UNIQUE (clinic_id, name_key)
);

CREATE TABLE IF NOT EXISTS infection_alerts (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  condition_id INTEGER NOT NULL REFERENCES infection_conditions(id),
  visit_id INTEGER REFERENCES visits(id),                 -- the inpatient stay going on when it was raised, if any
  identified_on TEXT NOT NULL,                            -- YYYY-MM-DD
  source TEXT NOT NULL CHECK (source IN ('lab','clinical','elsewhere')),
  raised_at TEXT NOT NULL,
  raised_by INTEGER NOT NULL REFERENCES users(id),
  cleared_at TEXT,
  cleared_by INTEGER REFERENCES users(id),
  clear_reason TEXT NOT NULL DEFAULT '' CHECK (clear_reason IN ('','tests_negative','treatment_done','policy_time','other')),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','entered_in_error','duplicate')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  CHECK ((cleared_at IS NULL) = (clear_reason = ''))
);
CREATE INDEX IF NOT EXISTS idx_infection_alerts_patient ON infection_alerts(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_infection_alert ON infection_alerts(patient_id, condition_id) WHERE cleared_at IS NULL AND void_reason = '';

CREATE TABLE IF NOT EXISTS isolation_rooms (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  bed_id INTEGER NOT NULL UNIQUE REFERENCES beds(id),
  kind TEXT NOT NULL CHECK (kind IN ('single','airborne'))
);

-- 0.194: lines and catheters. Each invasive device put in a person during a visit, its reviews, and its removal; and how often the clinic
-- wants each kind reviewed (no numbers are built in).
CREATE TABLE IF NOT EXISTS invasive_devices (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  kind TEXT NOT NULL CHECK (kind IN ('peripheral_cannula','central_line','picc','urinary_catheter','other')),
  site TEXT NOT NULL DEFAULT '',
  inserted_at TEXT NOT NULL,                              -- YYYY-MM-DD HH:MM, clinic time
  inserted_by INTEGER NOT NULL REFERENCES users(id),
  removed_at TEXT,
  removed_by INTEGER REFERENCES users(id),
  removal_reason TEXT NOT NULL DEFAULT '' CHECK (removal_reason IN ('','not_needed','failed','suspected_infection','dislodged','left','other')),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','entered_in_error','duplicate')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  CHECK ((removed_at IS NULL) = (removal_reason = '')),
  CHECK (removed_at IS NULL OR removed_at >= inserted_at)
);
CREATE INDEX IF NOT EXISTS idx_invasive_devices_patient ON invasive_devices(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_invasive_devices_visit ON invasive_devices(visit_id);

CREATE TABLE IF NOT EXISTS device_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  device_id INTEGER NOT NULL REFERENCES invasive_devices(id),
  reviewed_at TEXT NOT NULL,
  still_needed INTEGER NOT NULL CHECK (still_needed IN (0,1)),
  site_ok INTEGER NOT NULL CHECK (site_ok IN (0,1)),
  reviewed_by INTEGER NOT NULL REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_device_reviews_device ON device_reviews(device_id, reviewed_at);

CREATE TABLE IF NOT EXISTS device_review_hours (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL CHECK (kind IN ('peripheral_cannula','central_line','picc','urinary_catheter','other')),
  hours INTEGER NOT NULL CHECK (hours BETWEEN 1 AND 168),
  UNIQUE (clinic_id, kind)
);

-- 0.195: hand hygiene observations on the WHO observation form. Staff data, not patient data: no person cared for is named.
CREATE TABLE IF NOT EXISTS hh_sessions (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  observed_at TEXT NOT NULL,                              -- YYYY-MM-DD HH:MM, clinic time, when the session began
  observer_id INTEGER NOT NULL REFERENCES users(id),
  closed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_hh_sessions_ward ON hh_sessions(clinic_id, ward_id, observed_at);

CREATE TABLE IF NOT EXISTS hh_opportunities (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  session_id INTEGER NOT NULL REFERENCES hh_sessions(id),
  category TEXT NOT NULL CHECK (category IN ('nurse_midwife','auxiliary','doctor','other')),
  moments TEXT NOT NULL CHECK (length(moments) BETWEEN 1 AND 9),   -- the WHO moments that apply, as "1,4"
  action TEXT NOT NULL CHECK (action IN ('rub','wash','missed')),
  gloves INTEGER NOT NULL DEFAULT 0 CHECK (gloves IN (0,1)),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','entered_in_error')),
  CHECK (action = 'missed' OR gloves = 0)
);
CREATE INDEX IF NOT EXISTS idx_hh_opportunities_session ON hh_opportunities(session_id);

-- 0.197: surgical site infection checks. Wound checks after an operation, each with the CDC NHSN type of surgical site infection found (or
-- none), and how many days after the operation the clinic follows each case (no number is built in).
CREATE TABLE IF NOT EXISTS ssi_checks (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  case_id INTEGER NOT NULL REFERENCES theatre_cases(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  checked_on TEXT NOT NULL,                               -- YYYY-MM-DD
  how TEXT NOT NULL CHECK (how IN ('ward','clinic','phone')),
  ssi_type TEXT NOT NULL CHECK (ssi_type IN ('none','superficial','deep','organ_space')),
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  recorded_at TEXT NOT NULL,
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_case','entered_in_error')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_ssi_checks_patient ON ssi_checks(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_ssi_checks_case ON ssi_checks(case_id);

CREATE TABLE IF NOT EXISTS ssi_settings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL UNIQUE REFERENCES clinics(id),
  follow_days INTEGER NOT NULL CHECK (follow_days BETWEEN 1 AND 90)
);

-- 0.198: infections linked to lines and catheters (CLABSI on a central or PICC line, CAUTI on a urinary catheter), one live record per
-- device, with the date of the event. The timing rule (in more than two days, still in that day or the day before) is checked in the code.
CREATE TABLE IF NOT EXISTS device_infections (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  device_id INTEGER NOT NULL REFERENCES invasive_devices(id),
  event TEXT NOT NULL CHECK (event IN ('clabsi','cauti')),
  event_on TEXT NOT NULL,                                 -- YYYY-MM-DD
  recorded_by INTEGER NOT NULL REFERENCES users(id),
  recorded_at TEXT NOT NULL,
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_device','entered_in_error','not_confirmed')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_device_infections_patient ON device_infections(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_device_infections_live ON device_infections(device_id) WHERE void_reason = '';

-- 0.200: antibiotic reviews on the ward (a time-out): the decision on an antibiotic on the ward round, and after how many hours the clinic
-- wants one (no number is built in).
CREATE TABLE IF NOT EXISTS abx_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  order_id INTEGER NOT NULL REFERENCES ward_med_orders(id),
  decision TEXT NOT NULL CHECK (decision IN ('continue','narrow','iv_to_oral','stop')),
  reviewed_at TEXT NOT NULL,                              -- YYYY-MM-DD HH:MM, clinic time
  reviewed_by INTEGER NOT NULL REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','wrong_medicine','entered_in_error')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_abx_reviews_patient ON abx_reviews(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_abx_reviews_order ON abx_reviews(order_id, reviewed_at);

CREATE TABLE IF NOT EXISTS abx_review_settings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL UNIQUE REFERENCES clinics(id),
  hours INTEGER NOT NULL CHECK (hours BETWEEN 1 AND 168)
);

-- 0.201: outbreak watch. The clinic's rule: so many new alerts of one condition on one ward within so many days. No numbers are built in.
CREATE TABLE IF NOT EXISTS outbreak_rules (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL UNIQUE REFERENCES clinics(id),
  cases INTEGER NOT NULL CHECK (cases BETWEEN 2 AND 50),
  days INTEGER NOT NULL CHECK (days BETWEEN 1 AND 90)
);

-- 0.202: how many minutes a critical lab result may stay open before it is passed on (set by the clinic; none built in).
CREATE TABLE IF NOT EXISTS lab_critical_settings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL UNIQUE REFERENCES clinics(id),
  minutes INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 1440)
);

-- 0.203: medicines reconciliation on admission (NICE QS120 statement 4, from NG5): the medicines a person took before an inpatient stay, from
-- the sources ticked, each with what is to happen to it in hospital, and within how many hours of admission the clinic wants the list (none
-- built in). Medicine names, doses and how often are typed by staff.
CREATE TABLE IF NOT EXISTS med_reconciliations (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  sources TEXT NOT NULL DEFAULT '',                       -- keys from services/medrec.py SOURCES, joined by commas
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done')),
  no_medicines INTEGER NOT NULL DEFAULT 0 CHECK (no_medicines IN (0,1)),
  started_at TEXT NOT NULL,                               -- YYYY-MM-DD HH:MM, clinic time
  started_by INTEGER NOT NULL REFERENCES users(id),
  done_at TEXT,
  done_by INTEGER REFERENCES users(id),
  void_reason TEXT NOT NULL DEFAULT '' CHECK (void_reason IN ('','wrong_person','entered_in_error')),
  voided_at TEXT,
  voided_by INTEGER REFERENCES users(id),
  CHECK (status = 'open' OR (done_at IS NOT NULL AND done_by IS NOT NULL AND sources != '')),
  CHECK (status = 'done' OR (done_at IS NULL AND no_medicines = 0))
);
CREATE INDEX IF NOT EXISTS idx_med_reconciliations_patient ON med_reconciliations(clinic_id, patient_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_med_reconciliations_live ON med_reconciliations(visit_id) WHERE void_reason = '';

CREATE TABLE IF NOT EXISTS med_rec_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  reconciliation_id INTEGER NOT NULL REFERENCES med_reconciliations(id),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  dose TEXT NOT NULL DEFAULT '' CHECK (length(dose) <= 60),
  frequency TEXT NOT NULL DEFAULT '' CHECK (length(frequency) <= 60),
  route TEXT NOT NULL CHECK (route IN ('oral','sublingual','inhaled','nasal','eye','ear','skin','rectal','vaginal','subcutaneous',
                                        'intramuscular','intravenous','other')),
  action TEXT NOT NULL CHECK (action IN ('continue','change','hold','stop')),
  difference INTEGER NOT NULL DEFAULT 0 CHECK (difference IN (0,1)),
  added_at TEXT NOT NULL,
  added_by INTEGER NOT NULL REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_med_rec_items_patient ON med_rec_items(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_med_rec_items_rec ON med_rec_items(reconciliation_id);

CREATE TABLE IF NOT EXISTS med_rec_settings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL UNIQUE REFERENCES clinics(id),
  hours INTEGER NOT NULL CHECK (hours BETWEEN 1 AND 168)
);

-- 0.206: when a bed was out of use and why. One row per time out of use, from when it was taken out until it was put back (open while it
-- is still out). Bed data, not patient data. Used by the bed occupancy report (0.204) so that a past day counts the beds in use that day.
CREATE TABLE IF NOT EXISTS bed_closures (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  bed_id INTEGER NOT NULL REFERENCES beds(id),
  reason TEXT NOT NULL CHECK (reason IN ('repair','cleaning','infection','staffing','other')),
  closed_at TEXT NOT NULL,                                -- YYYY-MM-DD HH:MM, clinic time
  closed_by INTEGER REFERENCES users(id),
  reopened_at TEXT,
  reopened_by INTEGER REFERENCES users(id),
  CHECK (reopened_at IS NULL OR reopened_at >= closed_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_bed_closures_open ON bed_closures(bed_id) WHERE reopened_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_bed_closures_bed ON bed_closures(clinic_id, bed_id, closed_at);

-- 0.207: when a ward was out of use and why, kept like bed_closures (0.206). Ward data, not patient data.
CREATE TABLE IF NOT EXISTS ward_closures (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  ward_id INTEGER NOT NULL REFERENCES wards(id),
  reason TEXT NOT NULL CHECK (reason IN ('repair','cleaning','infection','staffing','other')),
  closed_at TEXT NOT NULL,                                -- YYYY-MM-DD HH:MM, clinic time
  closed_by INTEGER REFERENCES users(id),
  reopened_at TEXT,
  reopened_by INTEGER REFERENCES users(id),
  CHECK (reopened_at IS NULL OR reopened_at >= closed_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_ward_closures_open ON ward_closures(ward_id) WHERE reopened_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_ward_closures_ward ON ward_closures(clinic_id, ward_id, closed_at);

-- 0.209: the clinic's own targets for the time from order to checked result, for lab tests and imaging exams, routine and urgent apart
-- (minutes, 1 to 7 days). No number is built in.
CREATE TABLE IF NOT EXISTS turnaround_targets (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  kind TEXT NOT NULL CHECK (kind IN ('lab','imaging')),
  priority TEXT NOT NULL CHECK (priority IN ('routine','urgent')),
  minutes INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 10080),
  UNIQUE (clinic_id, kind, priority)
);

-- 0.214: the clinic's own maternity early warning chart. A manager copies the bands from the printed chart the clinic uses (for example the
-- national MEWS chart for England): for each reading, the values from low to high (either end open) that score 1 or 2 points. Values outside
-- every band score 0. The clinic's chart is used only once it is switched on, and it can be switched on only when every reading has a band;
-- until then the bands of the BMJ Medicine 2024 paper (0.141) are used. Clinic settings, not patient data.
CREATE TABLE IF NOT EXISTS mews_chart_bands (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  measure TEXT NOT NULL CHECK (measure IN ('resp_rate','spo2','temp_tenths','pulse_antenatal','pulse_postnatal','systolic','diastolic')),
  low INTEGER,
  high INTEGER,
  points INTEGER NOT NULL CHECK (points IN (1,2)),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (low IS NOT NULL OR high IS NOT NULL),
  CHECK (low IS NULL OR high IS NULL OR low <= high)
);
CREATE INDEX IF NOT EXISTS idx_mews_chart_bands_clinic ON mews_chart_bands(clinic_id, measure);

CREATE TABLE IF NOT EXISTS mews_chart_settings (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  own_chart INTEGER NOT NULL DEFAULT 0 CHECK (own_chart IN (0,1)),
  changed_at TEXT,
  changed_by INTEGER REFERENCES users(id)
);

-- 0.218: the clinic's own limit for a late start in theatre, in minutes (the theatre list, the theatre report and the session use). No row
-- means the 15 minutes used since 0.87. Clinic settings, not patient data.
CREATE TABLE IF NOT EXISTS theatre_settings (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  late_minutes INTEGER NOT NULL CHECK (late_minutes BETWEEN 1 AND 120),
  changed_at TEXT,
  changed_by INTEGER REFERENCES users(id)
);
-- 0.219 medicine prices: the clinic's price of one unit from a given day. No row before the first day: the single price of drug_stock applies.
CREATE TABLE IF NOT EXISTS drug_price_changes (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  drug_id INTEGER NOT NULL REFERENCES drugs(id),
  effective_from TEXT NOT NULL,
  unit_price_p INTEGER NOT NULL CHECK (unit_price_p >= 0),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (drug_id, effective_from)
);
CREATE INDEX IF NOT EXISTS idx_drug_price_changes_drug ON drug_price_changes(clinic_id, drug_id, effective_from);

-- 0.219 medicine prices: what a payer allows for one unit of a medicine from a given day. No row: claims use the clinic's price.
CREATE TABLE IF NOT EXISTS payer_drug_prices (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  payer_id INTEGER NOT NULL REFERENCES payers(id),
  drug_id INTEGER NOT NULL REFERENCES drugs(id),
  effective_from TEXT NOT NULL,
  unit_price_p INTEGER NOT NULL CHECK (unit_price_p >= 0),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (payer_id, drug_id, effective_from)
);
CREATE INDEX IF NOT EXISTS idx_payer_drug_prices_lookup ON payer_drug_prices(clinic_id, payer_id, drug_id, effective_from);
CREATE TABLE IF NOT EXISTS bed_settings (                -- 0.222: whether a bed that is let go must be marked clean before it is given again
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  cleaning_step INTEGER NOT NULL DEFAULT 0 CHECK (cleaning_step IN (0,1)),
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS bed_cleanings (               -- 0.222: each time a bed was let go and then marked clean
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  bed_id INTEGER NOT NULL REFERENCES beds(id),
  freed_at TEXT NOT NULL,
  cleaned_at TEXT,
  cleaned_by INTEGER REFERENCES users(id),
  CHECK (cleaned_at IS NULL OR cleaned_at >= freed_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_cleaning_per_bed ON bed_cleanings(bed_id) WHERE cleaned_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_bed_cleanings_clinic ON bed_cleanings(clinic_id, freed_at);
CREATE TABLE IF NOT EXISTS ward_transfers (              -- 0.223: a request for a person to go to another ward, and how it ended
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  from_ward_id INTEGER REFERENCES wards(id),
  to_ward_id INTEGER NOT NULL REFERENCES wards(id),
  reason TEXT NOT NULL CHECK (reason IN ('step_up','step_down','specialty','isolation','capacity','other')),
  status TEXT NOT NULL DEFAULT 'requested' CHECK (status IN ('requested','done','declined','cancelled')),
  requested_by INTEGER NOT NULL REFERENCES users(id),
  requested_at TEXT NOT NULL,
  closed_by INTEGER REFERENCES users(id),
  closed_at TEXT,
  decline_reason TEXT CHECK (decline_reason IS NULL OR decline_reason IN ('no_bed','not_suitable','staffing','other')),
  bed_id INTEGER REFERENCES beds(id),
  CHECK ((status = 'requested') = (closed_at IS NULL)),
  CHECK ((status = 'declined') = (decline_reason IS NOT NULL)),
  CHECK ((status = 'done') = (bed_id IS NOT NULL)),
  CHECK (closed_at IS NULL OR closed_at >= requested_at),
  CHECK (from_ward_id IS NULL OR from_ward_id != to_ward_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_transfer_per_visit ON ward_transfers(visit_id) WHERE status = 'requested';
CREATE INDEX IF NOT EXISTS idx_ward_transfers_open ON ward_transfers(clinic_id, status, requested_at);
CREATE INDEX IF NOT EXISTS idx_ward_transfers_patient ON ward_transfers(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS bed_charge_settings (         -- 0.224: whether a stay over a rate change is charged night by night at each night's rate
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  split_at_change INTEGER NOT NULL DEFAULT 0 CHECK (split_at_change IN (0,1)),
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS theatre_rules (               -- 0.225: whether the WHO checklist questions must be answered at sign in, time out and sign out
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  checklist_required INTEGER NOT NULL DEFAULT 0 CHECK (checklist_required IN (0,1)),
  changed_by INTEGER REFERENCES users(id),
  changed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sepsis_prompt_settings (      -- 0.226: the clinic's NEWS2 score from which the sepsis board prompts a screen (none: no prompt)
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  news2_from INTEGER NOT NULL CHECK (news2_from BETWEEN 1 AND 20),
  changed_by INTEGER REFERENCES users(id),
  changed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sepsis_prompt_dismissals (    -- 0.226: a set of readings a clinician marked as not needing a sepsis screen
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  observation_id INTEGER NOT NULL UNIQUE REFERENCES nursing_observations(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  reason TEXT NOT NULL CHECK (reason IN ('no_infection','known_cause','end_of_life','other')),
  made_by INTEGER NOT NULL REFERENCES users(id),
  made_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_sepsis_prompt_dismissals_patient ON sepsis_prompt_dismissals(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS ward_shift_swaps (            -- 0.228: two shifts whose people changed places, and who made the swap
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  shift_a INTEGER NOT NULL REFERENCES ward_shifts(id),
  shift_b INTEGER NOT NULL REFERENCES ward_shifts(id),
  user_a INTEGER NOT NULL REFERENCES users(id),
  user_b INTEGER NOT NULL REFERENCES users(id),
  made_by INTEGER NOT NULL REFERENCES users(id),
  made_at TEXT NOT NULL,
  CHECK (shift_a != shift_b AND user_a != user_b)
);
CREATE INDEX IF NOT EXISTS idx_ward_shift_swaps ON ward_shift_swaps(clinic_id, made_at);

-- 0.229: the controlled drugs register. Each stock move of an item on the register is a line; a second member of the clinical staff
-- witnesses it once, and never the person who made it. A stock check is confirmed by a second person. No typed words are kept here.
CREATE TABLE IF NOT EXISTS cd_items (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  added_by INTEGER NOT NULL REFERENCES users(id),
  added_at TEXT NOT NULL,
  before_move_id INTEGER NOT NULL DEFAULT 0,             -- the item's last stock move when it was put on the register: older lines need no witness
  UNIQUE (clinic_id, item_id)
);
CREATE TABLE IF NOT EXISTS cd_witnesses (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  move_id INTEGER NOT NULL UNIQUE REFERENCES stock_moves(id),
  witness_by INTEGER NOT NULL REFERENCES users(id),
  witnessed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cd_witnesses ON cd_witnesses(clinic_id, witnessed_at);
CREATE TABLE IF NOT EXISTS cd_checks (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  book_qty INTEGER NOT NULL,
  counted_qty INTEGER NOT NULL CHECK (counted_qty >= 0),
  checked_by INTEGER NOT NULL REFERENCES users(id),
  checked_at TEXT NOT NULL,
  confirmed_by INTEGER REFERENCES users(id),
  confirmed_at TEXT,
  CHECK ((confirmed_by IS NULL) = (confirmed_at IS NULL)),
  CHECK (confirmed_by IS NULL OR confirmed_by != checked_by)
);
CREATE INDEX IF NOT EXISTS idx_cd_checks_item ON cd_checks(clinic_id, item_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_cd_check ON cd_checks(item_id) WHERE confirmed_by IS NULL;
CREATE TABLE IF NOT EXISTS cd_settings (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  check_every_days INTEGER CHECK (check_every_days IS NULL OR check_every_days BETWEEN 1 AND 31)
);

-- 0.231: a person's numbers from outside the clinic (Ghana Card, NHIS, passport, other). A number belongs to one person in a clinic.
CREATE TABLE IF NOT EXISTS patient_identifiers (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  kind TEXT NOT NULL CHECK (kind IN ('ghana_card','nhis','passport','other')),
  value TEXT NOT NULL CHECK (length(value) BETWEEN 3 AND 40),
  added_by INTEGER REFERENCES users(id),
  added_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (clinic_id, kind, value)
);
CREATE INDEX IF NOT EXISTS idx_patient_identifiers_patient ON patient_identifiers(clinic_id, patient_id);
-- 0.235: imaging reports brought in from the old system. History only: no order, no charge and no review step; shown on the person's
-- imaging page as from the old system.
CREATE TABLE IF NOT EXISTS old_imaging_reports (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  exam TEXT NOT NULL DEFAULT '',
  modality TEXT NOT NULL DEFAULT 'other' CHECK (modality IN ('xray','opg','cbct','ct','mri','ultrasound','other')),
  done_at TEXT,
  status TEXT NOT NULL DEFAULT 'final' CHECK (status IN ('final','corrected')),
  report TEXT NOT NULL CHECK (report <> ''),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_old_imaging_reports_patient ON old_imaging_reports(clinic_id, patient_id, done_at);

-- 0.244: neurological observations (the Glasgow Coma Scale and the pupils). NULL in eye, verbal or motor means not testable.
CREATE TABLE IF NOT EXISTS neuro_obs (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  eye INTEGER CHECK (eye BETWEEN 1 AND 4),
  verbal INTEGER CHECK (verbal BETWEEN 1 AND 5),
  motor INTEGER CHECK (motor BETWEEN 1 AND 6),
  total INTEGER CHECK (total IS NULL OR total = eye + verbal + motor),
  left_pupil TEXT NOT NULL CHECK (left_pupil IN ('brisk','sluggish','none','nt')),
  right_pupil TEXT NOT NULL CHECK (right_pupil IN ('brisk','sluggish','none','nt')),
  left_mm INTEGER CHECK (left_mm IS NULL OR (left_mm BETWEEN 1 AND 9 AND left_pupil != 'nt')),
  right_mm INTEGER CHECK (right_mm IS NULL OR (right_mm BETWEEN 1 AND 9 AND right_pupil != 'nt')),
  gcs_p INTEGER CHECK (gcs_p IS NULL OR gcs_p BETWEEN 1 AND 15),
  reason TEXT NOT NULL DEFAULT '',                         -- why a response or a pupil could not be tested; never in the activity log
  taken_at TEXT NOT NULL,
  taken_by INTEGER NOT NULL REFERENCES users(id),
  CHECK ((total IS NULL) = (eye IS NULL OR verbal IS NULL OR motor IS NULL)),
  CHECK (gcs_p IS NULL OR (total IS NOT NULL AND left_pupil != 'nt' AND right_pupil != 'nt'
         AND gcs_p = total - (CASE WHEN left_pupil = 'none' THEN 1 ELSE 0 END) - (CASE WHEN right_pupil = 'none' THEN 1 ELSE 0 END))),
  CHECK (gcs_p IS NOT NULL OR total IS NULL OR left_pupil = 'nt' OR right_pupil = 'nt'),
  CHECK ((reason != '') = (eye IS NULL OR verbal IS NULL OR motor IS NULL OR left_pupil = 'nt' OR right_pupil = 'nt'))
);
CREATE INDEX IF NOT EXISTS idx_neuro_obs_patient ON neuro_obs(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_neuro_obs_visit ON neuro_obs(clinic_id, visit_id, taken_at);

-- 0.245: whether the clinic is a dental clinic or a hospital, and for a dental clinic whether its manager has switched the hospital pages on.
-- With no row the clinic is treated as a hospital, so a clinic that has never chosen keeps every page it had.
CREATE TABLE IF NOT EXISTS clinic_facility (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  kind TEXT NOT NULL CHECK (kind IN ('dental','hospital')),
  hospital_pages INTEGER NOT NULL CHECK (hospital_pages IN (0,1)),
  changed_by INTEGER REFERENCES users(id),
  changed_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (kind = 'dental' OR hospital_pages = 1)
);

-- 0.246: wound charts. A wound with its site and kind, and a review of it at each dressing change, until it heals.
CREATE TABLE IF NOT EXISTS wounds (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  site TEXT NOT NULL CHECK (length(site) BETWEEN 3 AND 60),
  kind TEXT NOT NULL CHECK (kind IN ('surgical','burn','leg_ulcer','diabetic_foot','trauma','other')),
  found_at TEXT NOT NULL,
  opened_by INTEGER REFERENCES users(id),
  healed_at TEXT,
  healed_by INTEGER REFERENCES users(id),
  CHECK (healed_at IS NULL OR healed_at >= found_at),
  CHECK ((healed_at IS NULL) = (healed_by IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_wounds_patient ON wounds(clinic_id, patient_id);
CREATE TABLE IF NOT EXISTS wound_reviews (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  wound_id INTEGER NOT NULL REFERENCES wounds(id),
  seen_at TEXT NOT NULL,
  length_mm INTEGER NOT NULL CHECK (length_mm BETWEEN 0 AND 999),
  width_mm INTEGER NOT NULL CHECK (width_mm BETWEEN 0 AND 999),
  depth_mm INTEGER CHECK (depth_mm BETWEEN 0 AND 999),
  tissue TEXT NOT NULL CHECK (tissue != ''),
  exudate TEXT NOT NULL CHECK (exudate IN ('nil','low','moderate','high')),
  infection TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  dressing TEXT NOT NULL DEFAULT '',
  next_due TEXT,
  seen_by INTEGER REFERENCES users(id),
  CHECK (next_due IS NULL OR next_due > seen_at)
);
CREATE INDEX IF NOT EXISTS idx_wound_reviews_patient ON wound_reviews(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_wound_reviews_wound ON wound_reviews(wound_id, seen_at);

-- 0.247: bowel charts. Each bowel movement of a person on a stay or in the emergency department, with its Bristol stool type (1 to 7).
CREATE TABLE IF NOT EXISTS bowel_movements (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  passed_at TEXT NOT NULL,
  stool_type INTEGER NOT NULL CHECK (stool_type BETWEEN 1 AND 7),
  amount TEXT NOT NULL CHECK (amount IN ('small','medium','large')),
  colour TEXT NOT NULL DEFAULT '' CHECK (length(colour) <= 30),
  sample_sent INTEGER NOT NULL DEFAULT 0 CHECK (sample_sent IN (0,1)),
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 120),
  recorded_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_bowel_movements_patient ON bowel_movements(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_bowel_movements_visit ON bowel_movements(visit_id, passed_at);

-- 0.248: blood glucose charts. The range is the clinic's own, set by a manager (nothing until then); readings in tenths of mmol/L.
CREATE TABLE IF NOT EXISTS glucose_settings (
  clinic_id INTEGER PRIMARY KEY REFERENCES clinics(id),
  low_tenths INTEGER NOT NULL CHECK (low_tenths BETWEEN 10 AND 400),
  high_tenths INTEGER NOT NULL CHECK (high_tenths BETWEEN 10 AND 400),
  set_by INTEGER REFERENCES users(id),
  set_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (low_tenths < high_tenths)
);
CREATE TABLE IF NOT EXISTS glucose_readings (
  id INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinics(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  visit_id INTEGER NOT NULL REFERENCES visits(id),
  taken_at TEXT NOT NULL,
  glucose_tenths INTEGER NOT NULL CHECK (glucose_tenths BETWEEN 10 AND 400),
  ketone_tenths INTEGER CHECK (ketone_tenths BETWEEN 0 AND 99),
  flag TEXT CHECK (flag IN ('low','high','in')),
  low_tenths INTEGER,                          -- the clinic's range when the reading was taken
  high_tenths INTEGER,
  action TEXT NOT NULL DEFAULT '' CHECK (length(action) <= 120),
  recheck_at TEXT,
  taken_by INTEGER REFERENCES users(id),
  CHECK ((flag IS NULL) = (low_tenths IS NULL) AND (low_tenths IS NULL) = (high_tenths IS NULL)),
  CHECK (flag IS NULL OR flag = CASE WHEN glucose_tenths < low_tenths THEN 'low' WHEN glucose_tenths > high_tenths THEN 'high' ELSE 'in' END),
  CHECK (flag IS NULL OR flag = 'in' OR length(action) >= 3),
  CHECK (recheck_at IS NULL OR recheck_at > taken_at)
);
CREATE INDEX IF NOT EXISTS idx_glucose_readings_patient ON glucose_readings(clinic_id, patient_id);
CREATE INDEX IF NOT EXISTS idx_glucose_readings_visit ON glucose_readings(visit_id, taken_at);
