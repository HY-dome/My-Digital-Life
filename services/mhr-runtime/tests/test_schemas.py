import math
import unittest

from pydantic import ValidationError

from app.schemas import DeformRequest


def valid_payload():
    return {
        "identity_coeffs": [0.0] * 45,
        "model_parameters": [0.0] * 204,
        "face_expr_coeffs": [0.0] * 72,
    }


class DeformRequestTests(unittest.TestCase):
    def test_accepts_exact_dimensions(self):
        request = DeformRequest.model_validate(valid_payload())
        self.assertEqual(len(request.identity_coeffs), 45)
        self.assertEqual(len(request.model_parameters), 204)
        self.assertEqual(len(request.face_expr_coeffs), 72)

    def test_rejects_short_identity_vector(self):
        payload = valid_payload()
        payload["identity_coeffs"] = [0.0] * 44
        with self.assertRaises(ValidationError):
            DeformRequest.model_validate(payload)

    def test_rejects_long_pose_vector(self):
        payload = valid_payload()
        payload["model_parameters"] = [0.0] * 205
        with self.assertRaises(ValidationError):
            DeformRequest.model_validate(payload)

    def test_rejects_short_expression_vector(self):
        payload = valid_payload()
        payload["face_expr_coeffs"] = [0.0] * 71
        with self.assertRaises(ValidationError):
            DeformRequest.model_validate(payload)

    def test_rejects_non_finite_values(self):
        for invalid in (math.nan, math.inf, -math.inf):
            payload = valid_payload()
            payload["identity_coeffs"][0] = invalid
            with self.subTest(value=invalid):
                with self.assertRaises(ValidationError):
                    DeformRequest.model_validate(payload)


if __name__ == "__main__":
    unittest.main()
