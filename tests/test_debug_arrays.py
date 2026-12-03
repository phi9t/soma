import json
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from debug_arrays import inspect_array, MAX_SAMPLES


class ArrayInspectorTest(unittest.TestCase):
    def test_slice_uses_original_strides_and_axis_coordinates(self):
        array = np.arange(2 * 60 * 70).reshape(2, 60, 70)[:, ::-1, ::2]
        info = inspect_array(array, {"indices": [1]}, array + 3)
        preview = info["preview"]
        self.assertEqual(info["strides"], list(array.strides))
        np.testing.assert_array_equal(preview["values"], array[1][np.ix_(preview["y"], preview["x"])])
        self.assertEqual(info["comparison"]["maxAbs"], 3)
        self.assertEqual(info["stats"]["min"], array[1].min())
        self.assertEqual(info["comparison"]["rmse"], 3)

    def test_broadcast_huge_view_bounds_read_and_payload(self):
        view = np.broadcast_to(np.array(2.0), (200_000, 12_000))
        info = inspect_array(view, {})
        self.assertEqual(info["stats"]["sampled"], MAX_SAMPLES)
        self.assertEqual(info["stats"]["count"], 2_400_000_000)
        self.assertLess(len(json.dumps(info, allow_nan=False)), 22000)

    def test_empty_scalar_nan_and_unsupported(self):
        self.assertEqual(inspect_array(np.array(4), {})["preview"]["values"], 4)
        self.assertEqual(inspect_array(np.empty((0, 3)), {})["stats"]["sampled"], 0)
        self.assertIn("message", inspect_array(np.empty((0, 3, 3)), {}))
        self.assertFalse(inspect_array(np.array([object()]), {})["supported"])
        info = inspect_array(np.array([np.nan, np.inf, -np.inf, -2.]), {})
        self.assertEqual([info["stats"][k] for k in ["nan", "posinf", "neginf", "mean"]], [1, 1, 1, -2.])
        self.assertEqual(info["preview"]["values"], [None, None, None, -2.])
        json.dumps(info, allow_nan=False)

    def test_extreme_integer_error_and_complex_distance(self):
        large = np.array([2**63+1], dtype=np.uint64)
        info = inspect_array(large, {}, large - np.uint64(1))
        self.assertEqual(info["stats"]["max"], str(2**63+1))
        self.assertEqual(info["comparison"]["maxAbs"], 1)
        complex_info = inspect_array(np.array([1j, 3+4j]), {}, np.array([-1j, 3-4j]))
        self.assertTrue(complex_info["magnitude"])
        self.assertEqual(complex_info["stats"]["max"], 5.)
        self.assertEqual(complex_info["comparison"]["maxAbs"], 8.)
        edge = np.array([-np.finfo(float).max, np.finfo(float).max])
        json.dumps(inspect_array(edge, {}, -edge), allow_nan=False)

    def test_histogram_preserves_nearly_equal_finite_values(self):
        left = np.array([np.nextafter(1., 0.), 1.] * 100)
        histogram = inspect_array(left, {})["histogram"]
        self.assertEqual(histogram["counts"], [100, 100])
        self.assertEqual(histogram["centers"], left[:2].tolist())

    def test_rejects_invalid_indices_and_reference(self):
        with self.assertRaises(ValueError):
            inspect_array(np.zeros((2, 4, 4)), {"indices": [-1]})
        with self.assertRaises(ValueError):
            inspect_array(np.zeros(4), {}, np.zeros(5))
