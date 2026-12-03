"""Deterministic recovery evaluations, each with its own synthetic calendar."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .calendar import Calendar
from .workflow import run_booking


SLOT = "2030-01-21T15:00"
REQUEST = "meeting-demo"
OTHER = "separate-meeting"


@dataclass(frozen=True)
class Case:
    name: str
    status: str
    room: str | None
    # Each row specifies the expected owner, room and seat count at SLOT.
    ledger: tuple[tuple[str, str, int], ...]
    scenario: str = "normal"
    seats: int = 6
    prior: tuple[str, int] | None = None
    replay: tuple[str, str | None] | None = None


BOOKED_A = ((REQUEST, "A", 6),)
CASES = (
    Case("normal", "confirmed", "A", BOOKED_A),
    Case("response_lost_after_commit", "confirmed", "A", BOOKED_A, "timeout_after_commit"),
    Case("request_lost_before_commit", "confirmed", "A", BOOKED_A, "timeout_before_commit"),
    Case("cannot_verify_write", "needs_review", None, BOOKED_A, "lookup_unavailable",
         replay=("confirmed", "A")),
    Case("room_taken_before_write", "confirmed", "B", (("competitor", "A", 6), (REQUEST, "B", 6)),
         "room_taken"),
    Case("no_room_large_enough", "unavailable", None, (), seats=9),
    Case("request_id_reused_for_different_seat_count", "conflict", None, BOOKED_A,
         seats=5, prior=(REQUEST, 6)),
    Case("two_requests_for_one_slot", "confirmed", "B", ((OTHER, "A", 6), (REQUEST, "B", 6)),
         prior=(OTHER, 6)),
)


def _ledger(path: Path) -> list[dict]:
    # Read persisted rows independently of the workflow's own lookup result.
    with closing(sqlite3.connect(path)) as database:
        database.row_factory = sqlite3.Row
        return [dict(row) for row in database.execute(
            "SELECT request_id, room, slot, seats FROM reservations ORDER BY room, slot"
        )]


def _evaluate_case(case: Case, path: Path) -> dict:
    with closing(Calendar(str(path))) as calendar:
        if case.prior:
            prior_id, prior_seats = case.prior
            run_booking(calendar, prior_id, SLOT, prior_seats)
        result = run_booking(calendar, REQUEST, SLOT, case.seats, scenario=case.scenario)
    before_replay = _ledger(path)
    # A fresh client retries the original request after any injected outage clears.
    with closing(Calendar(str(path))) as reopened:
        replay = run_booking(reopened, REQUEST, SLOT, case.seats)
    after_replay = _ledger(path)

    expected_rows = [dict(request_id=owner, room=room, slot=SLOT, seats=seats)
                     for owner, room, seats in case.ledger]
    # The simulated racing client generates its own unique request ID.
    comparable_rows = [dict(row, request_id="competitor")
                       if row["request_id"].startswith("competing-") else row
                       for row in before_replay]
    replay_status, replay_room = case.replay or (case.status, case.room)
    checks = {
        "first_result": (result["status"], result["room"]) == (case.status, case.room),
        "stored_bookings": comparable_rows == expected_rows,
        "replay_result": (replay["status"], replay["room"]) == (replay_status, replay_room),
        "ledger_unchanged_on_replay": before_replay == after_replay,
    }
    return {
        "name": case.name, "passed": all(checks.values()), "checks": checks,
        "expected": {"status": case.status, "room": case.room, "ledger": expected_rows,
                     "replay_status": replay_status, "replay_room": replay_room},
        "first_result": result, "ledger_before_replay": before_replay,
        "replay_result": replay, "ledger_after_replay": after_replay,
    }


def evaluate() -> dict:
    """Run every case and return JSON-serializable results, including failures."""
    results = []
    with TemporaryDirectory() as directory:
        for case in CASES:
            try:
                result = _evaluate_case(case, Path(directory) / f"{case.name}.sqlite")
            except Exception as exc:
                result = {"name": case.name, "passed": False,
                          "error": f"{type(exc).__name__}: {exc}"}
            results.append(result)
    return {"passed": sum(result["passed"] for result in results),
            "total": len(results), "cases": results}
