from __future__ import annotations

import json
import math
import os
import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from .inventory import InventoryPolicy, LootKind

KEYS = frozenset(
    [
        *(str(i) for i in range(10)),
        *"abcdefghijklmnopqrstuvwxyz",
        *(f"f{i}" for i in range(1, 11)),
        "esc",
        "enter",
        "tab",
        "space",
        "shift",
        "ctrl",
        "alt",
        "backspace",
        "grave",
        "home",
        "end",
    ]
)
CORE_TEMPLATES = frozenset(
    "online_character_selected character_select lobby_button friends_join_enabled friends_join_disabled friends_join_toggle online_selected online_lobby create_form create_tab room_name room_password create_submit in_game a5_town red_portal pindle_entry pindle_alive pindle_dead main_hand cta_hand skill_bc skill_bo bc_applied bo_applied skill_es energy_shield_active skill_thunder_storm thunder_storm_active skill_nova skill_teleport merc_alive merc_dead save_exit revive_option revive_failed character_dead disconnected".split()
)
REQUIRED_ROUTES = frozenset(["town_to_portal", "entry_to_boss", "town_to_merc", "merc_to_portal"])
MAINTENANCE_ROUTES = frozenset(
    ["town_to_stash", "merc_to_stash", "stash_to_portal", "stash_to_repair", "repair_to_portal"]
)
CALIBRATION_ROUTES = REQUIRED_ROUTES | MAINTENANCE_ROUTES


def number(value, low, high, name):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"invalid numeric setting: {name}")
    return value


def section(cls, data):
    if not isinstance(data, dict) or set(data) - {f.name for f in fields(cls)}:
        raise ValueError(f"unknown/invalid fields in {cls.__name__}")
    try:
        return cls(**data)
    except TypeError:
        raise ValueError(f"missing fields in {cls.__name__}") from None


def box(value):
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 4
        or any(type(n) is not int for n in value)
    ):
        raise ValueError("ROI must be [x, y, width, height]")
    x, y, w, h = value
    if min(x, y) < 0 or min(w, h) <= 0 or x + w > 1280 or y + h > 720:
        raise ValueError("ROI lies outside the 1280x720 client area")
    return tuple(value)


def contained(base: Path, value: str) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError("paths must be relative to their configuration file")
    path = (base / value).resolve()
    if not path.is_relative_to(base.resolve()):
        raise ValueError("path escapes its configuration directory")
    return path


@dataclass(frozen=True)
class Game:
    mode: str = "online"
    process_name: str = "D2R.exe"
    room_prefix: str = "kp"
    password_env: str = "D2RBOT_GAME_PASSWORD"
    difficulty: str = "hell"
    max_games: int = 10
    max_runtime_seconds: float = 3600
    cooldown_seconds: float = 30


@dataclass(frozen=True)
class Window:
    width: int = 1280
    height: int = 720


@dataclass(frozen=True)
class Keybinds:
    teleport: str = "f1"
    nova: str = "f2"
    energy_shield: str = "f4"
    thunder_storm: str = "f5"
    battle_command: str = "f6"
    battle_orders: str = "f7"
    weapon_swap: str = "w"
    show_items: str = "alt"
    inventory: str = "i"
    belt_expand: str = "grave"


@dataclass(frozen=True)
class Timing:
    cast_seconds: float = 0.5
    poll_seconds: float = 0.1
    stage_timeout: float = 12
    combat_timeout: float = 10
    frame_max_age: float = 0.4


@dataclass(frozen=True)
class ProtectionSettings:
    health_potion: float = 0.8
    mana_potion: float = 0.65
    rejuv_health: float = 0.5
    rejuv_mana: float = 0.3
    exit_health: float = 0.25
    exit_mana: float = 0.08
    merc_health_potion: float = 0.7
    merc_rejuv: float = 0.35
    potion_cooldown: float = 1
    recovery_timeout: float = 4


@dataclass(frozen=True)
class BeltSlot:
    key: str
    kind: str
    template: str


@dataclass(frozen=True)
class Paths:
    profile: Path
    state: Path
    logs: Path


@dataclass(frozen=True)
class Loot:
    enabled: bool = False


@dataclass(frozen=True)
class Casting:
    mode: str = "classic"


@dataclass(frozen=True)
class Maintenance:
    enabled: bool = False
    every_successful_runs: int = 20
    gold_keep: int = 800000


@dataclass(frozen=True)
class Config:
    game: Game
    window: Window
    keys: Keybinds
    timing: Timing
    protection: ProtectionSettings
    belt: tuple[BeltSlot, ...]
    paths: Paths
    loot: Loot
    inventory: InventoryPolicy = InventoryPolicy()
    maintenance: Maintenance = Maintenance()
    casting: Casting = Casting()

    @classmethod
    def from_dict(cls, data: dict, base: Path) -> Config:
        expected = {f.name for f in fields(cls)}
        if (
            not isinstance(data, dict)
            or set(data) - expected
            or not expected - {"inventory", "maintenance", "casting"} <= data.keys()
        ):
            raise ValueError(
                "configuration requires game/window/keys/timing/protection/belt/paths/loot sections"
            )
        g, w, k, t, p = [
            section(c, data[n])
            for c, n in [
                (Game, "game"),
                (Window, "window"),
                (Keybinds, "keys"),
                (Timing, "timing"),
                (ProtectionSettings, "protection"),
            ]
        ]
        if (
            g.mode != "online"
            or g.process_name.lower() != "d2r.exe"
            or g.difficulty not in {"normal", "nightmare", "hell"}
        ):
            raise ValueError("only online D2R.exe games with a supported difficulty are allowed")
        if not isinstance(g.room_prefix, str) or not re.fullmatch(
            r"[A-Za-z0-9]{1,6}", g.room_prefix
        ):
            raise ValueError("room_prefix must be 1-6 ASCII letters/digits")
        if not isinstance(g.password_env, str) or not re.fullmatch(
            r"[A-Z_][A-Z0-9_]*", g.password_env
        ):
            raise ValueError("invalid password environment variable name")
        if type(g.max_games) is not int:
            raise ValueError("max_games must be an integer")
        number(g.max_games, 1, 1000, "max_games")
        number(g.max_runtime_seconds, 1, 86400, "max_runtime_seconds")
        number(g.cooldown_seconds, 1, 3600, "cooldown_seconds")
        if (
            type(w.width) is not int
            or type(w.height) is not int
            or (w.width, w.height) != (1280, 720)
        ):
            raise ValueError("only 1280x720 client area is supported")
        keyvalues = [getattr(k, f.name) for f in fields(k)]
        if any(not isinstance(v, str) or v not in KEYS for v in keyvalues) or len(
            set(keyvalues)
        ) != len(keyvalues):
            raise ValueError("skill keys must be supported, unique, and cannot use F11/F12")
        for f in fields(t):
            number(getattr(t, f.name), 0.02, 60, f.name)
        if t.poll_seconds > t.frame_max_age or t.cast_seconds > 2:
            raise ValueError(
                "poll interval must not exceed frame age; cast interval must be <=2 seconds"
            )
        for f in fields(p):
            number(
                getattr(p, f.name),
                0.001,
                60 if f.name in {"potion_cooldown", "recovery_timeout"} else 1,
                f.name,
            )
        threshold_orders = [
            ("exit_health", "rejuv_health", "health_potion"),
            ("exit_mana", "rejuv_mana", "mana_potion"),
            ("merc_rejuv", "merc_health_potion"),
        ]
        invalid_orders = [
            " < ".join(f"{name}={getattr(p, name):g}" for name in names)
            for names in threshold_orders
            if any(
                getattr(p, left) >= getattr(p, right)
                for left, right in zip(names, names[1:], strict=False)
            )
        ]
        if invalid_orders:
            raise ValueError(
                "protection thresholds must be ordered (required ascending order; current values): "
                + "; ".join(invalid_orders)
            )
        if not isinstance(data["belt"], list) or len(data["belt"]) != 4:
            raise ValueError("configure all four belt columns")
        belt = tuple(section(BeltSlot, x) for x in data["belt"])
        if (
            any(
                not isinstance(x.key, str) or x.key not in KEYS or x.key in {"shift", "ctrl", "alt"}
                for x in belt
            )
            or len({x.key for x in belt}) != 4
            or len({x.template for x in belt}) != 4
            or any(
                x.kind not in {"health", "mana", "rejuv"}
                or not isinstance(x.template, str)
                or not x.template
                for x in belt
            )
        ):
            raise ValueError("invalid/duplicate belt slots or potion types")
        if any(x.key in keyvalues for x in belt):
            raise ValueError("belt keys must not conflict with skill keys")
        if not any(x.kind in {"health", "rejuv"} for x in belt) or not any(
            x.kind in {"mana", "rejuv"} for x in belt
        ):
            raise ValueError("belt must support both player mana and player/mercenary healing")
        raw_paths = section(Paths, data["paths"])
        paths = Paths(*(contained(base, getattr(raw_paths, f.name)) for f in fields(Paths)))
        loot = section(Loot, data["loot"])
        if type(loot.enabled) is not bool:
            raise ValueError("loot.enabled must be boolean")
        inv = section(InventoryPolicy, data.get("inventory", {}))
        inv = InventoryPolicy(tuple(inv.grid), inv.columns, inv.rows, inv.locked_right_columns)
        maintenance = section(Maintenance, data.get("maintenance", {}))
        if (
            type(maintenance.enabled) is not bool
            or type(maintenance.every_successful_runs) is not int
            or type(maintenance.gold_keep) is not int
        ):
            raise ValueError("invalid maintenance options")
        number(maintenance.every_successful_runs, 1, 1000, "every_successful_runs")
        number(maintenance.gold_keep, 1, 2000000000, "gold_keep")
        casting = section(Casting, data.get("casting", {}))
        if casting.mode not in {"classic", "quick"}:
            raise ValueError("casting mode must be classic or quick")
        return cls(g, w, k, t, p, belt, paths, loot, inv, maintenance, casting)

    def password(self) -> str:
        value = os.environ.get(self.game.password_env, "")
        if not 1 <= len(value) <= 15 or not value.isascii() or not value.isalnum():
            raise ValueError(
                "set the game-password environment variable to 1-15 ASCII letters/digits"
            )
        return value


@dataclass(frozen=True)
class TemplateSpec:
    file: Path
    roi: tuple[int, int, int, int]
    threshold: float


@dataclass(frozen=True)
class MeterSpec:
    roi: tuple[int, int, int, int]
    fill_bgr_min: tuple[int, int, int]
    fill_bgr_max: tuple[int, int, int]
    empty_bgr_min: tuple[int, int, int]
    empty_bgr_max: tuple[int, int, int]
    min_coverage: float = 0.8
    empty_fraction: float = 0
    full_fraction: float = 1
    color_space: str = "bgr"


@dataclass(frozen=True)
class RouteStep:
    kind: str
    expect: str
    template: str | None = None
    point: tuple[int, int] | None = None
    key: str | None = None
    offset: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class StackTarget:
    item_key: str
    page: str
    counter: tuple[int, int, int, int]
    maximum: int


@dataclass(frozen=True)
class LootOCRSpec:
    catalog: Path
    roi: tuple[int, int, int, int]
    tessdata: Path


@dataclass(frozen=True)
class Profile:
    calibrated: bool
    templates: dict[str, TemplateSpec]
    meters: dict[str, MeterSpec]
    routes: dict[str, tuple[RouteStep, ...]]
    loot_templates: tuple[str, ...] = ()
    loot_kinds: dict[str, str] = field(default_factory=dict)
    sensors: dict = field(default_factory=dict)
    base: Path = Path(".")
    storage: dict[str, StackTarget] = field(default_factory=dict)
    loot_ocr: LootOCRSpec | None = None

    @classmethod
    def from_dict(cls, raw: dict, base: Path) -> Profile:
        if (
            not isinstance(raw, dict)
            or set(raw)
            - {
                "version",
                "calibrated",
                "templates",
                "meters",
                "routes",
                "loot_templates",
                "loot_kinds",
                "sensors",
                "storage",
                "loot_ocr",
            }
            or type(raw.get("version")) is not int
            or raw.get("version") != 1
            or type(raw.get("calibrated")) is not bool
        ):
            raise ValueError("invalid calibration profile version/fields")
        loot_ocr = None
        if "loot_ocr" in raw:
            spec = section(LootOCRSpec, raw["loot_ocr"])
            roi = box(spec.roi)
            if roi[1] + roi[3] > 600:
                raise ValueError("OCR ground-label ROI must exclude the HUD")
            loot_ocr = LootOCRSpec(
                contained(base, spec.catalog), roi, contained(base, spec.tessdata)
            )
        templates = {}
        for name, item in raw.get("templates", {}).items():
            if not isinstance(name, str) or not name:
                raise ValueError("template names must be non-empty strings")
            spec = section(TemplateSpec, item)
            templates[name] = TemplateSpec(
                contained(base, spec.file),
                box(spec.roi),
                number(spec.threshold, 0.8, 1, "template threshold"),
            )
        meters = {}
        for name, item in raw.get("meters", {}).items():
            if name not in {"health", "mana", "merc_health"}:
                raise ValueError("only player HP/MP and mercenary HP meters are supported")
            s = section(MeterSpec, item)
            if s.color_space not in {"bgr", "hsv"}:
                raise ValueError("meter color_space must be bgr or hsv")
            limits = (179, 255, 255) if s.color_space == "hsv" else (255, 255, 255)
            colors = []
            for prefix in ["fill", "empty"]:
                low, high = getattr(s, prefix + "_bgr_min"), getattr(s, prefix + "_bgr_max")
                if (
                    len(low) != 3
                    or len(high) != 3
                    or any(
                        type(x) is not int or not 0 <= x <= limit
                        for values in (low, high)
                        for x, limit in zip(values, limits, strict=True)
                    )
                    or any(
                        a > b and not (s.color_space == "hsv" and i == 0)
                        for i, (a, b) in enumerate(zip(low, high, strict=True))
                    )
                ):
                    raise ValueError("meter colors must be valid ordered BGR/HSV triples")
                colors.extend([tuple(low), tuple(high)])
            overlaps = []
            for limit, (a, b, c, d) in zip(limits, zip(*colors, strict=True), strict=True):
                fill_intervals = [(a, b)] if a <= b else [(0, b), (a, limit)]
                empty_intervals = [(c, d)] if c <= d else [(0, d), (c, limit)]
                overlaps.append(
                    any(
                        max(lo1, lo2) <= min(hi1, hi2)
                        for lo1, hi1 in fill_intervals
                        for lo2, hi2 in empty_intervals
                    )
                )
            if all(overlaps):
                raise ValueError("filled and empty meter color ranges overlap")
            number(s.min_coverage, 0.5, 1, "min_coverage")
            if not 0 <= s.empty_fraction < s.full_fraction <= 1:
                raise ValueError("meter empty/full fractions must be ordered within [0,1]")
            meters[name] = MeterSpec(
                box(s.roi),
                *colors,
                s.min_coverage,
                s.empty_fraction,
                s.full_fraction,
                s.color_space,
            )
        routes = {}
        for name, items in raw.get("routes", {}).items():
            if not isinstance(items, list):
                raise ValueError("routes must contain lists of steps")
            steps = []
            for item in items:
                s = section(RouteStep, item)
                if s.kind not in {"wait", "key", "click", "cast"} or s.expect not in templates:
                    raise ValueError("route kind/evidence is invalid")
                if s.template is not None and s.template not in templates:
                    raise ValueError("route target template is undefined")
                if s.point is not None:
                    if (
                        len(s.point) != 2
                        or any(type(x) is not int for x in s.point)
                        or not (0 <= s.point[0] < 1280 and 0 <= s.point[1] < 720)
                    ):
                        raise ValueError("route point outside the client")
                if (
                    not isinstance(s.offset, (list, tuple))
                    or len(s.offset) != 2
                    or any(type(x) is not int for x in s.offset)
                    or not (-1280 < s.offset[0] < 1280 and -720 < s.offset[1] < 720)
                ):
                    raise ValueError("route offset must be two integers within client dimensions")
                if any(s.offset) and (s.kind not in {"click", "cast"} or s.template is None):
                    raise ValueError("nonzero route offset requires a template click/cast")
                if s.template is not None and s.point is not None:
                    raise ValueError("route must choose template OR point")
                if s.kind == "cast" and s.key != "teleport":
                    raise ValueError("route casts are restricted to teleport")
                if s.kind in {"key", "cast"} and s.key not in {
                    *[f.name for f in fields(Keybinds)],
                    *KEYS,
                }:
                    raise ValueError("invalid route key")
                if s.kind in {"click", "cast"} and s.template is None and s.point is None:
                    raise ValueError("click/cast route needs a target")
                steps.append(
                    RouteStep(
                        s.kind,
                        s.expect,
                        s.template,
                        tuple(s.point) if s.point is not None else None,
                        s.key,
                        tuple(s.offset),
                    )
                )
            routes[name] = tuple(steps)
        loot = raw.get("loot_templates", [])
        if not isinstance(loot, list) or any(x not in templates for x in loot):
            raise ValueError("loot templates must reference defined templates")
        kinds = raw.get("loot_kinds", {})
        if (
            not isinstance(kinds, dict)
            or kinds.keys() - set(loot)
            or any(kind not in set(LootKind) for kind in kinds.values())
        ):
            raise ValueError("invalid loot kind metadata")
        sensors = raw.get("sensors", {})
        from .sensors import validate_sensors

        validate_sensors(sensors, base)
        storage = {}
        for name, target in raw.get("storage", {}).items():
            t = section(StackTarget, target)
            if (
                name not in templates
                or not isinstance(t.item_key, str)
                or not re.fullmatch(
                    r"r(?:0[1-9]|[12][0-9]|3[0-3])|gzv|gly|glb|glg|glr|glw|skl", t.item_key
                )
                or t.page not in {"gem_stash_selected", "rune_stash_selected"}
                or (t.item_key.startswith("r")) != (t.page == "rune_stash_selected")
                or type(t.maximum) is not int
                or not 1 <= t.maximum <= 1000000
            ):
                raise ValueError("invalid stack item/page mapping")
            roi = templates[name].roi
            if roi[0] < 845 or roi[1] < 367 or roi[0] + roi[2] > 1107 or roi[1] + roi[3] > 499:
                raise ValueError("stack source templates must be inside unlocked inventory")
            storage[name] = StackTarget(t.item_key, t.page, box(t.counter), t.maximum)
        return cls(
            raw["calibrated"],
            templates,
            meters,
            routes,
            tuple(loot),
            kinds,
            sensors,
            base,
            storage,
            loot_ocr,
        )

    def live_issues(self, cfg: Config | None = None) -> list[str]:
        issues = []
        if not self.calibrated:
            issues.append("profile is not marked calibrated")
        required = set(CORE_TEMPLATES)
        if cfg:
            required.add("difficulty_" + cfg.game.difficulty)
            required.add("difficulty_" + cfg.game.difficulty + "_selected")
            required.update(x.template for x in cfg.belt)
            if cfg.loot.enabled:
                required.update({"inventory_open", "belt_expanded"})
                for sensor in ("inventory", "belt"):
                    if sensor not in self.sensors:
                        issues.append(f"missing inventory/belt sensor: {sensor}")
                if self.loot_ocr is not None:
                    from .ocr import ItemCatalog

                    try:
                        ItemCatalog.load(self.loot_ocr.catalog)
                    except (OSError, ValueError):
                        issues.append("invalid or missing OCR loot catalog")
                    for language in ("chi_sim", "eng"):
                        if not (self.loot_ocr.tessdata / (language + ".traineddata")).is_file():
                            issues.append(f"missing OCR language model: {language}")
                    if "gold" not in self.sensors or "on_hand" not in self.sensors["gold"]:
                        issues.append("missing OCR loot gold sensor: on_hand")
                elif not self.loot_templates or set(self.loot_templates) - self.loot_kinds.keys():
                    issues.append("missing loot kind metadata or item catalog")
            if cfg.maintenance.enabled:
                required.update(
                    {
                        "inventory_open",
                        "stash_open",
                        "shared_stash_selected",
                        "shared_stash_tab",
                        "gem_stash_tab",
                        "rune_stash_tab",
                        "gem_stash_selected",
                        "rune_stash_selected",
                        "repair_vendor_open",
                        "repair_all",
                        "repair_confirmed",
                        "repair_failed",
                        "gold_deposit_button",
                        "gold_deposit_dialog",
                        "gold_deposit_amount",
                        "gold_deposit_confirm",
                    }
                )
                for name in sorted(MAINTENANCE_ROUTES):
                    if not self.routes.get(name):
                        issues.append(f"missing maintenance route: {name}")
                if "gold" not in self.sensors or "dialog_amount" not in self.sensors["gold"]:
                    issues.append("missing inventory/shared gold sensors or dialog_amount")
                if not self.storage:
                    issues.append("missing stack item mapping")
                if "inventory" not in self.sensors:
                    issues.append("missing maintenance inventory sensor")
            if (
                "inventory" in self.sensors
                and tuple(self.sensors["inventory"]["grid"]) != cfg.inventory.grid
            ):
                issues.append("inventory sensor and protection grid do not match")
            if cfg.loot.enabled and self.loot_ocr is None and not self.loot_templates:
                issues.append("loot enabled without whitelist templates")
        for name in sorted(required - self.templates.keys()):
            issues.append(f"missing template definition: {name}")
        for name, template in self.templates.items():
            if not template.file.is_file():
                issues.append(f"missing template image: {name}")
        for name in sorted({"health", "mana", "merc_health"} - self.meters.keys()):
            issues.append(f"missing meter: {name}")
        for name in sorted(REQUIRED_ROUTES):
            if not self.routes.get(name):
                issues.append(f"missing/empty route: {name}")
        return issues


def load_config(path: Path) -> Config:
    try:
        return Config.from_dict(
            tomllib.loads(path.read_text(encoding="utf-8-sig")), path.resolve().parent
        )
    except (tomllib.TOMLDecodeError, TypeError, AttributeError):
        raise ValueError("invalid TOML configuration") from None


def load_profile(path: Path) -> Profile:
    try:
        return Profile.from_dict(
            json.loads(path.read_text(encoding="utf-8-sig")), path.resolve().parent
        )
    except (json.JSONDecodeError, TypeError, AttributeError):
        raise ValueError("invalid JSON calibration profile") from None
