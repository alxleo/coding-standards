FROM node:24.22.2-trixie-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /usr/local/bin/
COPY --from=openpolicyagent/conftest:v0.71.1 /conftest /usr/local/bin/
RUN apt-get update && apt-get install -y --no-install-recommends \
      'ca-certificates=20250419*' 'curl=8.14.*' 'git=1:2.47.*' \
      'openssh-server=1:10.0p1-*' 'python3=3.13.*' 'ripgrep=14.1.*' 'tmux=3.5a-*' \
    && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* \
    && UV_TOOL_BIN_DIR=/usr/local/bin UV_TOOL_DIR=/opt/uv-tools \
       uv tool install --no-cache rust-just==1.57.0 \
    && install -d -o node -g node /workspace /home/node/.ssh \
    && install -d /run/sshd

COPY start.sh /usr/local/bin/orca-docker-ssh-entrypoint
ENTRYPOINT ["/usr/local/bin/orca-docker-ssh-entrypoint"]
