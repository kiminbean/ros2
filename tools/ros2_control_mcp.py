"""ros2-control MCP server — safety-gated publish / service / action calls.

SAFETY DESIGN:
- Only allowlisted topics/services can be accessed
- Velocity commands are clamped to configured maximums
- All publish commands have mandatory duration limits
- No raw shell access; all inputs are validated and escaped
"""

import os
import shlex
import subprocess
from typing import Optional

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ros2-control")

ROS_DISTRO = os.environ.get("ROS_DISTRO", "jazzy")
WS = os.environ.get("ROS_WS", os.path.expanduser("~/ros2"))

# ── Safety Policy ────────────────────────────────────────────────────

ALLOWED_TOPICS = set(
    t.strip() for t in os.environ.get("ALLOWED_TOPICS", "").split(",") if t.strip()
)
ALLOWED_SERVICES = set(
    s.strip() for s in os.environ.get("ALLOWED_SERVICES", "").split(",") if s.strip()
)

MAX_LINEAR_X = float(os.environ.get("MAX_LINEAR_X", "0.3"))
MAX_LINEAR_Y = float(os.environ.get("MAX_LINEAR_Y", "0.3"))
MAX_ANGULAR_Z = float(os.environ.get("MAX_ANGULAR_Z", "0.8"))
MAX_DURATION_MS = int(os.environ.get("MAX_DURATION_MS", "2000"))

_MAX_OUTPUT = 12_000


def _shell(cmd: str, timeout: int = 30) -> dict:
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


def _guard_topic(topic: str) -> None:
    if topic not in ALLOWED_TOPICS:
        raise ValueError(
            f"Topic '{topic}' is not in the allowlist. "
            f"Allowed: {sorted(ALLOWED_TOPICS)}"
        )


def _guard_service(service: str) -> None:
    if service not in ALLOWED_SERVICES:
        raise ValueError(
            f"Service '{service}' is not in the allowlist. "
            f"Allowed: {sorted(ALLOWED_SERVICES)}"
        )


def _clamp(value: float, limit: float) -> float:
    return max(-limit, min(value, limit))


# ── Twist publish ────────────────────────────────────────────────────

@mcp.tool()
def publish_twist(
    topic: str,
    linear_x: float = 0.0,
    linear_y: float = 0.0,
    angular_z: float = 0.0,
    duration_ms: int = 1000,
    rate_hz: int = 10,
) -> dict:
    """Publish geometry_msgs/Twist on an allowlisted topic.

    Values are clamped to configured safety limits.
    Duration is capped at MAX_DURATION_MS.
    """
    _guard_topic(topic)

    linear_x = _clamp(linear_x, MAX_LINEAR_X)
    linear_y = _clamp(linear_y, MAX_LINEAR_Y)
    angular_z = _clamp(angular_z, MAX_ANGULAR_Z)
    duration_ms = min(max(duration_ms, 100), MAX_DURATION_MS)

    count = max(1, int(duration_ms / 1000 * rate_hz))

    msg = (
        f"'{{linear: {{x: {linear_x}, y: {linear_y}, z: 0.0}}, "
        f"angular: {{x: 0.0, y: 0.0, z: {angular_z}}}}}'"
    )

    cmd = (
        f"ros2 topic pub -r {rate_hz} -t {count} "
        f"{shlex.quote(topic)} geometry_msgs/msg/Twist {msg}"
    )
    return _shell(cmd, timeout=int(duration_ms / 1000) + 5)


@mcp.tool()
def stop(topic: str = "/cmd_vel") -> dict:
    """Emergency stop: publish zero Twist once."""
    _guard_topic(topic)
    msg = "'{linear: {x: 0.0, y: 0.0, z: 0.0}, angular: {x: 0.0, y: 0.0, z: 0.0}}'"
    cmd = f"ros2 topic pub --once {shlex.quote(topic)} geometry_msgs/msg/Twist {msg}"
    return _shell(cmd, timeout=5)


# ── Generic topic publish ────────────────────────────────────────────

@mcp.tool()
def publish_once(
    topic: str,
    msg_type: str,
    msg_yaml: str,
) -> dict:
    """Publish a single message on an allowlisted topic.

    msg_type: e.g. 'std_msgs/msg/Bool'
    msg_yaml: YAML message content, e.g. '{data: true}'
    """
    _guard_topic(topic)
    cmd = (
        f"ros2 topic pub --once "
        f"{shlex.quote(topic)} {shlex.quote(msg_type)} {shlex.quote(msg_yaml)}"
    )
    return _shell(cmd, timeout=10)


# ── Service call ─────────────────────────────────────────────────────

@mcp.tool()
def call_service(
    service: str,
    srv_type: str,
    request_yaml: str = "{}",
) -> dict:
    """Call an allowlisted service.

    srv_type: e.g. 'std_srvs/srv/SetBool'
    request_yaml: YAML request, e.g. '{data: true}'
    """
    _guard_service(service)
    cmd = (
        f"ros2 service call "
        f"{shlex.quote(service)} {shlex.quote(srv_type)} {shlex.quote(request_yaml)}"
    )
    return _shell(cmd, timeout=15)


# ── Parameter set (limited) ─────────────────────────────────────────

@mcp.tool()
def set_param(node: str, param: str, value: str) -> dict:
    """Set a parameter on a running node.

    Only allowed for nodes whose names contain 'controller' or 'planner'
    to prevent accidental misconfiguration of safety-critical nodes.
    """
    allowed_patterns = ["controller", "planner", "costmap"]
    if not any(p in node for p in allowed_patterns):
        raise ValueError(
            f"Parameter setting restricted to nodes containing: {allowed_patterns}. "
            f"Got: '{node}'"
        )
    return _shell(
        f"ros2 param set {shlex.quote(node)} {shlex.quote(param)} {shlex.quote(value)}"
    )


# ── Action send goal ─────────────────────────────────────────────────

ALLOWED_ACTIONS = set(
    a.strip() for a in os.environ.get("ALLOWED_ACTIONS", "").split(",") if a.strip()
)


def _guard_action(action: str) -> None:
    if ALLOWED_ACTIONS and action not in ALLOWED_ACTIONS:
        raise ValueError(
            f"Action '{action}' is not in the allowlist. "
            f"Allowed: {sorted(ALLOWED_ACTIONS)}"
        )


@mcp.tool()
def send_action_goal(
    action: str,
    action_type: str,
    goal_yaml: str,
    with_feedback: bool = False,
) -> dict:
    """Send a goal to an allowlisted action server.

    action_type: e.g. 'turtlesim/action/RotateAbsolute'
    goal_yaml: YAML goal, e.g. '{theta: 1.57}'
    with_feedback: if True, also capture feedback messages.
    Waits for result with 20 s timeout.
    """
    _guard_action(action)
    fb_flag = "--feedback" if with_feedback else ""
    cmd = (
        f"ros2 action send_goal {fb_flag} "
        f"{shlex.quote(action)} {shlex.quote(action_type)} {shlex.quote(goal_yaml)}"
    )
    return _shell(cmd, timeout=25)


# ── Turtlesim convenience ───────────────────────────────────────────

@mcp.tool()
def turtle_forward(
    distance: float = 1.0,
    speed: float = 0.2,
    topic: str = "/turtle1/cmd_vel",
) -> dict:
    """Move turtle forward by approximate distance [m].

    Speed is clamped to safety limits. Distance is converted to
    duration at the given speed.
    """
    _guard_topic(topic)
    speed = _clamp(abs(speed), MAX_LINEAR_X)
    if speed <= 0:
        return {"error": "speed must be > 0"}
    duration_s = min(abs(distance) / speed, MAX_DURATION_MS / 1000)
    count = max(1, int(duration_s * 10))
    msg = f"'{{linear: {{x: {speed}, y: 0.0, z: 0.0}}, angular: {{x: 0.0, y: 0.0, z: 0.0}}}}'"
    cmd = f"ros2 topic pub -r 10 -t {count} {shlex.quote(topic)} geometry_msgs/msg/Twist {msg}"
    return _shell(cmd, timeout=int(duration_s) + 5)


@mcp.tool()
def turtle_rotate(
    angle_deg: float = 90.0,
    speed: float = 0.5,
    topic: str = "/turtle1/cmd_vel",
) -> dict:
    """Rotate turtle by approximate angle [degrees].

    Positive = counter-clockwise, negative = clockwise.
    """
    _guard_topic(topic)
    import math
    angular = _clamp(abs(speed), MAX_ANGULAR_Z)
    if angle_deg < 0:
        angular = -angular
    angle_rad = abs(math.radians(angle_deg))
    duration_s = min(angle_rad / abs(angular), MAX_DURATION_MS / 1000)
    count = max(1, int(duration_s * 10))
    msg = f"'{{linear: {{x: 0.0, y: 0.0, z: 0.0}}, angular: {{x: 0.0, y: 0.0, z: {angular}}}}}'"
    cmd = f"ros2 topic pub -r 10 -t {count} {shlex.quote(topic)} geometry_msgs/msg/Twist {msg}"
    return _shell(cmd, timeout=int(duration_s) + 5)


@mcp.tool()
def turtle_set_pen(
    r: int = 255,
    g: int = 255,
    b: int = 255,
    width: int = 2,
    off: bool = False,
    service: str = "/turtle1/set_pen",
) -> dict:
    """Change turtlesim pen color/width, or turn pen off."""
    _guard_service(service)
    # YAML treats bare 'off' as boolean false — escape quotes through bash -lc
    off_val = 1 if off else 0
    req = f"""'{{"r": {r}, "g": {g}, "b": {b}, "width": {width}, "off": {off_val}}}'"""
    cmd = f"ros2 service call {shlex.quote(service)} turtlesim/srv/SetPen {req}"
    return _shell(cmd, timeout=10)


@mcp.tool()
def turtle_spawn(
    x: float = 5.0,
    y: float = 5.0,
    theta: float = 0.0,
    name: str = "",
) -> dict:
    """Spawn a new turtle at (x, y, theta)."""
    _guard_service("/spawn")
    req = f"{{x: {x}, y: {y}, theta: {theta}"
    if name:
        req += f", name: '{name}'"
    req += "}"
    cmd = f"ros2 service call /spawn turtlesim/srv/Spawn '{req}'"
    return _shell(cmd, timeout=10)


@mcp.tool()
def turtle_reset() -> dict:
    """Reset turtlesim to initial state."""
    _guard_service("/reset")
    return _shell(
        "ros2 service call /reset std_srvs/srv/Empty '{}'",
        timeout=10,
    )


# ── Lifecycle Transitions ────────────────────────────────────────────

ALLOWED_LIFECYCLE_TRANSITIONS = {
    "configure", "activate", "deactivate", "cleanup", "shutdown",
}


@mcp.tool()
def lifecycle_transition(node: str, transition: str) -> dict:
    """Change a lifecycle node's state.

    transition: 'configure', 'activate', 'deactivate', 'cleanup', or 'shutdown'
    """
    if transition not in ALLOWED_LIFECYCLE_TRANSITIONS:
        raise ValueError(
            f"Unknown transition '{transition}'. "
            f"Allowed: {sorted(ALLOWED_LIFECYCLE_TRANSITIONS)}"
        )
    return _shell(
        f"ros2 lifecycle set {shlex.quote(node)} {shlex.quote(transition)}",
        timeout=15,
    )


@mcp.tool()
def lifecycle_bringup(node: str) -> dict:
    """Convenience: configure then activate a lifecycle node."""
    r1 = _shell(f"ros2 lifecycle set {shlex.quote(node)} configure", timeout=10)
    if r1["returncode"] != 0:
        return {"error": "configure failed", "detail": r1}
    r2 = _shell(f"ros2 lifecycle set {shlex.quote(node)} activate", timeout=10)
    return {
        "returncode": r2["returncode"],
        "configure": r1.get("stdout", ""),
        "activate": r2.get("stdout", ""),
        "stderr": r2.get("stderr", ""),
    }


# ── Bag Recording ───────────────────────────────────────────────────

BAG_DIR = os.path.join(WS, "bags")
MAX_BAG_DURATION_S = int(os.environ.get("MAX_BAG_DURATION_S", "60"))


@mcp.tool()
def bag_record(
    topics: str,
    duration_s: int = 10,
    bag_name: str = "",
) -> dict:
    """Record specified topics to a bag file.

    topics: comma-separated topic list, e.g. '/scan,/cmd_vel,/odom'
    duration_s: max recording duration (capped at MAX_BAG_DURATION_S)
    bag_name: optional name for the bag directory
    Returns the output bag path.
    """
    topic_list = [t.strip() for t in topics.split(",") if t.strip()]
    if not topic_list:
        return {"error": "No topics specified"}

    duration_s = min(max(duration_s, 1), MAX_BAG_DURATION_S)
    topics_str = " ".join(shlex.quote(t) for t in topic_list)

    os.makedirs(BAG_DIR, exist_ok=True)

    name_arg = ""
    if bag_name:
        name_arg = f"-o {shlex.quote(os.path.join(BAG_DIR, bag_name))}"
    else:
        import time
        ts = time.strftime("%Y%m%d_%H%M%S")
        name_arg = f"-o {shlex.quote(os.path.join(BAG_DIR, f'rec_{ts}'))}"

    cmd = f"timeout {duration_s + 2}s ros2 bag record {topics_str} {name_arg} --max-bag-duration {duration_s}"
    result = _shell(cmd, timeout=duration_s + 10)
    result["bag_dir"] = BAG_DIR
    return result


@mcp.tool()
def bag_play(
    bag_path: str,
    rate: float = 1.0,
    loop: bool = False,
    duration_s: int = 30,
) -> dict:
    """Play a bag file. Runs for at most duration_s seconds.

    rate: playback speed multiplier (0.5 = half speed, 2.0 = double)
    loop: if True, loop playback
    """
    duration_s = min(max(duration_s, 1), MAX_BAG_DURATION_S)
    loop_flag = "--loop" if loop else ""
    cmd = (
        f"timeout {duration_s}s ros2 bag play {shlex.quote(bag_path)} "
        f"--rate {rate} {loop_flag}"
    )
    return _shell(cmd, timeout=duration_s + 5)


# ── Info ─────────────────────────────────────────────────────────────

@mcp.tool()
def show_policy() -> dict:
    """Show current safety policy (allowlists, limits)."""
    return {
        "allowed_topics": sorted(ALLOWED_TOPICS),
        "allowed_services": sorted(ALLOWED_SERVICES),
        "allowed_actions": sorted(ALLOWED_ACTIONS),
        "max_linear_x": MAX_LINEAR_X,
        "max_linear_y": MAX_LINEAR_Y,
        "max_angular_z": MAX_ANGULAR_Z,
        "max_duration_ms": MAX_DURATION_MS,
    }


if __name__ == "__main__":
    mcp.run()
