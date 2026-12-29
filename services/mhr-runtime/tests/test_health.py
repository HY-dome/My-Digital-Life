"""Readiness and startup-diagnostic contract tests for the MHR runtime."""
import asyncio
import os
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

# Health-route contract tests do not execute inference. Keep this lightweight
# job independent from the heavyweight PyTorch runtime dependency.
try:
    import torch  # noqa: F401
except ModuleNotFoundError:
    with patch.dict(sys.modules, {"torch": ModuleType("torch")}):
        from app import create_app
else:
    from app import create_app


def _health_route(application):
    return next(route for route in application.routes
                if getattr(route, "path", None) == "/health")


class MHRRuntimeHealthTests(unittest.TestCase):
    def _read_health(self, application):
        route = _health_route(application)

        async def invoke():
            async with application.router.lifespan_context(application):
                return route.endpoint()

        return asyncio.run(invoke())

    def test_missing_assets_are_reported_with_actionable_code_and_redacted_path(self):
        def missing_assets(_model_dir, _max_vertices):
            raise FileNotFoundError(
                "Missing or empty required MHR runtime assets: rig.npz, lod1.npz in /tmp/private-mhr-assets"
            )

        with patch.dict(os.environ, {"MHR_MODEL_DIR": "/tmp/private-mhr-assets"}):
            health = self._read_health(create_app(model_loader=missing_assets))

        self.assertEqual(health["status"], "unavailable")
        self.assertFalse(health["ready"])
        self.assertEqual(health["error"]["code"], "missing_or_empty_assets")
        self.assertIn("rig.npz", health["error"]["message"])
        self.assertNotIn("/tmp/private-mhr-assets", health["error"]["message"])
        self.assertIn("$MHR_MODEL_DIR", health["error"]["message"])

    def test_missing_runtime_dependency_has_distinct_error_code(self):
        def missing_dependency(_model_dir, _max_vertices):
            raise ModuleNotFoundError("No module named 'pymomentum'")

        health = self._read_health(create_app(model_loader=missing_dependency))

        self.assertEqual(health["status"], "unavailable")
        self.assertFalse(health["ready"])
        self.assertEqual(health["error"]["code"], "missing_runtime_dependency")

    def test_ready_health_includes_explicit_readiness_and_model_dimensions(self):
        engine = SimpleNamespace(
            joint_names=[f"joint_{index}" for index in range(127)],
            vertex_count=18439,
            faces=SimpleNamespace(shape=(36874, 3)),
        )
        health = self._read_health(create_app(model_loader=lambda _path, _limit: engine))

        self.assertEqual(health["status"], "ready")
        self.assertTrue(health["ready"])
        self.assertEqual(health["joint_count"], 127)
        self.assertEqual(health["vertex_count"], 18439)
        self.assertEqual(health["triangle_count"], 36874)
        self.assertNotIn("error", health)


if __name__ == "__main__":
    unittest.main()
