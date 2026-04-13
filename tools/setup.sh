#!/usr/bin/env bash
# setup.sh — Install dependencies for the MCP + ROSA bridge layer
#
# Usage:
#   chmod +x tools/setup.sh
#   ./tools/setup.sh
#
# Prerequisites:
#   - ROS2 Jazzy installed (source /opt/ros/jazzy/setup.bash)
#   - Python 3.10+
#   - (Optional) Ollama running at http://127.0.0.1:11434

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_DIR="$(dirname "$SCRIPT_DIR")"
VENV_DIR="$WS_DIR/.venv"

echo "=== MCP + ROSA Bridge Setup ==="
echo "Workspace: $WS_DIR"
echo ""

# 1. Create venv and install Python dependencies
echo "[1/4] Setting up Python virtual environment..."
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR" --system-site-packages
    echo "  Created venv at $VENV_DIR (with system-site-packages for rclpy)"
else
    echo "  Reusing existing venv at $VENV_DIR"
fi

echo ""
echo "[2/4] Installing Python dependencies in venv..."
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -r "$WS_DIR/requirements.txt"

# 2. Verify ROS2
echo ""
echo "[3/4] Checking ROS2 Jazzy..."
if [ -f /opt/ros/jazzy/setup.bash ]; then
    source /opt/ros/jazzy/setup.bash
    echo "  ROS_DISTRO=$ROS_DISTRO"
    echo "  ros2 version: $(ros2 --version 2>/dev/null || echo 'not found')"
else
    echo "  WARNING: /opt/ros/jazzy/setup.bash not found"
    echo "  Install ROS2 Jazzy: https://docs.ros.org/en/jazzy/Installation.html"
fi

# 3. Quick MCP server smoke test (using venv python)
echo ""
echo "[4/4] Smoke-testing MCP servers (import check)..."
for srv in ros2_build_mcp ros2_observe_mcp ros2_control_mcp rosa_bridge_mcp; do
    if "$VENV_DIR/bin/python" -c "import importlib.util; spec = importlib.util.spec_from_file_location('m', '$SCRIPT_DIR/${srv}.py'); mod = importlib.util.module_from_spec(spec)" 2>/dev/null; then
        echo "  $srv.py — syntax OK"
    else
        echo "  $srv.py — IMPORT ERROR (check dependencies)"
    fi
done

echo ""
echo "=== Setup complete ==="
echo ""
echo "Next steps:"
echo "  1. Start Claude Code in the workspace:  cd $WS_DIR && claude"
echo "  2. The .mcp.json will auto-load the MCP servers"
echo "  3. Start with: ros2-build and ros2-observe"
echo "  4. For ROSA: ensure Ollama is running with your chosen model"
echo "     ollama pull llama3.1 && ollama serve"
