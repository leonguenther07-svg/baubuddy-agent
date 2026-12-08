from datetime import date

from baubuddy.domain import lv_positions, open_points, schedule_conflicts, schedule_tasks


def test_lv_positions_parse_quantity_and_unit(store):
    pos = {p.position: p for p in lv_positions(store.documents())}
    assert len(pos) == 11
    plate = pos["02.003"]
    assert plate.text == "Bodenplatte C25/30, XC2, d = 25 cm"
    assert (plate.quantity, plate.unit) == ("24,8", "m3")
    assert plate.line.citation == "Leistungsverzeichnis.csv, Zeile 6"


def test_schedule_includes_reported_change_from_protocol(store):
    tasks = {t.name: t for t in schedule_tasks(store.documents())}
    assert len(tasks) == 7
    mw = tasks["Mauerwerk EG"]
    assert mw.end == date(2026, 12, 4)
    assert len(mw.reported_changes) == 1
    change = mw.reported_changes[0]
    assert change.new_end == date(2026, 12, 11)
    assert change.protocol_date == date(2026, 11, 30)
    assert mw.current_end == date(2026, 12, 11)
    assert tasks["Decke über EG"].reported_changes == []


def test_conflict_detected_with_successor(store):
    conflicts = schedule_conflicts(schedule_tasks(store.documents()))
    assert [(c.predecessor.name, c.successor.name) for c in conflicts] == [("Mauerwerk EG", "Decke über EG")]
    assert conflicts[0].overlap_days == 5


def test_open_points(store):
    points = open_points(store.documents())
    assert [p.topic for p in points] == ["Haustür", "Fensteraufmaß"]
    door = points[0]
    assert door.responsible == "Frau Muster"
    assert door.due == "07.12.2026"
    assert points[1].responsible is None
