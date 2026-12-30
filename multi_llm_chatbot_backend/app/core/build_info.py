"""Build stamp shown in the UI: app version, short commit, UTC time.

Resolved once at process start. The browser never calls git.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.version import __version__

logger = logging.getLogger(__name__)

_COMMIT_ENV = (
    "SPACE_REPOSITORY_COMMIT",
    "GIT_COMMIT",
    "COMMIT_SHA",
    "SOURCE_COMMIT",
)

_info: Optional[dict] = None


def _short(value: str) -> str:
    text = (value or "").strip()
    if len(text) >= 7 and all(ch in "0123456789abcdefABCDEF" for ch in text):
        return text[:7].lower()
    return text


def _commit_from_env() -> str:
    for name in _COMMIT_ENV:
        raw = (os.getenv(name) or "").strip()
        if raw:
            return _short(raw)
    return ""


def _git_roots() -> list[Path]:
    roots = [Path.cwd(), Path("/repo"), Path("/app")]
    here = Path(__file__).resolve()
    roots.extend(here.parents)
    seen = set()
    ordered = []
    for root in roots:
        key = str(root)
        if key not in seen:
            seen.add(key)
            ordered.append(root)
    return ordered


def _commit_from_git() -> str:
    for root in _git_roots():
        if not (root / ".git").exists():
            continue
        try:
            out = subprocess.check_output(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=str(root),
                stderr=subprocess.DEVNULL,
                timeout=5,
                text=True,
            )
        except (OSError, subprocess.SubprocessError):
            out = _commit_from_git_dir(root / ".git")
        short = _short(out)
        if short:
            return short
    return ""


def _commit_from_git_dir(git_dir: Path) -> str:
    """Read HEAD when the git executable is missing but .git is present."""
    try:
        if git_dir.is_file():
            text = git_dir.read_text(encoding="utf-8").strip()
            if text.startswith("gitdir:"):
                git_dir = (git_dir.parent / text.split(":", 1)[1].strip()).resolve()
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref:"):
            ref = head.split(":", 1)[1].strip()
            ref_path = git_dir / ref
            if ref_path.is_file():
                return ref_path.read_text(encoding="utf-8").strip()
            packed = git_dir / "packed-refs"
            if packed.is_file():
                for line in packed.read_text(encoding="utf-8").splitlines():
                    if line.startswith("#") or " " not in line:
                        continue
                    sha, name = line.split(" ", 1)
                    if name.strip() == ref:
                        return sha.strip()
            return ""
        return head
    except OSError:
        return ""


def _commit_from_space_api() -> str:
    """Hugging Face documents no commit env var, and the Space image has no .git.

    The public Space API returns the deployed revision. Used only when the
    process is running inside a Space and git could not supply a hash.
    """
    space_id = (os.getenv("HF_SPACE_ID") or os.getenv("SPACE_ID") or "").strip()
    if not space_id or "/" not in space_id:
        return ""
    url = f"https://huggingface.co/api/spaces/{space_id}?expand[]=sha"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return _short(str(payload.get("sha") or ""))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, ValueError) as exc:
        logger.warning("Could not read Space revision: %s", exc)
        return ""


def resolve_commit() -> str:
    return (
        _commit_from_env()
        or _commit_from_git()
        or _commit_from_space_api()
        or "unknown"
    )


def _built_at() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _version_paths() -> list[Path]:
    paths = []
    data_dir = (os.getenv("DATA_DIR") or "").strip()
    if data_dir:
        paths.append(Path(data_dir) / "version.json")
    paths.append(Path.cwd() / "version.json")
    return paths


def refresh_build_info() -> dict:
    """Compute the stamp, write version.json, and cache it for this process."""
    global _info
    commit = resolve_commit()
    built_at = _built_at()
    label = f"v{__version__} · {commit} · built {built_at}"
    payload = {
        "version": __version__,
        "commit": commit,
        "built_at": built_at,
        "label": label,
    }
    written = False
    for path in _version_paths():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            written = True
            break
        except OSError as exc:
            logger.warning("Could not write %s: %s", path, exc)
    if not written:
        logger.warning("Build stamp was not written to version.json")
    _info = payload
    logger.info("Build stamp: %s", label)
    return payload


def get_build_info() -> dict:
    if _info is None:
        return refresh_build_info()
    return dict(_info)
