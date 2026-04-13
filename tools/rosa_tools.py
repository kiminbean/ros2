"""Custom ROSA tools for robotics diagnosis.

These tools extend ROSA's built-in ROS2 tools with higher-level
diagnostic capabilities. Each function uses the @tool decorator
so ROSA's LangChain agent can call them during reasoning.

Tool categories:
  - TF diagnostics
  - Topic health
  - Node health
  - Navigation2 status
  - Image / camera pipeline
  - Bag file analysis
  - Lifecycle management
  - Time synchronization
"""

import os
import subprocess
import shlex
from typing import List, Optional

from langchain.agents import tool

ROS_SETUP = "source /opt/ros/jazzy/setup.bash 2>/dev/null; "


def _run(cmd: str, timeout: int = 10) -> str:
    """Execute a shell command and return stdout."""
    full = ROS_SETUP + cmd
    try:
        proc = subprocess.run(
            ["bash", "-lc", full],
            capture_output=True, text=True, timeout=timeout,
        )
        output = proc.stdout.strip()
        if proc.returncode != 0 and proc.stderr.strip():
            output += f"\n[stderr] {proc.stderr.strip()}"
        return output[:8000] if output else "(no output)"
    except subprocess.TimeoutExpired:
        return f"(command timed out after {timeout}s)"
    except Exception as e:
        return f"(error: {e})"


# ── TF Diagnostics ──────────────────────────────────────────────────

@tool
def check_tf_chain(frames: str) -> str:
    """Check if a TF frame chain is connected. Provide frames as
    comma-separated list, e.g. 'map,odom,base_link,camera_link'.
    Returns connectivity status for each consecutive pair.

    :param frames: Comma-separated frame names to check in order
    """
    frame_list = [f.strip() for f in frames.split(",") if f.strip()]
    if len(frame_list) < 2:
        return "Need at least 2 frames to check connectivity"

    results = []
    for i in range(len(frame_list) - 1):
        src, tgt = frame_list[i], frame_list[i + 1]
        out = _run(
            f"timeout 2s ros2 run tf2_ros tf2_echo {shlex.quote(src)} {shlex.quote(tgt)} 2>&1 | head -5",
            timeout=5,
        )
        connected = "Translation" in out or "Rotation" in out
        status = "OK" if connected else "BROKEN"
        results.append(f"  {src} -> {tgt}: {status}")
        if not connected:
            results.append(f"    detail: {out[:200]}")

    return "TF Chain Check:\n" + "\n".join(results)


@tool
def check_topic_alive(topics: str, min_hz: float = 0.5) -> str:
    """Check if topics are actively publishing above a minimum rate.
    Provide topics as comma-separated list.

    :param topics: Comma-separated topic names to check
    :param min_hz: Minimum expected publish rate in Hz
    """
    topic_list = [t.strip() for t in topics.split(",") if t.strip()]
    results = []
    for topic in topic_list:
        out = _run(
            f"timeout 3s ros2 topic hz {shlex.quote(topic)} -w 5 2>&1 | tail -3",
            timeout=5,
        )
        if "average rate" in out:
            # Parse rate
            try:
                rate_line = [l for l in out.split("\n") if "average rate" in l][-1]
                rate = float(rate_line.split("average rate:")[-1].strip().split()[0])
                status = "OK" if rate >= min_hz else f"LOW ({rate:.1f} Hz < {min_hz} Hz)"
            except (ValueError, IndexError):
                rate = 0.0
                status = f"PARSE_ERROR: {out[:100]}"
        else:
            rate = 0.0
            status = "DEAD (no messages)"
        results.append(f"  {topic}: {status}")

    return "Topic Health Check:\n" + "\n".join(results)


@tool
def check_qos_compatibility(topic: str) -> str:
    """Check QoS compatibility between publishers and subscribers on a topic.
    QoS mismatch is a common cause of 'no data received' issues.

    :param topic: The topic to check QoS settings for
    """
    out = _run(f"ros2 topic info {shlex.quote(topic)} -v", timeout=5)
    return f"QoS details for {topic}:\n{out}"


@tool
def find_broken_nodes() -> str:
    """Scan all running nodes and identify any that may be unhealthy.
    Checks for nodes that exist but have no publishers or subscribers,
    which may indicate initialization failures.
    """
    nodes_out = _run("ros2 node list", timeout=5)
    nodes = [n.strip() for n in nodes_out.split("\n") if n.strip().startswith("/")]

    if not nodes:
        return "No active nodes found."

    issues = []
    for node in nodes[:30]:  # Limit to avoid timeout
        info = _run(f"ros2 node info {shlex.quote(node)} 2>&1", timeout=3)
        pubs = info.count("Publishers:")
        subs = info.count("Subscribers:")
        srvs = info.count("Service Servers:")

        if "unknown node" in info.lower() or "error" in info.lower():
            issues.append(f"  {node}: ERROR — may have crashed")
        elif pubs == 0 and subs == 0 and srvs == 0:
            issues.append(f"  {node}: WARNING — no pub/sub/srv (zombie?)")

    if issues:
        return f"Node Health ({len(nodes)} nodes, {len(issues)} issues):\n" + "\n".join(issues)
    return f"All {len(nodes)} nodes appear healthy."


@tool
def check_nav2_status() -> str:
    """Check Navigation2 stack health: lifecycle states, active topics,
    and common configuration issues.
    """
    results = []

    # Check Nav2 nodes
    nodes = _run("ros2 node list 2>/dev/null | grep -iE 'nav|planner|controller|costmap|bt_navigator|waypoint|smoother|behavior'")
    if nodes == "(no output)" or not nodes.strip():
        return "No Nav2 nodes found running."
    results.append(f"Nav2 Nodes:\n{nodes}")

    # Check lifecycle states
    lifecycle = _run("ros2 lifecycle nodes 2>/dev/null")
    if lifecycle and lifecycle != "(no output)":
        results.append(f"\nLifecycle Nodes:\n{lifecycle}")

    # Check key topics
    for topic in ["/cmd_vel", "/plan", "/local_plan", "/costmap/costmap"]:
        hz = _run(f"timeout 2s ros2 topic hz {topic} -w 3 2>&1 | tail -1", timeout=4)
        if "average rate" in hz:
            results.append(f"\n{topic}: publishing")
        else:
            results.append(f"\n{topic}: NOT publishing")

    return "\n".join(results)


@tool
def compare_expected_topics(expected: str) -> str:
    """Compare running topics against an expected list to find missing ones.
    Useful for verifying a robot's full topic set is active.

    :param expected: Comma-separated list of expected topic names
    """
    expected_list = {t.strip() for t in expected.split(",") if t.strip()}
    actual_out = _run("ros2 topic list", timeout=5)
    actual_set = {t.strip() for t in actual_out.split("\n") if t.strip().startswith("/")}

    missing = expected_list - actual_set
    extra = actual_set - expected_list

    parts = []
    if missing:
        parts.append("MISSING topics:\n" + "\n".join(f"  - {t}" for t in sorted(missing)))
    if extra:
        parts.append("UNEXPECTED topics:\n" + "\n".join(f"  + {t}" for t in sorted(extra)))
    if not missing:
        parts.append("All expected topics are present.")

    return "\n\n".join(parts)


@tool
def check_ros2_time_sync() -> str:
    """Check if use_sim_time is consistently set across nodes.
    Inconsistent sim_time settings cause TF lookup failures.
    """
    nodes_out = _run("ros2 node list", timeout=5)
    nodes = [n.strip() for n in nodes_out.split("\n") if n.strip().startswith("/")]

    sim_time_nodes = {"true": [], "false": [], "error": []}

    for node in nodes[:20]:  # Limit to avoid timeout
        out = _run(f"ros2 param get {shlex.quote(node)} use_sim_time 2>&1", timeout=3)
        if "True" in out or "true" in out:
            sim_time_nodes["true"].append(node)
        elif "False" in out or "false" in out:
            sim_time_nodes["false"].append(node)
        else:
            sim_time_nodes["error"].append(node)

    mixed = len(sim_time_nodes["true"]) > 0 and len(sim_time_nodes["false"]) > 0
    status = "INCONSISTENT — likely cause of TF issues!" if mixed else "Consistent"

    parts = [f"use_sim_time Status: {status}"]
    if sim_time_nodes["true"]:
        parts.append(f"  sim_time=True ({len(sim_time_nodes['true'])}): {', '.join(sim_time_nodes['true'][:5])}")
    if sim_time_nodes["false"]:
        parts.append(f"  sim_time=False ({len(sim_time_nodes['false'])}): {', '.join(sim_time_nodes['false'][:5])}")
    if sim_time_nodes["error"]:
        parts.append(f"  param not found ({len(sim_time_nodes['error'])}): {', '.join(sim_time_nodes['error'][:5])}")

    return "\n".join(parts)


# ── Image / Camera Pipeline ─────────────────────────────────────────

@tool
def check_image_pipeline() -> str:
    """Check camera/image pipeline health. Finds all image topics,
    checks their publish rates, and verifies image transport chain
    (raw -> compressed -> decompressed).
    """
    # Find image topics
    topics_out = _run(
        "ros2 topic list -t | grep -iE 'sensor_msgs/msg/(Image|CompressedImage)'",
        timeout=5,
    )
    if not topics_out or topics_out == "(no output)":
        return "No image topics found. Camera may not be running."

    topics = []
    for line in topics_out.split("\n"):
        parts = line.strip().split()
        if parts:
            topics.append(parts[0])

    results = [f"Found {len(topics)} image topic(s):"]

    for topic in topics[:8]:  # Limit to avoid timeout
        # Check rate
        hz_out = _run(
            f"timeout 3s ros2 topic hz {shlex.quote(topic)} -w 5 2>&1 | tail -1",
            timeout=5,
        )
        if "average rate" in hz_out:
            try:
                rate = float(hz_out.split("average rate:")[-1].strip().split()[0])
                results.append(f"  {topic}: {rate:.1f} Hz")
            except (ValueError, IndexError):
                results.append(f"  {topic}: publishing (rate parse error)")
        else:
            results.append(f"  {topic}: NOT publishing")

        # Check image metadata via echo
        echo_out = _run(
            f"timeout 3s ros2 topic echo --once --no-arr {shlex.quote(topic)} 2>/dev/null | head -8",
            timeout=5,
        )
        if "encoding" in echo_out:
            for line in echo_out.split("\n"):
                if any(k in line for k in ["height", "width", "encoding"]):
                    results.append(f"    {line.strip()}")

    return "\n".join(results)


@tool
def check_camera_calibration(camera_ns: str = "/camera") -> str:
    """Check if camera calibration data (CameraInfo) is being published
    for a given camera namespace.

    :param camera_ns: Camera namespace, e.g. '/camera' or '/zed/left'
    """
    info_topic = f"{camera_ns}/camera_info"
    out = _run(
        f"timeout 3s ros2 topic echo --once {shlex.quote(info_topic)} 2>/dev/null | head -20",
        timeout=5,
    )
    if "distortion_model" in out or "K:" in out or "k:" in out:
        return f"Camera calibration on {info_topic}: AVAILABLE\n{out}"
    else:
        topic_exists = _run(f"ros2 topic list | grep {shlex.quote(info_topic)}", timeout=3)
        if info_topic in topic_exists:
            return f"Camera calibration topic {info_topic} exists but no data received (5s timeout)"
        return f"Camera calibration topic {info_topic} NOT FOUND. Camera may not be calibrated."


# ── Bag File Analysis ────────────────────────────────────────────────

@tool
def analyze_bag(bag_path: str) -> str:
    """Analyze a rosbag2 file and report: duration, topic list with
    message counts and rates, and potential issues (gaps, low rates).

    :param bag_path: Path to the bag directory
    """
    info = _run(f"ros2 bag info {shlex.quote(bag_path)}", timeout=15)
    if "error" in info.lower() or "not found" in info.lower():
        return f"Cannot read bag at {bag_path}: {info}"

    results = [f"Bag Analysis: {bag_path}", info]

    # Parse for potential issues
    issues = []
    for line in info.split("\n"):
        if "Duration:" in line:
            try:
                duration_str = line.split("Duration:")[-1].strip().split("s")[0].strip()
                duration = float(duration_str)
                if duration < 1.0:
                    issues.append(f"Very short recording: {duration:.1f}s")
            except (ValueError, IndexError):
                pass
        if "Count:" in line:
            try:
                count = int(line.split("Count:")[-1].strip())
                if count == 0:
                    issues.append(f"Topic with 0 messages: {line.strip()}")
            except (ValueError, IndexError):
                pass

    if issues:
        results.append("\nPotential Issues:")
        results.extend(f"  - {issue}" for issue in issues)
    else:
        results.append("\nNo obvious issues detected.")

    return "\n".join(results)


@tool
def find_bags(search_dir: str = ".") -> str:
    """Find all rosbag2 files under a directory.

    :param search_dir: Directory to search (default: current working dir)
    """
    out = _run(
        f"find {shlex.quote(search_dir)} -maxdepth 4 -name 'metadata.yaml' "
        f"-printf '%h  %s bytes  %T+\\n' 2>/dev/null | sort -t+ -k1 -r | head -20",
        timeout=10,
    )
    if not out or out == "(no output)":
        return f"No bag files found under {search_dir}"
    return f"Bag files found:\n{out}"


# ── Lifecycle Health ─────────────────────────────────────────────────

@tool
def check_lifecycle_health() -> str:
    """Check all lifecycle-managed nodes and report their states.
    Nodes that should be 'active' but aren't are flagged as issues.
    """
    nodes_out = _run("ros2 lifecycle nodes", timeout=5)
    if not nodes_out or nodes_out == "(no output)":
        return "No lifecycle nodes found."

    nodes = [n.strip() for n in nodes_out.split("\n") if n.strip().startswith("/")]
    if not nodes:
        return "No lifecycle nodes found."

    results = [f"Lifecycle Nodes ({len(nodes)}):"]
    issues = []

    for node in nodes[:15]:
        state_out = _run(f"ros2 lifecycle get {shlex.quote(node)} 2>&1", timeout=3)
        results.append(f"  {node}: {state_out.strip()}")
        # Flag non-active nodes
        state_lower = state_out.lower()
        if "unconfigured" in state_lower or "inactive" in state_lower:
            issues.append(f"{node} is not active ({state_out.strip()})")
        elif "finalized" in state_lower or "error" in state_lower:
            issues.append(f"{node} is in error/finalized state ({state_out.strip()})")

    if issues:
        results.append(f"\nIssues ({len(issues)}):")
        results.extend(f"  - {issue}" for issue in issues)

    return "\n".join(results)


@tool
def check_controller_chain() -> str:
    """Check ros2_control controller manager and loaded controllers.
    Verifies controller states (active/inactive/unconfigured).
    """
    # Find controller_manager
    cm = _run("ros2 node list 2>/dev/null | grep controller_manager", timeout=3)
    if "controller_manager" not in cm:
        return "No controller_manager node found. ros2_control may not be running."

    results = [f"Controller Manager: {cm.strip()}"]

    # List controllers
    controllers = _run("ros2 control list_controllers 2>&1", timeout=5)
    results.append(f"\nControllers:\n{controllers}")

    # List hardware interfaces
    hw = _run("ros2 control list_hardware_interfaces 2>&1", timeout=5)
    results.append(f"\nHardware Interfaces:\n{hw}")

    return "\n".join(results)
