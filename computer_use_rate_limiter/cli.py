"""CLI for Computer Use Rate Limiter."""
import argparse
import json
from .core import ActionRequest, ComputerUseGuard, WindowBounds


def main() -> None:
    parser = argparse.ArgumentParser(description="Test GUI agent rate limiter guardrails")
    parser.add_argument("--clicks", type=int, default=4, help="Repeated clicks to simulate")
    args = parser.parse_args()

    guard = ComputerUseGuard()
    guard.register_window(WindowBounds("browser", 0, 0, 1280, 720))
    results = []
    for i in range(args.clicks):
        dec = guard.evaluate(ActionRequest("click", x=300, y=400, window_id="browser", timestamp=10.0 + i * 0.25))
        results.append({"step": i + 1, "allowed": dec.allowed, "code": dec.code})
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
