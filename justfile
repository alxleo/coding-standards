set unstable

check:
    uvx pre-commit run --all-files -c lint-configs/.pre-commit-config.yaml

test:
    uv run --extra test python -m pytest test/

test-rego:
    conftest verify -p policies/compose/

[doc('Validate semgrep rules')]
[group('check')]
test-semgrep:
    uvx semgrep scan --config semgrep-rules/ --validate

[doc('Change impact analysis (blast radius, coupling, criticality)')]
[group('check')]
measure *ARGS:
    uv run --with networkx python3 scripts/blast_radius.py {{ ARGS }}
