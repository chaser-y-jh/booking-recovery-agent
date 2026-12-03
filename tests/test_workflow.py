import unittest
from unittest.mock import patch

from booking_agent.calendar import Calendar
from booking_agent.workflow import MAX_ATTEMPTS, run_booking


class BookingWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.calendar = Calendar(":memory:")
        self.addCleanup(self.calendar.close)

    def book(self, **overrides):
        args = {"request_id": "team-1", "slot": "2027-01-04T15:00", "seats": 6, **overrides}
        return run_booking(self.calendar, **args)

    def test_confirmed_write_is_checked_and_duplicate_request_performs_no_write(self):
        with patch.object(self.calendar, "reserve", wraps=self.calendar.reserve) as reserve:
            first = self.book()
            second = self.book()
        self.assertEqual((first["status"], first["room"]), ("confirmed", "A"))
        self.assertEqual(second["room"], first["room"])
        self.assertEqual(reserve.call_count, 1)

    def test_timeout_after_commit_reconciles_without_duplicate_write(self):
        with patch.object(self.calendar, "reserve", wraps=self.calendar.reserve) as reserve:
            result = self.book(scenario="timeout_after_commit")
        self.assertEqual((result["status"], result["room"]), ("confirmed", "A"))
        self.assertEqual(reserve.call_count, 1)
        self.assertIn("uncertain", result["trace"][-2])

    def test_timeout_before_commit_retries_same_room(self):
        result = self.book(scenario="timeout_before_commit")
        self.assertEqual((result["status"], result["room"]), ("confirmed", "A"))
        self.assertIn("reserve A (attempt 2): acknowledged", result["trace"])

    def test_lookup_outage_stops_and_new_run_reconciles(self):
        with patch.object(self.calendar, "reserve", wraps=self.calendar.reserve) as reserve:
            result = self.book(scenario="lookup_unavailable")
            recovered = self.book()
        self.assertEqual((result["status"], result["room"]), ("needs_review", None))
        self.assertEqual((recovered["status"], recovered["room"]), ("confirmed", "A"))
        self.assertEqual(reserve.call_count, 1)

    def test_known_collision_advances_to_next_room(self):
        result = self.book(scenario="room_taken")
        self.assertEqual((result["status"], result["room"]), ("confirmed", "B"))
        self.assertEqual(self.calendar.lookup("team-1"), "B")

    def test_different_request_details_report_conflict(self):
        self.book()
        result = self.book(seats=7)
        self.assertEqual((result["status"], result["room"]), ("conflict", None))
        self.assertEqual(self.calendar.lookup_details("team-1")["seats"], 6)

    def test_unsuitable_rooms_are_unavailable(self):
        result = self.book(seats=9)
        self.assertEqual((result["status"], result["room"]), ("unavailable", None))

    def test_concurrent_replay_that_took_last_room_is_reported_as_confirmed(self):
        def search_after_other_worker_booked(slot, seats):
            self.calendar.reserve("team-1", "B", slot, seats)
            return []

        with patch.object(self.calendar, "search", side_effect=search_after_other_worker_booked):
            result = self.book(seats=8)
        self.assertEqual((result["status"], result["room"]), ("confirmed", "B"))

    def test_planner_selects_last_available_room(self):
        self.assertEqual(self.book(planner=lambda rooms: rooms[-1])["room"], "B")

    def test_planner_cannot_invent_candidates(self):
        def bad_planner(rooms):
            rooms.append("imaginary")
            return rooms[-1]

        result = self.book(planner=bad_planner)
        self.assertEqual(result["status"], "needs_review")
        self.assertIsNone(self.calendar.lookup("team-1"))

    def test_repeated_timeouts_obey_budget(self):
        with patch.object(self.calendar, "reserve", side_effect=TimeoutError) as reserve:
            result = self.book()
        self.assertEqual((result["status"], result["room"]), ("needs_review", None))
        self.assertEqual(reserve.call_count, MAX_ATTEMPTS)

    def test_acknowledgement_without_database_record_never_confirms(self):
        with patch.object(self.calendar, "reserve", return_value="A") as reserve:
            result = self.book()
        self.assertEqual((result["status"], result["room"]), ("needs_review", None))
        self.assertEqual(reserve.call_count, 1)
