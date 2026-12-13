def log(db, clinic_id, user_id, action, object_type=None, object_id=None, detail=None):
    """Record who did what. Never put message text or clinical notes in detail."""
    db.execute(
        "INSERT INTO audit_log(clinic_id, user_id, action, object_type, object_id, detail) VALUES (?,?,?,?,?,?)",
        (clinic_id, user_id, action, object_type, object_id, detail),
    )
    if object_type == "patient" and action.endswith(".view"):
        _mark_view_logged()


def _mark_view_logged():
    """Tell the request that a page has logged its own view of a patient, so log_page_view does not log it again (0.89)."""
    from flask import g, has_request_context
    if has_request_context():
        g.patient_view_logged = True


# Blueprints whose "pid" is not a patient, or that are reached with a key rather than a signed-in person.
PAGE_VIEW_SKIP = ("hq", "api", "fhir", "operator")


def log_page_view(db, request, user, clinic):
    """0.89: every page that shows a patient's record leaves a line in the access log, even when the page does not log one itself.
    Called after the page is built. Only for a page that worked (any method: a form shown again with an error shows the record too),
    by a signed-in person, for a patient of that person's clinic.
    The detail names the page (its endpoint), never anything the page shows."""
    from flask import g
    if not user or not clinic or g.get("patient_view_logged"):
        return
    endpoint = request.endpoint or ""
    if endpoint.split(".")[0] in PAGE_VIEW_SKIP:
        return
    args = request.view_args or {}
    pid = args.get("pid", args.get("patient_id"))
    if not isinstance(pid, int) or isinstance(pid, bool):
        return
    if not db.execute("SELECT 1 FROM patients WHERE id = ? AND clinic_id = ?", (pid, clinic["id"])).fetchone():
        return
    log(db, clinic["id"], user["id"], "record.view", "patient", pid, endpoint[:80])


def recent(db, clinic_id, limit=200):
    return db.execute(
        """SELECT a.*, u.display_name AS user_name FROM audit_log a
           LEFT JOIN users u ON u.id = a.user_id
           WHERE a.clinic_id = ? ORDER BY a.id DESC LIMIT ?""",
        (clinic_id, limit),
    ).fetchall()
