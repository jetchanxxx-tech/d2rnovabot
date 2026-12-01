"""Portal preparation after loot TP; no game capture/input or runner startup."""
import ast
import math
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "botty-cn/src"))


def prepare(matches, *, reached=True):
    tree = ast.parse((ROOT / "botty-cn/src/run/trav.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Trav")
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
                  and n.name == "_prepare_portal_spot")
    locator = SimpleNamespace(locate=Mock(side_effect=matches))
    frames = Mock(return_value=np.zeros((720, 1280, 3), np.uint8))
    writes = Mock()
    ns = {"grab": frames, "math": math, "wait": lambda seconds: None,
          "Config": lambda: SimpleNamespace(cn={"council_landing_dist": 120}),
          "Logger": Mock(), "convert_screen_to_monitor": lambda point: point,
          "cv2": SimpleNamespace(imwrite=writes)}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "trav.py", "exec"), ns)
    route = SimpleNamespace(_char=SimpleNamespace(move=Mock()),
                            _pather=SimpleNamespace(traverse_nodes=Mock(return_value=reached)))
    with patch.dict(sys.modules, {"cn_council": SimpleNamespace(council_locator=lambda: locator)}):
        result = ns["_prepare_portal_spot"](route)
    return result, route


def match(point):
    return SimpleNamespace(point=point)


def test_loot_tp_inside_chamber_must_return_to_227_before_clear_spot():
    result, route = prepare([match((454, 564)), match((650, 350)), None])
    assert result is True
    route._pather.traverse_nodes.assert_called_once()
    assert route._pather.traverse_nodes.call_args.args[0] == [227]
    route._char.move.assert_called_once_with((230, 510), force_tp=True)


def test_missing_initial_landmark_cannot_silently_skip_the_clear_spot():
    result, route = prepare([None, match((640, 360)), None])
    assert result is True
    route._pather.traverse_nodes.assert_called_once()
    route._char.move.assert_called_once_with((220, 520), force_tp=True)


def test_failed_return_to_227_refuses_blind_portal_preparation():
    result, route = prepare([match((454, 564))], reached=False)
    assert result is False
    route._char.move.assert_not_called()


def test_character_already_near_227_uses_the_existing_clear_spot_directly():
    result, route = prepare([match((650, 350)), None])
    assert result is True
    route._pather.traverse_nodes.assert_not_called()
    route._char.move.assert_called_once_with((230, 510), force_tp=True)


def test_verified_227_can_use_center_if_a_transient_frame_hides_its_landmark():
    result, route = prepare([None, None, None])
    assert result is True
    route._pather.traverse_nodes.assert_called_once()
    route._char.move.assert_called_once_with((220, 520), force_tp=True)


def test_replay_reported_loot_frame_exposes_the_250px_bypass():
    """Real saved image + real locator, not a fabricated far-node coordinate."""
    source = ROOT / "runtime/verification/20261129-trav-portal-after-loot/cn-latest-loot.png"
    if not source.is_file():
        pytest.skip("requires the local reported failure screenshot")
    from cn_council import council_locator
    found = council_locator().locate(cv2.imread(str(source)), 227)
    assert found is not None
    assert math.dist(found.point, (640, 360)) > 250
    result, route = prepare([found, match((650, 350)), None])
    assert result is True
    route._pather.traverse_nodes.assert_called_once()
    route._char.move.assert_called_once()


@pytest.mark.parametrize("point", [(769, 423), (691, 443), (593, 592)])
def test_nearby_227_with_offscreen_clear_spot_recenters_instead_of_stopping(point):
    # All are within the old 250px guard, but adding (-420, 160) hits the HUD.
    assert math.dist(point, (640, 360)) < 250
    result, route = prepare([match(point), match((652, 345)), None])
    assert result is True
    route._pather.traverse_nodes.assert_called_once()
    route._char.move.assert_called_once_with((232, 505), force_tp=True)
    # 120px combat tolerance can accept y=443 without moving at all. Only
    # this recenter call needs the 50px vertical margin for a safe clear click.
    limit = route._pather.traverse_nodes.call_args.kwargs["reached_node_dist"]
    assert limit < 50


def test_offscreen_clear_spot_stops_when_recenter_cannot_be_proven():
    result, route = prepare([match((769, 423))], reached=False)
    assert result is False
    route._pather.traverse_nodes.assert_called_once()
    route._char.move.assert_not_called()


def test_recentered_landmark_still_out_of_bounds_never_clicks_hud():
    result, route = prepare([match((769, 423)), match((690, 450))])
    assert result is False
    route._pather.traverse_nodes.assert_called_once()
    route._char.move.assert_not_called()


def test_reported_1435_scene_recenters_before_using_clear_platform():
    source = ROOT / "runtime/verification/20261129-portal-screen-bounds/cn-town-portal-prepare-before.png"
    if not source.is_file():
        pytest.skip("requires the local 14:35 reported failure screenshot")
    from cn_council import council_locator
    found = council_locator().locate(cv2.imread(str(source)), 227)
    assert found is not None
    assert math.dist(found.point, (640, 360)) < 250
    assert found.point[1] + 160 > 570
    result, route = prepare([found, match((652, 345)), None])
    assert result is True
    route._pather.traverse_nodes.assert_called_once()
    route._char.move.assert_called_once_with((232, 505), force_tp=True)
