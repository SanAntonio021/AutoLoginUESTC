#!/usr/bin/env python3
"""Command-line interface for AutoLoginUESTC."""

from __future__ import annotations

import argparse
import getpass
from pathlib import Path
import sys

from autologinuestc_startup import (
    GlobalMutex,
    StateStore,
    StartupError,
    absolute_path,
    acl_status,
    cleanup_data,
    create_acceptance_report,
    default_data_root,
    installed_cli_path,
    install_monitor_task,
    is_system_account,
    public_task_status,
    remove_monitor_task,
    run_self_test_worker,
    run_system_self_test,
    task_status,
    validate_protected_paths,
)
from uestc_autologin import (
    APP_VERSION,
    AppConfig,
    AppError,
    ConfigError,
    CredentialError,
    CredentialStore,
    PortalError,
    SrunClient,
    configure_logging,
    mask_username,
    print_json,
    run_doctor,
    run_monitor,
    run_once,
    run_recovery_test,
    run_setup,
    sanitize_status,
)


def source_root() -> Path:
    return Path(__file__).resolve().parent


def default_config_path() -> Path:
    if getattr(sys, "frozen", False):
        return default_data_root() / "config.json"
    return source_root() / "config.json"


def build_parser(default_config: Path | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default=str(default_config or default_config_path()),
        help="Config JSON path",
    )
    parser.add_argument("--version", action="version", version=APP_VERSION)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("discover", help="Discover same-origin portal settings")
    subparsers.add_parser("status", help="Read sanitized portal status; no login")
    subparsers.add_parser("doctor", help="Read-only compatibility checks")

    setup = subparsers.add_parser(
        "setup", help="Detect account and store DPAPI credentials; no login"
    )
    setup.add_argument("--scope", choices=("user", "machine"), default="user")
    subparsers.add_parser("once", help="Login only when portal reports offline")

    monitor = subparsers.add_parser("monitor", help="Run continuous online monitor")
    monitor.add_argument("--verbose", action="store_true")
    monitor.add_argument("--system", action="store_true", help=argparse.SUPPRESS)

    recovery_test = subparsers.add_parser(
        "test-recovery",
        help="Run a bounded, user-confirmed re-login test; never logs out",
    )
    recovery_test.add_argument("--timeout", type=int, default=180)
    recovery_test.add_argument("--poll-seconds", type=int, default=10)

    credentials = subparsers.add_parser("credentials", help="Manage DPAPI credentials")
    credential_commands = credentials.add_subparsers(
        dest="credential_command", required=True
    )
    set_credentials = credential_commands.add_parser(
        "set", help="Prompt and encrypt credentials"
    )
    set_credentials.add_argument("--scope", choices=("user", "machine"), default="user")
    credential_commands.add_parser("check", help="Show presence and DPAPI scope")
    delete_credentials = credential_commands.add_parser(
        "delete", help="Delete encrypted credentials"
    )
    delete_credentials.add_argument("--yes", action="store_true")

    wifi = subparsers.add_parser("wifi-add-current", help="Allow the connected Wi-Fi for the saved account")
    wifi.add_argument("--current", required=True, help="Expected connected Windows profile name")
    wifi.add_argument("--existing", required=True, help="Original authorized Wi-Fi name")

    backups = subparsers.add_parser("wifi-enable-backups", help="Enable two existing authorized profiles")
    backups.add_argument("--preferred", required=True)
    backups.add_argument("--fallback", required=True)

    startup = subparsers.add_parser("startup", help="Manage protected startup task")
    startup_commands = startup.add_subparsers(dest="startup_command", required=True)
    startup_commands.add_parser("install", help="Install the SYSTEM monitor task")
    startup_commands.add_parser("status", help="Inspect task configuration")
    self_test = startup_commands.add_parser(
        "self-test", help="Run status and challenge checks as SYSTEM"
    )
    self_test.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    self_test.add_argument("--state", help=argparse.SUPPRESS)
    self_test.add_argument("--output", help=argparse.SUPPRESS)
    uninstall = startup_commands.add_parser(
        "uninstall", help="Remove task and local protected data"
    )
    uninstall.add_argument("--yes", action="store_true")
    uninstall.add_argument("--keep-credentials", action="store_true")
    uninstall.add_argument("--task-only", action="store_true", help=argparse.SUPPRESS)

    report = subparsers.add_parser(
        "acceptance-report", help="Export a sanitized acceptance ZIP"
    )
    report.add_argument("--output", required=True, help="Output directory")
    return parser


def _load_config(config_path: Path, command: str) -> AppConfig:
    if config_path.exists():
        return AppConfig.load(config_path)
    if command == "discover":
        template = source_root() / "config.json"
        if template.exists():
            return AppConfig.load(template)
    raise ConfigError(f"Config file not found: {config_path}")


def _run_startup(args: argparse.Namespace, config_path: Path) -> int:
    executable = installed_cli_path()
    if args.startup_command == "status":
        result = public_task_status(task_status(), executable, config_path)
        result["acl"] = acl_status(config_path.parent)
        result["side_effects"] = "none; read-only"
        print_json(result)
        return 0 if result["valid"] else 3
    if args.startup_command == "install":
        result = install_monitor_task(executable, config_path)
        print_json(public_task_status(result, executable, config_path))
        return 0 if result["valid"] else 3
    if args.startup_command == "self-test":
        state_path = Path(args.state).resolve() if args.state else config_path.parent / "state.json"
        output_path = Path(args.output).resolve() if args.output else None
        if args.worker:
            code, result = run_self_test_worker(
                config_path, state_path, output_path, require_system=True
            )
        else:
            code, result = run_system_self_test(executable, config_path)
        print_json(result)
        return code
    if args.startup_command == "uninstall":
        if not args.yes:
            answer = input(
                "Remove the startup task and local data? Type DELETE to continue: "
            ).strip()
            if answer != "DELETE":
                raise StartupError("Uninstall cancelled")
        remove_monitor_task()
        if not args.task_only:
            cleanup_data(config_path.parent, args.keep_credentials)
        print_json(
            {
                "ok": True,
                "task_removed": True,
                "data_removed": not args.task_only and not args.keep_credentials,
                "credentials_preserved": bool(args.keep_credentials),
            }
        )
        return 0
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config_path = absolute_path(Path(args.config).expanduser())

        if args.command == "acceptance-report":
            archive = create_acceptance_report(Path(args.output).expanduser(), config_path)
            print_json({"ok": True, "report": str(archive.resolve())})
            return 0
        if args.command == "startup":
            return _run_startup(args, config_path)

        if args.command == "wifi-enable-backups":
            from autologinuestc_dual import enable_backups
            enable_backups(config_path, args.preferred, args.fallback)
            print_json({"ok": True, "automatic": True})
            return 0
        if args.command == "wifi-add-current":
            from autologinuestc_dual import add_current_wifi
            names = add_current_wifi(config_path, args.current, args.existing)
            print_json({"ok": True, "network_count": len(names)})
            return 0

        config = _load_config(config_path, args.command)
        store = CredentialStore(config_path.parent / config.credential_file)
        client = SrunClient(config)

        if args.command == "discover":
            print_json(client.discover().public_result())
            return 0
        if args.command == "status":
            result = sanitize_status(client.status(), config.gateway)
            result["action"] = "none; read-only"
            print_json(result)
            return 0
        if args.command == "doctor":
            return run_doctor(client, store)
        if args.command == "setup":
            if getattr(sys, "frozen", False):
                raise CredentialError(
                    "Packaged credentials must be entered in the elevated GUI"
                )
            return run_setup(client, store, args.scope)
        if args.command == "once":
            return run_once(client, store)
        if args.command == "monitor":
            logger = configure_logging(config_path.parent, args.verbose)
            if args.system:
                if not is_system_account():
                    raise StartupError("SYSTEM monitor flag requires the SYSTEM account")
                validate_protected_paths(installed_cli_path(), config_path)
                if store.inspect() != {"configured": True, "scope": "machine"}:
                    raise CredentialError("Machine-scope credentials are required")
            state_store = StateStore(config_path.parent / "state.json")
            with GlobalMutex():
                if args.system:
                    from autologinuestc_dual import run_system_monitor
                    return run_system_monitor(config, store, logger)
                try:
                    client.discover()
                except PortalError:
                    logger.warning("Portal discovery unavailable; using protected config")
                return run_monitor(
                    client,
                    store,
                    logger,
                    state_callback=state_store.update,
                )
        if args.command == "test-recovery":
            logger = configure_logging(config_path.parent, verbose=True)
            return run_recovery_test(
                client,
                store,
                logger,
                timeout_seconds=args.timeout,
                poll_seconds=args.poll_seconds,
            )
        if args.command == "credentials":
            if args.credential_command == "check":
                print_json(store.inspect())
                return 0
            if args.credential_command == "set":
                if getattr(sys, "frozen", False):
                    raise CredentialError(
                        "Packaged credentials must be entered in the elevated GUI"
                    )
                username = input("UESTC username: ").strip()
                password = getpass.getpass("UESTC password: ")
                confirmation = getpass.getpass("Confirm password: ")
                if password != confirmation:
                    raise CredentialError("Password confirmation does not match")
                full_username = client.normalize_username(username)
                store.save(full_username, password, args.scope)
                print_json(
                    {
                        "configured": True,
                        "scope": args.scope,
                        "account": mask_username(full_username),
                    }
                )
                return 0
            if args.credential_command == "delete":
                if not args.yes:
                    raise CredentialError(
                        "Use --yes to delete the encrypted credential file"
                    )
                store.delete()
                print_json({"configured": False})
                return 0
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 130
    except AppError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
