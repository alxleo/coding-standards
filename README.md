# coding-standards

A drop-in MegaLinter image for amd64 and arm64. Run one Docker command to detect your stack and report findings offline.

## Option 1: Just Docker (local, no CI)

```bash
docker run --rm -v .:/tmp/lint ghcr.io/alxleo/coding-standards:latest
```

Results in `megalinter-reports/`. Auto-fix:

```bash
docker run --rm -v .:/tmp/lint ghcr.io/alxleo/coding-standards:latest fix
```

## Option 2: Justfile integration (local + CI)

```bash
curl -fsSL https://raw.githubusercontent.com/alxleo/coding-standards/main/consumer.just > consumer.just
echo 'import? "consumer.just"' >> justfile
just cs-init        # creates CI workflow + .gitignore
just cs-lint        # run locally
just cs-recommend   # what checks to enable for this repo
```

No `.mega-linter.yml` needed — the image auto-detects your stack.

## Skip build and lint on Markdown-only pull requests

Call [Pull request scope](.github/workflows/pr-scope.yml) from a job in your existing workflow. Pin `alxleo/coding-standards/.github/workflows/pr-scope.yml` to a reviewed commit and give the calling job `contents: read`.

Add the scope job to `needs` for checks independent of Markdown, such as workflow YAML lint. Set optional `runner` to reuse an existing Linux runner label.

Set `full-validation-paths` to a single-line JSON array of build inputs ending in `.md`. For a README declared in package metadata, use `'["README.md"]'`. A matching change runs full validation.

```yaml
needs: change-scope
if: ${{ !cancelled() && needs.change-scope.outputs.markdown-only != 'true' }}
```

Keep workflow triggers and job names so GitHub reports the same required checks. Skipped jobs satisfy required checks. Keep review and merge-policy jobs independent of the scope result.

Classification compares the tested merge commit with its first parent. Renames out of non-Markdown paths, empty diffs, non-PR events and classification failures all run full validation.

Run Markdown lint, text hygiene and secret scanning in both lanes. The default `cs-init` lint job includes these checks alongside other linters. Keep that job active on Markdown-only pull requests.

## What runs automatically

| Your repo has | Image runs |
|---|---|
| `*.py` | ruff, pyright, vulture, deptry, semgrep |
| `*.js`/`*.ts`/`*.tsx` | eslint, prettier, typescript, knip, oxlint |
| `*.sh` | shellcheck, shfmt |
| `*.md` | rumdl |
| `Dockerfile` | hadolint, dclint |
| `docker-compose.yml` | conftest (healthchecks, resource limits, security) |
| `*.tf` | tflint |
| `*.yml`/`*.yaml` | yamllint, prettier, v8r (schema validation) |
| `ansible/` | ansible-lint |
| `*.go` | golangci-lint |
| `package.json` | npm-audit, license-checker, knip, publint |
| `pyproject.toml` | deptry, import-linter |
| `.github/workflows/` | actionlint, zizmor |
| Repository-wide | Betterleaks (secrets), plus full Semgrep on scheduled and other non-PR runs |
| Any repo | repo-standards (tells you what's missing) |

## Add your own rules

- **`.semgrep/`** adds custom rules to a full Semgrep run in the coding-standards image.
- For a PR check with local Semgrep rules, use the stock per-linter workflow with `semgrep-config`. It checks eligible changed files and reports when it skips the scan.
- **`policy/`** plus `conftest.toml` adds custom structural validation policies.

## Customize

```
just cs-help              All commands + topics
just cs-help semgrep      Add custom rules
just cs-help conftest     Add custom policies
just cs-help ruff         Override Python config
just cs-help suppress     Suppress specific findings
just cs-help migrate      Get from 200 errors to green fast
just cs-help debug        Troubleshoot a failing linter
```

## Docs

Use one source line per Markdown paragraph and keep docs short. Use a table or diagram when it makes the answer easier to scan. Markdown lint allows full-width prose, and Prettier preserves the existing wrapping.

- `just cs-help <topic>` — progressive disclosure guides
- `just cs-catalog` — full check inventory (rendered at runtime)
- [Config decisions](docs/config-decisions.md) — every decision with rationale
