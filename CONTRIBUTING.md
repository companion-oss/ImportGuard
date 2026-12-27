# Contributing

We welcome small reproductions of incorrect CSV imports and well-scoped audit
improvements. Please use synthetic data rather than production/customer records.

1. Create a local virtual environment and install `python -m pip install -e ".[all,test]"`.
2. Add a focused test with the engine/version, expected contract, and actual result.
3. Run `python -m pytest -q` and `ruff check .`.
4. Describe the issue, reproduction commands and any changes to report semantics.

A regression test should still make sense after an upstream engine fixes a bug.
Do not add new parsers or broad data-cleaning features without an explicit use
case. Prefer no new mandatory dependency. Keep example data synthetic.

This project is licensed under MIT. Contributions should be compatible with that
license; do not submit code or datasets you lack permission to contribute.
