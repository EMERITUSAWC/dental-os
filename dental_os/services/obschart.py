"""Charts of nursing readings over time (version 0.173).

The NEWS2 observation chart (Royal College of Physicians, National Early Warning Score 2, 2017) shows each reading plotted over time against
coloured bands, so that a trend can be seen before the score crosses a trigger. Here, for the stay going on, each reading set that has not been
struck out in the chosen window (24 hours, 3 days or 7 days) is drawn as a line for breathing rate, oxygen saturation, systolic blood pressure,
pulse, temperature and the NEWS2 total. The band where that part of NEWS2 scores 0 is shaded (oxygen saturation on scale 1), and the NEWS2 chart
marks the totals of 5 (urgent response) and 7 (emergency response). A value outside the chart's range is drawn at its edge and marked. The table
of readings on the same page stays the record; the chart only shows the trend. Nothing is stored."""
from datetime import timedelta

from .timeutil import parse_dt, to_str

WIDTH, HEIGHT, PAD = 600, 120, 4
WINDOWS = {24: "24 hours", 72: "3 days", 168: "7 days"}
# key, label, unit, lowest shown, highest shown, the band that scores 0 (or None), lines to mark
MEASURES = (
    ("resp_rate", "Breathing rate", "/min", 0, 40, (12, 20), ()),
    ("spo2", "Oxygen saturation", "%", 80, 100, (96, 100), ()),
    ("systolic", "Systolic blood pressure", "mmHg", 60, 230, (111, 219), ()),
    ("pulse", "Pulse", "/min", 30, 160, (51, 90), ()),
    ("temp_tenths", "Temperature", "°C", 340, 410, (361, 380), ()),
    ("news_score", "NEWS2 total", "", 0, 20, None, (5, 7)),
)
LABELS = {m[0]: m[1] for m in MEASURES}


def _y(value, low, high):
    span = high - low
    clamped = min(max(value, low), high)
    return round(PAD + (HEIGHT - 2 * PAD) * (high - clamped) / span, 1)


def _shown(key, value):
    return f"{value // 10}.{value % 10}" if key == "temp_tenths" else str(value)


def chart(db, cid, visit_id, now, hours=72):
    """For one stay: the window, and for each measure its points (x, y, value as shown, time, whether outside the range), the polyline, the
    shaded band and the lines to mark, all in the chart's own units (WIDTH by HEIGHT)."""
    if hours not in WINDOWS:
        hours = 72
    start = now - timedelta(hours=hours)
    rows = db.execute("""SELECT * FROM nursing_observations WHERE clinic_id = ? AND visit_id = ? AND void_reason = '' AND taken_at >= ? AND taken_at <= ?
                         ORDER BY taken_at, id""", (cid, visit_id, to_str(start), to_str(now))).fetchall()
    span = (now - start).total_seconds()
    out = []
    for key, label, unit, low, high, band, marks in MEASURES:
        points = []
        for r in rows:
            x = round(PAD + (WIDTH - 2 * PAD) * (parse_dt(r["taken_at"]) - start).total_seconds() / span, 1)
            value = r[key]
            points.append({"x": x, "y": _y(value, low, high), "value": _shown(key, value), "at": r["taken_at"], "outside": not low <= value <= high})
        out.append({"key": key, "label": label, "unit": unit, "points": points,
                    "line": " ".join(f"{p['x']},{p['y']}" for p in points),
                    "band": None if band is None else {"top": _y(band[1], low, high), "height": round(_y(band[0], low, high) - _y(band[1], low, high), 1)},
                    "marks": [{"value": m, "y": _y(m, low, high)} for m in marks],
                    "latest": points[-1]["value"] if points else None,
                    "range": (_shown(key, low), _shown(key, high))})
    return {"hours": hours, "start": to_str(start), "end": to_str(now), "count": len(rows), "measures": out, "width": WIDTH, "height": HEIGHT}
