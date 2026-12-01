from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

from .calibration import add_meter, add_route, add_template, seal_profile
from .config import CALIBRATION_ROUTES, load_config, load_profile
from .control import Clock, Control
from .model import BotError
from .protection import Protection
from .runner import Runner
from .state import StateStore
from .vision import Vision, read_image, write_image


def output(value):
    print(json.dumps(value, ensure_ascii=False))


def csv_ints(text):
    try:
        return tuple(int(x) for x in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("expected comma-separated integers") from None


def observation_json(obs):
    return {
        "health": obs.health,
        "mana": obs.mana,
        "merc_health": obs.merc_health,
        "inventory_free": obs.inventory_free,
        "belt_free": obs.belt_free,
        "merc_mana": None,
        "merc_mana_supported": False,
        "evidence": {
            name: {"score": item.score, "point": item.point} for name, item in obs.evidence.items()
        },
    }


def parser():
    p = argparse.ArgumentParser(
        description="国服线上 KP 视觉脚本；默认只读，实控必须完成校准并按 F11"
    )
    p.add_argument("--config", type=Path, default=Path("config.local.toml"))
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="创建未校准的本地配置；不覆盖已有文件")
    check = commands.add_parser("check", help="校验配置/素材，不操作游戏")
    check.add_argument("--seal", action="store_true", help="用户确认校准后封存；缺素材时拒绝")
    capture = commands.add_parser("capture", help="只截 D2R 客户区，不发键鼠")
    capture.add_argument("output", type=Path)
    capture.add_argument("--delay", type=float, default=3)
    capture.add_argument("--force", action="store_true")
    template = commands.add_parser("template", help="从已有客户区截图裁剪并登记模板")
    template.add_argument("name")
    template.add_argument("--image", type=Path, required=True)
    template.add_argument("--rect", type=csv_ints, required=True)
    template.add_argument("--search", type=csv_ints, required=True)
    template.add_argument("--threshold", type=float, default=0.95)
    template.add_argument("--force", action="store_true")
    meter = commands.add_parser("meter", help="登记角色 HP/MP 或佣兵 HP 的颜色标定")
    meter.add_argument("name", choices=["health", "mana", "merc_health"])
    meter.add_argument("--rect", type=csv_ints, required=True)
    for field in ["fill-min", "fill-max", "empty-min", "empty-max"]:
        meter.add_argument("--" + field, type=csv_ints, required=True)
    meter.add_argument("--color-space", choices=["bgr", "hsv"], default="bgr")
    meter.add_argument("--min-coverage", type=float, default=0.8)
    meter.add_argument("--empty-fraction", type=float, default=0)
    meter.add_argument("--full-fraction", type=float, default=1)
    route = commands.add_parser("route", help="登记路线 JSON；不执行路线")
    route.add_argument("name", choices=sorted(CALIBRATION_ROUTES))
    route.add_argument("file", type=Path)
    observe = commands.add_parser("observe", help="限时只读观察，不发送任何键鼠")
    observe.add_argument("--seconds", type=float, default=10)
    replay = commands.add_parser("replay", help="离线逐帧识别/药水决策分析，不操作桌面")
    replay.add_argument("directory", type=Path)
    run = commands.add_parser("run", help="默认仅输出就绪检查；--live 后仍须按 F11")
    run.add_argument("--live", action="store_true")
    run.add_argument("--games", type=int)
    return p


def initialize(config_path):
    config_path = config_path.resolve()
    profile_path = config_path.parent / "profiles/local/cn-720p.json"
    if config_path.exists() or profile_path.exists():
        raise ValueError("local config/profile already exists; refusing to overwrite")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        files("d2rbot").joinpath("defaults.toml").read_text(encoding="utf-8-sig"), encoding="utf-8"
    )
    profile_path.write_text(
        files("d2rbot").joinpath("profile.example.json").read_text(encoding="utf-8-sig"),
        encoding="utf-8",
    )
    output(
        {
            "mode": "initialized_uncalibrated",
            "config": str(config_path),
            "profile": str(profile_path),
        }
    )
    return 0


def capture_only(args):
    if args.output.exists() and not args.force:
        raise ValueError("screenshot exists; pass --force to replace it")
    if not 0 <= args.delay <= 60:
        raise ValueError("capture delay must be within 0..60 seconds")
    from .windows import WindowsPort

    port = WindowsPort(None)
    try:
        print(f"{args.delay:g} 秒后只截游戏客户区；请切换到 D2R。", file=sys.stderr)
        time.sleep(args.delay)
        image, _, _ = port.raw_capture()
        write_image(args.output, image)
    finally:
        port.close()
    output({"mode": "capture_only", "output": str(args.output)})
    return 0


def analyze_replay(args, cfg, profile):
    images = sorted(args.directory.glob("*.png"))
    if not images:
        raise ValueError("replay directory must contain PNG client screenshots")
    from .model import WindowInfo

    vision, policy = Vision(profile), Protection(cfg)
    # No native adapter is imported. Times are synthetic and explicitly labeled.
    window = WindowInfo(1, 1, "D2R.exe", True, False, (0, 0, 1280, 720))
    for i, path in enumerate(images):
        stamp = i * cfg.timing.poll_seconds
        obs = vision.inspect(read_image(path), stamp, window)
        report = {
            "mode": "offline_analysis",
            "file": path.name,
            "timestamp_source": "synthetic_fixed_interval",
            **observation_json(obs),
        }
        try:
            report["would_do"] = [a.public() for a in policy.decide(obs, stamp)]
        except BotError as error:
            report["would_stop"] = str(error)
        output(report)
    return 0


def observe_only(args, cfg, profile):
    if not 0 < args.seconds <= 300:
        raise ValueError("observe seconds must be within 0..300")
    from .windows import WindowsPort

    port = WindowsPort(Vision(profile), cfg.game.process_name)
    try:
        end = time.monotonic() + args.seconds
        while time.monotonic() < end:
            if port.poll_signal() == "stop":
                break
            obs = port.capture()
            output({"mode": "read_only_observe", **observation_json(obs)})
            time.sleep(max(cfg.timing.poll_seconds, 0.2))
    finally:
        port.close()
    return 0


def run_command(args, cfg, profile):
    issues = profile.live_issues(cfg)
    if not issues:
        Vision(profile)
    if not args.live or issues:
        output(
            {
                "mode": "live_refused" if args.live else "dry_run",
                "ready": not issues,
                "issues": issues,
                "input_sent": False,
            }
        )
        return 2 if issues else 0
    cfg.password()  # Validate before opening any input-capable adapter; never print it.
    if args.games is not None and not 1 <= args.games <= cfg.game.max_games:
        raise ValueError("--games exceeds configured budget")
    from .windows import WindowsPort

    cfg.paths.logs.mkdir(parents=True, exist_ok=True)
    log_path = cfg.paths.logs / f"run-{datetime.now():%Y%m%d-%H%M%S-%f}.jsonl"
    port = WindowsPort(Vision(profile), cfg.game.process_name)
    try:
        print(
            "实控待命：请确保线上大厅、正确角色/难度、主手、腰带和窗口设置；切到游戏按 F11 开始，F12 停止。纯视觉不保证账号安全。",
            file=sys.stderr,
        )
        port.wait_for_arm()
        with log_path.open("w", encoding="utf-8") as log:

            def sink(event):
                log.write(
                    json.dumps({"time": datetime.now(UTC).isoformat(), **event}, ensure_ascii=False)
                    + "\n"
                )
                log.flush()

            ctl = Control(cfg, profile, port, Clock(), live=True, event_sink=sink)
            results = Runner(ctl, StateStore(cfg.paths.state)).run(args.games)
        output(
            {
                "mode": "live",
                "results": [asdict(r) for r in results],
                "confirmed_kills": sum(r.kill_confirmed for r in results),
                "pending_merc_revive": StateStore(cfg.paths.state).load().pending_merc_revive,
                "log": str(log_path),
            }
        )
        return (
            0
            if results
            and all(
                r.status in {"kill_confirmed", "merc_dead"} and r.exit_confirmed for r in results
            )
            else 2
        )
    finally:
        port.close()


def main(argv=None):
    # Windows redirected streams otherwise inherit a legacy code page and corrupt Chinese.
    for stream in [sys.stdout, sys.stderr]:
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            except (ValueError, OSError):
                pass
    args = parser().parse_args(argv)
    try:
        if args.command == "init":
            return initialize(args.config)
        if args.command == "capture":
            return capture_only(args)
        cfg = load_config(args.config)
        if args.command == "template":
            add_template(
                cfg.paths.profile,
                args.image,
                args.name,
                args.rect,
                args.search,
                threshold=args.threshold,
                force=args.force,
            )
            output({"saved_template": args.name, "calibrated": False})
            return 0
        if args.command == "meter":
            add_meter(
                cfg.paths.profile,
                args.name,
                {
                    "roi": list(args.rect),
                    "fill_bgr_min": list(args.fill_min),
                    "fill_bgr_max": list(args.fill_max),
                    "empty_bgr_min": list(args.empty_min),
                    "empty_bgr_max": list(args.empty_max),
                    "color_space": args.color_space,
                    "min_coverage": args.min_coverage,
                    "empty_fraction": args.empty_fraction,
                    "full_fraction": args.full_fraction,
                },
            )
            output({"saved_meter": args.name, "calibrated": False})
            return 0
        if args.command == "route":
            try:
                steps = json.loads(args.file.read_text(encoding="utf-8-sig"))
            except json.JSONDecodeError:
                raise ValueError("invalid route JSON") from None
            add_route(cfg.paths.profile, args.name, steps)
            output({"saved_route": args.name, "calibrated": False})
            return 0
        profile = load_profile(cfg.paths.profile)
        if args.command == "check":
            if args.seal:
                profile = seal_profile(cfg.paths.profile, cfg)
            issues = profile.live_issues(cfg)
            if not issues:
                Vision(profile)
            output(
                {
                    "ready": not issues,
                    "issues": issues,
                    "merc_mana_supported": False,
                    "input_sent": False,
                }
            )
            return 2 if issues else 0
        if args.command == "replay":
            return analyze_replay(args, cfg, profile)
        if args.command == "observe":
            return observe_only(args, cfg, profile)
        if args.command == "run":
            return run_command(args, cfg, profile)
        return 2
    except (ValueError, OSError, BotError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已中断；本程序持有的输入会在清理阶段释放。", file=sys.stderr)
        return 130
