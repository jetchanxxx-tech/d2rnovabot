import sys
from pathlib import Path
import cv2
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"botty-cn/src"))
from cn_character import CharacterLock, first_entry_name


def name_image(name):
    image=np.zeros((22,194,3),dtype=np.uint8)
    cv2.putText(image,name,(2,17),cv2.FONT_HERSHEY_SIMPLEX,.55,(255,255,255),1)
    return image


def test_first_selection_requires_two_matching_names_and_images():
    lock=CharacterLock()
    image=name_image("Sorc1")
    lock.accept(image,image,"Sorc1","Sorc1")
    assert lock.name=="Sorc1" and lock.locked
    lock.accept(image.copy(),image.copy(),"Sorc1","Sorc1")


@pytest.mark.parametrize("a,b",[("", ""),(None,None),("Sorc1","Sorc2"),("?", "?")])
def test_unreadable_names_do_not_lock(a,b):
    lock=CharacterLock()
    with pytest.raises(RuntimeError):
        lock.accept(name_image("Sorc1"),name_image("Sorc1"),a,b)
    assert not lock.locked


def test_different_first_character_never_replaces_lock():
    lock=CharacterLock()
    lock.accept(name_image("Sorc1"),name_image("Sorc1"),"Sorc1","Sorc1")
    with pytest.raises(RuntimeError,match="identity_changed"):
        lock.accept(name_image("Sorc2"),name_image("Sorc2"),"Sorc2","Sorc2")
    assert lock.name=="Sorc1"


def test_same_ocr_name_but_changed_glyphs_is_rejected():
    lock=CharacterLock()
    lock.accept(name_image("Sorc1"),name_image("Sorc1"),"Sorc1","Sorc1")
    with pytest.raises(RuntimeError):
        lock.accept(name_image("Sorc2"),name_image("Sorc2"),"Sorc1","Sorc1")


def test_blank_images_or_unstable_frames_do_not_lock():
    for a,b in ((np.zeros((22,194,3),np.uint8),np.zeros((22,194,3),np.uint8)),
                (name_image("Sorc1"),name_image("Sorc2"))):
        with pytest.raises(RuntimeError):
            CharacterLock().accept(a,b,"Sorc1","Sorc1")


def test_name_crop_must_belong_to_first_highlighted_card():
    frame=np.zeros((720,1280,3),np.uint8)
    frame[64:86,1035:1229]=name_image("Sorc1")
    cropped=first_entry_name(frame,(1033,44,205,61),(1033,44,226,554),(2,20,194,22))
    assert np.array_equal(cropped,name_image("Sorc1"))
    for region in ((1033,125,205,61),(1033,0,205,61),(0,44,205,61)):
        with pytest.raises(RuntimeError,match="first_entry"):
            first_entry_name(frame,region,(1033,44,226,554),(2,20,194,22))


def test_offline_evidence_never_locks():
    lock=CharacterLock()
    with pytest.raises(RuntimeError,match="online_character_required"):
        lock.accept(name_image("Sorc1"),name_image("Sorc1"),"Sorc1","Sorc1",online=False)


@pytest.mark.parametrize("rows",[None, [], [["SorcOne",.97]], [["SorcOne",float("nan")]],
                                [["SorcOne",.99],["Other",.99]], [["",.99]]])
def test_name_ocr_needs_one_high_confidence_result(rows):
    from cn_character import decoded_name
    assert decoded_name(rows)==""


def test_name_ocr_keeps_chinese_and_english_names_without_catalog():
    from cn_character import decoded_name
    assert decoded_name([["SorcOne",.995]])=="SorcOne"
    assert decoded_name([["测试女巫",.999]])=="测试女巫"
