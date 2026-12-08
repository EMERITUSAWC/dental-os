import importlib
import os
import sys
import unittest
from unittest import mock


class WsgiSecretKeyTests(unittest.TestCase):
    def _load(self, env):
        sys.modules.pop("wsgi", None)
        with mock.patch.dict(os.environ, env, clear=False):
            for k in ("SECRET_KEY", "DENTAL_OS_ALLOW_DEV_KEY"):
                if k not in env:
                    os.environ.pop(k, None)
            return importlib.import_module("wsgi")

    def test_refuses_without_secret_key(self):
        with self.assertRaises(RuntimeError):
            self._load({"DATABASE_PATH": ":memory:"})

    def test_starts_with_secret_key(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            m = self._load({"SECRET_KEY": "x" * 40, "DATABASE_PATH": os.path.join(d, "t.sqlite")})
            self.assertTrue(hasattr(m, "app"))

    def test_dev_override(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            m = self._load({"DENTAL_OS_ALLOW_DEV_KEY": "1", "DATABASE_PATH": os.path.join(d, "t.sqlite")})
            self.assertTrue(hasattr(m, "app"))


if __name__ == "__main__":
    unittest.main()
