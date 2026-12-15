# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Run with python -m pytest codegen. Set both README inputs to test generation."""

import hashlib
import json
import os
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from codegen.check_models import check_models

ROOT = Path(__file__).resolve().parents[1]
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


def test_schema_versions_by_class():
    check_models(DOCUMENT, SOURCE)


@pytest.mark.parametrize(
    "hint", ["str", "int"], ids=["duplicate-field", "shadowed-field"]
)
def test_reject_duplicate_field(hint):
    source = SOURCE.replace(
        "    schemaVersion: str",
        f"    schemaVersion: {hint}\n    schemaVersion: str",
        1,
    )
    with pytest.raises(ValueError, match=r"Duplicate field Submission\.schemaVersion"):
        check_models(DOCUMENT, source)


def test_reject_duplicate_model():
    with pytest.raises(ValueError, match="Duplicate model Submission"):
        check_models(DOCUMENT, "class Submission(TypedDict): pass\n" + SOURCE)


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
        check_models(document, SOURCE)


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
        check_models(DOCUMENT, MODELS + "SCHEMA_VERSIONS = " + mapping)


def test_reject_missing_schema_versions():
    with pytest.raises(ValueError, match="SCHEMA_VERSIONS"):
        check_models(DOCUMENT, MODELS)


def test_generate_with_reversed_version_types(tmp_path):
    spec = os.getenv("SCINTX_SPEC")
    jar = os.getenv("OPENAPI_GENERATOR_JAR")
    if not spec or not jar:
        pytest.skip("Set SCINTX_SPEC and OPENAPI_GENERATOR_JAR to run generation")

    checksums = (ROOT / "codegen/inputs.sha256").read_text().splitlines()
    pins = {name: digest for digest, name in (line.split() for line in checksums)}
    data = Path(spec).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == pins["scintx.openapi.yaml"]
    generator = Path(jar).resolve()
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
    check_models(document, (tmp_path / "out/src/scintx/_wire_models.py").read_bytes())
