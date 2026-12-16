# coding-standards

Follow the [Markdown writing convention](README.md#docs). Run `just check` before pushing.

The [stock workflow](.github/workflows/stock-lint.yml) checks out [the composite action](stock/action.yml) at the same revision. Keep scanner versions in [the image lock](stock/Dockerfile.images) aligned with [the file selectors](stock/file-selectors.json). Exercise changes with the [scanner contracts](stock/tests/test_contract.py).
