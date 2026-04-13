"""ros2-observe MCP server — read-only ROS2 graph introspection.

This server NEVER publishes, calls services, or mutates state.
All tools are pure queries against the running ROS2 system.
"""

import os
import shlex
import subprocess
from typing import Optional

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ros2-observe")

ROS_DISTRO = os.environ.get("ROS_DISTRO", "jazzy")
WS = os.environ.get("ROS_WS", os.path.expanduser("~/ros2"))
_MAX_OUTPUT = 12_000


def _shell(cmd: str, timeout: int = 10) -> dict:
    preamble = (
        f"source /opt/ros/{ROS_DISTRO}/setup.bash && "
        f"cd {shlex.quote(WS)} && "
        "{ [ -f install/setup.bash ] && source install/setup.bash; } 2>/dev/null; "
    )
    proc = subprocess.run(
        ["bash", "-lc", preamble + cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return {
        "returncode": proc.returncode,
        "stdout": proc.stdout[-_MAX_OUTPUT:],
        "stderr": proc.stderr[-_MAX_OUTPUT:],
    }


# ── Nodes ────────────────────────────────────────────────────────────

@mcp.tool()
def list_nodes() -> dict:
    """List all active ROS2 nodes."""
    return _shell("ros2 node list")


@mcp.tool()
def node_info(node: str) -> dict:
    """Show subscribers, publishers, services, actions for a node."""
    return _shell(f"ros2 node info {shlex.quote(node)}")


# ── Topics ───────────────────────────────────────────────────────────

@mcp.tool()
def list_topics() -> dict:
    """List all active topics with types."""
    return _shell("ros2 topic list -t")


@mcp.tool()
def topic_info(topic: str) -> dict:
    """Verbose info for a topic (type, QoS, publishers, subscribers)."""
    return _shell(f"ros2 topic info {shlex.quote(topic)} -v")


@mcp.tool()
def topic_hz(topic: str, window: int = 20) -> dict:
    """Measure publish rate of a topic (3 s sample)."""
    return _shell(
        f"timeout 3s ros2 topic hz {shlex.quote(topic)} -w {window}",
        timeout=5,
    )


@mcp.tool()
def topic_echo_once(topic: str) -> dict:
    """Capture a single message from a topic (3 s timeout)."""
    return _shell(
        f"timeout 3s ros2 topic echo --once {shlex.quote(topic)}",
        timeout=5,
    )


@mcp.tool()
def topic_echo_n(topic: str, count: int = 5) -> dict:
    """Capture up to *count* messages (max 10, 5 s timeout)."""
    n = min(count, 10)
    return _shell(
        f"timeout 5s ros2 topic echo {shlex.quote(topic)} --max-wait-time 5 | head -n {n * 20}",
        timeout=7,
    )


# ── Services ─────────────────────────────────────────────────────────

@mcp.tool()
def list_services() -> dict:
    """List all active services with types."""
    return _shell("ros2 service list -t")


@mcp.tool()
def service_type(service: str) -> dict:
    """Show the interface type of a service."""
    return _shell(f"ros2 service type {shlex.quote(service)}")


# ── Actions ──────────────────────────────────────────────────────────

@mcp.tool()
def list_actions() -> dict:
    """List all active actions with types."""
    return _shell("ros2 action list -t")


@mcp.tool()
def action_info(action: str) -> dict:
    """Show details of an action (clients, servers)."""
    return _shell(f"ros2 action info {shlex.quote(action)}")


# ── Parameters ───────────────────────────────────────────────────────

@mcp.tool()
def list_params(node: str) -> dict:
    """List all parameters of a node."""
    return _shell(f"ros2 param list {shlex.quote(node)}")


@mcp.tool()
def get_param(node: str, param: str) -> dict:
    """Get a specific parameter value from a node."""
    return _shell(f"ros2 param get {shlex.quote(node)} {shlex.quote(param)}")


@mcp.tool()
def dump_params(node: str) -> dict:
    """Dump all parameters of a node as YAML."""
    return _shell(f"ros2 param dump {shlex.quote(node)}")


# ── Interfaces ───────────────────────────────────────────────────────

@mcp.tool()
def show_interface(interface_name: str) -> dict:
    """Show the definition of a msg/srv/action interface."""
    return _shell(f"ros2 interface show {shlex.quote(interface_name)}")


@mcp.tool()
def list_interfaces(kind: str = "msg") -> dict:
    """List available interfaces. kind: 'msg', 'srv', or 'action'."""
    if kind not in ("msg", "srv", "action"):
        return {"error": "kind must be 'msg', 'srv', or 'action'"}
    return _shell(f"ros2 interface list -m" if kind == "msg" else
                  f"ros2 interface list -s" if kind == "srv" else
                  f"ros2 interface list -a")


# ── TF ───────────────────────────────────────────────────────────────

@mcp.tool()
def tf_echo(source_frame: str, target_frame: str) -> dict:
    """Echo the transform between two frames (3 s sample)."""
    return _shell(
        f"timeout 3s ros2 run tf2_ros tf2_echo {shlex.quote(source_frame)} {shlex.quote(target_frame)}",
        timeout=5,
    )


@mcp.tool()
def tf_tree() -> dict:
    """Generate TF tree as text (view_frames produces PDF, we list frames)."""
    return _shell("ros2 run tf2_tools view_frames --ros-args 2>&1; cat frames.gv 2>/dev/null || echo 'No TF data'",
                  timeout=10)


# ── Lifecycle ────────────────────────────────────────────────────────

@mcp.tool()
def lifecycle_nodes() -> dict:
    """List lifecycle (managed) nodes."""
    return _shell("ros2 lifecycle nodes")


@mcp.tool()
def lifecycle_get_state(node: str) -> dict:
    """Get the current lifecycle state of a managed node."""
    return _shell(f"ros2 lifecycle get {shlex.quote(node)}")


@mcp.tool()
def lifecycle_get_available(node: str) -> dict:
    """List available lifecycle transitions for a node."""
    return _shell(f"ros2 lifecycle list {shlex.quote(node)}")


# ── Components ───────────────────────────────────────────────────────

@mcp.tool()
def component_list(container: str = "") -> dict:
    """List loaded components. If container is given, list only that container."""
    if container:
        return _shell(f"ros2 component list {shlex.quote(container)}")
    return _shell("ros2 component list")


# ── Image / Camera ──────────────────────────────────────────────────

@mcp.tool()
def list_image_topics() -> dict:
    """Find all topics that carry image data (sensor_msgs/Image or CompressedImage)."""
    return _shell(
        "ros2 topic list -t | grep -iE 'sensor_msgs/msg/(Image|CompressedImage)'"
    )


@mcp.tool()
def capture_image(
    topic: str,
    output_path: str = "/tmp/ros2_capture.png",
) -> dict:
    """Save one frame from an image topic as a PNG file.

    Uses cv_bridge + rclpy to grab a single message and write it.
    Returns the file path on success.
    """
    script = f'''
import rclpy, sys
from rclpy.node import Node
from sensor_msgs.msg import Image, CompressedImage
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
import cv2, numpy as np

class Grabber(Node):
    def __init__(self):
        super().__init__("image_grabber")
        qos = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT,
                         durability=DurabilityPolicy.VOLATILE, depth=1)
        self.done = False
        # Try raw Image first
        self.sub = self.create_subscription(Image, "{topic}", self.cb, qos)
        self.timer = self.create_timer(5.0, self.timeout)

    def cb(self, msg):
        if self.done:
            return
        self.done = True
        if msg.encoding in ("bgr8", "rgb8", "mono8", "8UC3", "8UC1"):
            dtype = np.uint8
        elif msg.encoding in ("16UC1", "mono16"):
            dtype = np.uint16
        else:
            dtype = np.uint8
        channels = 3 if "rgb" in msg.encoding or "bgr" in msg.encoding or "8UC3" in msg.encoding else 1
        shape = (msg.height, msg.width, channels) if channels > 1 else (msg.height, msg.width)
        img = np.frombuffer(msg.data, dtype=dtype).reshape(shape)
        if "rgb" in msg.encoding:
            img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
        cv2.imwrite("{output_path}", img)
        print(f"saved {output_path} ({{msg.width}}x{{msg.height}}, {{msg.encoding}})")
        raise SystemExit(0)

    def timeout(self):
        if not self.done:
            print("timeout: no image received in 5s", file=sys.stderr)
            raise SystemExit(1)

rclpy.init()
try:
    rclpy.spin(Grabber())
except SystemExit:
    pass
finally:
    rclpy.shutdown()
'''
    cmd = f"python3 -c {shlex.quote(script)}"
    result = _shell(cmd, timeout=10)
    if result["returncode"] == 0:
        result["image_path"] = output_path
    return result


@mcp.tool()
def image_topic_info(topic: str) -> dict:
    """Get detailed info about an image topic: encoding, resolution,
    frame rate, and QoS settings.
    """
    info = _shell(f"ros2 topic info {shlex.quote(topic)} -v", timeout=5)
    hz = _shell(f"timeout 3s ros2 topic hz {shlex.quote(topic)} -w 5 2>&1 | tail -3", timeout=5)
    # Echo one message to get encoding and dimensions (header only)
    echo = _shell(
        f"timeout 3s ros2 topic echo --once --no-arr {shlex.quote(topic)} 2>/dev/null | head -10",
        timeout=5,
    )
    return {
        "returncode": 0,
        "info": info.get("stdout", ""),
        "hz": hz.get("stdout", ""),
        "sample": echo.get("stdout", ""),
    }


# ── Bag Files ────────────────────────────────────────────────────────

@mcp.tool()
def bag_info(bag_path: str) -> dict:
    """Show metadata for a rosbag2 file (duration, topics, message counts)."""
    return _shell(f"ros2 bag info {shlex.quote(bag_path)}", timeout=15)


@mcp.tool()
def bag_list_topics(bag_path: str) -> dict:
    """List all topics recorded in a bag file with message types and counts."""
    return _shell(f"ros2 bag info {shlex.quote(bag_path)} 2>/dev/null | grep -E 'Topic:|Count:'", timeout=15)


@mcp.tool()
def bag_list_dir(directory: str = ".") -> dict:
    """Find all rosbag2 directories/files under the given path."""
    return _shell(
        f"find {shlex.quote(directory)} -maxdepth 3 -name 'metadata.yaml' -printf '%h\\n' 2>/dev/null | sort",
        timeout=10,
    )


# ── Graph / Computation ─────────────────────────────────────────────

@mcp.tool()
def graph_summary() -> dict:
    """Get a summary of the ROS2 computation graph:
    node count, topic count, service count, action count.
    """
    nodes = _shell("ros2 node list 2>/dev/null | wc -l", timeout=5)
    topics = _shell("ros2 topic list 2>/dev/null | wc -l", timeout=5)
    services = _shell("ros2 service list 2>/dev/null | wc -l", timeout=5)
    actions = _shell("ros2 action list 2>/dev/null | wc -l", timeout=5)
    return {
        "returncode": 0,
        "nodes": nodes.get("stdout", "").strip(),
        "topics": topics.get("stdout", "").strip(),
        "services": services.get("stdout", "").strip(),
        "actions": actions.get("stdout", "").strip(),
    }


@mcp.tool()
def rosout_grep(pattern: str, count: int = 20) -> dict:
    """Search recent /rosout messages for a pattern (regex).

    Captures up to *count* matching log lines (5 s timeout).
    Useful for finding errors/warnings across all nodes.
    """
    n = min(count, 50)
    return _shell(
        f"timeout 5s ros2 topic echo /rosout rcl_interfaces/msg/Log "
        f"--no-arr 2>/dev/null | grep -iE {shlex.quote(pattern)} | head -n {n}",
        timeout=7,
    )


if __name__ == "__main__":
    mcp.run()
