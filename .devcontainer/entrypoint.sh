#!/bin/bash
# Ensure non-zero exit code if any command fails.
set -e

# Start tailscaled in the background
echo "Starting tailscaled in background..."
/usr/sbin/tailscaled --state=/var/lib/tailscale/tailscaled.state --socket=/var/run/tailscale/tailscaled.sock &
echo "tailscaled started (PID: $!)"

# Connect to tailnet
echo "Bringing Tailscale up..."
export PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# Ensure PLAYWRIGHT_BROWSERS_PATH is available in all shells
if ! grep -q "PLAYWRIGHT_BROWSERS_PATH" /home/devuser/.bashrc; then
    echo "export PLAYWRIGHT_BROWSERS_PATH=/ms-playwright" >> /home/devuser/.bashrc
fi
echo "If you are running this for the first time, please open the URL that appears in the logs to authenticate."
( sleep 5 && /usr/bin/tailscale up --hostname="vnc-docker-container" --advertise-tags="tag:vnc-container" --accept-routes --accept-dns --advertise-exit-node --netfilter-mode=off --ssh ) &
echo "tailscale up initiated in background"

# Fix permissions for GitHub CLI config
echo "Fixing GitHub CLI config permissions..."
mkdir -p /home/devuser/.config/gh
chown -R devuser:devuser /home/devuser/.config/gh
echo "GitHub CLI config permissions fixed."

# Fix workspace permissions
echo "Fixing workspace permissions (selective)..."
# Avoid recursive chown on the entire workspace if possible, as it's very slow.
# Instead, just ensure the top-level directory is owned by devuser, or let the user handle it.
chown devuser:devuser /home/devuser/workspace || true
# For .local and .cache, only chown if they exist and are not already owned by devuser
[ -d /home/devuser/.local ] && chown -R devuser:devuser /home/devuser/.local || true
[ -d /home/devuser/.cache ] && chown -R devuser:devuser /home/devuser/.cache || true
echo "Workspace permissions fixed."

# Setup GitHub CLI and Git user info synchronously
echo "Configuring Git credentials and user info..."
sudo -u devuser /bin/bash -c "
    # Ensure .gitconfig exists
    touch /home/devuser/.gitconfig

    # Setup GitHub CLI as git credential helper
    gh auth setup-git

    # Set default git user info if not already set
    if ! git config --global user.name > /dev/null; then
        git config --global user.name \"devuser\"
    fi
    if ! git config --global user.email > /dev/null; then
        git config --global user.email \"devuser@example.com\"
    fi
"
echo "Git configuration complete."


# Apply VS Code settings
echo "Applying VS Code settings..."
/usr/local/bin/apply-vscode-settings.sh

# Start VS Code Web (serve-web)
echo "Starting VS Code Web..."
sudo -u devuser nohup /usr/bin/code-web serve-web --host 0.0.0.0 --port 8000 --without-connection-token --accept-server-license-terms > /home/devuser/vscode-web.log 2>&1 &
echo "VS Code Web started."

# Keep the container alive
exec sleep infinity
