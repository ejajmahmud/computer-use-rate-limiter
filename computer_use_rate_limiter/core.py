"""Safety guardrails for OS/desktop GUI agent actions."""
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Optional, Set, Tuple


DEFAULT_BLOCKED_HOTKEYS: Set[Tuple[str, ...]] = {
    ("alt", "f4"),
    ("alt", "ctrl", "delete"),
    ("cmd", "q"),
    ("ctrl", "alt", "del"),
    ("ctrl", "alt", "delete"),
    ("super", "l"),
    ("win", "r"),
}


def normalize_chord(keys: Tuple[str, ...]) -> Tuple[str, ...]:
    if not keys:
        raise ValueError("hotkey chord must contain at least one key")
    cleaned = [k.strip().lower() for k in keys if k.strip()]
    if not cleaned:
        raise ValueError("hotkey chord must contain non-empty keys")
    aliases = {"control": "ctrl", "command": "cmd", "meta": "super", "option": "alt"}
    mapped = [aliases.get(k, k) for k in cleaned]
    return tuple(sorted(set(mapped)))


@dataclass
class WindowBounds:
    window_id: str
    x: int
    y: int
    width: int
    height: int
    allow_input: bool = True

    def __post_init__(self) -> None:
        if not self.window_id or self.width <= 0 or self.height <= 0:
            raise ValueError("Invalid window bounds")

    def contains(self, px: int, py: int) -> bool:
        return self.x <= px < (self.x + self.width) and self.y <= py < (self.y + self.height)


@dataclass
class ActionRequest:
    action_type: str
    x: Optional[int] = None
    y: Optional[int] = None
    keys: Tuple[str, ...] = ()
    window_id: Optional[str] = None
    timestamp: float = 0.0

    def __post_init__(self) -> None:
        if not self.action_type:
            raise ValueError("action_type is required")
        if self.timestamp < 0:
            raise ValueError("timestamp must be non-negative")


@dataclass
class RateLimitPolicy:
    max_actions_per_sec: int = 5
    max_consecutive_same_point: int = 3
    same_point_radius_px: float = 8.0
    max_thrash_oscillations: int = 4
    cooldown_sec: float = 2.0
    require_window_bounds: bool = True
    blocked_hotkeys: Set[Tuple[str, ...]] = field(
        default_factory=lambda: {normalize_chord(c) for c in DEFAULT_BLOCKED_HOTKEYS}
    )

    def __post_init__(self) -> None:
        if self.max_actions_per_sec < 1:
            raise ValueError("max_actions_per_sec must be >= 1")
        if self.max_consecutive_same_point < 2:
            raise ValueError("max_consecutive_same_point must be >= 2")


@dataclass
class GuardDecision:
    allowed: bool
    code: str
    reason: str
    retry_after_sec: float = 0.0


class ComputerUseGuard:
    """Enforces rate limits, loop/thrash detection, hotkey blocks, and window fences."""

    def __init__(self, policy: Optional[RateLimitPolicy] = None) -> None:
        self.policy = policy or RateLimitPolicy()
        self._windows: Dict[str, WindowBounds] = {}
        self._timestamps: Deque[float] = deque()
        self._recent_points: Deque[Tuple[int, int]] = deque(maxlen=12)
        self._cooldown_until: float = 0.0

    def register_window(self, bounds: WindowBounds) -> None:
        self._windows[bounds.window_id] = bounds

    def _dist(self, p1: Tuple[int, int], p2: Tuple[int, int]) -> float:
        return math.hypot(p1[0] - p2[0], p1[1] - p2[1])

    def _detect_thrash(self) -> bool:
        pts = list(self._recent_points)
        n = self.policy.max_thrash_oscillations
        if len(pts) < n:
            return False
        tail = pts[-n:]
        a, b = tail[0], tail[1]
        if self._dist(a, b) <= self.policy.same_point_radius_px:
            return False
        for idx, p in enumerate(tail):
            expected = a if idx % 2 == 0 else b
            if self._dist(p, expected) > self.policy.same_point_radius_px:
                return False
        return True

    def evaluate(self, req: ActionRequest) -> GuardDecision:
        now = req.timestamp
        if now < self._cooldown_until:
            return GuardDecision(False, "COOLDOWN_ACTIVE", "Guard in cooldown after prior trip", round(self._cooldown_until - now, 3))

        if req.action_type == "hotkey":
            chord = normalize_chord(req.keys)
            if chord in self.policy.blocked_hotkeys:
                return GuardDecision(False, "BLOCKED_HOTKEY", f"Hotkey chord {'+'.join(chord)} is blocked")

        if req.x is not None and req.y is not None:
            if req.x < 0 or req.y < 0:
                raise ValueError("Coordinates must be non-negative")
            if self.policy.require_window_bounds:
                if not req.window_id or req.window_id not in self._windows:
                    return GuardDecision(False, "UNKNOWN_WINDOW", "Target window is not registered")
                win = self._windows[req.window_id]
                if not win.allow_input:
                    return GuardDecision(False, "WINDOW_LOCKED", f"Input locked on window {win.window_id}")
                if not win.contains(req.x, req.y):
                    return GuardDecision(False, "OUT_OF_BOUNDS", f"({req.x}, {req.y}) outside window {win.window_id}")

        while self._timestamps and (now - self._timestamps[0]) >= 1.0:
            self._timestamps.popleft()
        if len(self._timestamps) >= self.policy.max_actions_per_sec:
            retry = max(0.01, 1.0 - (now - self._timestamps[0]))
            return GuardDecision(False, "RATE_LIMIT_EXCEEDED", "Actions per second limit exceeded", round(retry, 3))

        if req.action_type in ("click", "double_click") and req.x is not None and req.y is not None:
            pt = (req.x, req.y)
            self._recent_points.append(pt)
            tail_n = self.policy.max_consecutive_same_point
            if len(self._recent_points) >= tail_n:
                last_pts = list(self._recent_points)[-tail_n:]
                if all(self._dist(p, pt) <= self.policy.same_point_radius_px for p in last_pts):
                    self._cooldown_until = now + self.policy.cooldown_sec
                    return GuardDecision(False, "CLICK_LOOP_DETECTED", "Repeated clicks on identical target", self.policy.cooldown_sec)
            if self._detect_thrash():
                self._cooldown_until = now + self.policy.cooldown_sec
                return GuardDecision(False, "COORDINATE_THRASHING", "A-B-A-B coordinate oscillation detected", self.policy.cooldown_sec)

        self._timestamps.append(now)
        return GuardDecision(True, "OK", "Action permitted")
