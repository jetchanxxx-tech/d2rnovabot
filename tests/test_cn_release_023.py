import importlib.util
from pathlib import Path
import json


def test_release_resets_only_run_selection_and_omits_personal_backup(tmp_path):
    source=Path(__file__).resolve().parents[1]/"packaging/windows/release_files.py"
    spec=importlib.util.spec_from_file_location("release_023",source)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path/"run-settings.json").write_text("personal")
    (tmp_path/"run-settings.json.bak").write_text("personal backup")
    (tmp_path/"inventory-lock.json").write_text("must not change")
    module.write_default_run_settings(tmp_path)
    data=json.loads((tmp_path/"run-settings.json").read_text(encoding="utf-8"))
    assert data=={"version":1,"routes":["run_pindle"],"character_policy":"first_online"}
    assert not (tmp_path/"run-settings.json.bak").exists()
    assert (tmp_path/"inventory-lock.json").read_text()=="must not change"
