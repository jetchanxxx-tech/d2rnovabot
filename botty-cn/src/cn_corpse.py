"""Durable known-death marker; deliberately separate from route counters."""
import json
import os
from pathlib import Path


class CNCorpseState:
    def __init__(self, path=Path("log/cn-corpse.json")):
        self.path = Path(path)
        data = {"pending": False}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.keys() != {"pending"} or type(data["pending"]) is not bool:
            raise ValueError("invalid_cn_corpse_state")
        self.pending = data["pending"]

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump({"pending": self.pending}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.path)

    def mark_death(self):
        self.pending = True
        self._save()

    def recovered(self):
        self.pending = False
        self._save()
