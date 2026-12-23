# Author: Animesh Kumar Dubey
"""The book of commands. A command is carried out once, however often it arrives.

The state before it is written down first, so taking it back needs nothing but its number. An undo for
a command that never came is written down as well, and the command is then refused if it still arrives.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from app.actions import Action, RefusedError, Target

DONE, REFUSED, UNDONE, VOID, RUNNING = "DONE", "REFUSED", "UNDONE", "VOID", "RUNNING"


class Commands:
    def __init__(self, path: Path, target: Target) -> None:
        self.path, self.target = path, target
        self.lock = threading.Lock()  # one change at a time in the whole sandbox
        with self._open() as book:
            book.execute(
                "CREATE TABLE IF NOT EXISTS command (id TEXT PRIMARY KEY, status TEXT NOT NULL, action TEXT, "
                "state_before TEXT, state_after TEXT, detail TEXT, at TEXT NOT NULL)"
            )

    def _open(self):
        connection = sqlite3.connect(self.path, autocommit=True)
        connection.row_factory = sqlite3.Row
        return closing(connection)

    def _write(self, id: str, status: str, **values) -> None:
        with self._open() as book:
            book.execute("INSERT OR IGNORE INTO command (id, status, at) VALUES (?, ?, ?)",
                         [id, status, datetime.now(UTC).isoformat()])  # fmt: skip
            for name, value in {"status": status, **values}.items():
                book.execute(f"UPDATE command SET {name} = ? WHERE id = ?", [value, id])

    def get(self, id: str) -> dict | None:
        with self._open() as book:
            row = book.execute("SELECT * FROM command WHERE id = ?", [id]).fetchone()
        return row and {
            "commandId": row["id"],
            "status": row["status"],
            "detail": row["detail"],
            "before": json.loads(row["state_before"] or "null"),
            "after": json.loads(row["state_after"] or "null"),
        }

    def run(self, id: str, action: Action, expires_at: datetime) -> dict:
        with self.lock:
            if (known := self.get(id)) is not None:
                return known
            described = json.dumps([action.kind, action.service, action.parameters])
            try:
                if datetime.now(UTC) >= expires_at:
                    raise RefusedError("The command came after its time was over")
                facts = self.target.facts(action.service) if action.service in self.target.services() else None
                self._write(id, RUNNING, action=described, state_before=json.dumps(facts))
                before, after = self.target.apply(action)
                self._write(id, DONE, state_before=json.dumps(before), state_after=json.dumps(after),
                            detail="Carried out")  # fmt: skip
            except RefusedError as why:
                self._write(id, REFUSED, action=described, detail=str(why))
            return self.get(id)

    def undo(self, id: str) -> dict:
        with self.lock:
            known = self.get(id)
            if known is None:
                self._write(id, VOID, detail="The command never came, and will be ignored if it still does")
            elif known["status"] in (DONE, RUNNING):
                with self._open() as book:
                    row = book.execute("SELECT action FROM command WHERE id = ?", [id]).fetchone()
                action = Action(*json.loads(row["action"]))
                after = self.target.restore(action, known["before"])
                self._write(id, UNDONE, state_after=json.dumps(after), detail="Put back as it was")
            return self.get(id)
