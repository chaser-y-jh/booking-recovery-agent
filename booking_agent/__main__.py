import argparse
import json

from .calendar import Calendar
from .evals import evaluate
from .planner import ollama_planner
from .workflow import SCENARIOS, run_booking


def main() -> int:
    parser = argparse.ArgumentParser(description="Run and evaluate a local booking recovery workflow.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("eval", help="Run independent scenarios against a temporary calendar")
    book = commands.add_parser("book", help="Run one booking and print its action trace")
    book.add_argument("--db", default="booking.sqlite3")
    book.add_argument("--request-id", required=True, help="Reuse the same ID when replaying one booking")
    book.add_argument("--slot", default="demo-15h", help="A single discrete time block")
    book.add_argument("--seats", type=int, default=6)
    book.add_argument("--scenario", choices=SCENARIOS, default="normal")
    book.add_argument("--model", help="Optional installed Ollama model for candidate selection")
    book.add_argument("--preference", default="", help="Natural-language room preference for --model")
    args = parser.parse_args()
    if args.command == "eval":
        report = evaluate()
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return int(report["passed"] != report["total"])
    if not args.request_id.strip() or not args.slot.strip() or args.seats < 1:
        parser.error("Provide a nonempty request ID, a nonempty slot and positive seats")
    if args.preference and not args.model:
        parser.error("--preference requires --model")
    planner = ollama_planner(args.model, args.preference, args.seats) if args.model else None
    calendar = Calendar(args.db)
    try:
        result = run_booking(calendar, args.request_id, args.slot, args.seats, args.scenario, planner)
    finally:
        calendar.close()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["status"] == "confirmed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
