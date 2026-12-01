"""Run selection and per-game completion. No desktop/input imports."""
import json
from pathlib import Path

from cn_gui_model import InstanceLock, atomic_json
from cn_runtime import profile_root

ROUTE_ORDER = ("run_trav", "run_pindle")
ROUTE_LABELS = {"run_pindle": "KP", "run_trav": "K3C"}


class RunSettings:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else profile_root() / "run-settings.json"

    @staticmethod
    def validate(routes):
        if (not isinstance(routes, (tuple, list)) or not routes
                or any(type(r) is not str or r not in ROUTE_ORDER for r in routes)
                or len(set(routes)) != len(routes)):
            raise ValueError("请选择KP、K3C或两者；至少选择一条线路")
        return tuple(r for r in ROUTE_ORDER if r in routes)

    def load(self):
        if not self.path.exists():
            return ("run_pindle",)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if (not isinstance(data, dict)
                    or data.keys() != {"version", "routes", "character_policy"}
                    or type(data["version"]) is not int or data["version"] != 1
                    or data["character_policy"] not in ("current_online", "first_online")):
                raise ValueError("invalid schema")
            return self.validate(data["routes"])
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("线路配置无效；未自动改用其他线路：" + str(self.path)) from exc

    def save(self, routes, *, log_dir, running=False):
        routes = self.validate(routes)
        if running:
            raise ValueError("请先停止脚本，不能在运行或暂停时修改线路")
        guard = InstanceLock(Path(log_dir) / "worker.lock")
        guard.acquire()
        try:
            if self.path.exists():
                self.path.with_suffix(".json.bak").write_bytes(self.path.read_bytes())
            atomic_json(self.path, {"version": 1, "routes": routes, "character_policy": "current_online"})
        finally:
            guard.close()
        return routes


def apply_settings(config, settings=None):
    routes = (settings or RunSettings()).load()
    config.routes_order = list(routes)
    config.routes = {r: True for r in routes}
    config.general["randomize_runs"] = False
    return routes


class RunCycle:
    """One completed game, not one counter increment per boss/route."""
    def __init__(self, routes):
        self.routes = RunSettings.validate(routes)
        self.results = {}

    def record(self, route, success, *, returned_a5=False):
        if route not in self.routes or route in self.results:
            raise ValueError("unexpected_or_duplicate_route_result:" + str(route))
        self.results[route] = success is True and (route != "run_trav" or returned_a5 is True)

    @property
    def completed(self):
        return all(self.results.get(route) is True for route in self.routes)
