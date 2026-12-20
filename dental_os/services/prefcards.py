"""Surgeon preference cards (version 0.171).

A preference card lists the consumables usually opened for one operation, for one surgeon or for any surgeon, with how many and whether each is
opened for every case or held and opened only if needed. The American College of Surgeons' "7 steps to optimize a preference card" asks for a
card led by the surgeon for each procedure, a review of each item for ongoing need, and rarely used items moved from "opened for every case" to
"available if needed". A dentist or a manager keeps the cards.

In theatre, the card for the case (the surgeon's own card first, then the card for any surgeon, the operation's name matched without regard to
case or spacing) fills the quantities on the items page: the items held start at 0. What is given is recorded in one go through the 0.169 item
uses, so the stock goes down and the prices go on the account as for any item, and one refusal records none of them. Implants stay off cards,
because each one is picked by its lot. The card page shows, for each item, in how many of the last cases of that operation it was used, so the
card can be reviewed. A card holds no patient data. The audit trail says what happened, never the names typed."""
from . import audit, permissions
from .billing import _begin
from .theatre import TheatreError
from . import theatreitems as TI

HOW = {"open": "Open for every case", "hold": "Hold, open if needed"}
MAX_QTY = 999
REVIEW_CASES = 20


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def key(name):
    """The operation's name as it is matched: spaces tidied and case ignored."""
    return " ".join(name.split()).casefold() if isinstance(name, str) else ""


def _signer(user):
    if not permissions.can_sign(user):
        raise TheatreError("Only a dentist or a manager can change a preference card.")


def get(db, cid, card_id):
    if not _id(card_id):
        return None
    return db.execute("""SELECT c.*, p.name AS surgeon_name FROM theatre_pref_cards c LEFT JOIN providers p ON p.id = c.surgeon_provider_id
                         WHERE c.id = ? AND c.clinic_id = ?""", (card_id, cid)).fetchone()


def _card(db, cid, card_id):
    row = get(db, cid, card_id)
    if not row:
        raise TheatreError("That preference card was not found.")
    return row


def save_card(db, clinic, user, procedure_name, surgeon_id=None, card_id=None, active=True):
    """Add a card, or change one when card_id is given. surgeon_id None means any surgeon. Returns the card's id."""
    cid = clinic["id"]
    _signer(user)
    name = " ".join(procedure_name.split()) if isinstance(procedure_name, str) else ""
    if len(name) < 2:
        raise TheatreError("Give the operation's name.")
    if len(name) > 120:
        raise TheatreError("Keep the operation's name to 120 characters or fewer.")
    if surgeon_id is not None and (not _id(surgeon_id) or not db.execute(
            "SELECT 1 FROM providers WHERE id = ? AND clinic_id = ? AND active = 1", (surgeon_id, cid)).fetchone()):
        raise TheatreError("Pick a surgeon from this clinic, or leave it for any surgeon.")
    if card_id is not None:
        _card(db, cid, card_id)
    k = key(name)
    clash = db.execute("""SELECT id FROM theatre_pref_cards WHERE clinic_id = ? AND procedure_key = ? AND COALESCE(surgeon_provider_id, 0) = ?
                          AND id != ?""", (cid, k, surgeon_id or 0, card_id or 0)).fetchone()
    if clash:
        raise TheatreError("There is already a card for this operation and surgeon. Change that card instead.")
    _begin(db)
    if card_id is None:
        card_id = db.execute("""INSERT INTO theatre_pref_cards(clinic_id, procedure_name, procedure_key, surgeon_provider_id, active, created_by)
                                VALUES (?,?,?,?,?,?)""", (cid, name, k, surgeon_id, 1 if active else 0, user["id"])).lastrowid
    else:
        db.execute("""UPDATE theatre_pref_cards SET procedure_name = ?, procedure_key = ?, surgeon_provider_id = ?, active = ?, updated_at = datetime('now')
                      WHERE id = ? AND clinic_id = ?""", (name, k, surgeon_id, 1 if active else 0, card_id, cid))
    audit.log(db, cid, user["id"], "theatre.pref_card", "theatre_pref_card", card_id)
    return card_id


def cards(db, cid):
    return db.execute("""SELECT c.*, p.name AS surgeon_name, (SELECT COUNT(*) FROM theatre_pref_items i WHERE i.card_id = c.id) AS n_items
                         FROM theatre_pref_cards c LEFT JOIN providers p ON p.id = c.surgeon_provider_id WHERE c.clinic_id = ?
                         ORDER BY c.procedure_key, c.surgeon_provider_id IS NOT NULL, p.name, c.id""", (cid,)).fetchall()


def items(db, cid, card_id):
    return db.execute("""SELECT i.*, s.name, s.unit, t.unit_price_p, t.active AS priced FROM theatre_pref_items i JOIN stock_items s ON s.id = i.item_id
                         LEFT JOIN theatre_item_prices t ON t.clinic_id = i.clinic_id AND t.item_id = i.item_id
                         WHERE i.clinic_id = ? AND i.card_id = ? ORDER BY s.name, i.id""", (cid, card_id)).fetchall()


def set_item(db, clinic, user, card_id, item_id, qty, how):
    """Put an item on a card, change it, or take it off with a quantity of 0."""
    cid = clinic["id"]
    _signer(user)
    card = _card(db, cid, card_id)
    if not _id(qty) or not 0 <= qty <= MAX_QTY:
        raise TheatreError("Give how many as a whole number from 0 to 999. 0 takes the item off the card.")
    on = db.execute("SELECT id FROM theatre_pref_items WHERE card_id = ? AND item_id = ?", (card["id"], item_id)).fetchone() if _id(item_id) else None
    if qty == 0:
        if not on:
            raise TheatreError("That item is not on the card.")
        _begin(db)
        db.execute("DELETE FROM theatre_pref_items WHERE id = ?", (on["id"],))
    else:
        if how not in HOW:
            raise TheatreError("Say whether the item is opened for every case or held.")
        p = TI._price(db, cid, item_id)
        if not p:
            raise TheatreError("Pick a consumable from the theatre price list.")
        if p["kind"] != "consumable":
            raise TheatreError("An implant is picked by its lot, one at a time, so it is recorded on its own and not from a card.")
        _begin(db)
        db.execute("""INSERT INTO theatre_pref_items(clinic_id, card_id, item_id, qty, open_how) VALUES (?,?,?,?,?)
                      ON CONFLICT(card_id, item_id) DO UPDATE SET qty = excluded.qty, open_how = excluded.open_how""",
                   (cid, card["id"], item_id, qty, how))
    audit.log(db, cid, user["id"], "theatre.pref_item", "theatre_pref_card", card["id"])


def _matches(db, cid, card):
    """The cases this card is for, newest first: same operation, and the same surgeon when the card is a surgeon's."""
    rows = db.execute("""SELECT id, procedure_name, surgeon_provider_id, status FROM theatre_cases WHERE clinic_id = ? ORDER BY planned_start DESC, id DESC""",
                      (cid,))
    return [r for r in rows if key(r["procedure_name"]) == card["procedure_key"]
            and (card["surgeon_provider_id"] is None or r["surgeon_provider_id"] == card["surgeon_provider_id"])]


def card_for_case(db, cid, case):
    """The surgeon's own active card for the operation, else the active card for any surgeon, else None."""
    k = key(case["procedure_name"])
    mine = db.execute("""SELECT * FROM theatre_pref_cards WHERE clinic_id = ? AND procedure_key = ? AND surgeon_provider_id = ? AND active = 1""",
                      (cid, k, case["surgeon_provider_id"])).fetchone()
    return mine or db.execute("""SELECT * FROM theatre_pref_cards WHERE clinic_id = ? AND procedure_key = ? AND surgeon_provider_id IS NULL
                                 AND active = 1""", (cid, k)).fetchone()


def use_card(db, clinic, user, case_id, card_id, picks, now=None):
    """Record the items given (item id to quantity; 0 or missing means not opened) in one go. Returns the use ids, in the card's order."""
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise TheatreError("Only clinical staff can record what was used.")
    case = TI._case(db, cid, case_id)
    card = _card(db, cid, card_id)
    if not card["active"]:
        raise TheatreError("That preference card is no longer in use.")
    if card["procedure_key"] != key(case["procedure_name"]) or (card["surgeon_provider_id"] is not None
                                                                and card["surgeon_provider_id"] != case["surgeon_provider_id"]):
        raise TheatreError("That card is not for this operation and surgeon.")
    picks = picks if isinstance(picks, dict) else {}
    on = {r["item_id"]: r for r in items(db, cid, card["id"])}
    for item_id, qty in picks.items():
        if item_id not in on:
            raise TheatreError("An item given is not on the card.")
        if not _id(qty) or not 0 <= qty <= MAX_QTY:
            raise TheatreError("Give each quantity as a whole number from 1 to 999, or 0 when it was not opened.")
    chosen = [(i, picks[i]) for i in on if picks.get(i)]
    if not chosen:
        raise TheatreError("Give at least one item that was used.")
    _begin(db)
    ids = [TI.use(db, clinic, user, case["id"], item_id, qty, now=now) for item_id, qty in chosen]
    audit.log(db, cid, user["id"], "theatre.pref_card_use", "theatre_case", case["id"], f"{len(ids)} items")
    return ids


def usage(db, cid, card):
    """In how many of the last cases of this card's operation (and surgeon) that are over, each item on it was used."""
    if not isinstance(card, dict) and not hasattr(card, "keys"):
        card = _card(db, cid, card)
    done = [r["id"] for r in _matches(db, cid, card) if r["status"] == "done"][:REVIEW_CASES]
    used = {}
    if done:
        marks = ",".join("?" * len(done))
        for r in db.execute(f"""SELECT item_id, COUNT(DISTINCT case_id) AS n FROM theatre_item_uses WHERE clinic_id = ? AND status = 'used'
                                AND case_id IN ({marks}) GROUP BY item_id""", (cid, *done)):
            used[r["item_id"]] = r["n"]
    return {"cases": len(done), "used": used}
