"""Tamper-evident, hash-chained ledger of submissions (one chain per class).

entryHash_n = SHA256(entryHash_{n-1} | receiptId | studentId | assignmentId | fileSha256 | receivedAt)

Appends use a conditional put on the sequence number, so two simultaneous submissions can never
take the same position: the loser retries with the next number.
"""
import hashlib
from typing import Any, Dict, List, Optional

from . import db

GENESIS = "0" * 64
FIELDS = ("receiptId", "studentId", "assignmentId", "fileSha256", "receivedAt")
MAX_ATTEMPTS = 8


def entry_hash(prev_hash: str, entry: Dict[str, Any]) -> str:
    payload = "|".join([prev_hash] + [str(entry[f]) for f in FIELDS])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def head(class_id: str) -> Optional[Dict[str, Any]]:
    items = db.ledger().query(class_id, desc=True, limit=1, consistent=True)
    return items[0] if items else None


def find_by_receipt(receipt_id: str) -> Optional[Dict[str, Any]]:
    items = db.ledger().query(receipt_id, index="byReceipt")
    if not items:
        return None
    return db.get(db.ledger(), {"classId": items[0]["classId"], "seq": items[0]["seq"]}, consistent=True)


def append(class_id: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    """Append an entry and return the stored item (with seq, prevHash, entryHash)."""
    for _ in range(MAX_ATTEMPTS):
        last = head(class_id)
        seq = int(last["seq"]) + 1 if last else 1
        prev = last["entryHash"] if last else GENESIS
        item = {
            "classId": class_id,
            "seq": seq,
            **{f: entry[f] for f in FIELDS},
            "prevHash": prev,
            "entryHash": entry_hash(prev, entry),
        }
        try:
            db.ledger().put(item, if_absent=True)
            return item
        except db.Conflict:
            pass  # Someone else took this sequence number; read the new head and try again.
    raise RuntimeError("Could not append to the ledger after several attempts")


def verify_chain(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Check a whole chain (items sorted by seq). Returns where it breaks, if it does."""
    prev = GENESIS
    expected_seq = 1
    for item in items:
        if int(item["seq"]) != expected_seq:
            return {"intact": False, "length": len(items), "brokenAt": int(item["seq"]), "reason": "gap"}
        if item["prevHash"] != prev or entry_hash(prev, item) != item["entryHash"]:
            return {"intact": False, "length": len(items), "brokenAt": int(item["seq"]), "reason": "hash"}
        prev = item["entryHash"]
        expected_seq += 1
    return {"intact": True, "length": len(items), "headHash": prev}


def load_chain(class_id: str) -> List[Dict[str, Any]]:
    return db.ledger().query(class_id, consistent=True)
