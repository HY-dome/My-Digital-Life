"""确保 API 应用不调用存在临时安全例外的 Pillow ImageMath 功能。"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1] / "app"


class PillowImageMathRestrictionTests(unittest.TestCase):
    def test_application_does_not_import_or_reference_imagemath(self) -> None:
        violations: list[str] = []
        for source_path in sorted(APP_ROOT.rglob("*.py")):
            tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "PIL.ImageMath":
                            violations.append(f"{source_path}: import PIL.ImageMath")
                elif isinstance(node, ast.ImportFrom):
                    if node.module == "PIL.ImageMath" or (
                        node.module == "PIL"
                        and any(alias.name == "ImageMath" for alias in node.names)
                    ):
                        violations.append(f"{source_path}: from {node.module} import ImageMath")
                elif isinstance(node, ast.Attribute):
                    if node.attr == "ImageMath" and isinstance(node.value, ast.Name) and node.value.id == "PIL":
                        violations.append(f"{source_path}: PIL.ImageMath")

        self.assertEqual(violations, [], "API must not use Pillow ImageMath while CVE-2026-137940 is excepted.")


if __name__ == "__main__":
    unittest.main()
