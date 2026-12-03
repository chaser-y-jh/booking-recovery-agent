"""A bounded LangGraph workflow for reservations with ambiguous write outcomes."""

import operator
import sqlite3
from collections.abc import Callable
from typing import Annotated, Literal, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from .calendar import Calendar, RequestConflict, RoomUnavailable


SCENARIOS = (
    "normal", "timeout_after_commit", "timeout_before_commit",
    "lookup_unavailable", "room_taken",
)
MAX_ATTEMPTS = 3


class BookingState(TypedDict, total=False):
    candidates: list[str]
    selected: str
    attempts: int
    write_timed_out: bool
    status_if_absent: str
    trace: Annotated[list[str], operator.add]
    status: str
    room: str | None


def run_booking(
    calendar: Calendar,
    request_id: str,
    slot: str,
    seats: int,
    scenario: str = "normal",
    planner: Callable[[list[str]], str] | None = None,
) -> dict:
    """Choose an available room and verify the persisted outcome before reporting it.

    The calendar is authoritative and strongly consistent. A timeout may hide a
    committed write. Only an authoritative absence permits a bounded retry.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario: {scenario}")
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError("request_id must be a non-empty string")
    if not isinstance(slot, str) or not slot.strip() or type(seats) is not int or seats < 1:
        raise ValueError("provide a non-empty slot and a positive integer for seats")

    def lookup(state: BookingState) -> Command[Literal["search", "reserve", "__end__"]]:
        try:
            if scenario == "lookup_unavailable" and state["attempts"]:
                raise TimeoutError("simulated reconciliation outage")
            booking = calendar.lookup_details(request_id)
        except (TimeoutError, sqlite3.OperationalError):
            return Command(goto=END, update={"status": "needs_review", "trace": ["lookup: unavailable"]})

        if booking is not None:
            if (booking["request_id"], booking["slot"], booking["seats"]) != (request_id, slot, seats):
                return Command(goto=END, update={"status": "conflict", "trace": ["lookup: request details conflict"]})
            return Command(goto=END, update={
                "status": "confirmed", "room": booking["room"],
                "trace": [f"lookup: confirmed {booking['room']}"],
            })
        if "status_if_absent" in state:
            return Command(goto=END, update={
                "status": state["status_if_absent"], "trace": ["lookup: no reservation"],
            })
        if not state["attempts"]:
            return Command(goto="search", update={"trace": ["lookup: no existing reservation"]})
        if state["write_timed_out"] and state["attempts"] < MAX_ATTEMPTS:
            return Command(goto="reserve", update={"trace": ["lookup: absent; retry with same request and room"]})
        return Command(goto=END, update={"status": "needs_review", "trace": ["lookup: no verified reservation"]})

    def search(state: BookingState) -> Command[Literal["choose", "lookup", "__end__"]]:
        try:
            rooms = calendar.search(slot, seats)
        except (TimeoutError, sqlite3.OperationalError):
            return Command(goto=END, update={"status": "needs_review", "trace": ["search: unavailable"]})
        if not rooms:
            # A concurrent replay can take the last room for this very request.
            return Command(goto="lookup", update={"status_if_absent": "unavailable", "trace": ["search: no rooms"]})
        return Command(goto="choose", update={"candidates": rooms, "trace": [f"search: {', '.join(rooms)}"]})

    def choose(state: BookingState) -> Command[Literal["reserve", "__end__"]]:
        candidates = state["candidates"]
        try:
            choice = planner(candidates.copy()) if planner else candidates[0]
        except Exception as exc:
            return Command(goto=END, update={
                "status": "needs_review", "trace": [f"choose: planner failed ({type(exc).__name__})"],
            })
        if choice not in candidates:
            return Command(goto=END, update={"status": "needs_review", "trace": ["choose: invalid room"]})
        return Command(goto="reserve", update={"selected": choice, "trace": [f"choose: {choice}"]})

    def reserve(state: BookingState) -> Command[Literal["lookup", "choose", "__end__"]]:
        room = state["selected"]
        attempt = state["attempts"] + 1
        update = {"attempts": attempt, "write_timed_out": False}
        event = f"reserve {room} (attempt {attempt})"
        try:
            if attempt == 1 and scenario == "timeout_before_commit":
                raise TimeoutError("simulated lost request")
            if attempt == 1 and scenario == "room_taken":
                calendar.reserve(f"competing-{uuid4().hex}", room, slot, seats)
            calendar.reserve(request_id, room, slot, seats)
            if attempt == 1 and scenario in {"timeout_after_commit", "lookup_unavailable"}:
                raise TimeoutError("simulated lost response")
        except (TimeoutError, sqlite3.OperationalError):
            return Command(goto="lookup", update={**update, "write_timed_out": True, "trace": [f"{event}: uncertain"]})
        except RequestConflict:
            # A concurrent attempt may have completed this same request in another room.
            return Command(goto="lookup", update={**update, "trace": [f"{event}: request already used"]})
        except RoomUnavailable:
            remaining = [candidate for candidate in state["candidates"] if candidate != room]
            update["trace"] = [f"{event}: room unavailable"]
            if remaining and attempt < MAX_ATTEMPTS:
                return Command(goto="choose", update={**update, "candidates": remaining})
            return Command(goto="lookup", update={
                **update, "status_if_absent": "needs_review" if remaining else "unavailable",
            })
        return Command(goto="lookup", update={**update, "trace": [f"{event}: acknowledged"]})

    builder = StateGraph(BookingState)
    for node in (lookup, search, choose, reserve):
        builder.add_node(node)
    builder.add_edge(START, "lookup")
    result = builder.compile().invoke({"attempts": 0, "room": None, "trace": []})
    return {key: result[key] for key in ("status", "room", "trace")}
