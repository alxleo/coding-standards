# coding-standards

Run [stock MegaLinter](.github/workflows/stock-lint.yml) with shared lint rules, workflow audits and Compose policies. The reusable workflow checks out its own policy revision alongside the caller's source.

## Add a workflow

Save this example as `.github/workflows/lint.yml`. Pin the workflow to a reviewed release commit for reproducible runs.

```yaml
name: Lint
on: [pull_request, push]
permissions:
  contents: read
jobs:
  lint:
    uses: alxleo/coding-standards/.github/workflows/stock-lint.yml@v1
    with:
      runner: ubuntu-24.04
```

| Input | Behavior |
| --- | --- |
| `runtime` | The default `per-linter` runs digest-pinned upstream images. Use `image` for the upstream Cupcake image and automatic fixes. |
| `consumer-config` | A repository-relative YAML file selects blocking linters and local settings in per-linter mode. The loader accepts an explicit `ENABLE_LINTERS` list or the [shared defaults](.mega-linter-default.yml). |
| `semgrep-config` | Run additional local rules. Pull requests skip the full shared Semgrep scan. |
| `pyright-project` | A uv project directory for Pyright. Set `venv` to `.venv` in the project's Pyright config. |

Replace calls to the former Docker action with the workflow above. Migrate custom descriptor checks separately. The [image lock](stock/Dockerfile.images) lists the available per-linter tools.

## Development

Run `just check` for the same pre-commit checks as CI. Run `just test-rego` with Conftest installed to verify the Compose policies. The [contract tests](stock/tests/test_contract.py) exercise real scanner images and Renovate dependency discovery in GitHub Actions.

## Docs

Use one source line per Markdown paragraph and keep docs short. Use a table or diagram when it makes the answer easier to scan. Markdown lint allows full-width prose, and Prettier preserves the existing wrapping.
