#!/usr/bin/env python3
"""Stage 4 integration test — image, bag, lifecycle, action extensions.

Tests new tools added in stage 4 across all 3 MCP servers + ROSA tools.

Usage:
    # Start turtlesim first:  ros2 run turtlesim turtlesim_node
    .venv/bin/python tools/test_stage4.py
"""

import os
import sys
import time

os.environ.setdefault("ROS_DISTRO", "jazzy")
os.environ.setdefault("ROS_WS", "/home/addinedu/ros2")
os.environ.setdefault("ALLOWED_TOPICS", "/cmd_vel,/turtle1/cmd_vel,/robot/enable")
os.environ.setdefault("ALLOWED_SERVICES", "/robot/set_mode,/turtle1/set_pen,/reset,/clear,/kill,/spawn")
os.environ.setdefault("ALLOWED_ACTIONS", "/turtle1/rotate_absolute")
os.environ.setdefault("MAX_LINEAR_X", "0.30")
os.environ.setdefault("MAX_ANGULAR_Z", "0.80")
os.environ.setdefault("MAX_DURATION_MS", "2000")
os.environ.setdefault("MAX_BAG_DURATION_S", "60")
os.environ.setdefault("ROSA_LLM_TYPE", "ollama")
os.environ.setdefault("ROSA_MODEL_NAME", "qwen3:8b")
os.environ.setdefault("ROSA_BASE_URL", "http://127.0.0.1:11434")

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))

# Suppress noisy httpx/httpcore logs from Ollama client
import logging
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

import importlib.util

passed = 0
failed = 0
skipped = 0
total = 0


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test(name, fn, expect_pass=True, skip_if=None):
    global passed, failed, skipped, total
    total += 1
    if skip_if:
        print(f"  SKIP  {name} ({skip_if})")
        skipped += 1
        return None
    try:
        result = fn()
        if expect_pass:
            print(f"  PASS  {name}")
            passed += 1
        else:
            print(f"  FAIL  {name} — expected error")
            failed += 1
        return result
    except Exception as e:
        if not expect_pass:
            print(f"  PASS  {name} (blocked: {type(e).__name__})")
            passed += 1
        else:
            print(f"  FAIL  {name} — {e}")
            failed += 1
        return None


print("=" * 60)
print("Stage 4 — Extension Integration Tests")
print("=" * 60)

# Load modules
tools_dir = os.path.dirname(__file__)
observe = load_module("observe", os.path.join(tools_dir, "ros2_observe_mcp.py"))
control = load_module("control", os.path.join(tools_dir, "ros2_control_mcp.py"))

# ── 1. ros2-observe: new tools ──────────────────────────────────
print("\n── 1. ros2-observe Extensions ──")

test("graph_summary",
     lambda: observe.graph_summary())

test("lifecycle_nodes",
     lambda: observe.lifecycle_nodes())

test("component_list",
     lambda: observe.component_list())

test("list_image_topics (may be empty)",
     lambda: observe.list_image_topics())

r = test("bag_list_dir /home/addinedu/ros2",
         lambda: observe.bag_list_dir("/home/addinedu/ros2"))

test("rosout_grep 'error|warn'",
     lambda: observe.rosout_grep("error|warn"))

# ── 2. ros2-control: lifecycle transitions ──────────────────────
print("\n── 2. ros2-control Lifecycle ──")

test("block invalid lifecycle transition 'destroy'",
     lambda: control.lifecycle_transition("/some_node", "destroy"),
     expect_pass=False)

test("lifecycle_transition valid name accepted",
     lambda: (
         # This will fail (no lifecycle node) but should not raise ValueError
         control.lifecycle_transition("/nonexistent_node", "configure")
     ),
     expect_pass=True)

# ── 3. ros2-control: bag recording ─────────────────────────────
print("\n── 3. ros2-control Bag Recording ──")

r = test("bag_record /rosout for 3s",
         lambda: control.bag_record(topics="/rosout", duration_s=3, bag_name="test_stage4"))

time.sleep(1)

test("verify bag was created",
     lambda: observe.bag_info(os.path.join("/home/addinedu/ros2/bags", "test_stage4")))

# ── 4. ros2-control: action with feedback ───────────────────────
print("\n── 4. ros2-control Action ──")

test("send_action_goal to turtlesim rotate_absolute",
     lambda: control.send_action_goal(
         action="/turtle1/rotate_absolute",
         action_type="turtlesim/action/RotateAbsolute",
         goal_yaml="{theta: 1.57}",
         with_feedback=True,
     ))

# ── 5. ROSA custom tools (direct call, no LLM) ─────────────────
print("\n── 5. ROSA Custom Tools (direct) ──")

import rosa_tools

test("check_image_pipeline",
     lambda: rosa_tools.check_image_pipeline.invoke({}))

test("check_lifecycle_health",
     lambda: rosa_tools.check_lifecycle_health.invoke({}))

test("check_controller_chain",
     lambda: rosa_tools.check_controller_chain.invoke({}))

test("find_bags /home/addinedu/ros2",
     lambda: rosa_tools.find_bags.invoke({"search_dir": "/home/addinedu/ros2"}))

test("analyze_bag test_stage4",
     lambda: rosa_tools.analyze_bag.invoke(
         {"bag_path": os.path.join("/home/addinedu/ros2/bags", "test_stage4")}))

# ── 6. ROSA agent with new tools (requires Ollama) ─────────────
print("\n── 6. ROSA Agent with Extended Tools ──")

ollama_ok = False
try:
    import httpx
    resp = httpx.get("http://127.0.0.1:11434/api/tags", timeout=3)
    ollama_ok = resp.status_code == 200 and any(
        "qwen3" in m["name"] for m in resp.json().get("models", []))
except Exception:
    pass

skip_rosa = None if ollama_ok else "Ollama/qwen3:8b not ready"

if skip_rosa is None:
    from rosa import ROSA
    from langchain_ollama import ChatOllama

    llm = ChatOllama(model="qwen3:8b", base_url="http://127.0.0.1:11434", temperature=0)
    agent = ROSA(ros_version=2, llm=llm, tool_packages=[rosa_tools],
                 verbose=False, streaming=False, max_iterations=15)

    # Count total tools
    tools = agent._ROSA__tools.get_tools()
    tool_names = [t.name for t in tools]
    builtin = sum(1 for n in tool_names if n.startswith("ros2_"))
    custom = sum(1 for n in tool_names if not n.startswith("ros2_") and not n.startswith("ros") and n != "wait" and n != "set_verbosity" and n != "set_debugging" and n != "read_log")
    print(f"  INFO  {len(tools)} total tools ({builtin} built-in ROS2, {custom} custom diag)")

    test("ROSA has check_image_pipeline",
         lambda: None if "check_image_pipeline" in tool_names else (_ for _ in ()).throw(
             AssertionError("missing")),
         skip_if=skip_rosa)

    test("ROSA has check_lifecycle_health",
         lambda: None if "check_lifecycle_health" in tool_names else (_ for _ in ()).throw(
             AssertionError("missing")),
         skip_if=skip_rosa)

    test("ROSA has analyze_bag",
         lambda: None if "analyze_bag" in tool_names else (_ for _ in ()).throw(
             AssertionError("missing")),
         skip_if=skip_rosa)

    test("ROSA invoke: check camera pipeline",
         lambda: agent.invoke("Check if any cameras or image topics are available in the system."),
         skip_if=skip_rosa)
else:
    test("ROSA agent init", lambda: None, skip_if=skip_rosa)

# ── Cleanup ─────────────────────────────────────────────────────
import shutil
bag_test_path = os.path.join("/home/addinedu/ros2/bags", "test_stage4")
if os.path.exists(bag_test_path):
    shutil.rmtree(bag_test_path, ignore_errors=True)
    print("\n  INFO  Cleaned up test bag")

# ── Summary ─────────────────────────────────────────────────────
print(f"\n{'=' * 60}")
print(f"Results: {passed}/{total} passed, {failed} failed, {skipped} skipped")
if failed == 0:
    print("All executed tests passed!")
else:
    print("SOME TESTS FAILED")
print(f"{'=' * 60}")

sys.exit(0 if failed == 0 else 1)
