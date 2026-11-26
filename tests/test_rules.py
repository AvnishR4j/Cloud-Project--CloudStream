"""Pure logic: deadlines, ledger hashing, group parsing, key parsing, name masking."""
from cloudstream import auth, deadlines, ids, ledger

DUE = "2026-11-29T18:29:59Z"  # 23:59:59 IST


def test_exactly_at_deadline_is_on_time():
    r = deadlines.evaluate("2026-11-29T18:29:59Z", DUE)
    assert r == {"late": False, "inGrace": False, "minutesLate": 0, "accepted": True}


def test_one_second_late_counts_as_one_minute():
    r = deadlines.evaluate("2026-11-29T18:30:00Z", DUE)
    assert r["late"] is True and r["minutesLate"] == 1


def test_inside_grace_is_not_late():
    r = deadlines.evaluate("2026-11-29T18:33:00Z", DUE, grace_minutes=5)
    assert r["late"] is False and r["inGrace"] is True and r["accepted"] is True


def test_after_grace_and_late_not_allowed_is_refused():
    r = deadlines.evaluate("2026-11-29T18:40:00Z", DUE, grace_minutes=5, allow_late=False)
    assert r["late"] is True and r["accepted"] is False and r["minutesLate"] == 11


def test_timezone_offsets_are_normalised():
    # 23:59:59 IST written with an offset is the same instant as DUE.
    r = deadlines.evaluate("2026-11-29T23:59:59+05:30", DUE)
    assert r["late"] is False


def test_entry_hash_changes_when_any_field_changes():
    entry = {"receiptId": "CS-AAAA-BBBB", "studentId": "s1", "assignmentId": "a1",
             "fileSha256": "f" * 64, "receivedAt": "2026-11-29T18:00:00.000Z"}
    h = ledger.entry_hash(ledger.GENESIS, entry)
    for field in ledger.FIELDS:
        changed = {**entry, field: entry[field] + "x"}
        assert ledger.entry_hash(ledger.GENESIS, changed) != h


def test_verify_chain_detects_tampering():
    items, prev = [], ledger.GENESIS
    for i in range(1, 4):
        e = {"receiptId": f"CS-0000-000{i}", "studentId": "s", "assignmentId": "a",
             "fileSha256": str(i) * 64, "receivedAt": f"2026-11-29T18:0{i}:00.000Z"}
        h = ledger.entry_hash(prev, e)
        items.append({**e, "seq": i, "prevHash": prev, "entryHash": h})
        prev = h
    assert ledger.verify_chain(items)["intact"] is True
    items[1]["fileSha256"] = "0" * 64  # someone swaps the file hash in the database
    result = ledger.verify_chain(items)
    assert result["intact"] is False and result["brokenAt"] == 2


def test_group_claim_formats():
    assert auth._parse_groups("[teacher]") == ["teacher"]
    assert auth._parse_groups("[student teacher]") == ["student", "teacher"]
    assert auth._parse_groups(["teacher"]) == ["teacher"]
    assert auth._parse_groups(None) == []


def test_submission_key_round_trip():
    key = ids.submission_key("c1", "a1", "s-uuid", 7)
    assert key == "submissions/c1/a1/s-uuid/v007.pdf"
    assert ids.parse_submission_key(key) == {"classId": "c1", "assignmentId": "a1", "studentId": "s-uuid", "version": 7}
    assert ids.parse_submission_key("submissions/../../etc/passwd") is None


def test_receipt_id_format():
    import re

    assert re.match(r"^CS-[0-9A-Z]{4}-[0-9A-Z]{4}$", ids.new_receipt_id())


def test_name_masking():
    from conftest import load_function

    public = load_function("public")
    assert public.mask_name("Avnish Raj") == "A***h R."
    assert public.mask_name("Al") == "A***"
    assert public.mask_name("") == "Student"
