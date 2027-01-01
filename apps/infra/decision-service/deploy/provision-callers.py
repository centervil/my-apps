#!/usr/bin/env python3
"""Provision, rotate, and revoke decision-service callers and tokens.

Token plaintext is written ONLY to <tokens_dir>/<caller>.token (mode 0600).
callers.json stores SHA-256 hashes only and is updated atomically so the running
service detects changes via mtime without restart.
Nothing sensitive (tokens or hashes) is ever printed to stdout/stderr.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "decision-service"
DEFAULT_CALLERS_FILE = DEFAULT_CONFIG_DIR / "callers.json"
DEFAULT_TOKENS_DIR = DEFAULT_CONFIG_DIR / "tokens"

SUPPORTED_PROFILES = ("voice_action", "news_axes")

DEFAULT_CALLERS: dict[str, tuple[list[str], int]] = {
    "unified-pwa": (["voice_action"], 60),
    "candidate-f-shadow": (["news_axes"], 10),
}


def _sha256_hex(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _atomic_write_text(path: Path, content: str, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def load_callers(callers_file: Path) -> dict[str, Any]:
    if not callers_file.exists():
        return {"callers": {}}
    data = json.loads(callers_file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("callers"), dict):
        raise ValueError(f"invalid callers file format: {callers_file}")
    return data


def save_callers(callers_file: Path, data: dict[str, Any]) -> None:
    callers_file.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    # Keep callers.json readable by container non-root uid 10001 under :ro bind mount,
    # while parent config dir remains 0700 and contains only SHA-256 hashes.
    _atomic_write_text(callers_file, payload, 0o644)


def _write_token_file(tokens_dir: Path, name: str, token: str) -> Path:
    tokens_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(tokens_dir, 0o700)
    token_path = tokens_dir / f"{name}.token"
    _atomic_write_text(token_path, token + "\n", 0o600)
    return token_path


def _validate_name(name: str) -> None:
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"invalid caller name: {name!r}")


def _validate_profiles(profiles: list[str]) -> list[str]:
    if not profiles:
        raise ValueError("profiles must not be empty")
    for profile in profiles:
        if profile not in SUPPORTED_PROFILES:
            raise ValueError(f"unsupported profile: {profile}")
    return list(dict.fromkeys(profiles))


def ensure_caller(
    callers_file: Path,
    tokens_dir: Path,
    name: str,
    profiles: list[str],
    rate_per_minute: int,
) -> str:
    _validate_name(name)
    valid_profiles = _validate_profiles(profiles)
    if rate_per_minute <= 0:
        raise ValueError("rate_per_minute must be positive")

    data = load_callers(callers_file)
    callers: dict[str, Any] = data["callers"]
    token_path = tokens_dir / f"{name}.token"

    if name in callers and token_path.exists():
        os.chmod(tokens_dir, 0o700)
        os.chmod(token_path, 0o600)
        return "kept"

    token = secrets.token_urlsafe(32)
    _write_token_file(tokens_dir, name, token)
    callers[name] = {
        "token_sha256": _sha256_hex(token),
        "profiles": valid_profiles,
        "rate_per_minute": rate_per_minute,
    }
    save_callers(callers_file, data)
    return "created"


def rotate_caller(
    callers_file: Path,
    tokens_dir: Path,
    name: str,
    profiles: list[str] | None = None,
    rate_per_minute: int | None = None,
) -> str:
    _validate_name(name)
    data = load_callers(callers_file)
    callers: dict[str, Any] = data["callers"]
    existing = callers.get(name)

    if existing is None:
        if profiles is None:
            raise KeyError(f"caller not found: {name}")
        target_profiles = _validate_profiles(profiles)
        target_rate = rate_per_minute if rate_per_minute is not None else 60
    else:
        target_profiles = (
            _validate_profiles(profiles)
            if profiles is not None
            else list(existing["profiles"])
        )
        target_rate = (
            rate_per_minute
            if rate_per_minute is not None
            else int(existing.get("rate_per_minute", 60))
        )

    if target_rate <= 0:
        raise ValueError("rate_per_minute must be positive")

    token = secrets.token_urlsafe(32)
    _write_token_file(tokens_dir, name, token)
    callers[name] = {
        "token_sha256": _sha256_hex(token),
        "profiles": target_profiles,
        "rate_per_minute": target_rate,
    }
    save_callers(callers_file, data)
    return "rotated"


def revoke_caller(callers_file: Path, tokens_dir: Path, name: str) -> str:
    _validate_name(name)
    data = load_callers(callers_file)
    callers: dict[str, Any] = data["callers"]
    existed = name in callers
    callers.pop(name, None)
    if existed:
        save_callers(callers_file, data)
    token_path = tokens_dir / f"{name}.token"
    if token_path.exists():
        token_path.unlink()
    return "revoked" if existed else "not_found"


def ensure_defaults(callers_file: Path, tokens_dir: Path) -> dict[str, str]:
    results: dict[str, str] = {}
    for name, (profiles, rate) in DEFAULT_CALLERS.items():
        results[name] = ensure_caller(callers_file, tokens_dir, name, profiles, rate)
    return results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Provision, rotate, or revoke decision-service callers."
    )
    parser.add_argument(
        "--callers-file",
        type=Path,
        default=Path(os.environ.get("DECISION_CALLERS_FILE") or DEFAULT_CALLERS_FILE),
    )
    parser.add_argument(
        "--tokens-dir",
        type=Path,
        default=Path(os.environ.get("DECISION_TOKENS_DIR") or DEFAULT_TOKENS_DIR),
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ensure-defaults", action="store_true")
    group.add_argument("--ensure", metavar="NAME")
    group.add_argument("--rotate", metavar="NAME")
    group.add_argument("--revoke", metavar="NAME")
    group.add_argument("--list", action="store_true")

    parser.add_argument("--profiles", help="Comma-separated profiles (e.g. voice_action)")
    parser.add_argument("--rate", type=int, help="Requests per minute limit")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    profiles = (
        [p.strip() for p in args.profiles.split(",") if p.strip()]
        if args.profiles
        else None
    )

    if args.ensure_defaults:
        results = ensure_defaults(args.callers_file, args.tokens_dir)
        for name, status in results.items():
            print(f"{name}: {status}")
        return 0

    if args.ensure:
        if not profiles:
            parser.error("--ensure requires --profiles")
        rate = args.rate if args.rate is not None else 60
        status = ensure_caller(args.callers_file, args.tokens_dir, args.ensure, profiles, rate)
        print(f"{args.ensure}: {status}")
        return 0

    if args.rotate:
        try:
            status = rotate_caller(
                args.callers_file, args.tokens_dir, args.rotate, profiles, args.rate
            )
        except KeyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"{args.rotate}: {status}")
        return 0

    if args.revoke:
        status = revoke_caller(args.callers_file, args.tokens_dir, args.revoke)
        print(f"{args.revoke}: {status}")
        return 0

    if args.list:
        data = load_callers(args.callers_file)
        for name, entry in sorted(data["callers"].items()):
            p = ",".join(entry.get("profiles", []))
            r = entry.get("rate_per_minute", 60)
            print(f"{name}: profiles=[{p}] rate_per_minute={r}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
