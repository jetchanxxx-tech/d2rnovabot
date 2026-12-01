"""Bounded, local hover inspection; no monster chasing or kill confirmation."""
import time

import numpy as np


# Two staggered sweeps around the second landing, never over the HUD.
# Hover only: no clicks, skill selection, character movement or target locks.
HOVER_SWEEPS = tuple(
    tuple((x + dx, y + dy) for y in (280, 350, 420) for x in (480, 560, 640, 720, 800))
    for dx, dy in ((0, 0), (30, -25))
)


def enemy_bar_state(image):
    """True=red enemy HP, False=no header, None=invalid/ambiguous header.

    This reads the shared enemy HUD, not English or Chinese monster names.
    An absent header in ONE frame is not a no-enemies decision.
    """
    if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
            or image.dtype != np.uint8):
        return None
    header = image[19:43, 440:840].astype(np.float32)
    blue, green, red = (header[:, :, channel] for channel in range(3))
    fill = (red > 60) & (red > green * 1.6) & (red > blue * 1.6)
    columns = fill.mean(axis=0) >= .65
    if np.any(columns[:-2] & columns[1:-1] & columns[2:]):
        return True
    # Nearly empty HP, stale nameplate or an obscured header are uncertain.
    # Do not mistake a name without measurable red fill for a dead monster.
    if np.count_nonzero(header[:, 80:320].max(axis=2) > 140) >= 12:
        return None
    return False


def probe_enemies(profile, capture, hover, pause):
    """Inspect nearby selectable enemies in <=2.5s, restoring the cursor.

    False means two complete local sweeps found no visible target, NOT that
    all Council members died. Hidden/out-of-range enemies can still be missed.
    Capture/panel/input problems or an incomplete sweep always return None.
    """
    deadline = time.monotonic() + 2.5
    uncertain = False
    try:
        for sweep in HOVER_SWEEPS:
            for point in sweep:
                if time.monotonic() >= deadline:
                    return None
                hover(point)
                pause(.04)
                image = capture(force_new=True)
                state = enemy_bar_state(image)
                if (not profile.visible('in_game', image)
                        or any(profile.visible(name, image) for name in (
                            'inventory_open', 'stash_open', 'character_dead'))):
                    return None
                if state is True:
                    return True
                uncertain = uncertain or state is None
        if time.monotonic() >= deadline:
            return None
        return None if uncertain else False
    except Exception:
        # A failed scan must not authorize skipping the remaining casts.
        return None
    finally:
        try:
            hover((640, 360))
        except Exception:
            return None
