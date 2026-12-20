"""Unit tests for Cloud Production Security, Rate Limiting & PWA Assets (Student 2 & 5)."""
import json
import unittest
from pathlib import Path

from backend.config import normalize_database_url
from backend.rate_limit import SlidingWindowRateLimiter, extract_client_ip

ROOT = Path(__file__).resolve().parent.parent


class TestProductionReadiness(unittest.TestCase):
    def test_postgres_url_normalization(self):
        self.assertEqual(
            normalize_database_url("postgres://user:pass@host:5432/db"),
            "postgresql://user:pass@host:5432/db",
        )
        self.assertEqual(
            normalize_database_url("postgresql://user:pass@host:5432/db"),
            "postgresql://user:pass@host:5432/db",
        )
        self.assertEqual(
            normalize_database_url("sqlite:///./optipay.db"),
            "sqlite:///./optipay.db",
        )

    def test_sliding_window_rate_limiter(self):
        rl = SlidingWindowRateLimiter()
        for _ in range(3):
            ok, retry = rl.check("test:1.2.3.4", max_requests=3, window_seconds=60)
            self.assertTrue(ok)
            self.assertEqual(retry, 0)
        ok, retry = rl.check("test:1.2.3.4", max_requests=3, window_seconds=60)
        self.assertFalse(ok)
        self.assertGreaterEqual(retry, 1)

        # Different IP stays unaffected
        ok_other, _ = rl.check("test:5.6.7.8", max_requests=3, window_seconds=60)
        self.assertTrue(ok_other)

    def test_extract_client_ip_behind_proxy(self):
        ip = extract_client_ip({"x-forwarded-for": "203.0.113.5, 10.0.0.1"}, "127.0.0.1")
        self.assertEqual(ip, "203.0.113.5")
        self.assertEqual(extract_client_ip({}, "192.168.1.10"), "192.168.1.10")

    def test_pwa_assets_present_and_valid(self):
        static_dir = ROOT / "frontend" / "static_app"
        manifest_path = static_dir / "manifest.webmanifest"
        sw_path = static_dir / "sw.js"
        self.assertTrue(manifest_path.exists())
        self.assertTrue(sw_path.exists())

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["dir"], "rtl")
        self.assertEqual(manifest["lang"], "he")
        for icon in manifest["icons"]:
            rel = icon["src"].lstrip("/")
            self.assertTrue((static_dir / rel).exists(), f"Missing icon: {rel}")

    def test_cloud_deploy_configs_exist(self):
        for fname in ("render.yaml", "fly.toml", "railway.json", "Procfile", "DEPLOY.md"):
            self.assertTrue((ROOT / fname).exists(), f"Missing cloud config: {fname}")
        dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("${PORT:-8000}", dockerfile)


if __name__ == "__main__":
    unittest.main()
