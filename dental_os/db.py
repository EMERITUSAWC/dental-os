import atexit
import hashlib
import os
import sqlite3
from pathlib import Path

from flask import current_app, g

from . import dbpg

SCHEMA = Path(__file__).with_name("schema.sql")
_TEST_SCHEMAS = set()


def is_postgres(path):
    return dbpg.is_url(path) or bool(os.environ.get("DENTAL_OS_TEST_PG") and str(path) != ":memory:")


def _drop_test_schemas():
    url = os.environ.get("DENTAL_OS_TEST_PG")
    if not url or not _TEST_SCHEMAS:
        return
    try:
        raw = dbpg.open_raw(url)
        cur = raw.cursor()
        for name in list(_TEST_SCHEMAS):
            cur.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % name)
        raw.commit()
        raw.close()
    except Exception:                                      # noqa: BLE001 - cleaning up a test server must never fail a test run
        pass


atexit.register(_drop_test_schemas)


def connect(path):
    test_url = os.environ.get("DENTAL_OS_TEST_PG")
    if dbpg.is_url(path):
        return dbpg.connect(str(path))
    if test_url and str(path) != ":memory:":
        # Test mode: every database file path gets its own schema on one PostgreSQL server, so the whole suite runs unchanged.
        schema = "t_" + hashlib.md5(str(path).encode(), usedforsecurity=False).hexdigest()[:20]
        if schema not in _TEST_SCHEMAS:
            raw = dbpg.open_raw(test_url)
            raw.cursor().execute('CREATE SCHEMA IF NOT EXISTS "%s"' % schema)
            raw.commit()
            raw.close()
            _TEST_SCHEMAS.add(schema)
        return dbpg.connect(test_url, schema)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def ensure_column(conn, table, column, ddl):
    """Add a column to an existing table if it is not there yet. Lets older databases pick up new fields."""
    if isinstance(conn, dbpg.Connection):
        cols = conn.table_columns(table)
        ddl = dbpg.translate_ddl(ddl)
    else:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


# New columns on tables that already existed in an earlier version: (table, column, definition).
COLUMN_UPGRADES = [
    ("users", "must_change_password", "INTEGER NOT NULL DEFAULT 0"),
    ("payments", "purpose", "TEXT NOT NULL DEFAULT 'treatment'"),       # 'membership' fees stay out of the treatment balance
    ("payments", "plan_id", "INTEGER"),                                  # a deposit held against a treatment plan
    ("payments", "claim_id", "INTEGER"),                                 # a payment from a payer, matched to a claim
    ("clinics", "tax_name", "TEXT"),                                     # for example VAT, GST, NHIL. Empty means no tax on invoices
    ("clinics", "tax_rate_bp", "INTEGER NOT NULL DEFAULT 0"),            # basis points: 1500 = 15%
    ("clinics", "tax_inclusive", "INTEGER NOT NULL DEFAULT 1"),          # 1: prices already include tax
    ("clinics", "tax_number", "TEXT"),
    ("clinics", "invoice_footer", "TEXT"),                               # for example bank details
    ("messages", "read_at", "TEXT"),                                     # for replies from patients: when staff read them
    ("clinics", "org_id", "INTEGER"),                                    # the group this clinic belongs to, if any
    ("procedure_codes", "tax_rate_id", "INTEGER"),                       # empty: the clinic's default tax rate applies
    ("users", "totp_secret", "TEXT"),                                    # encrypted. Empty until two-step login is being set up
    ("users", "totp_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "totp_last_step", "INTEGER NOT NULL DEFAULT 0"),           # the last 30-second step used, so a code works once
    ("clinics", "require_2fa", "INTEGER NOT NULL DEFAULT 0"),            # 1: every staff member must use two-step login
    ("patients", "anonymised_on", "TEXT"),                               # set when a manager removed the person's identity details
    ("clinics", "language", "TEXT NOT NULL DEFAULT 'en'"),               # language of menus and patient documents: en or fr
    ("users", "language", "TEXT"),                                       # a member of staff's own choice. Empty means the clinic's
    ("patients", "language", "TEXT"),                                    # the language for this patient's messages and documents
    ("clinics", "retention_years", "INTEGER NOT NULL DEFAULT 10"),       # a starting value only. The clinic's lawyer decides the real period
    ("invoice_lines", "tax_name", "TEXT"),
    ("invoice_lines", "tax_rate_bp", "INTEGER NOT NULL DEFAULT 0"),
    ("messages", "provider_id", "TEXT"),                                 # WhatsApp's own number for a message sent through the API (the wamid)
    ("messages", "error", "TEXT"),                                       # why WhatsApp could not deliver it
    ("clinics", "voice_perio", "INTEGER NOT NULL DEFAULT 0"),            # 1: the gum chart screen offers hands-free entry by voice
    ("clinics", "voice_cloud", "INTEGER NOT NULL DEFAULT 0"),
    ("clinics", "voice_notes", "INTEGER NOT NULL DEFAULT 0"),
    ("claims", "edi_ack", "TEXT"),
    ("api_keys", "fhir", "INTEGER NOT NULL DEFAULT 0"),
    ("ai_account", "assistant", "INTEGER NOT NULL DEFAULT 0"),           # 0.65: the in-app assistant, switched on separately from note drafting                  # 0.64: 1 lets the key read clinical records through FHIR                                       # 0.63: the latest acknowledgement from the clearinghouse or payer            # 0.61: dictation in clinical notes, on the device only            # 1: voice may use the browser maker's online speech service when the device cannot listen itself
    ("clinics", "tooth_notation", "TEXT NOT NULL DEFAULT 'fdi'"),        # how teeth are shown and typed: fdi, universal or palmer. Stored as FDI
    ("appointments", "type_id", "INTEGER"),                              # the appointment type it was booked as, if any
    ("appointments", "arrived_at", "TEXT"),                              # checked in at the desk, clinic time
    ("appointments", "seated_at", "TEXT"),                               # taken into the surgery
    ("appointments", "dismissed_at", "TEXT"),                            # left the surgery
    ("clinics", "address", "TEXT"),                                      # printed on letters and prescriptions
    ("clinics", "email", "TEXT"),
    ("clinics", "bp_amber", "TEXT NOT NULL DEFAULT '160/100'"),          # blood pressure at or above this: defer planned treatment and refer
    ("clinics", "bp_red", "TEXT NOT NULL DEFAULT '180/110'"),            # at or above this: no treatment without a doctor's advice
    ("providers", "reg_body", "TEXT"),                                   # for example GDC, Medical and Dental Council
    ("providers", "reg_number", "TEXT"),
    ("providers", "qualifications", "TEXT"),
    ("patients", "referrer_id", "INTEGER"),                              # who sent this patient to us
    ("patients", "referral_source", "TEXT"),                             # how they heard of us, when no referrer is named
    ("patient_cover", "cover_rank", "INTEGER NOT NULL DEFAULT 1"),            # 1: the main cover. 2: a second payer, who pays after the first
    ("patient_cover", "deductible_p", "INTEGER NOT NULL DEFAULT 0"),     # the excess the patient pays first each benefit year
    ("patient_cover", "deductible_on_preventive", "INTEGER NOT NULL DEFAULT 0"),  # 0: check-ups, cleaning and X-rays skip the excess
    ("patient_cover", "year_start_month", "INTEGER NOT NULL DEFAULT 1"), # the month the benefit year starts, 1 = January
    ("patient_cover", "ortho_max_p", "INTEGER"),                         # a lifetime limit for orthodontics, if the payer has one
    ("patient_cover", "waiting_from", "TEXT"),                           # waiting periods count from this date (default: the cover start)
    ("patient_cover", "verified_on", "TEXT"),                            # when someone last checked the cover with the payer
    ("patient_cover", "verified_by", "INTEGER"),
    ("patient_cover", "verify_note", "TEXT"),
    ("claim_items", "deductible_p", "INTEGER NOT NULL DEFAULT 0"),       # the part of this line the patient pays as excess
    ("claim_items", "note", "TEXT"),                                     # why the payer is expected to pay less, for example a waiting period
    ("payments", "payer_payment_id", "INTEGER"),                         # the payer's payment this was part of
    ("clinics", "export_account", "TEXT"),                               # sales account code for the accountant's invoice export
    ("clinics", "export_tax_type", "TEXT"),                              # the tax type name used in the clinic's accounting package
    ("procedure_codes", "cdt_code", "TEXT"),                             # the clinic's own CDT code for US claims, from its CDT licence
    ("providers", "npi", "TEXT"),                                        # US National Provider Identifier, for claims
    ("payers", "edi_payer_id", "TEXT"),                                  # the payer's ID at the clinic's clearinghouse
    ("patient_cover", "relationship", "TEXT"),                           # who holds the policy: self, spouse, child, other
    ("patient_cover", "holder_first", "TEXT"),
    ("patient_cover", "holder_last", "TEXT"),
    ("patient_cover", "holder_dob", "TEXT"),
    ("patient_cover", "holder_gender", "TEXT"),
    ("patient_cover", "group_no", "TEXT"),
    ("patient_cover", "holder_address", "TEXT"),
    ("patient_cover", "holder_city", "TEXT"),
    ("patient_cover", "holder_state", "TEXT"),
    ("patient_cover", "holder_zip", "TEXT"),
    ("providers", "nhs_performer_no", "TEXT"),                           # England: the dentist's NHS performer number
    ("procedure_codes", "nhs_class", "TEXT"),                            # England: which NHS band this procedure belongs to, empty if not NHS work
    ("users", "perm_group_id", "INTEGER"),                                # a permission group that narrows what the role allows
    ("pay_accounts", "allow_save", "INTEGER NOT NULL DEFAULT 0"),        # 1: patients may choose to keep their card on file
    ("pay_links", "save_card", "INTEGER NOT NULL DEFAULT 0"),            # the patient asked to keep the card used on this link
    ("pay_links", "auto_ok", "INTEGER NOT NULL DEFAULT 0"),              # and to have monthly fees charged to it
    ("pay_links", "consent_text", "TEXT"),
    ("pay_links", "consent_at", "TEXT"),
    ("membership_charges", "auto_tried", "INTEGER NOT NULL DEFAULT 0"),  # the saved card was tried for this fee
    ("patients", "prefers_sms", "INTEGER NOT NULL DEFAULT 0"),           # 1: send messages by SMS rather than WhatsApp
    ("ortho_charges", "auto_tried", "INTEGER NOT NULL DEFAULT 0"),       # the saved card was tried for this ortho amount
    ("patients", "fee_schedule_id", "INTEGER"),                          # empty: the standard prices
    ("patients", "merged_into", "INTEGER"),                              # set when this record was a duplicate, merged into that one
    ("procedures", "dx_code", "TEXT"),                                   # 0.52: the ICD-10 diagnosis, for claims that ask for one
    ("claim_items", "dx_code", "TEXT"),                                  # the diagnosis as sent on the claim
    ("claims", "batch_id", "INTEGER"),                                   # the monthly batch it was sent in
    ("payers", "needs_dx", "INTEGER NOT NULL DEFAULT 0"),                # 1: every claim line must carry a diagnosis
    ("clinics", "plan_state", "TEXT NOT NULL DEFAULT 'active'"),         # 0.53: trial, active, past_due, suspended, cancelled
    ("clinics", "trial_ends_on", "TEXT"),
    ("clinics", "state_reason", "TEXT"),                                 # why the service paused or closed the clinic, shown to its manager
    ("clinics", "plan_id", "INTEGER"),                                   # 0.54: the plan it pays for
    ("clinics", "paid_until", "TEXT"),                                   # paid up to this date; the next bill starts here
    ("operators", "totp_secret", "TEXT"),                                # 0.68: encrypted. The operator's two-step login
    ("operators", "totp_last_step", "INTEGER NOT NULL DEFAULT 0"),
    ("operators", "role", "TEXT NOT NULL DEFAULT 'owner'"),            # 0.69: owner, support, finance, sales, engineering
    ("operators", "must_change", "INTEGER NOT NULL DEFAULT 0"),          # 0.69: a one-time password from the owner: choose your own
    ("operators", "starts_on", "TEXT"),                                  # 0.71: the login works from this day
    ("operators", "ends_on", "TEXT"),                                    # 0.71: and stops after this day (a contract or a leaver)
    ("operators", "email", "TEXT"),                                      # 0.71: work email, for the team list
    ("clinics", "offer_membership", "INTEGER NOT NULL DEFAULT 1"),       # 0.73: show membership savings on quotes for patients without cover
    ("patient_files", "teeth", "TEXT"),                                  # 0.74: FDI teeth an X-ray or photo shows, "36,37", for comparing over time
    ("clinics", "card_fee_bp", "INTEGER NOT NULL DEFAULT 0"),            # 0.74: credit card fee in hundredths of a per cent (300 = 3%); 0 is off
]


def init_schema(conn):
    conn.executescript(SCHEMA.read_text())
    for table, column, ddl in COLUMN_UPGRADES:
        ensure_column(conn, table, column, ddl)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_provider ON messages(clinic_id, provider_id)")
    conn.commit()
    lock_logs(conn)


LOCKED = ("audit_log", "audit_seals")        # 0.67: rows go in and are never changed or removed
LOCKED_MESSAGE = "The activity log cannot be changed or deleted."


REAGENT_LOCKED_MESSAGE = "Reagent, calibration and lot records are never changed or deleted. Retire a lot instead."
IMPORT_LOCKED_MESSAGE = "An import record is never changed or deleted."
SHARE_LOCKED_MESSAGE = "A result share is never changed or deleted. Withdraw it with a reason instead."
QC_LOCKED_MESSAGE = "A quality control run cannot be changed or deleted. Run the control again."
PC_LOCKED_MESSAGE = "An applied or cancelled stock count and its lines are never changed or deleted."
PO_LOCKED_MESSAGE = "A sent order, its lines and its receipts are never changed or deleted."
CD_LOCKED_MESSAGE = "Controlled drug checks, destructions and resolutions are never changed or deleted."
RECALL_LOCKED_MESSAGE = "Lot numbers, draws, recall lines and closed recalls are never changed or deleted."
PHARM_LOCKED_MESSAGE = "A dispensing record cannot be changed or deleted. Record a return with a reason."
PHARM_CORE = ("qty", "clinic_id", "prescription_id", "prescription_item_id", "stock_item_id", "dispensed_by", "dispensed_at", "witness_id", "move_id", "note", "override_reason")
PHARM_RETURN = ("status", "returned_by", "returned_at", "return_reason", "restocked", "return_move_id")
LIS_LOCKED_MESSAGE = "A released lab result cannot be changed or deleted. Record a correction with a reason."
NOTE_LOCKED_MESSAGE = "A signed clinical note cannot be changed or deleted. Add an addendum."
PAYMENT_LOCKED_MESSAGE = "A recorded payment cannot be changed or deleted. Void it with a reason and record it again."
PAYMENT_FIELDS = ("amount_p", "method", "receipt_no", "received_on", "clinic_id", "purpose", "reference", "created_at")
NOTE_FIELDS = ("body", "title", "tooth", "status", "author_id", "signed_by", "signed_at", "created_at", "addendum_of", "clinic_id", "template")


def lock_logs(conn):
    """0.67: the database itself refuses UPDATE and DELETE on the activity log and its seals, whatever program asks.
    0.68: and a signed clinical note's words, author and signature can never change, nor can it be deleted. Moving it to another
    patient record is still allowed, because merging two records of the same person does that."""
    if isinstance(conn, sqlite3.Connection):
        for t in LOCKED:
            for op in ("UPDATE", "DELETE"):
                conn.execute(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
                             f"BEGIN SELECT RAISE(ABORT, '{LOCKED_MESSAGE}'); END")
        changed = " OR ".join(f"NEW.{f} IS NOT OLD.{f}" for f in NOTE_FIELDS)
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS signed_note_keep BEFORE UPDATE ON clinical_notes WHEN OLD.status = 'signed' AND ({changed}) "
                     f"BEGIN SELECT RAISE(ABORT, '{NOTE_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS signed_note_no_delete BEFORE DELETE ON clinical_notes WHEN OLD.status = 'signed' "
                     f"BEGIN SELECT RAISE(ABORT, '{NOTE_LOCKED_MESSAGE}'); END")
        # 0.68: money taken stays as it was recorded. Voiding (once), the payer link and a merge's move of patient are allowed.
        paid = " OR ".join(f"NEW.{f} IS NOT OLD.{f}" for f in PAYMENT_FIELDS)
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS payment_keep BEFORE UPDATE ON payments WHEN ({paid}) OR (OLD.voided = 1 AND NEW.voided = 0) "
                     f"BEGIN SELECT RAISE(ABORT, '{PAYMENT_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS payment_no_delete BEFORE DELETE ON payments BEGIN SELECT RAISE(ABORT, '{PAYMENT_LOCKED_MESSAGE}'); END")
        # 0.76: a released lab result is locked, and corrections are never changed or removed.
        for op in ("UPDATE", "DELETE"):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS lis_item_keep_{op.lower()} BEFORE {op} ON lis_order_items "
                         "WHEN (SELECT status FROM lis_orders WHERE id = OLD.order_id) = 'released' "
                         f"BEGIN SELECT RAISE(ABORT, '{LIS_LOCKED_MESSAGE}'); END")
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS lis_corrections_no_{op.lower()} BEFORE {op} ON lis_corrections "
                         f"BEGIN SELECT RAISE(ABORT, '{LIS_LOCKED_MESSAGE}'); END")
        # 0.77: a dispensing record never changes, except one move from dispensed to returned. A merge may move its patient.
        core = " OR ".join(f"NEW.{f} IS NOT OLD.{f}" for f in PHARM_CORE)
        back = " OR ".join(f"NEW.{f} IS NOT OLD.{f}" for f in PHARM_RETURN)
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS pharm_dispense_keep BEFORE UPDATE ON pharm_dispenses WHEN ({core}) OR (OLD.status = 'returned' AND ({back})) "
                     f"BEGIN SELECT RAISE(ABORT, '{PHARM_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS pharm_dispense_no_delete BEFORE DELETE ON pharm_dispenses BEGIN SELECT RAISE(ABORT, '{PHARM_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS lis_qc_run_keep BEFORE UPDATE ON lis_qc_runs BEGIN SELECT RAISE(ABORT, '{QC_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS lis_qc_run_no_delete BEFORE DELETE ON lis_qc_runs BEGIN SELECT RAISE(ABORT, '{QC_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS lis_share_keep BEFORE UPDATE ON lis_shares WHEN OLD.withdrawn_at IS NOT NULL OR NEW.clinic_id IS NOT OLD.clinic_id "
                     "OR NEW.order_id IS NOT OLD.order_id OR NEW.shared_at IS NOT OLD.shared_at OR NEW.shared_by IS NOT OLD.shared_by OR NEW.withdrawn_at IS NULL "
                     f"BEGIN SELECT RAISE(ABORT, '{SHARE_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS lis_share_no_delete BEFORE DELETE ON lis_shares BEGIN SELECT RAISE(ABORT, '{SHARE_LOCKED_MESSAGE}'); END")
        for trig, ev in (("lis_import_keep", "UPDATE"), ("lis_import_no_delete", "DELETE")):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS {trig} BEFORE {ev} ON lis_imports BEGIN SELECT RAISE(ABORT, '{IMPORT_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS lis_reagent_keep BEFORE UPDATE ON lis_reagents WHEN OLD.status <> 'active' OR NEW.status <> 'retired' "
                     "OR NEW.clinic_id IS NOT OLD.clinic_id OR NEW.test_id IS NOT OLD.test_id OR NEW.name IS NOT OLD.name OR NEW.lot IS NOT OLD.lot "
                     "OR NEW.expires_on IS NOT OLD.expires_on OR NEW.added_at IS NOT OLD.added_at OR NEW.added_by IS NOT OLD.added_by "
                     f"BEGIN SELECT RAISE(ABORT, '{REAGENT_LOCKED_MESSAGE}'); END")
        for tbl, ev in (("lis_reagents", "DELETE"), ("lis_calibrations", "UPDATE"), ("lis_calibrations", "DELETE"), ("lis_result_lots", "UPDATE"), ("lis_result_lots", "DELETE")):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS {tbl}_{ev.lower()}_locked BEFORE {ev} ON {tbl} BEGIN SELECT RAISE(ABORT, '{REAGENT_LOCKED_MESSAGE}'); END")
        # 0.85: lots, draws and recall lines are never changed. A recall changes once, from open to closed.
        for tbl in ("pharm_lots", "pharm_draws", "pharm_recall_actions"):
            for ev in ("UPDATE", "DELETE"):
                conn.execute(f"CREATE TRIGGER IF NOT EXISTS {tbl}_{ev.lower()}_locked BEFORE {ev} ON {tbl} BEGIN SELECT RAISE(ABORT, '{RECALL_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS pharm_recall_keep BEFORE UPDATE ON pharm_recalls WHEN OLD.status <> 'open' OR NEW.status <> 'closed' "
                     "OR NEW.clinic_id IS NOT OLD.clinic_id OR NEW.item_id IS NOT OLD.item_id OR NEW.lot IS NOT OLD.lot OR NEW.reason IS NOT OLD.reason "
                     "OR NEW.opened_at IS NOT OLD.opened_at OR NEW.opened_by IS NOT OLD.opened_by "
                     f"BEGIN SELECT RAISE(ABORT, '{RECALL_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS pharm_recall_no_delete BEFORE DELETE ON pharm_recalls BEGIN SELECT RAISE(ABORT, '{RECALL_LOCKED_MESSAGE}'); END")
        for tbl in ("cd_checks", "cd_destructions", "cd_resolutions"):
            for ev in ("UPDATE", "DELETE"):
                conn.execute(f"CREATE TRIGGER IF NOT EXISTS {tbl}_{ev.lower()}_locked BEFORE {ev} ON {tbl} BEGIN SELECT RAISE(ABORT, '{CD_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS pharm_counts_delete_locked BEFORE DELETE ON pharm_counts BEGIN SELECT RAISE(ABORT, '{PC_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS pharm_counts_update_locked BEFORE UPDATE ON pharm_counts "
                     "WHEN OLD.status <> 'open' OR NEW.status NOT IN ('open','applied','cancelled') OR NEW.clinic_id IS NOT OLD.clinic_id "
                     "OR NEW.started_by IS NOT OLD.started_by OR NEW.started_at IS NOT OLD.started_at "
                     f"BEGIN SELECT RAISE(ABORT, '{PC_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS pharm_count_lines_delete_locked BEFORE DELETE ON pharm_count_lines BEGIN SELECT RAISE(ABORT, '{PC_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS pharm_count_lines_update_locked BEFORE UPDATE ON pharm_count_lines "
                     "WHEN (SELECT status FROM pharm_counts WHERE id = OLD.count_id) <> 'open' OR NEW.count_id <> OLD.count_id OR NEW.item_id <> OLD.item_id "
                     f"BEGIN SELECT RAISE(ABORT, '{PC_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS purchase_receipts_update_locked BEFORE UPDATE ON purchase_receipts BEGIN SELECT RAISE(ABORT, '{PO_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS purchase_receipts_delete_locked BEFORE DELETE ON purchase_receipts BEGIN SELECT RAISE(ABORT, '{PO_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS purchase_lines_update_locked BEFORE UPDATE ON purchase_lines "
                     "WHEN (SELECT status FROM purchase_orders WHERE id = OLD.order_id) <> 'draft' OR NEW.order_id <> OLD.order_id OR NEW.item_id <> OLD.item_id "
                     f"BEGIN SELECT RAISE(ABORT, '{PO_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS purchase_lines_delete_locked BEFORE DELETE ON purchase_lines "
                     "WHEN (SELECT status FROM purchase_orders WHERE id = OLD.order_id) <> 'draft' "
                     f"BEGIN SELECT RAISE(ABORT, '{PO_LOCKED_MESSAGE}'); END")
        conn.execute(f"CREATE TRIGGER IF NOT EXISTS purchase_orders_delete_locked BEFORE DELETE ON purchase_orders BEGIN SELECT RAISE(ABORT, '{PO_LOCKED_MESSAGE}'); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS purchase_orders_update_locked BEFORE UPDATE ON purchase_orders "
                     "WHEN NOT ((OLD.status = 'draft' AND NEW.status IN ('draft','sent','cancelled')) OR (OLD.status = 'sent' AND NEW.status IN ('sent','cancelled'))) "
                     "OR NEW.clinic_id IS NOT OLD.clinic_id OR NEW.supplier_id IS NOT OLD.supplier_id OR NEW.created_by IS NOT OLD.created_by OR NEW.created_at IS NOT OLD.created_at "
                     f"BEGIN SELECT RAISE(ABORT, '{PO_LOCKED_MESSAGE}'); END")
        conn.commit()
        return
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_reagent() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF TG_OP = 'DELETE' OR OLD.status <> 'active' OR NEW.status <> 'retired' OR NEW.clinic_id IS DISTINCT FROM OLD.clinic_id "
               "OR NEW.test_id IS DISTINCT FROM OLD.test_id OR NEW.name IS DISTINCT FROM OLD.name OR NEW.lot IS DISTINCT FROM OLD.lot "
               "OR NEW.expires_on IS DISTINCT FROM OLD.expires_on OR NEW.added_at IS DISTINCT FROM OLD.added_at OR NEW.added_by IS DISTINCT FROM OLD.added_by "
               f"THEN RAISE EXCEPTION '{REAGENT_LOCKED_MESSAGE}'; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER lis_reagent_keep BEFORE UPDATE OR DELETE ON lis_reagents FOR EACH ROW EXECUTE FUNCTION dos_keep_reagent()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_lock_reagent_logs() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               f"RAISE EXCEPTION '{REAGENT_LOCKED_MESSAGE}'; END $$")
    for tbl in ("lis_calibrations", "lis_result_lots"):
        conn._exec(f"CREATE OR REPLACE TRIGGER {tbl}_locked BEFORE UPDATE OR DELETE ON {tbl} FOR EACH ROW EXECUTE FUNCTION dos_lock_reagent_logs()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_lock_recall_logs() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               f"RAISE EXCEPTION '{RECALL_LOCKED_MESSAGE}'; END $$")
    for tbl in ("pharm_lots", "pharm_draws", "pharm_recall_actions"):
        conn._exec(f"CREATE OR REPLACE TRIGGER {tbl}_locked BEFORE UPDATE OR DELETE ON {tbl} FOR EACH ROW EXECUTE FUNCTION dos_lock_recall_logs()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_lock_cd() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               f"RAISE EXCEPTION '{CD_LOCKED_MESSAGE}'; END $$")
    for tbl in ("cd_checks", "cd_destructions", "cd_resolutions"):
        conn._exec(f"CREATE OR REPLACE TRIGGER {tbl}_locked BEFORE UPDATE OR DELETE ON {tbl} FOR EACH ROW EXECUTE FUNCTION dos_lock_cd()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_pcount() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF TG_OP = 'DELETE' OR OLD.status <> 'open' OR NEW.status NOT IN ('open','applied','cancelled') OR NEW.clinic_id IS DISTINCT FROM OLD.clinic_id "
               f"OR NEW.started_by IS DISTINCT FROM OLD.started_by OR NEW.started_at IS DISTINCT FROM OLD.started_at THEN RAISE EXCEPTION '{PC_LOCKED_MESSAGE}'; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER pharm_counts_keep BEFORE UPDATE OR DELETE ON pharm_counts FOR EACH ROW EXECUTE FUNCTION dos_keep_pcount()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_pcount_line() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE st TEXT; BEGIN "
               "SELECT status INTO st FROM pharm_counts WHERE id = OLD.count_id; "
               "IF TG_OP = 'DELETE' OR st <> 'open' OR NEW.count_id <> OLD.count_id OR NEW.item_id <> OLD.item_id "
               f"THEN RAISE EXCEPTION '{PC_LOCKED_MESSAGE}'; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER pharm_count_lines_keep BEFORE UPDATE OR DELETE ON pharm_count_lines FOR EACH ROW EXECUTE FUNCTION dos_keep_pcount_line()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_lock_po() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               f"RAISE EXCEPTION '{PO_LOCKED_MESSAGE}'; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER purchase_receipts_locked BEFORE UPDATE OR DELETE ON purchase_receipts FOR EACH ROW EXECUTE FUNCTION dos_lock_po()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_po_line() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE st TEXT; BEGIN "
               "SELECT status INTO st FROM purchase_orders WHERE id = OLD.order_id; "
               "IF st <> 'draft' OR (TG_OP = 'UPDATE' AND (NEW.order_id <> OLD.order_id OR NEW.item_id <> OLD.item_id)) "
               f"THEN RAISE EXCEPTION '{PO_LOCKED_MESSAGE}'; END IF; IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER purchase_lines_keep BEFORE UPDATE OR DELETE ON purchase_lines FOR EACH ROW EXECUTE FUNCTION dos_keep_po_line()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_po() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF TG_OP = 'DELETE' OR NOT ((OLD.status = 'draft' AND NEW.status IN ('draft','sent','cancelled')) OR (OLD.status = 'sent' AND NEW.status IN ('sent','cancelled'))) "
               "OR NEW.clinic_id IS DISTINCT FROM OLD.clinic_id OR NEW.supplier_id IS DISTINCT FROM OLD.supplier_id OR NEW.created_by IS DISTINCT FROM OLD.created_by "
               f"OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN RAISE EXCEPTION '{PO_LOCKED_MESSAGE}'; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER purchase_orders_keep BEFORE UPDATE OR DELETE ON purchase_orders FOR EACH ROW EXECUTE FUNCTION dos_keep_po()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_recall() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF TG_OP = 'DELETE' OR OLD.status <> 'open' OR NEW.status <> 'closed' OR NEW.clinic_id IS DISTINCT FROM OLD.clinic_id "
               "OR NEW.item_id IS DISTINCT FROM OLD.item_id OR NEW.lot IS DISTINCT FROM OLD.lot OR NEW.reason IS DISTINCT FROM OLD.reason "
               "OR NEW.opened_at IS DISTINCT FROM OLD.opened_at OR NEW.opened_by IS DISTINCT FROM OLD.opened_by "
               f"THEN RAISE EXCEPTION '{RECALL_LOCKED_MESSAGE}'; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER pharm_recall_keep BEFORE UPDATE OR DELETE ON pharm_recalls FOR EACH ROW EXECUTE FUNCTION dos_keep_recall()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_import() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               f"RAISE EXCEPTION '{IMPORT_LOCKED_MESSAGE}'; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER lis_import_keep BEFORE UPDATE OR DELETE ON lis_imports FOR EACH ROW EXECUTE FUNCTION dos_keep_import()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_share() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF TG_OP = 'DELETE' OR OLD.withdrawn_at IS NOT NULL OR NEW.clinic_id IS DISTINCT FROM OLD.clinic_id OR NEW.order_id IS DISTINCT FROM OLD.order_id "
               "OR NEW.shared_at IS DISTINCT FROM OLD.shared_at OR NEW.shared_by IS DISTINCT FROM OLD.shared_by OR NEW.withdrawn_at IS NULL "
               f"THEN RAISE EXCEPTION '{SHARE_LOCKED_MESSAGE}'; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER lis_share_keep BEFORE UPDATE OR DELETE ON lis_shares FOR EACH ROW EXECUTE FUNCTION dos_keep_share()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_qc() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               f"RAISE EXCEPTION '{QC_LOCKED_MESSAGE}'; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER lis_qc_run_keep BEFORE UPDATE OR DELETE ON lis_qc_runs FOR EACH ROW EXECUTE FUNCTION dos_keep_qc()")
    pcore = " OR ".join(f"NEW.{f} IS DISTINCT FROM OLD.{f}" for f in PHARM_CORE)
    pback = " OR ".join(f"NEW.{f} IS DISTINCT FROM OLD.{f}" for f in PHARM_RETURN)
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_pharm() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF TG_OP = 'DELETE' OR " + pcore + " OR (OLD.status = 'returned' AND (" + pback + ")) THEN "
               f"RAISE EXCEPTION '{PHARM_LOCKED_MESSAGE}'; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER pharm_dispense_keep BEFORE UPDATE OR DELETE ON pharm_dispenses FOR EACH ROW EXECUTE FUNCTION dos_keep_pharm()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_lis_item() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF (SELECT status FROM lis_orders WHERE id = OLD.order_id) = 'released' THEN "
               f"RAISE EXCEPTION '{LIS_LOCKED_MESSAGE}'; END IF; IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER lis_item_keep BEFORE UPDATE OR DELETE ON lis_order_items FOR EACH ROW EXECUTE FUNCTION dos_keep_lis_item()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_lis_correction() RETURNS trigger LANGUAGE plpgsql AS "
               f"$$ BEGIN RAISE EXCEPTION '{LIS_LOCKED_MESSAGE}'; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER lis_corrections_keep BEFORE UPDATE OR DELETE ON lis_corrections FOR EACH ROW EXECUTE FUNCTION dos_keep_lis_correction()")
    changed = " OR ".join(f"NEW.{f} IS DISTINCT FROM OLD.{f}" for f in NOTE_FIELDS)
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_note() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF OLD.status = 'signed' AND (TG_OP = 'DELETE' OR " + changed + ") THEN "
               f"RAISE EXCEPTION '{NOTE_LOCKED_MESSAGE}'; END IF; "
               "IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER signed_note_keep BEFORE UPDATE OR DELETE ON clinical_notes FOR EACH ROW EXECUTE FUNCTION dos_keep_note()")
    paid = " OR ".join(f"NEW.{f} IS DISTINCT FROM OLD.{f}" for f in PAYMENT_FIELDS)
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_payment() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
               "IF TG_OP = 'DELETE' OR " + paid + " OR (OLD.voided = 1 AND NEW.voided = 0) THEN "
               f"RAISE EXCEPTION '{PAYMENT_LOCKED_MESSAGE}'; END IF; RETURN NEW; END $$")
    conn._exec("CREATE OR REPLACE TRIGGER payment_keep BEFORE UPDATE OR DELETE ON payments FOR EACH ROW EXECUTE FUNCTION dos_keep_payment()")
    conn._exec("CREATE OR REPLACE FUNCTION dos_keep_log() RETURNS trigger LANGUAGE plpgsql AS "
               f"$$ BEGIN RAISE EXCEPTION '{LOCKED_MESSAGE}'; END $$")
    for t in LOCKED:
        conn._exec(f"CREATE OR REPLACE TRIGGER {t}_keep BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION dos_keep_log()")
        conn._exec(f"CREATE OR REPLACE TRIGGER {t}_keep_all BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION dos_keep_log()")
    conn.raw.commit()


def logs_locked(conn):
    """True when every lock is in place. The evidence pack reports this."""
    if isinstance(conn, sqlite3.Connection):
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        return all(f"{t}_no_{op}" in names for t in LOCKED for op in ("update", "delete"))
    names = {r[0] for r in conn.execute("SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                                        "WHERE c.relnamespace = to_regnamespace(current_schema()) AND NOT t.tgisinternal AND t.tgenabled <> 'D'")}
    return all(f"{t}_keep" in names and f"{t}_keep_all" in names for t in LOCKED)


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        if exc is not None:
            conn.rollback()
        conn.close()


def records_locked(conn):
    """0.68: True when signed notes and recorded payments are locked in the database."""
    if isinstance(conn, sqlite3.Connection):
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        return {"signed_note_keep", "signed_note_no_delete", "payment_keep", "payment_no_delete"} <= names
    names = {r[0] for r in conn.execute("SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                                        "WHERE c.relnamespace = to_regnamespace(current_schema()) AND NOT t.tgisinternal AND t.tgenabled <> 'D'")}
    return {"signed_note_keep", "payment_keep"} <= names
