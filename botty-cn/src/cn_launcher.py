"""Windows console entry point. No imports of the live bot before CLI parsing."""
import argparse
import json
import multiprocessing
import os
import sys
import traceback
from pathlib import Path

from cn_runtime import application_root

VERSION = '0.2.4-cn.20261202.1'


def positive_int(value):
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError('route count must be greater than zero')
    return result


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='Botty CN - Nova / KP / K3C (experimental build)')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--start', action='store_true', help='Start immediately; default waits for F11')
    mode.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    mode.add_argument('--diagnose', action='store_true', help='Offline dependency/resource check; no game input')
    mode.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('--console', action='store_true', help='Legacy console mode; default opens GUI')
    parser.add_argument('--status', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--max-routes', type=positive_int, help='Stop after N additional saved/exited routes')
    parser.add_argument('--report', type=Path, help='Write diagnostic JSON to this path')
    args = parser.parse_args(argv)
    if args.report is not None and not args.diagnose:
        parser.error('--report requires --diagnose')
    if args.worker != (args.status is not None):
        parser.error('--worker requires --status; --status is worker-only')
    return args


def diagnose():
    """Load real native engines and production modules, but never start a controller."""
    import cv2
    import main as live_main
    import numpy as np
    import tesserocr
    from char.sorceress.cn_nova_sorc import CNNovaSorc
    from char.sorceress.nova_sorc import NovaSorc
    from cn_state import CNState
    from cn_support import CNProfile
    from config import Config

    from d2rbot.inventory import LootKind

    config = Config()
    if not config.cn['enabled'] or config.char['type'] != 'nova_sorc':
        raise RuntimeError('CN Nova configuration is required')
    profile = CNProfile()
    sample = np.zeros((80, 370, 3), np.uint8)
    cv2.putText(sample, '808080', (15, 55), cv2.FONT_HERSHEY_DUPLEX, 1.5, (255, 255, 255), 2)
    number = profile.ocr.number(sample)
    if number != 808080:
        raise RuntimeError('offline numeric OCR self-test failed: ' + repr(number))
    rows, _ = profile.native_reader.engine(sample)
    if not rows:
        raise RuntimeError('native ONNX OCR inference returned no result')
    with tesserocr.PyTessBaseAPI(path='assets/tessdata', lang='hover-eng_inconsolata_inv_th_fast') as api:
        api.SetImageBytes(np.full((32, 80), 255, np.uint8).tobytes(), 80, 32, 1, 80)
        api.GetUTF8Text()
    unique_keys = sorted(item.key for item in profile.catalog.items if item.kind == LootKind.UNIQUE_EQUIPMENT)
    if unique_keys != ['7wa', 'ci3']:
        raise RuntimeError('expected unique item rules missing')
    if CNNovaSorc.kill_pindle is not NovaSorc.kill_pindle:
        raise RuntimeError('fixed-position Pindle combat is not wired')
    # Import verifies the frozen dependency graph; do not call main()/Bot.start().
    assert callable(live_main.main)
    state = CNState()
    import template_finder
    variants = sorted(name for name in template_finder.stored_templates() if "__CN_" in name)
    if len(variants) < 3:
        raise RuntimeError('CN navigation variant assets missing')
    return {
        'ok': True, 'version': VERSION, 'frozen': bool(getattr(sys, 'frozen', False)),
        'application_root': str(application_root()), 'profile_root': str(profile.base),
        'python': sys.version.split()[0], 'catalog_items': len(profile.catalog.items),
        'unique_keys': unique_keys, 'numeric_ocr': number, 'onnx_inference': True,
        'native_tesserocr': True, 'production_imports': True,
        'fixed_position_combat': True, 'completed_routes': state.completed_routes,
        'navigation_variants': variants, 'vision_diagnostics': True,
        'belt_frame_guard': hasattr(CNProfile, 'belt_frame_metrics'),
        'selected_routes': config.routes_order, 'available_routes': ['run_pindle', 'run_trav'],
        'character_policy': 'current_online', 'a5_only_maintenance': True,
        'trav_waypoint_calibrated': (profile.base / 'trav-waypoint.json').is_file(),
        'input_sent': False, 'hooks_registered': False, 'live_game_tested': False,
    }


def run(argv=None):
    args = parse_args(argv)
    os.chdir(application_root())
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    if not getattr(sys, 'frozen', False):
        sys.path.insert(0, str(application_root().parent / 'src'))
    try:
        if args.diagnose:
            report = diagnose()
            if args.report:
                args.report.parent.mkdir(parents=True, exist_ok=True)
                args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.worker:
            from cn_gui_model import InstanceLock
            lock = InstanceLock(application_root() / 'log/worker.lock')
            lock.acquire()
            try:
                from main import main
                result = main(max_routes=args.max_routes, managed_status=args.status)
            finally:
                lock.close()
            # Upstream threads can be non-daemon; cleanup has already run.
            os._exit(result or 0)
        if not args.console:
            from cn_gui import launch
            return launch(max_routes=args.max_routes, auto_start=args.start)
        print('Botty CN ' + VERSION, flush=True)
        print('Experimental build. Default: waiting for F11. F12: force exit.', flush=True)
        from cn_gui_model import InstanceLock
        lock = InstanceLock(application_root() / 'log/worker.lock')
        lock.acquire()
        try:
            from main import main
            main(auto_start=args.start, max_routes=args.max_routes)
        finally:
            lock.close()
        return 0
    except Exception:
        traceback.print_exc()
        if args.console and sys.stdin is not None and sys.stdin.isatty():
            input('Startup failed. Press Enter to exit ...')
        return 1


if __name__ == '__main__':
    multiprocessing.freeze_support()
    raise SystemExit(run())
