"""Build-time release config sanitization; never edits the user's live settings."""
import configparser
import io


def portable_custom(text):
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(text)
    config['general']['name'] = 'BottyCN'
    config['general']['saved_games_folder'] = r'%USERPROFILE%\Saved Games\Diablo II Resurrected (CN)'
    config['general']['d2r_path'] = r'C:\Program Files (x86)\Diablo II Resurrected'
    for key in ('custom_message_hook', 'custom_loot_message_hook'):
        config['general'][key] = ''
    config['general']['restart_d2r_when_stuck'] = '0'
    # Factory combat default, without changing the developer's live tuning.
    if not config.has_section('char'):
        config.add_section('char')
    config['char']['atk_len_trav'] = '8.0'
    output = io.StringIO()
    config.write(output)
    return output.getvalue()


def write_default_run_settings(profile_directory):
    """Only call on the release staging directory, never on live profiles."""
    import json
    from pathlib import Path
    profile = Path(profile_directory)
    profile.mkdir(parents=True, exist_ok=True)
    (profile / "run-settings.json").write_text(json.dumps({
        "version": 1, "routes": ["run_pindle"], "character_policy": "current_online"
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    previous = profile / "run-settings.json.bak"
    if previous.is_file():
        previous.unlink()
