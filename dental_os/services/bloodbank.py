"""Blood groups and blood stock (version 0.141), the first part of transfusion.

A person's group: each grouping sample is recorded with its ABO and RhD group. The group counts as confirmed only when at least two standing
groupings from samples taken on different days agree; one grouping is "one sample only", and any disagreement is a conflict that stops units from
being matched until the wrong grouping is struck out.

Blood stock: each unit received is kept with its unit number, product, ABO and RhD group and expiry date. It stays in stock until it is issued for a
transfusion (0.142) or discarded with a reason. Expired units still in stock are marked, as are units expiring within three days.

Compatibility follows Australian Red Cross Lifeblood's component compatibility tables:
- red cells: O receives O; A receives A then O; B receives B then O; AB receives AB then O, A or B;
- plasma and cryoprecipitate: O receives O, then A, B or AB; A receives A then AB; B receives B then AB; AB receives AB only (this version
  leaves out low-titre group A plasma, which needs a titre the stock does not record);
- platelets: any ABO group, the same group first;
- whole blood carries both red cells and plasma, so this version allows the same ABO group only;
- RhD: an RhD negative person receives RhD negative red cells, whole blood and platelets only (Lifeblood says RhD positive red cells should be
  avoided where possible and allows them for some patients; this version leaves that decision to the doctor outside the system). Plasma and
  cryoprecipitate of either RhD type suit everyone.
Audit entries say what happened, never the sample reference."""
from datetime import timedelta

from . import audit, permissions
from .deathreview import _date, _today
from .deaths import DeathError, _is_id, _text
from .maternity import STRIKE_REASONS


class BloodError(ValueError):
    pass


ABO = ("O", "A", "B", "AB")
RHD = {"pos": "RhD positive", "neg": "RhD negative"}
PRODUCTS = {"red_cells": "Red cells", "whole_blood": "Whole blood", "plasma": "Fresh frozen plasma", "platelets": "Platelets", "cryo": "Cryoprecipitate"}
DISCARD_REASONS = {"expired": "Expired", "damaged": "Damaged or leaking", "out_of_cold_chain": "Out of the cold chain too long",
                   "returned_late": "Returned too late to reuse", "other": "Other"}
GROUP_STATES = {"none": "No blood group recorded", "one": "One sample only", "confirmed": "Confirmed on two samples", "conflict": "Groupings disagree"}
SOON_DAYS = 3
UNIT_MAX, REF_MAX = 30, 40

RED = {"O": ("O",), "A": ("A", "O"), "B": ("B", "O"), "AB": ("AB", "O", "A", "B")}
PLASMA = {"O": ("O", "A", "B", "AB"), "A": ("A", "AB"), "B": ("B", "AB"), "AB": ("AB",)}
PLATELETS = {g: (g,) + tuple(x for x in ABO if x != g) for g in ABO}
WHOLE = {g: (g,) for g in ABO}
ORDER = {"red_cells": RED, "whole_blood": WHOLE, "plasma": PLASMA, "cryo": PLASMA, "platelets": PLATELETS}
RHD_MATTERS = ("red_cells", "whole_blood", "platelets")


def compatible(product, unit_abo, unit_rhd, abo, rhd):
    """None if the unit must not be given to a person of this group, else its place in the order of choice (0 is the best)."""
    choices = ORDER[product][abo]
    if unit_abo not in choices:
        return None
    if product in RHD_MATTERS and rhd == "neg" and unit_rhd != "neg":
        return None
    return choices.index(unit_abo) * 2 + (0 if unit_rhd == rhd or product not in RHD_MATTERS else 1)


def _patient(db, cid, pid):
    row = db.execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (pid, cid)).fetchone() if _is_id(pid) else None
    if not row:
        raise BloodError("That person was not found.")
    return row


def add_grouping(db, clinic, user, pid, abo, rhd, sampled_on=None, sample_ref="", now=None):
    """Record one grouping sample's result. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    person = _patient(db, cid, pid)
    if abo not in ABO:
        raise BloodError("Pick the ABO group, from the list.")
    if not isinstance(rhd, str) or rhd not in RHD:
        raise BloodError("Pick the RhD type, from the list.")
    try:
        day = today if sampled_on in (None, "") else _date(sampled_on)
    except DeathError as exc:
        raise BloodError(str(exc))
    if day > today:
        raise BloodError("The date cannot be in the future.")
    if person["dob"] and day.isoformat() < person["dob"][:10]:
        raise BloodError("The sample cannot be before the person was born.")
    try:
        ref = _text(sample_ref, REF_MAX, "Keep the sample reference to 40 characters or fewer.")
    except DeathError as exc:
        raise BloodError(str(exc))
    gid = db.execute("INSERT INTO blood_groupings(clinic_id, patient_id, abo, rhd, sampled_on, sample_ref, recorded_by) VALUES (?,?,?,?,?,?,?)",
                     (cid, pid, abo, rhd, day.isoformat(), ref, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "blood_group.record", "blood_grouping", gid, "")
    return gid


def strike_grouping(db, clinic, user, grouping_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise BloodError("Only a dentist or a manager can strike out a blood grouping.")
    row = db.execute("SELECT * FROM blood_groupings WHERE id = ? AND clinic_id = ?", (grouping_id, cid)).fetchone() if _is_id(grouping_id) else None
    if not row or row["void_reason"]:
        raise BloodError("That grouping was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise BloodError("Pick why it is struck out, from the list.")
    db.execute("UPDATE blood_groupings SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], grouping_id, cid))
    audit.log(db, cid, user["id"], "blood_group.strike", "blood_grouping", grouping_id, reason)


def group_of(db, cid, pid):
    """The person's group: state none, one, confirmed or conflict, with the ABO and RhD when they are known and agree."""
    rows = [dict(r) for r in db.execute("SELECT * FROM blood_groupings WHERE clinic_id = ? AND patient_id = ? ORDER BY (void_reason = '') DESC, sampled_on DESC, id DESC",
                                        (cid, pid))]
    standing = [r for r in rows if not r["void_reason"]]
    found = {(r["abo"], r["rhd"]) for r in standing}
    if not standing:
        state = "none"
    elif len(found) > 1:
        state = "conflict"
    elif len({r["sampled_on"] for r in standing}) >= 2:
        state = "confirmed"
    else:
        state = "one"
    abo, rhd = next(iter(found)) if len(found) == 1 else (None, None)
    return {"state": state, "abo": abo, "rhd": rhd, "rows": rows}


def receive_unit(db, clinic, user, unit_number, product, abo, rhd, expires_on, received_on=None, now=None):
    """Take a unit into stock. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    try:
        number = _text(unit_number, UNIT_MAX, "Keep the unit number to 30 characters or fewer.")
    except DeathError as exc:
        raise BloodError(str(exc))
    if not number:
        raise BloodError("Give the unit number from the bag's label.")
    if not isinstance(product, str) or product not in PRODUCTS:
        raise BloodError("Pick the product, from the list.")
    if abo not in ABO:
        raise BloodError("Pick the ABO group, from the list.")
    if not isinstance(rhd, str) or rhd not in RHD:
        raise BloodError("Pick the RhD type, from the list.")
    try:
        got = today if received_on in (None, "") else _date(received_on)
        ends = _date(expires_on)
    except DeathError as exc:
        raise BloodError(str(exc))
    if got > today:
        raise BloodError("The date cannot be in the future.")
    if ends < got:
        raise BloodError("The unit has already expired.")
    if db.execute("SELECT 1 FROM blood_units WHERE clinic_id = ? AND unit_number = ?", (cid, number)).fetchone():
        raise BloodError("A unit with this number is already recorded.")
    uid = db.execute("""INSERT INTO blood_units(clinic_id, unit_number, product, abo, rhd, received_on, expires_on, recorded_by)
                        VALUES (?,?,?,?,?,?,?,?)""", (cid, number, product, abo, rhd, got.isoformat(), ends.isoformat(), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "blood_unit.receive", "blood_unit", uid, product)
    return uid


def discard_unit(db, clinic, user, unit_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM blood_units WHERE id = ? AND clinic_id = ?", (unit_id, cid)).fetchone() if _is_id(unit_id) else None
    if not row:
        raise BloodError("That unit was not found.")
    if row["status"] != "stock":
        raise BloodError("Only a unit in stock can be discarded.")
    if not isinstance(reason, str) or reason not in DISCARD_REASONS:
        raise BloodError("Pick why the unit is discarded, from the list.")
    db.execute("UPDATE blood_units SET status = 'discarded', discard_reason = ?, discarded_on = ?, discarded_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], unit_id, cid))
    audit.log(db, cid, user["id"], "blood_unit.discard", "blood_unit", unit_id, reason)


def _mark(u, today):
    u = dict(u)
    u["expired"] = u["expires_on"] < today.isoformat()
    u["soon"] = not u["expired"] and u["expires_on"] <= (today + timedelta(days=SOON_DAYS)).isoformat()
    return u


def stock(db, clinic, now=None):
    """Units in stock, soonest expiry first, with counts by product and group of the ones still in date."""
    today = _today(clinic, now)
    units = [_mark(u, today) for u in db.execute("SELECT * FROM blood_units WHERE clinic_id = ? AND status = 'stock' ORDER BY expires_on, id", (clinic["id"],))]
    counts = {p: {f"{g}{r}": 0 for g in ABO for r in ("pos", "neg")} for p in PRODUCTS}
    for u in units:
        if not u["expired"]:
            counts[u["product"]][u["abo"] + u["rhd"]] += 1
    return {"units": units, "counts": counts, "expired": sum(u["expired"] for u in units), "soon": sum(u["soon"] for u in units)}


def matching_units(db, clinic, pid, product, now=None):
    """Units in stock and in date that suit the person's confirmed group, best choice first, then soonest expiry. Refused unless the group is
    confirmed."""
    cid, today = clinic["id"], _today(clinic, now)
    _patient(db, cid, pid)
    if not isinstance(product, str) or product not in PRODUCTS:
        raise BloodError("Pick the product, from the list.")
    g = group_of(db, cid, pid)
    if g["state"] != "confirmed":
        raise BloodError("Confirm the person's blood group on two samples before matching units.")
    out = []
    for u in db.execute("SELECT * FROM blood_units WHERE clinic_id = ? AND status = 'stock' AND product = ? AND expires_on >= ?", (cid, product, today.isoformat())):
        rank = compatible(product, u["abo"], u["rhd"], g["abo"], g["rhd"])
        if rank is not None:
            out.append(dict(_mark(u, today), rank=rank))
    out.sort(key=lambda u: (u["rank"], u["expires_on"], u["id"]))
    return out


def recent_units(db, clinic, days=30, now=None):
    """Units received, discarded or used in the last days, most recent first."""
    today = _today(clinic, now)
    since = (today - timedelta(days=days)).isoformat()
    return [dict(u) for u in db.execute("""SELECT * FROM blood_units WHERE clinic_id = ? AND status != 'stock' AND (received_on >= ? OR discarded_on >= ?)
                                           ORDER BY COALESCE(discarded_on, received_on) DESC, id DESC""", (clinic["id"], since, since))]



# ------------------------------------------------------------------------------------------------------------------- 0.144 prices
CODE, CODE_NAME, CODE_CATEGORY = "BLOOD", "Blood unit", "Blood bank"


def set_price(db, clinic, user, product, price_text):
    """Set the price of one unit of a product. Managers only. Zero means no charge."""
    from . import money
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise BloodError("Only a manager can set blood prices.")
    if not isinstance(product, str) or product not in PRODUCTS:
        raise BloodError("Pick the product, from the list.")
    try:
        price = money.parse_money(price_text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise BloodError(str(exc))
    db.execute("""INSERT INTO blood_prices(clinic_id, product, price_p, updated_by) VALUES (?,?,?,?)
                  ON CONFLICT(clinic_id, product) DO UPDATE SET price_p = excluded.price_p, updated_by = excluded.updated_by, updated_at = datetime('now')""",
               (cid, product, price, user["id"]))
    audit.log(db, cid, user["id"], "blood_price.set", "blood_price", None, product)


def prices(db, cid):
    """Price of one unit of each product, 0 where none is set."""
    out = {p: 0 for p in PRODUCTS}
    for r in db.execute("SELECT product, price_p FROM blood_prices WHERE clinic_id = ?", (cid,)):
        out[r["product"]] = r["price_p"]
    return out


def code_id(db, cid):
    row = db.execute("SELECT id FROM procedure_codes WHERE clinic_id = ? AND code = ?", (cid, CODE)).fetchone()
    if row:
        return row[0]
    return db.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (?,?,?,?,0,0)",
                      (cid, CODE, CODE_NAME, CODE_CATEGORY)).lastrowid
