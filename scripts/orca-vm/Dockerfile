# workspace.py supplies the versions from stock/mise.toml.
ARG NODE_VERSION
ARG UV_VERSION
ARG CONFTEST_VERSION
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv
FROM openpolicyagent/conftest:v${CONFTEST_VERSION} AS conftest
FROM node:${NODE_VERSION}-trixie-slim

ARG JUST_VERSION
COPY --from=uv /uv /uvx /usr/local/bin/
COPY --from=conftest /conftest /usr/local/bin/
RUN apt-get update && apt-get install -y --no-install-recommends \
      'ca-certificates=20250419*' 'curl=8.14.*' 'git=1:2.47.*' \
      'openssh-server=1:10.0p1-*' 'python3=3.13.*' 'ripgrep=14.1.*' 'tmux=3.5a-*' \
    && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* \
    && UV_TOOL_BIN_DIR=/usr/local/bin UV_TOOL_DIR=/opt/uv-tools \
       uv tool install --no-cache "rust-just==${JUST_VERSION}" \
    && install -d -o node -g node /workspace /home/node/.ssh \
    && install -d /run/sshd

COPY start.sh /usr/local/bin/orca-docker-ssh-entrypoint
ENTRYPOINT ["/usr/local/bin/orca-docker-ssh-entrypoint"]
