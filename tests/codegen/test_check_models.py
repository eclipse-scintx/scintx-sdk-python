# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Check generated models, field declarations, schema versions and probe routes."""

import hashlib
import json
import os
import subprocess
from copy import deepcopy
from pathlib import Path
from runpy import run_path

import pytest

ROOT = Path(__file__).resolve().parents[2]
check_document = run_path(str(ROOT / "codegen/check_models.py"))["check_document"]
SPEC = Path(os.getenv("SCINTX_SPEC", ROOT / "codegen/scintx.openapi.yaml"))
GENERATED = Path(os.getenv("SCINTX_MODELS", ROOT / "src/scintx/_generated_models.py"))

MODELS = """
class Submission(TypedDict):
    schemaVersion: str

class PolicyReport(TypedDict):
    schemaVersion: str

class Health200Response(TypedDict):
    status: str
    version: str

class Ready200Response(TypedDict):
    status: str
"""


def _model(version):
    return {
        "type": "object",
        "properties": {"schemaVersion": version},
        "required": ["schemaVersion"],
    }


def _probe(name, *fields):
    schema = {
        "type": "object",
        "properties": {field: {"type": "string"} for field in fields},
        "required": list(fields),
    }
    response = {"content": {"application/json": {"schema": schema}}}
    return {"get": {"operationId": name, "responses": {"200": response}}}


SCHEMAS = {
    "Submission": _model({"const": "1"}),
    "PolicyReport": _model({"type": "string", "const": "2"}),
}
DOCUMENT = {
    "components": {"schemas": SCHEMAS},
    "paths": {
        "/healthz": _probe("health", "status", "version"),
        "/readyz": _probe("ready", "status"),
    },
}
SOURCE = MODELS + 'SCHEMA_VERSIONS = {PolicyReport: "2", Submission: "1"}'


# A source checkout may generate preview files outside the package tree.
if "SCINTX_MODELS" in os.environ or (ROOT / "src/scintx/scintx_client.py").is_file():

    @pytest.mark.parametrize(
        ("original", "replacement", "error"),
        [
            pytest.param(
                "retryable: bool",
                "retryable: NotRequired[bool]",
                "retryable",
                id="required-as-optional",
            ),
            pytest.param(
                "reason: NotRequired[str]",
                "reason: str",
                "reason",
                id="optional-as-required",
            ),
            pytest.param("retryable: bool", "", "AdapterError", id="missing-field"),
            pytest.param(
                "retryable: bool",
                "retryable: bool\n    extra: str",
                "AdapterError",
                id="extra-field",
            ),
            pytest.param(
                "retryable: bool",
                "retryable: bool\n    retryable: bool",
                "Duplicate field",
                id="duplicate-field",
            ),
            pytest.param(
                "class Submission(",
                "class Submission(TypedDict): pass\nclass Submission(",
                "Duplicate model Submission",
                id="duplicate-model",
            ),
        ],
    )
    def test_generated_model_fields(original, replacement, error):
        document = json.loads(SPEC.read_bytes())
        source = GENERATED.read_text(encoding="utf-8")
        check_document(document, source)
        assert original in source
        with pytest.raises(ValueError, match=error):
            check_document(document, source.replace(original, replacement, 1))


@pytest.mark.parametrize(
    "hint", ["str", "int"], ids=["repeated-field", "shadowed-field"]
)
def test_reject_duplicate_field(hint):
    source = SOURCE.replace(
        "    schemaVersion: str",
        f"    schemaVersion: {hint}\n    schemaVersion: str",
        1,
    )
    with pytest.raises(ValueError, match=r"Duplicate field Submission\.schemaVersion"):
        check_document(DOCUMENT, source)


def test_reject_duplicate_model():
    with pytest.raises(ValueError, match="Duplicate model Submission"):
        check_document(DOCUMENT, "class Submission(TypedDict): pass\n" + SOURCE)


def test_schema_versions_by_class():
    check_document(DOCUMENT, SOURCE)


@pytest.mark.parametrize(
    "mapping",
    [
        '{Submission: "", PolicyReport: "2"}',
        '{Submission: "2", PolicyReport: "1"}',
        '{Submission: "1"}',
        '{Submission: "1", PolicyReport: "2", Extra: "3"}',
        '{"Submission": "1", PolicyReport: "2"}',
        '{Submission: "1", Submission: "1", PolicyReport: "2"}',
        '{Submission: 1, PolicyReport: "2"}',
    ],
)
def test_reject_invalid_schema_versions(mapping):
    with pytest.raises(ValueError, match="SCHEMA_VERSIONS"):
        check_document(DOCUMENT, MODELS + "SCHEMA_VERSIONS = " + mapping)


def test_reject_missing_schema_versions():
    with pytest.raises(ValueError, match="SCHEMA_VERSIONS"):
        check_document(DOCUMENT, MODELS)


@pytest.mark.parametrize(
    "path", ["/healthz", "/readyz"], ids=["probe-health", "probe-ready"]
)
@pytest.mark.parametrize(
    "problem", ["missing", "method", "operation", "status", "media", "schema", "field"]
)
def test_probe_contract(path, problem):
    document = deepcopy(DOCUMENT)
    paths = document["paths"]
    route = paths[path]
    operation = route["get"]
    responses = operation["responses"]
    content = responses["200"]["content"]
    schema = content["application/json"]["schema"]
    if problem == "missing":
        del paths[path]
    elif problem == "method":
        route["post"] = route.pop("get")
    elif problem == "operation":
        operation["operationId"] = "unknown"
    elif problem == "status":
        responses["201"] = responses.pop("200")
    elif problem == "media":
        content["text/plain"] = content.pop("application/json")
    elif problem == "schema":
        schema["type"] = "string"
    elif problem == "field":
        schema["properties"]["status"]["type"] = "integer"
    with pytest.raises(ValueError, match=f"GET {path}"):
        check_document(document, SOURCE)


# Generation needs the JDK and pinned JAR. The standalone suite supplies both.
if os.getenv("OPENAPI_GENERATOR_JAR"):

    def test_generate_with_reversed_version_types(tmp_path):
        checksums = (ROOT / "codegen/inputs.sha256").read_text().splitlines()
        pins = {name: digest for digest, name in (line.split() for line in checksums)}
        data = SPEC.read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(data).hexdigest() == pins["scintx.openapi.yaml"]
        generator = Path(os.environ["OPENAPI_GENERATOR_JAR"]).resolve()
        with generator.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        assert digest == pins["openapi-generator-cli-7.28.0.jar"]

        document = json.loads(data)
        for schema in document["components"]["schemas"].values():
            version = schema.get("properties", {}).get("schemaVersion")
            if version is not None:
                if "type" in version:
                    del version["type"]
                else:
                    version["type"] = "string"

        swapped = tmp_path / "scintx.openapi.yaml"
        swapped.write_text(json.dumps(document), encoding="utf-8")
        subprocess.run(
            [
                "java",
                "-jar",
                generator,
                "generate",
                "-c",
                "openapi-generator.json",
                "-i",
                swapped,
                "-o",
                tmp_path / "out",
            ],
            cwd=ROOT,
            check=True,
        )
        check_document(
            document, (tmp_path / "out/src/scintx/_generated_models.py").read_bytes()
        )
