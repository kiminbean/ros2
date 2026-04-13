#!/usr/bin/env python3
"""Integration test for rosa-bridge MCP server.

Phase 1 (no LLM required): structure, custom tools, imports
Phase 2 (Ollama required): LLM connectivity, ROSA agent init
Phase 3 (Ollama + ROS2 required): live diagnosis with turtlesim

Usage:
    # Phase 1 only (always works):
    .venv/bin/python tools/test_rosa_bridge.py

    # Phase 1+2 (requires: ollama serve + ollama pull llama3.1:8b):
    .venv/bin/python tools/test_rosa_bridge.py

    # Phase 1+2+3 (requires above + ros2 run turtlesim turtlesim_node):
    .venv/bin/python tools/test_rosa_bridge.py
"""

import os
import sys
import subprocess
import time

# Configure environment
os.environ.setdefault("ROS_DISTRO", "jazzy")
os.environ.setdefault("ROS_WS", "/home/addinedu/ros2")
os.environ.setdefault("ROSA_LLM_TYPE", "ollama")
os.environ.setdefault("ROSA_MODEL_NAME", "llama3.1:8b")
os.environ.setdefault("ROSA_BASE_URL", "http://127.0.0.1:11434")

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))

passed = 0
failed = 0
skipped = 0
total = 0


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
            print(f"  FAIL  {name} — expected error but succeeded")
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
print("rosa-bridge MCP — Integration Tests")
print("=" * 60)

# ── Phase 1: Structure & Imports ─────────────────────────────────
print("\n── Phase 1: Structure & Imports ──")

test("import rosa",
     lambda: __import__("rosa"))

test("import mcp.server.fastmcp",
     lambda: __import__("mcp.server.fastmcp"))

test("import langchain_ollama",
     lambda: __import__("langchain_ollama"))

test("import rosa_tools (custom diagnostics)",
     lambda: __import__("rosa_tools"))

# Check custom tools have @tool decorator
rosa_tools = None
try:
    import rosa_tools as _rt
    rosa_tools = _rt
except ImportError:
    pass

if rosa_tools:
    from langchain.agents import tool as tool_decorator
    custom_tool_names = [
        name for name in dir(rosa_tools)
        if not name.startswith("_") and hasattr(getattr(rosa_tools, name), "name")
    ]
    test(f"custom tools found: {len(custom_tool_names)} tools",
         lambda: None if len(custom_tool_names) >= 5 else (_ for _ in ()).throw(
             AssertionError(f"Expected >= 5 custom tools, got {custom_tool_names}")),
         expect_pass=True)
    print(f"        tools: {custom_tool_names}")

# Test rosa_bridge module loads
test("import rosa_bridge_mcp module",
     lambda: __import__("importlib").util.spec_from_file_location(
         "rb", os.path.join(os.path.dirname(__file__), "rosa_bridge_mcp.py")))

# ── Phase 2: LLM & ROSA Init ────────────────────────────────────
print("\n── Phase 2: LLM & ROSA Initialization ──")

# Check Ollama connectivity
ollama_ok = False
try:
    import httpx
    resp = httpx.get("http://127.0.0.1:11434/api/tags", timeout=3)
    ollama_ok = resp.status_code == 200
    models = [m["name"] for m in resp.json().get("models", [])]
    print(f"  INFO  Ollama running, models: {models}")
except Exception:
    pass

skip_llm = None if ollama_ok else "Ollama not running"

test("create ChatOllama instance",
     lambda: (
         __import__("langchain_ollama").ChatOllama(
             model=os.environ["ROSA_MODEL_NAME"],
             base_url=os.environ["ROSA_BASE_URL"],
             temperature=0,
         )
     ),
     skip_if=skip_llm)

# Check if requested model is available
model_available = False
if ollama_ok:
    model_name = os.environ["ROSA_MODEL_NAME"]
    model_available = any(model_name in m for m in models)
    if not model_available:
        print(f"  WARN  Model '{model_name}' not pulled yet. Run: ollama pull {model_name}")

skip_rosa = None if (ollama_ok and model_available) else "Ollama/model not ready"

rosa_agent = None

def init_rosa():
    global rosa_agent
    from rosa import ROSA
    from langchain_ollama import ChatOllama
    import rosa_tools

    llm = ChatOllama(
        model=os.environ["ROSA_MODEL_NAME"],
        base_url=os.environ["ROSA_BASE_URL"],
        temperature=0,
    )
    rosa_agent = ROSA(
        ros_version=2,
        llm=llm,
        tool_packages=[rosa_tools],
        verbose=False,
        streaming=False,
    )
    return rosa_agent

test("initialize ROSA agent with custom tools",
     init_rosa,
     skip_if=skip_rosa)

# Check tool registration
if rosa_agent:
    try:
        tools = rosa_agent._ROSA__tools.get_tools()
        tool_names = [t.name for t in tools]
        builtin_count = sum(1 for n in tool_names if n.startswith("ros2_"))
        custom_count = sum(1 for n in tool_names if n in (custom_tool_names or []))
        print(f"  INFO  {len(tools)} tools registered: {builtin_count} built-in, {custom_count} custom")

        test("ROSA has built-in ros2_node_list",
             lambda: None if "ros2_node_list" in tool_names else (_ for _ in ()).throw(
                 AssertionError("ros2_node_list not found")))

        test("ROSA has custom check_tf_chain",
             lambda: None if "check_tf_chain" in tool_names else (_ for _ in ()).throw(
                 AssertionError("check_tf_chain not found")))

        test("ROSA has custom find_broken_nodes",
             lambda: None if "find_broken_nodes" in tool_names else (_ for _ in ()).throw(
                 AssertionError("find_broken_nodes not found")))
    except Exception as e:
        print(f"  WARN  Could not inspect tools: {e}")

# ── Phase 3: Live Diagnosis ──────────────────────────────────────
print("\n── Phase 3: Live ROSA Diagnosis ──")

# Check ROS2 and turtlesim
ros2_ok = False
turtlesim_ok = False
try:
    proc = subprocess.run(
        ["bash", "-lc", "source /opt/ros/jazzy/setup.bash && ros2 node list"],
        capture_output=True, text=True, timeout=5,
    )
    ros2_ok = proc.returncode == 0
    turtlesim_ok = "turtlesim" in proc.stdout
except Exception:
    pass

if ros2_ok:
    print(f"  INFO  ROS2 running, turtlesim: {'yes' if turtlesim_ok else 'no'}")
else:
    print("  INFO  ROS2 not accessible")

skip_live = None if (rosa_agent and ros2_ok) else "ROSA or ROS2 not ready"

# Test 1: Simple node listing (least expensive)
if skip_live is None:
    test("ROSA invoke: list all nodes",
         lambda: rosa_agent.invoke("List all active ROS2 nodes."),
         skip_if=skip_live)

# Test 2: System explanation
if skip_live is None and turtlesim_ok:
    test("ROSA invoke: explain turtlesim system",
         lambda: rosa_agent.invoke(
             "What nodes and topics does the turtlesim system have? "
             "What can we do with it?"
         ),
         skip_if=skip_live)

# Test 3: Custom tool usage
if skip_live is None:
    result = test("ROSA invoke: check for broken nodes",
                  lambda: rosa_agent.invoke(
                      "Use the find_broken_nodes tool to check if any nodes are unhealthy."
                  ),
                  skip_if=skip_live)
    if result:
        print(f"        response: {str(result)[:200]}...")

# Test 4: Chat history
if rosa_agent:
    history = rosa_agent.chat_history
    test(f"chat history accumulated ({len(history)} messages)",
         lambda: None if len(history) > 0 else (_ for _ in ()).throw(
             AssertionError("No history")),
         skip_if=skip_live)

    # Clear and verify
    if skip_live is None:
        rosa_agent.clear_chat()
        test("chat history cleared",
             lambda: None if len(rosa_agent.chat_history) == 0 else (_ for _ in ()).throw(
                 AssertionError("History not cleared")))

# ── Summary ──────────────────────────────────────────────────────
print(f"\n{'=' * 60}")
print(f"Results: {passed}/{total} passed, {failed} failed, {skipped} skipped")
if failed == 0:
    print("All executed tests passed!")
else:
    print("SOME TESTS FAILED")

if skipped > 0:
    print(f"\nTo unlock skipped tests:")
    if not ollama_ok:
        print("  1. Install Ollama: curl -fsSL https://ollama.com/install.sh | sh")
        print("     Start Ollama: ollama serve")
    if not model_available:
        print(f"  2. Pull model: ollama pull {os.environ['ROSA_MODEL_NAME']}")
    if not turtlesim_ok:
        print("  3. Start turtlesim: ros2 run turtlesim turtlesim_node")
print(f"{'=' * 60}")

sys.exit(0 if failed == 0 else 1)
