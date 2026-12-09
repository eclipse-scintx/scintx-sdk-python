# Eclipse SCINTX Python SDK

Unreleased package scaffold for Python 3.11 or later. The distribution is
`eclipse-scintx-sdk` and the import name is `scintx`.

## Project layout

- `pyproject.toml` defines the package and its build.
- The gateway client will live in [client.py](src/scintx/client.py) and its request and response models in [models.py](src/scintx/models.py).
- `tests/test_package.py` checks the SDK version and distribution metadata.
- `tests/package/check_version.py` imports the installed wheel and checks the expected version passed on the command line.

## Build and test

In a virtual environment, build the wheel and run the package tests.

```sh
python -m pip install -e ".[test]"
python -m build
python -m pytest
```

[EPL-2.0 license](LICENSE) · [Notices](NOTICE.md)
