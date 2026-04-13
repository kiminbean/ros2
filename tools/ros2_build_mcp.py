"""ros2-build MCP server — colcon build, test, run, launch wrapper.

Read-write layer: builds packages and launches nodes.
All commands run in a sourced ROS2 shell.
"""

import os
import shlex
import subprocess
from typing import Optional

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ros2-build")

ROS_DISTRO = os.environ.get("ROS_DISTRO", "jazzy")
WS = os.environ.get("ROS_WS", os.path.expanduser("~/ros2"))

# Output truncation limit (characters) to keep MCP responses manageable
_MAX_OUTPUT = 12_000


def _shell(cmd: str, timeout: int = 120) -> dict:
    """Run *cmd* inside a fully-sourced ROS2 + workspace shell."""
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


# ── Build ────────────────────────────────────────────────────────────

@mcp.tool()
def build(
    packages: Optional[str] = None,
    cmake_args: str = "-DCMAKE_BUILD_TYPE=Release",
) -> dict:
    """colcon build. *packages*: comma-separated list or empty for all."""
    cmd = "colcon build --symlink-install"
    if cmake_args:
        cmd += f" --cmake-args {cmake_args}"
    if packages:
        pkgs = " ".join(p.strip() for p in packages.split(","))
        cmd += f" --packages-select {pkgs}"
    return _shell(cmd, timeout=300)


@mcp.tool()
def build_up_to(package: str) -> dict:
    """colcon build --packages-up-to <package> (includes dependencies)."""
    return _shell(
        f"colcon build --symlink-install --packages-up-to {shlex.quote(package)}",
        timeout=300,
    )


@mcp.tool()
def clean_build(packages: Optional[str] = None) -> dict:
    """Remove build/install/log dirs (or per-package) then rebuild."""
    if packages:
        pkgs = [p.strip() for p in packages.split(",")]
        rm_dirs = " ".join(
            f"build/{p} install/{p}" for p in pkgs
        )
        cmd = f"rm -rf {rm_dirs} && colcon build --symlink-install --packages-select {' '.join(pkgs)}"
    else:
        cmd = "rm -rf build/ install/ log/ && colcon build --symlink-install"
    return _shell(cmd, timeout=300)


# ── Test ─────────────────────────────────────────────────────────────

@mcp.tool()
def test(packages: Optional[str] = None) -> dict:
    """colcon test, then return test-result summary."""
    cmd = "colcon test"
    if packages:
        pkgs = " ".join(p.strip() for p in packages.split(","))
        cmd += f" --packages-select {pkgs}"
    cmd += " && colcon test-result --verbose"
    return _shell(cmd, timeout=300)


# ── Run / Launch ─────────────────────────────────────────────────────

@mcp.tool()
def run_node(package: str, executable: str, args: str = "") -> dict:
    """ros2 run <package> <executable> [args].

    Runs with a 30 s timeout so the tool call returns.
    For long-running nodes use *launch* instead.
    """
    cmd = f"timeout 30s ros2 run {shlex.quote(package)} {shlex.quote(executable)}"
    if args:
        cmd += f" {args}"
    return _shell(cmd, timeout=35)


@mcp.tool()
def launch(
    package: str,
    launch_file: str,
    launch_args: str = "",
) -> dict:
    """ros2 launch <package> <launch_file> [args].

    Runs with a 30 s timeout to capture initial output.
    """
    cmd = f"timeout 30s ros2 launch {shlex.quote(package)} {shlex.quote(launch_file)}"
    if launch_args:
        cmd += f" {launch_args}"
    return _shell(cmd, timeout=35)


# ── Utility ──────────────────────────────────────────────────────────

@mcp.tool()
def rosdep_install() -> dict:
    """Install missing dependencies via rosdep."""
    return _shell(
        f"rosdep install --from-paths src --ignore-src -r -y",
        timeout=120,
    )


@mcp.tool()
def doctor() -> dict:
    """ros2 doctor --report for system-wide diagnostics."""
    return _shell("ros2 doctor --report", timeout=30)


if __name__ == "__main__":
    mcp.run()
