from __future__ import annotations

from .config import Config
from .model import Action, MercenaryDied, Observation, Unsafe


class Protection:
    """Pure decisions. Sends no input; unknown is never interpreted as healthy."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.last_slot: dict[str, float] = {}
        self.last_need: dict[str, float] = {}
        self.low_since: dict[str, float] = {}
        self.dead_since: float | None = None

    def _potion(self, obs: Observation, now: float, kind: str, target: str) -> list[Action]:
        p = self.cfg.protection
        need = target + ":" + kind
        if now - self.last_need.get(need, -1e9) < p.potion_cooldown:
            return []
        kinds = [kind] if kind == "rejuv" else [kind, "rejuv"]
        candidates = [
            s for k in kinds for s in self.cfg.belt if s.kind == k and obs.has(s.template)
        ]
        if not candidates:
            raise Unsafe(f"potions_unavailable:{target}:{kind}")
        for slot in candidates:
            if now - self.last_slot.get(slot.key, -1e9) >= p.potion_cooldown:
                self.last_slot[slot.key] = now
                self.last_need[need] = now
                return [Action("key", slot.key, modifiers=("shift",) if target == "merc" else ())]
        return []

    def decide(
        self, obs: Observation, now: float, *, allow_dead_merc=False, require_buffs=False
    ) -> list[Action]:
        if obs.has("disconnected") or obs.has("character_dead"):
            raise Unsafe("disconnected_or_character_dead")
        if not obs.has("in_game"):
            self.low_since.clear()
            self.dead_since = None
            return []
        p = self.cfg.protection
        if obs.health is None or obs.mana is None:
            raise Unsafe("player_vitals_unknown")
        if obs.health <= p.exit_health or obs.mana <= p.exit_mana:
            raise Unsafe("critical_player_resources")
        alive, dead = obs.has("merc_alive"), obs.has("merc_dead")
        if alive == dead:
            raise Unsafe("mercenary_state_ambiguous" if alive else "mercenary_state_unknown")
        if dead:
            if not allow_dead_merc:
                if self.dead_since is None:
                    self.dead_since = now
                if now - self.dead_since >= 0.3:
                    raise MercenaryDied("mercenary_death_confirmed")
                return [Action("hold")]
        else:
            self.dead_since = None
            if obs.merc_health is None:
                raise Unsafe("mercenary_health_unknown")
        if require_buffs and any(
            not obs.has(name) for name in ["energy_shield_active", "thunder_storm_active"]
        ):
            raise Unsafe("required_buff_lost")
        for name, value, limit in [
            ("health", obs.health, p.health_potion),
            ("mana", obs.mana, p.mana_potion),
            ("merc_health", obs.merc_health if alive else 1, p.merc_health_potion),
        ]:
            if value < limit:
                self.low_since.setdefault(name, now)
                if now - self.low_since[name] >= p.recovery_timeout:
                    raise Unsafe(f"{name}_not_recovering")
            else:
                self.low_since.pop(name, None)
        needs = [
            (obs.health <= p.rejuv_health or obs.mana <= p.rejuv_mana, "rejuv", "player"),
            (alive and obs.merc_health <= p.merc_rejuv, "rejuv", "merc"),
            (obs.health < p.health_potion, "health", "player"),
            (obs.mana < p.mana_potion, "mana", "player"),
            (alive and obs.merc_health < p.merc_health_potion, "health", "merc"),
        ]
        for needed, kind, target in needs:
            if needed:
                actions = self._potion(obs, now, kind, target)
                if actions:
                    return actions
        return []
