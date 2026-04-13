#!/usr/bin/env python3
"""Integration test for ros2-control MCP server.

Runs against a live turtlesim_node to validate:
  1. Safety guard (allowlist blocks unauthorized topics/services)
  2. Velocity clamping (values exceeding limits are clamped)
  3. Twist publish (turtle moves)
  4. Service calls (pen, spawn, reset)
  5. Stop command (zero velocity)
  6. Policy query

Usage:
    # Terminal 1: start turtlesim
    ros2 run turtlesim turtlesim_node

    # Terminal 2: run tests
    .venv/bin/python tools/test_control_mcp.py
"""

import os
import sys
import time

# Set env vars to match .mcp.json before importing the MCP module
os.environ.setdefault("ROS_DISTRO", "jazzy")
os.environ.setdefault("ROS_WS", "/home/addinedu/ros2")
os.environ.setdefault("ALLOWED_TOPICS", "/cmd_vel,/turtle1/cmd_vel,/robot/enable")
os.environ.setdefault("ALLOWED_SERVICES", "/robot/set_mode,/turtle1/set_pen,/reset,/clear,/kill,/spawn")
os.environ.setdefault("MAX_LINEAR_X", "0.30")
os.environ.setdefault("MAX_ANGULAR_Z", "0.80")
os.environ.setdefault("MAX_DURATION_MS", "2000")

# Import functions directly (bypass MCP transport for testing)
sys.path.insert(0, os.path.dirname(__file__))

# We need to import the module and access the tool functions
import importlib.util
spec = importlib.util.spec_from_file_location("ctrl", os.path.join(os.path.dirname(__file__), "ros2_control_mcp.py"))
ctrl_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ctrl_module)

# Direct function references (FastMCP wraps these, but the underlying functions work directly)
_guard_topic = ctrl_module._guard_topic
_guard_service = ctrl_module._guard_service
_clamp = ctrl_module._clamp
_shell = ctrl_module._shell

passed = 0
failed = 0
total = 0


def test(name: str, fn, expect_pass: bool = True):
    global passed, failed, total
    total += 1
    try:
        result = fn()
        if expect_pass:
            print(f"  PASS  {name}")
            if isinstance(result, dict) and result.get("returncode") is not None:
                print(f"        returncode={result['returncode']}")
            passed += 1
        else:
            print(f"  FAIL  {name} — expected error but got success")
            failed += 1
    except (ValueError, Exception) as e:
        if not expect_pass:
            print(f"  PASS  {name} (blocked: {e})")
            passed += 1
        else:
            print(f"  FAIL  {name} — {e}")
            failed += 1


print("=" * 60)
print("ros2-control MCP — Integration Tests")
print("=" * 60)

# ── 1. Safety Guard Tests ───────────────────────────────────────
print("\n── 1. Safety Guards ──")

test("block unauthorized topic /hack/cmd_vel",
     lambda: _guard_topic("/hack/cmd_vel"),
     expect_pass=False)

test("block unauthorized service /danger/kill_all",
     lambda: _guard_service("/danger/kill_all"),
     expect_pass=False)

test("allow /turtle1/cmd_vel",
     lambda: _guard_topic("/turtle1/cmd_vel"),
     expect_pass=True)

test("allow /turtle1/set_pen service",
     lambda: _guard_service("/turtle1/set_pen"),
     expect_pass=True)

test("allow /spawn service",
     lambda: _guard_service("/spawn"),
     expect_pass=True)

# ── 2. Clamping Tests ──────────────────────────────────────────
print("\n── 2. Velocity Clamping ──")

MAX_LIN = float(os.environ["MAX_LINEAR_X"])
MAX_ANG = float(os.environ["MAX_ANGULAR_Z"])

test(f"clamp linear 999.0 → {MAX_LIN}",
     lambda: None if _clamp(999.0, MAX_LIN) == MAX_LIN else (_ for _ in ()).throw(AssertionError("clamp failed")),
     expect_pass=True)

test(f"clamp angular -999.0 → {-MAX_ANG}",
     lambda: None if _clamp(-999.0, MAX_ANG) == -MAX_ANG else (_ for _ in ()).throw(AssertionError("clamp failed")),
     expect_pass=True)

test("clamp preserves safe value 0.1",
     lambda: None if _clamp(0.1, MAX_LIN) == 0.1 else (_ for _ in ()).throw(AssertionError("clamp failed")),
     expect_pass=True)

# ── 3. Check turtlesim is running ──────────────────────────────
print("\n── 3. Turtlesim Status ──")

node_check = _shell("ros2 node list 2>/dev/null | grep turtlesim")
turtlesim_running = node_check["returncode"] == 0 and "turtlesim" in node_check["stdout"]

if turtlesim_running:
    print("  INFO  turtlesim is running — live tests will execute")
else:
    print("  WARN  turtlesim NOT running — skipping live tests")
    print("        Start with: ros2 run turtlesim turtlesim_node")
    print(f"\n{'=' * 60}")
    print(f"Results: {passed}/{total} passed, {failed} failed")
    print(f"(Live tests skipped — start turtlesim for full test)")
    print(f"{'=' * 60}")
    sys.exit(0 if failed == 0 else 1)

# ── 4. Live Control Tests ──────────────────────────────────────
print("\n── 4. Live Twist Publish ──")

test("publish_twist forward 0.2 m/s for 500ms",
     lambda: ctrl_module.publish_twist(
         topic="/turtle1/cmd_vel", linear_x=0.2, duration_ms=500),
     expect_pass=True)

time.sleep(0.5)

test("publish_twist rotate 0.5 rad/s for 500ms",
     lambda: ctrl_module.publish_twist(
         topic="/turtle1/cmd_vel", angular_z=0.5, duration_ms=500),
     expect_pass=True)

time.sleep(0.5)

# ── 5. Convenience Commands ────────────────────────────────────
print("\n── 5. Convenience Commands ──")

test("turtle_forward 0.5m",
     lambda: ctrl_module.turtle_forward(distance=0.5, speed=0.2),
     expect_pass=True)

time.sleep(0.5)

test("turtle_rotate 90 degrees",
     lambda: ctrl_module.turtle_rotate(angle_deg=90.0),
     expect_pass=True)

time.sleep(0.5)

# ── 6. Service Calls ──────────────────────────────────────────
print("\n── 6. Service Calls ──")

test("set_pen to red (255,0,0), width=3",
     lambda: ctrl_module.turtle_set_pen(r=255, g=0, b=0, width=3),
     expect_pass=True)

test("turtle_forward after pen change",
     lambda: ctrl_module.turtle_forward(distance=0.5, speed=0.2),
     expect_pass=True)

time.sleep(0.5)

test("turtle_reset",
     lambda: ctrl_module.turtle_reset(),
     expect_pass=True)

# ── 7. Stop Command ───────────────────────────────────────────
print("\n── 7. Emergency Stop ──")

test("stop /turtle1/cmd_vel",
     lambda: ctrl_module.stop(topic="/turtle1/cmd_vel"),
     expect_pass=True)

# ── 8. Policy Query ───────────────────────────────────────────
print("\n── 8. Policy Query ──")

policy = ctrl_module.show_policy()
test("show_policy returns dict with limits",
     lambda: None if "max_linear_x" in policy else (_ for _ in ()).throw(AssertionError("missing key")),
     expect_pass=True)

print(f"\n  Policy: {policy}")

# ── Summary ────────────────────────────────────────────────────
print(f"\n{'=' * 60}")
print(f"Results: {passed}/{total} passed, {failed} failed")
if failed == 0:
    print("All tests passed!")
else:
    print("SOME TESTS FAILED")
print(f"{'=' * 60}")

sys.exit(0 if failed == 0 else 1)
