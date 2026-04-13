"""rosa-bridge MCP server — ROSA agent exposed as MCP tools.

ROSA (Robot Operating System Agent) provides LLM-powered reasoning
over live ROS2 systems. This bridge wraps it so Claude Code can
invoke ROSA diagnosis and planning through the MCP protocol.

Architecture:
    Claude Code  --MCP-->  rosa-bridge  --LangChain-->  ROSA agent
                                                          |
                                                    built-in ROS2 tools
                                                    + custom diag tools
                                                          |
                                                    ros2 CLI / rclpy

Required env vars:
    ROSA_LLM_TYPE   : 'ollama' | 'openai' | 'anthropic'
    ROSA_MODEL_NAME : model identifier (e.g. 'llama3.1:8b', 'gpt-4o')
    ROSA_BASE_URL   : endpoint for ollama/compatible API

Optional:
    OPENAI_API_KEY / ANTHROPIC_API_KEY : for cloud LLMs
    ROSA_BLACKLIST  : comma-separated tool names to disable
"""

import os
import subprocess
import sys
import traceback
from typing import Optional

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("rosa-bridge")

ROS_DISTRO = os.environ.get("ROS_DISTRO", "jazzy")
WS = os.environ.get("ROS_WS", os.path.expanduser("~/ros2"))

# LLM config
LLM_TYPE = os.environ.get("ROSA_LLM_TYPE", "ollama")
MODEL_NAME = os.environ.get("ROSA_MODEL_NAME", "llama3.1:8b")
BASE_URL = os.environ.get("ROSA_BASE_URL", "http://127.0.0.1:11434")

# Safety: tools ROSA should NOT call
BLACKLIST = [
    b.strip()
    for b in os.environ.get("ROSA_BLACKLIST", "").split(",")
    if b.strip()
]


def _make_llm():
    """Create a LangChain chat model from environment configuration."""
    if LLM_TYPE == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(
            model=MODEL_NAME,
            base_url=BASE_URL,
            temperature=0,
        )
    elif LLM_TYPE == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=MODEL_NAME, temperature=0)
    elif LLM_TYPE == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=MODEL_NAME, temperature=0)
    else:
        raise ValueError(f"Unknown ROSA_LLM_TYPE: {LLM_TYPE}")


def _load_custom_tools():
    """Load custom diagnostic tools from rosa_tools.py."""
    tools_dir = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, tools_dir)
    import rosa_tools
    return rosa_tools


def _make_rosa():
    """Instantiate a ROSA agent connected to the live ROS2 system."""
    from rosa import ROSA

    llm = _make_llm()
    custom_tools_module = _load_custom_tools()

    return ROSA(
        ros_version=2,
        llm=llm,
        tool_packages=[custom_tools_module],
        blacklist=BLACKLIST if BLACKLIST else None,
        verbose=False,
        streaming=False,
        show_token_usage=False,
        max_iterations=15,
    )


# ── Agent lifecycle ─────────────────────────────────────────────────

_rosa_agent = None


def _get_rosa():
    """Get or create the cached ROSA agent instance."""
    global _rosa_agent
    if _rosa_agent is None:
        _rosa_agent = _make_rosa()
    return _rosa_agent


def _reset_rosa():
    """Force re-creation of the ROSA agent (e.g. after config change)."""
    global _rosa_agent
    _rosa_agent = None


# ── MCP Tools ────────────────────────────────────────────────────────

@mcp.tool()
def diagnose(query: str) -> dict:
    """Ask ROSA to diagnose a ROS2 system issue.

    ROSA will autonomously use its ROS2 tools (node/topic/service
    inspection, TF checks, param queries, log analysis) and custom
    diagnostic tools (TF chain check, topic health, QoS compatibility,
    time sync) to investigate and return a structured diagnosis.

    Examples:
        "Why is /cmd_vel not being published?"
        "The robot is stuck and not moving"
        "Is the TF tree complete from map to base_link?"
        "Check why the LiDAR data isn't reaching the costmap"
    """
    try:
        agent = _get_rosa()
        result = agent.invoke(query)
        return {"status": "ok", "result": result}
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "trace": traceback.format_exc()[-2000:],
        }


@mcp.tool()
def explain_system() -> dict:
    """Ask ROSA to summarize the currently running ROS2 system.

    Returns an overview of active nodes, topics, services, and
    their likely roles grouped by subsystem. Also flags anomalies.
    """
    try:
        agent = _get_rosa()
        result = agent.invoke(
            "Summarize the active ROS2 system. "
            "List all nodes grouped by likely subsystem (perception, navigation, "
            "control, simulation, etc.). For each group, note the key topics "
            "and services. Flag anything that looks anomalous — "
            "zombie nodes, missing expected topics, QoS issues."
        )
        return {"status": "ok", "result": result}
    except Exception as e:
        return {"status": "error", "error": str(e), "trace": traceback.format_exc()[-2000:]}


@mcp.tool()
def check_navigation() -> dict:
    """Ask ROSA to verify the Navigation2 stack health.

    Checks: TF tree, Nav2 lifecycle states, costmap data flow,
    controller status, and common configuration issues.
    """
    try:
        agent = _get_rosa()
        result = agent.invoke(
            "Thoroughly check the navigation stack health. Investigate: "
            "1) TF chain: map -> odom -> base_link -> sensor frames. "
            "2) Nav2 node lifecycle states (should be 'active'). "
            "3) Costmap receiving sensor data (check topic rates). "
            "4) Controller output on /cmd_vel. "
            "5) use_sim_time consistency across all nodes. "
            "Report each check as PASS/FAIL with details."
        )
        return {"status": "ok", "result": result}
    except Exception as e:
        return {"status": "error", "error": str(e), "trace": traceback.format_exc()[-2000:]}


@mcp.tool()
def check_topic_health(topics: str) -> dict:
    """Ask ROSA to check if specific topics are alive and healthy.

    topics: comma-separated list, e.g. '/scan,/cmd_vel,/odom'
    """
    try:
        agent = _get_rosa()
        result = agent.invoke(
            f"Check the health of these topics: {topics}. "
            "For each topic: verify it exists, check the publish rate, "
            "echo one message to verify data content, and check QoS settings."
        )
        return {"status": "ok", "result": result}
    except Exception as e:
        return {"status": "error", "error": str(e), "trace": traceback.format_exc()[-2000:]}


@mcp.tool()
def ask_rosa(question: str) -> dict:
    """Free-form question to ROSA about the ROS2 system.

    ROSA has access to:
    - Built-in: node/topic/service/param listing & inspection,
      topic echo, service call, doctor, log reading
    - Custom: TF chain check, topic health, QoS compatibility,
      Nav2 status, time sync, broken node detection
    - Math: robotics calculations (distance, angles, trig)

    Use this for any ROS2 question that doesn't fit the specific
    tools above.
    """
    try:
        agent = _get_rosa()
        result = agent.invoke(question)
        return {"status": "ok", "result": result}
    except Exception as e:
        return {"status": "error", "error": str(e), "trace": traceback.format_exc()[-2000:]}


@mcp.tool()
def rosa_chat_history() -> dict:
    """Return ROSA's conversation history for this session.

    Useful for understanding what ROSA has already investigated
    and what context it has accumulated.
    """
    try:
        agent = _get_rosa()
        history = agent.chat_history
        messages = []
        for msg in history[-20:]:  # Last 20 messages
            messages.append({
                "role": msg.type,
                "content": msg.content[:500],
            })
        return {"status": "ok", "messages": messages, "total": len(history)}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def rosa_clear_history() -> dict:
    """Clear ROSA's conversation history to start fresh.

    Use when switching to a different diagnosis topic or when
    accumulated context is causing confusion.
    """
    try:
        agent = _get_rosa()
        agent.clear_chat()
        return {"status": "ok", "message": "Chat history cleared"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def rosa_reset() -> dict:
    """Fully reset the ROSA agent (new LLM connection, fresh state).

    Use after changing environment config or if the agent is in
    a bad state.
    """
    try:
        _reset_rosa()
        # Force re-creation to verify it works
        _get_rosa()
        return {"status": "ok", "message": "ROSA agent reset successfully"}
    except Exception as e:
        return {"status": "error", "error": str(e), "trace": traceback.format_exc()[-2000:]}


# ── Health Check ─────────────────────────────────────────────────────

@mcp.tool()
def rosa_status() -> dict:
    """Check ROSA readiness: LLM connectivity, ROS2 access, tool count.

    Run this first to verify the bridge is operational before
    sending diagnosis queries.
    """
    checks = {"llm": False, "rosa": False, "ros2": False}
    details = {}
    errors = []

    # LLM check
    try:
        llm = _make_llm()
        # Quick ping for Ollama
        if LLM_TYPE == "ollama":
            import httpx
            resp = httpx.get(f"{BASE_URL}/api/tags", timeout=5)
            models = [m["name"] for m in resp.json().get("models", [])]
            details["available_models"] = models
            if not any(MODEL_NAME in m for m in models):
                errors.append(f"Model '{MODEL_NAME}' not found. Available: {models}")
            else:
                checks["llm"] = True
        else:
            checks["llm"] = True
    except Exception as e:
        errors.append(f"LLM: {e}")

    # ROSA check
    try:
        agent = _get_rosa()
        checks["rosa"] = True
        # Count available tools
        if hasattr(agent, '_ROSA__tools'):
            tool_list = agent._ROSA__tools.get_tools()
            details["tool_count"] = len(tool_list)
            details["tool_names"] = [t.name for t in tool_list]
    except Exception as e:
        errors.append(f"ROSA: {e}")

    # ROS2 check
    try:
        proc = subprocess.run(
            ["bash", "-lc", f"source /opt/ros/{ROS_DISTRO}/setup.bash && ros2 node list"],
            capture_output=True, text=True, timeout=5,
        )
        checks["ros2"] = proc.returncode == 0
        if proc.returncode == 0:
            nodes = [n.strip() for n in proc.stdout.strip().split("\n") if n.strip()]
            details["active_nodes"] = len(nodes)
        else:
            errors.append(f"ROS2: {proc.stderr[:200]}")
    except Exception as e:
        errors.append(f"ROS2: {e}")

    return {
        "checks": checks,
        "all_ok": all(checks.values()),
        "details": details,
        "errors": errors,
        "config": {
            "llm_type": LLM_TYPE,
            "model": MODEL_NAME,
            "base_url": BASE_URL if LLM_TYPE == "ollama" else "(api key)",
            "ros_distro": ROS_DISTRO,
            "blacklist": BLACKLIST,
        },
    }


if __name__ == "__main__":
    mcp.run()
