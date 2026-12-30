"""Build stamp uses env or git and never requires the browser to call git."""

import os
import unittest
from unittest.mock import patch

from app.core import build_info
from app.version import __version__


class TestBuildInfo(unittest.TestCase):
    def test_env_commit_is_shortened(self):
        with patch.dict(os.environ, {"GIT_COMMIT": "abcdef1234567890"}, clear=False):
            self.assertEqual(build_info._commit_from_env(), "abcdef1")

    def test_resolve_falls_back_to_unknown(self):
        with patch.object(build_info, "_commit_from_env", return_value=""), \
             patch.object(build_info, "_commit_from_git", return_value=""), \
             patch.object(build_info, "_commit_from_space_api", return_value=""):
            self.assertEqual(build_info.resolve_commit(), "unknown")

    def test_label_includes_version_commit_and_utc_time(self):
        with patch.object(build_info, "resolve_commit", return_value="abc1234"), \
             patch.object(build_info, "_built_at", return_value="2026-12-30 14:05 UTC"), \
             patch.object(build_info, "_version_paths", return_value=[]):
            payload = build_info.refresh_build_info()
        self.assertEqual(payload["version"], __version__)
        self.assertEqual(
            payload["label"],
            f"v{__version__} · abc1234 · built 2026-12-30 14:05 UTC",
        )
