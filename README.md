# Eclipse SCINTX Python SDK

This checkout builds the Python package and generates bindings from the
SCINTX gateway contract. The package exposes its version.

SDK version `0.0.1` requires Python 3.11 or later.

## Build and test

```sh
python -m venv .venv
# Activate the virtual environment, then run:
python -m pip install -e ".[test]"
python -m pytest
python -m build
```

The local distribution is `eclipse-scintx-sdk`. Import it as `scintx`.
The package accepts HTTPX releases from 0.28.1 up to, but excluding, 0.29.
To reproduce the reference environment, install with
`python -m pip install -c requirements.lock -e ".[test]"`.

## Generate bindings for inspection

Use Bash, Python 3.11+, JDK 17 and the
[OpenAPI Generator CLI 7.28.0 JAR](https://repo.maven.apache.org/maven2/org/openapitools/openapi-generator-cli/7.28.0/openapi-generator-cli-7.28.0.jar).
Set `SCINTX_SPEC` to the matching gateway `openapi/scintx.openapi.yaml`
file and `OPENAPI_GENERATOR_JAR` to the downloaded JAR. From the
repository root, generate both files into a temporary directory and
check that a second run produces identical output.

```sh
output=$(mktemp -d)
bash scripts/generate.sh --spec "$SCINTX_SPEC" --output-dir "$output"
bash scripts/generate.sh --spec "$SCINTX_SPEC" --output-dir "$output" --check
SCINTX_SPEC="$SCINTX_SPEC" OPENAPI_GENERATOR_JAR="$OPENAPI_GENERATOR_JAR" python -m pytest codegen
```

The script verifies [both checksums](codegen/inputs.sha256), runs the
[configured generator](openapi-generator.json) with the SDK's
[templates](codegen/) and validates the generated types against the
document. The generated bindings depend on the SDK transport and stay
outside the package build. The codegen tests also regenerate the models
with the schema version constants switched between typed and untyped forms.

[Eclipse contribution guide](CONTRIBUTING.md) · [EPL-2.0 license](LICENSE)
