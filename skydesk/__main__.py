"""CLI entry point for SkyDesk."""

from __future__ import annotations

import sys

from .ipc import send_command


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else "show"

    if cmd == "history":
        from .history import format_age, load_history

        entries = load_history()
        if not entries:
            print("No runs yet.")
            return 0
        for entry in entries:
            print(f"{format_age(entry.finished_at):>9}  [{entry.status:<7}]  {entry.goal}  ({entry.steps} steps)")
        return 0

    if cmd in ("toggle", "show", "hide", "stop", "quit", "status", "providers", "activity", "collapse"):
        ok, reply = send_command(cmd)
        if ok:
            if reply and cmd == "status":
                print(reply)
            return 0
        if cmd in ("stop", "hide", "quit"):
            return 0
        if cmd == "status":
            print("stopped")
            return 1

    if cmd == "run" and len(args) > 1:
        goal = " ".join(args[1:])
        ok, reply = send_command(f"run {goal}")
        if ok:
            if reply:
                print(reply)
            return 0
        # Start daemon UI and kick off the task immediately.
        from .ui import run_app

        return run_app(initial_goal=goal, start_visible=True)

    from .ui import run_app

    return run_app(start_visible=(cmd != "background"))


if __name__ == "__main__":
    raise SystemExit(main())
