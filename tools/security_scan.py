#!/usr/bin/env python3
"""High-confidence release safety scan for tracked AutoLoginUESTC files."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_FILENAMES = {
    "campus.cred",
    "credentials.dpapi",
    "wifi.dpapi",
    "wifi.dpapi.tmp",
    "wifi-state.json",
    "autologin.log",
    "state.json",
}
TEXT_SUFFIXES = {
    ".cmd",
    ".iss",
    ".json",
    ".md",
    ".ps1",
    ".py",
    ".service",
    ".spec",
    ".txt",
    ".yml",
    ".yaml",
}
SECRET_PATTERNS = {
    "github_token": re.compile(r"\bgh(?:p|o|u|s|r)_[A-Za-z0-9]{30,}\b"),
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "local_user_path": re.compile(r"C:\\Users\\SanAn(?:\\|\b)", re.IGNORECASE),
}
LOGOUT_IMPLEMENTATION_PATTERNS = {
    "logout_function": re.compile(r"^\s*def\s+logout\s*\(", re.MULTILINE),
    "logout_endpoint": re.compile(r"/cgi-bin/(?:rad_user_dm|srun_portal_logout)", re.IGNORECASE),
    "logout_action": re.compile(
        r"['\"]action['\"]\s*:\s*['\"]logout['\"]", re.IGNORECASE
    ),
}


def tracked_files() -> list[Path]:
    commands = (
        ["git", "ls-files", "-z"],
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
    )
    relative_paths: set[str] = set()
    for command in commands:
        completed = subprocess.run(
            command,
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
        relative_paths.update(
            item.decode("utf-8") for item in completed.stdout.split(b"\0") if item
        )
    return [ROOT / item for item in sorted(relative_paths)]


def main() -> int:
    findings: list[dict[str, str]] = []
    files = tracked_files()
    for path in files:
        relative = path.relative_to(ROOT).as_posix()
        if path.name.casefold() in FORBIDDEN_FILENAMES:
            findings.append({"file": relative, "rule": "forbidden_runtime_file"})
        if path.suffix.lower() not in TEXT_SUFFIXES or not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for name, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                findings.append({"file": relative, "rule": name})
        if path.suffix.lower() == ".py":
            for name, pattern in LOGOUT_IMPLEMENTATION_PATTERNS.items():
                if pattern.search(text):
                    findings.append({"file": relative, "rule": name})

    image_files = [
        path.relative_to(ROOT).as_posix()
        for path in files
        if path.suffix.lower() in {".bmp", ".gif", ".ico", ".jpeg", ".jpg", ".png", ".svg", ".webp"}
    ]
    for relative in image_files:
        findings.append({"file": relative, "rule": "unexpected_logo_or_image"})

    result = {
        "ok": not findings,
        "tracked_files": len(files),
        "findings": findings,
        "checks": [
            "runtime files absent",
            "high-confidence secrets absent",
            "local user paths absent",
            "logout implementation absent",
            "logo and image assets absent",
        ],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
