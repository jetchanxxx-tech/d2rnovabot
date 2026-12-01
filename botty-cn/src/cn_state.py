"""Keep ended-game maintenance cadence separate from successful routes and kills."""

import json
import os
from pathlib import Path


class CNState:
    def __init__(self, path=Path("log/cn-state.json")):
        self.path = Path(path)
        old_counters = {"completed_routes": 0, "last_maintenance": 0,
                        "confirmed_kills": 0, "last_confirmed_maintenance": 0}
        counters = {**old_counters, "finished_games": 0, "last_finished_maintenance": 0}
        data = {"schema_version": 3, **counters}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.keys() == {"completed_routes", "last_maintenance"}:
            # Historical timed routes are retained as routes, never backfilled as kills.
            data = {"schema_version": 2, "confirmed_kills": 0,
                    "last_confirmed_maintenance": 0, **data}
        if (isinstance(data, dict) and data.keys() == {"schema_version", *old_counters}
                and type(data["schema_version"]) is int and data["schema_version"] == 2):
            # Historical failed games were not persisted. Preserve the existing
            # pending interval instead of guessing or resetting past progress.
            data = {**data, "schema_version": 3,
                    "finished_games": data["completed_routes"],
                    "last_finished_maintenance": data["last_maintenance"]}
        if (not isinstance(data, dict) or data.keys() != {"schema_version", *counters}
                or type(data["schema_version"]) is not int or data["schema_version"] != 3
                or any(type(data[k]) is not int or data[k] < 0 for k in counters)
                or data["last_maintenance"] > data["completed_routes"]
                or data["confirmed_kills"] > data["completed_routes"]
                or data["last_confirmed_maintenance"] > data["confirmed_kills"]
                or data["completed_routes"] > data["finished_games"]
                or data["last_finished_maintenance"] > data["finished_games"]
                or data["last_maintenance"] > data["last_finished_maintenance"]):
            raise ValueError("invalid_cn_persistent_state")
        for key in counters:
            setattr(self, key, data[key])

    @property
    def due(self):
        # A safely exited failed game still consumes a maintenance interval slot.
        return self.finished_games - self.last_finished_maintenance >= 20

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema_version": 3,
                    "completed_routes": self.completed_routes,
                    "last_maintenance": self.last_maintenance,
                    "confirmed_kills": self.confirmed_kills,
                    "last_confirmed_maintenance": self.last_confirmed_maintenance,
                    "finished_games": self.finished_games,
                    "last_finished_maintenance": self.last_finished_maintenance,
                },
                handle,
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.path)

    def finish(self, *, route_completed, failed, exited, kill_confirmed=False):
        if exited is True:
            self.finished_games += 1
            if route_completed is True and failed is False:
                self.completed_routes += 1
                if kill_confirmed is True:
                    self.confirmed_kills += 1
            self._save()

    def maintained(self):
        self.last_maintenance = self.completed_routes
        self.last_confirmed_maintenance = self.confirmed_kills
        self.last_finished_maintenance = self.finished_games
        self._save()
