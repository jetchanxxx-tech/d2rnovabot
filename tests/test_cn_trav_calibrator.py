import importlib.util
from pathlib import Path
import sys
import cv2
import numpy as np
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"botty-cn/src"))


def tool():
    spec=importlib.util.spec_from_file_location("trav_calibrator",ROOT/"botty-cn/tools/calibrate_cn_trav.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_offline_crop_produces_loadable_calibration_without_input(tmp_path):
    image=np.random.default_rng(3).integers(0,255,(720,1280,3),dtype=np.uint8)
    source=tmp_path/"frame.png"
    cv2.imwrite(str(source),image)
    output=tmp_path/"profile"
    tool().calibrate(source,(400,250,50,36),output)
    from cn_trav import WaypointCalibration
    assert WaypointCalibration(output).load().locate(image)==(425,268)


def test_refuse_overwrite_and_invalid_crop(tmp_path):
    image=np.random.default_rng(3).integers(0,255,(720,1280,3),dtype=np.uint8)
    source=tmp_path/"frame.png"
    cv2.imwrite(str(source),image)
    output=tmp_path/"profile"
    module=tool()
    for roi in ((400,650,50,36),(0,0,3,3),(-1,10,50,36)):
        with pytest.raises(ValueError):module.calibrate(source,roi,output)
    assert not output.exists()
    module.calibrate(source,(400,250,50,36),output)
    before=(output/"trav-waypoint.json").read_bytes()
    with pytest.raises(FileExistsError):module.calibrate(source,(450,250,50,36),output)
    assert (output/"trav-waypoint.json").read_bytes()==before


def test_colored_flat_crop_never_creates_calibration(tmp_path):
    source=tmp_path/"flat.png"
    cv2.imwrite(str(source),np.full((720,1280,3),(16,48,96),np.uint8))
    output=tmp_path/"profile"
    with pytest.raises(ValueError):tool().calibrate(source,(300,200,20,20),output)
    assert not output.exists()
