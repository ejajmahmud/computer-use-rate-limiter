"""Unit tests for Computer Use Rate Limiter."""
import unittest
from computer_use_rate_limiter.core import (
    ActionRequest,
    ComputerUseGuard,
    RateLimitPolicy,
    WindowBounds,
)


class TestComputerUseGuard(unittest.TestCase):
    def setUp(self):
        self.guard = ComputerUseGuard(RateLimitPolicy(max_actions_per_sec=4, max_consecutive_same_point=3, cooldown_sec=1.5))
        self.guard.register_window(WindowBounds("app", 100, 100, 800, 600))

    def test_sliding_rate_limit_and_window_bounds(self):
        self.assertEqual(self.guard.evaluate(ActionRequest("click", 200, 200, window_id="app", timestamp=1.0)).code, "OK")
        self.assertEqual(self.guard.evaluate(ActionRequest("click", 240, 200, window_id="app", timestamp=1.1)).code, "OK")
        self.assertEqual(self.guard.evaluate(ActionRequest("click", 280, 200, window_id="app", timestamp=1.2)).code, "OK")
        self.assertEqual(self.guard.evaluate(ActionRequest("click", 320, 200, window_id="app", timestamp=1.3)).code, "OK")
        over = self.guard.evaluate(ActionRequest("click", 360, 200, window_id="app", timestamp=1.4))
        self.assertFalse(over.allowed)
        self.assertEqual(over.code, "RATE_LIMIT_EXCEEDED")

        oob = self.guard.evaluate(ActionRequest("click", 50, 50, window_id="app", timestamp=3.0))
        self.assertEqual(oob.code, "OUT_OF_BOUNDS")

    def test_click_loop_trips_cooldown_and_recovers(self):
        self.guard.evaluate(ActionRequest("click", 200, 200, window_id="app", timestamp=1.0))
        self.guard.evaluate(ActionRequest("click", 202, 201, window_id="app", timestamp=1.3))
        tripped = self.guard.evaluate(ActionRequest("click", 201, 199, window_id="app", timestamp=1.6))
        self.assertFalse(tripped.allowed)
        self.assertEqual(tripped.code, "CLICK_LOOP_DETECTED")

        during = self.guard.evaluate(ActionRequest("click", 500, 500, window_id="app", timestamp=2.0))
        self.assertEqual(during.code, "COOLDOWN_ACTIVE")

        after = self.guard.evaluate(ActionRequest("click", 500, 500, window_id="app", timestamp=3.5))
        self.assertTrue(after.allowed)

    def test_coordinate_thrashing_and_blocked_hotkeys(self):
        pts = [(200, 200), (500, 500), (201, 200)]
        for i, (x, y) in enumerate(pts):
            res = self.guard.evaluate(ActionRequest("click", x, y, window_id="app", timestamp=float(i)))
            self.assertTrue(res.allowed)
        thrash = self.guard.evaluate(ActionRequest("click", 501, 500, window_id="app", timestamp=3.0))
        self.assertFalse(thrash.allowed)
        self.assertEqual(thrash.code, "COORDINATE_THRASHING")

        hk = self.guard.evaluate(ActionRequest("hotkey", keys=("Control", "Alt", "Delete"), timestamp=10.0))
        self.assertFalse(hk.allowed)
        self.assertEqual(hk.code, "BLOCKED_HOTKEY")

    def test_error_paths(self):
        with self.assertRaises(ValueError):
            self.guard.evaluate(ActionRequest("click", -1, 100, window_id="app", timestamp=1.0))
        with self.assertRaises(ValueError):
            self.guard.evaluate(ActionRequest("hotkey", keys=(), timestamp=1.0))
        with self.assertRaises(ValueError):
            WindowBounds("", 0, 0, 100, 100)
