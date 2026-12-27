import importlib.util
from pathlib import Path
import unittest


class MHRApplicationImportResolutionTests(unittest.TestCase):
    def test_app_resolves_to_the_root_fastapi_module(self):
        runtime_root = Path(__file__).resolve().parents[1]
        spec = importlib.util.find_spec("app")
        self.assertIsNotNone(spec)
        self.assertEqual(Path(spec.origin).resolve(), (runtime_root / "app.py").resolve())
        self.assertIsNone(spec.submodule_search_locations)


if __name__ == "__main__":
    unittest.main()
