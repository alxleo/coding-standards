# coding-standards

Follow the [Markdown writing convention](README.md#docs). Run `just check` before pushing.

The [stock workflow](.github/workflows/stock-lint.yml) checks out [the composite action](stock/action.yml) at the same revision. Keep scanner versions in [the image lock](stock/Dockerfile.images) aligned with [the file selectors](stock/file-selectors.json). Exercise changes with the [scanner contracts](stock/tests/test_contract.py).

## Key constraints

- Prefix Semgrep rule IDs with `coding-standards.` so consumers can use predictable `--exclude-rule` values. The [Semgrep validation hook](lint-configs/.pre-commit-config.yaml#L151) checks rule syntax and tests.
- Keep consumer linter configs under `LINTER_RULES_PATH`. Keep `.editorconfig` at the repository root for directory-based discovery.
- Pass scanner Git settings through `GIT_CONFIG_COUNT` and its key/value environment variables. Isolate global Git configuration in [tests](test/conftest.py).
- Treat consumer files as read-only during scans. Use temporary copies for tools that modify files unless the caller explicitly requests fixes in image mode.

## Orca workspaces

For isolated or overnight work, check the current execution host before starting a new workspace. See the [workspace setup](README.md#orca-workspaces) and [recipe](orca.yaml).

| Context | Action |
| --- | --- |
| Local Docker over SSH | Choose **Run on → Local Docker over SSH** (`docker-ssh`) for a fresh checkout. The recipe supplies `OPENAI_BASE_URL` and `OPENAI_API_KEY` for LiteLLM. Keep credentials out of logs and files. |
| Docker Sandboxes (`sbx`) | Use the project's configured [Orca SSH target](https://docs.docker.com/sandboxes-cli/integrations/orca/) when available. Check the sandbox's own Git and model access. For unattended work, verify [detached mode](https://docs.docker.com/sandboxes-cli/usage/#keep-a-sandbox-running-in-the-background) before disconnecting. |
| Inside either environment | Work in the current Git worktree. Check which coding CLI and model are available. Keep the Mac and workspace awake, use tmux for long jobs and push work you want to keep before deletion. |
