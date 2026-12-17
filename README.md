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

## Verify binding generation

Use Python 3.11+, Bash, JDK 17, and the
[OpenAPI Generator CLI 7.28.0 JAR](https://repo.maven.apache.org/maven2/org/openapitools/openapi-generator-cli/7.28.0/openapi-generator-cli-7.28.0.jar).

Export `OPENAPI_GENERATOR_JAR` with the path to the downloaded JAR.
This checkout includes an [offline copy](codegen/scintx.openapi.yaml) of the
[gateway OpenAPI document](https://github.com/eclipse-scintx/scintx/blob/9b540673d9b9d8d069ba841a85b24f0a90b28551/openapi/scintx.openapi.yaml)
under EPL-2.0.

Generate into a temporary directory and compare the output with a fresh run.
The bindings depend on the SDK client runtime. Keep these preview files
outside the package build.

```sh
out=$(mktemp -d)
bash scripts/generate.sh --spec codegen/scintx.openapi.yaml --output-dir "$out"
bash scripts/generate.sh --spec codegen/scintx.openapi.yaml --output-dir "$out" --check
bash tests/codegen/check-models.sh codegen/scintx.openapi.yaml "$out"
```

The last command tests the model checker against the generated output.
The generator verifies [both checksums](codegen/inputs.sha256) and runs the
[configured generator](openapi-generator.json) with the SDK's
[templates](codegen/).

[Eclipse contribution guide](CONTRIBUTING.md) | [EPL-2.0 license](LICENSE)
