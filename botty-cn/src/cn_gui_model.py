"""GUI data helpers. No game, hooks, OCR or native input imports."""

import json
import os
import tempfile
import time
from contextlib import suppress
from datetime import datetime
from pathlib import Path

from cn_runtime import profile_root


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(8):
            try:
                os.replace(temporary, path)
                break
            except PermissionError as exc:
                # A GUI read briefly denies Windows rename/delete sharing.
                # Retry only sharing/access errors; persistent failures still stop.
                if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 7:
                    raise
                time.sleep(min(0.01 * 2 ** attempt, 0.1))
    finally:
        with suppress(OSError):
            temporary.unlink()


class LockSettings:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else profile_root() / "inventory-lock.json"

    @staticmethod
    def validate(cells):
        # Import here: merely launching the GUI must not load OCR or live controllers.
        from d2rbot.inventory import InventoryPolicy

        try:
            result = tuple(tuple(p) for p in cells)
            InventoryPolicy(extra_locked_cells=result)
        except (ValueError, TypeError) as exc:
            raise ValueError("背包锁定设置无效；至少保留一个可用格") from exc
        return tuple(sorted(result))

    def load(self):
        if not self.path.exists():
            return ()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if (
                not isinstance(data, dict)
                or data.keys() != {"version", "extra_locked_cells"}
                or type(data["version"]) is not int
                or data["version"] != 1
            ):
                raise ValueError("invalid schema")
            return self.validate(data["extra_locked_cells"])
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError("无法读取背包锁定配置，未自动放开保护：" + str(self.path)) from exc

    def save(self, cells, *, log_dir, running=False):
        guard = InstanceLock(Path(log_dir) / "worker.lock")
        guard.acquire()
        try:
            return self._save_locked(cells, log_dir=log_dir, running=running)
        finally:
            guard.close()

    def _save_locked(self, cells, *, log_dir, running=False):
        cells = self.validate(cells)
        if running:
            raise ValueError("请先停止脚本，不能在运行或暂停时修改锁定范围")
        for filename in ("cn-corpse.json", "cn-equipment.json"):
            path = Path(log_dir) / filename
            if not path.exists():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if filename == "cn-corpse.json":
                    valid = (
                        isinstance(data, dict)
                        and data.keys() == {"pending"}
                        and data["pending"] is False
                    )
                else:
                    valid = (
                        isinstance(data, dict)
                        and data.keys() == {"version", "items", "intent"}
                        and type(data["version"]) is int
                        and data["version"] == 1
                        and data["items"] == []
                        and data["intent"] is None
                    )
                if not valid:
                    raise ValueError("pending or invalid journal")
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    "存在待恢复尸体/待转存装备或无效记录，请先按原锁定范围完成恢复；不要删除记录："
                    + filename
                ) from exc
        if self.path.exists():
            # Keep a recoverable previous setting; never modify gameplay journals.
            self.path.with_suffix(".json.bak").write_bytes(self.path.read_bytes())
        atomic_json(self.path, {"version": 1, "extra_locked_cells": cells})


class LineTail:
    """Bounded binary incremental tail, retaining incomplete UTF-8 lines."""

    def __init__(self, path, limit=262144):
        self.path = Path(path)
        self.limit = limit
        self.offset = 0
        self.identity = None
        self.pending = b""
        self.anchor = b""
        self.discarding = False

    def read(self):
        try:
            with self.path.open("rb") as handle:
                stat = os.fstat(handle.fileno())
                identity = (stat.st_dev, stat.st_ino)
                reset = identity != self.identity or stat.st_size < self.offset
                if not reset and self.anchor:
                    handle.seek(self.offset - len(self.anchor))
                    reset = handle.read(len(self.anchor)) != self.anchor
                if reset:
                    self.offset = max(0, stat.st_size - self.limit)
                    self.discarding = self.offset > 0
                    self.pending = b""
                    self.identity = identity
                handle.seek(self.offset)
                chunk = handle.read(self.limit)
                self.offset = handle.tell()
                handle.seek(max(0, self.offset - 64))
                self.anchor = handle.read(self.offset - handle.tell())
        except FileNotFoundError:
            return []
        parts = (self.pending + chunk).split(b"\n")
        self.pending = parts.pop()
        if self.discarding and parts:
            parts.pop(0)
            self.discarding = False
        if len(self.pending) > self.limit:
            self.pending = b""
            self.discarding = True
        lines = []
        for line in parts:
            line = line.rstrip(b"\r")
            try:
                lines.append(line.decode("utf-8"))
            except UnicodeDecodeError:
                lines.append(line.decode("gb18030", errors="replace"))
        return lines


def pickup_row(record):
    if not isinstance(record, dict) or record.get("event") not in (
        "cn_pickup",
        "cn_equipment_stash",
    ):
        return None
    result = record.get("result", "unknown")
    stash = record["event"] == "cn_equipment_stash"
    try:
        timestamp = datetime.fromtimestamp(float(record.get("time", 0))).strftime("%m-%d %H:%M:%S")
    except (ValueError, TypeError, OSError, OverflowError):
        timestamp = "?"
    return {
        "time": timestamp,
        "name": str(record.get("name", record.get("key", "?"))),
        "key": str(record.get("key", "")),
        "action": "装备转存" if stash else "拾取",
        "result": {
            "verified": "已确认",
            "unverified_stopping": "未确认/已停止",
            "skipped_capacity_unknown_or_full": "跳过：容量不足/未知",
            "skipped_gold_unreadable": "跳过：金币不可读",
            "skipped_belt_full": "跳过：腰带已满",
            "skipped_belt_unreadable": "跳过：腰带容量未识别",
            "attempted_best_effort": "已尝试：快速拾取（不核账）",
            "attempted_unverified_best_effort": "已尝试：未确认，不重试",
            "deferred_time_budget": "跳过：为返程预留时间",
            "deferred_priority_budget": "跳过：高优先级拾取预算已用完",
        }.get(result, str(result)),
        "collected": not stash and result == "verified",
    }


class InstanceLock:
    """OS-owned byte lock; released even after a process crash."""

    def __init__(self, path):
        self.path = Path(path)
        self.handle = None

    def acquire(self):
        import msvcrt

        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            handle.close()
            raise RuntimeError("已有窗口/运行器使用此安装目录，请勿重复启动") from exc
        self.handle = handle

    def close(self):
        if self.handle is not None:
            self.handle.close()
            self.handle = None
