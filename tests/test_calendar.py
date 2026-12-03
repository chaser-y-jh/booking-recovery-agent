import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from booking_agent.calendar import Calendar, RequestConflict, RoomUnavailable


class CalendarTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name) / "calendar.sqlite")
        self.calendar = Calendar(self.path)
        self.addCleanup(self.calendar.close)

    def test_search_respects_capacity_and_slot(self):
        self.assertEqual(self.calendar.search("morning", 6), ["A", "B"])
        self.assertEqual(self.calendar.search("morning", 8), ["B"])
        self.calendar.reserve("r1", "A", "morning", 6)
        self.assertEqual(self.calendar.search("morning", 6), ["B"])
        self.assertEqual(self.calendar.search("afternoon", 6), ["A", "B"])

    def test_replay_survives_reopening(self):
        self.calendar.reserve("r1", "A", "morning", 6)
        self.calendar.close()
        reopened = Calendar(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.reserve("r1", "A", "morning", 6), "A")
        self.assertEqual(reopened.lookup("r1"), "A")
        self.assertEqual(reopened.lookup_details("r1"), {
            "request_id": "r1", "room": "A", "slot": "morning", "seats": 6,
        })
        for changed in [("B", "morning", 6), ("A", "evening", 6), ("A", "morning", 5)]:
            with self.subTest(changed=changed), self.assertRaises(RequestConflict):
                reopened.reserve("r1", *changed)

    def test_failed_reserve_does_not_consume_request_id(self):
        self.calendar.reserve("other", "B", "morning", 6)
        for room, seats in [("unknown", 6), ("A", 7), ("B", 6)]:
            with self.subTest(room=room, seats=seats), self.assertRaises(RoomUnavailable):
                self.calendar.reserve("r1", room, "morning", seats)
            self.assertIsNone(self.calendar.lookup("r1"))
        self.assertEqual(self.calendar.reserve("r1", "A", "morning", 6), "A")

    def test_racing_reservations_create_exactly_one_booking(self):
        ready = Barrier(2)

        def reserve(request_id):
            calendar = Calendar(self.path)
            try:
                ready.wait(timeout=5)
                calendar.reserve(request_id, "A", "morning", 6)
                return True
            except RoomUnavailable:
                return False
            finally:
                calendar.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            successes = list(pool.map(reserve, ["r1", "r2"]))
        self.assertEqual(sum(successes), 1)
        self.assertCountEqual([self.calendar.lookup("r1"), self.calendar.lookup("r2")], ["A", None])

    def test_invalid_seats_and_slot(self):
        for slot, seats in [("", 1), (" ", 1), ("morning", 0), ("morning", True)]:
            with self.subTest(slot=slot, seats=seats), self.assertRaises(ValueError):
                self.calendar.search(slot, seats)


if __name__ == "__main__":
    unittest.main()
