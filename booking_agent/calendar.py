"""A local calendar tool. A slot is one caller-defined, indivisible time block."""

import sqlite3


class RoomUnavailable(Exception):
    """The room is unknown, too small, or occupied for this slot."""


class RequestConflict(Exception):
    """A confirmed request ID was reused for a different reservation."""


def _validate_slot_and_seats(slot: str, seats: int) -> None:
    if not isinstance(slot, str) or not slot.strip():
        raise ValueError("slot must be a non-empty string")
    if type(seats) is not int or seats < 1:
        raise ValueError("seats must be a positive integer")


class Calendar:
    """SQLite-backed demo with room A (6 seats) and room B (8 seats)."""

    def __init__(self, path: str):
        self._db = sqlite3.connect(path, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        with self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS rooms ("
                "room TEXT PRIMARY KEY, capacity INTEGER NOT NULL CHECK(capacity > 0))"
            )
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS reservations ("
                "request_id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms(room), "
                "slot TEXT NOT NULL, seats INTEGER NOT NULL CHECK(seats > 0), "
                "UNIQUE(room, slot))"
            )
            self._db.executemany(
                "INSERT INTO rooms (room, capacity) VALUES (?, ?) "
                "ON CONFLICT(room) DO NOTHING",
                [("A", 6), ("B", 8)],
            )

    def search(self, slot: str, seats: int) -> list[str]:
        _validate_slot_and_seats(slot, seats)
        rows = self._db.execute(
            "SELECT room FROM rooms WHERE capacity >= ? AND NOT EXISTS ("
            "SELECT 1 FROM reservations WHERE room = rooms.room AND slot = ?) "
            "ORDER BY room",
            (seats, slot),
        )
        return [row["room"] for row in rows]

    def lookup_details(self, request_id: str) -> dict | None:
        row = self._db.execute(
            "SELECT request_id, room, slot, seats FROM reservations WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def lookup(self, request_id: str) -> str | None:
        reservation = self.lookup_details(request_id)
        return reservation["room"] if reservation else None

    def reserve(self, request_id: str, room: str, slot: str, seats: int) -> str:
        _validate_slot_and_seats(slot, seats)
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string")
        with self._db:
            # Serialize the idempotency check and write across connections.
            self._db.execute("BEGIN IMMEDIATE")
            existing = self.lookup_details(request_id)
            if existing is not None:
                if (existing["room"], existing["slot"], existing["seats"]) != (room, slot, seats):
                    raise RequestConflict(f"request {request_id!r} has different booking details")
                return room

            result = self._db.execute(
                "INSERT INTO reservations (request_id, room, slot, seats) "
                "SELECT ?, room, ?, ? FROM rooms WHERE room = ? AND capacity >= ? "
                "ON CONFLICT(room, slot) DO NOTHING",
                (request_id, slot, seats, room, seats),
            )
            if result.rowcount != 1:
                raise RoomUnavailable(f"room {room!r} unavailable for {seats} at {slot!r}")
        return room

    def close(self) -> None:
        self._db.close()
