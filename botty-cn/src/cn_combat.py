"""Conservative evidence from an exact target under continuous, verified RMB Nova.

A vanished hover label or a timed attack by itself can never satisfy this gate.
"""

class PindleEvidence:
    def __init__(self):
        self.locked = False
        self.invalid = False
        self.initial_hp = None
        self.min_hp = None
        self.missing_since = None
        self.missing_frames = 0
        self.damage_samples = 0

    def arm(self, health):
        self.locked = type(health) in (int, float) and 0 < health <= 1
        if self.locked:
            self.initial_hp = self.min_hp = health

    def observe(self, target, *, holding, skill_selected, now):
        if not self.locked:
            return
        if not holding or not skill_selected:
            self.invalid = True
            return
        if target is not None:
            if target["health"] < self.min_hp:
                self.damage_samples += 1
            self.min_hp = min(self.min_hp, target["health"])
            self.missing_since = None
            self.missing_frames = 0
        elif self.damage_samples >= 2 and self.min_hp <= .50 and self.initial_hp - self.min_hp >= .30:
            if self.missing_since is None:
                self.missing_since = now
            self.missing_frames += 1

    def confirmed(self, *, now):
        return (self.locked and not self.invalid and self.missing_since is not None
                and self.missing_frames >= 5 and now - self.missing_since >= .65)
