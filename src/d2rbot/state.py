from __future__ import annotations

import json
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from .model import BotError


@dataclass
class PersistentState:
    pending_merc_revive: bool = False
    game_sequence: int = 0
    successful_runs: int = 0
    last_stash_run: int = 0
    last_repair_run: int = 0

    def stash_due(self, interval: int = 20) -> bool:
        return self.successful_runs - self.last_stash_run >= interval

    def repair_due(self, interval: int = 20) -> bool:
        return self.successful_runs - self.last_repair_run >= interval

    def validate(self):
        counters = (
            self.game_sequence,
            self.successful_runs,
            self.last_stash_run,
            self.last_repair_run,
        )
        if (
            type(self.pending_merc_revive) is not bool
            or any(type(v) is not int or v < 0 for v in counters)
            or max(self.last_stash_run, self.last_repair_run) > self.successful_runs
        ):
            raise ValueError("invalid persistent state")


class StateStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> PersistentState:
        if not self.path.exists():
            return PersistentState()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            required = {"pending_merc_revive", "game_sequence"}
            allowed = required | {"successful_runs", "last_stash_run", "last_repair_run"}
            if not isinstance(raw, dict) or not required <= raw.keys() or raw.keys() - allowed:
                raise ValueError
            state = PersistentState(**raw)
            state.validate()
            return state
        except (ValueError, TypeError, KeyError):
            raise ValueError(
                "persistent state is invalid; refusing to discard pending revival"
            ) from None

    def save(self, state: PersistentState) -> None:
        state.validate()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, suffix=".tmp", delete=False
        ) as file:
            temp = Path(file.name)
            try:
                json.dump(asdict(state), file)
                file.flush()
                os.fsync(file.fileno())
            except BaseException:
                file.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)

    @contextmanager
    def lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_suffix(".lock")
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            raise BotError(
                "another run or a stale runtime lock exists; inspect before removing it"
            ) from None
        try:
            try:
                os.write(fd, str(os.getpid()).encode("ascii"))
            finally:
                os.close(fd)
            yield
        finally:
            lock.unlink(missing_ok=True)
