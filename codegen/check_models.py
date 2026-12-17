# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Compare generated Python type declarations with the pinned JSON document."""

import ast
import json
import sys
from pathlib import Path


def _fields(model):
    fields = {}
    for item in model.body:
        if not isinstance(item, ast.AnnAssign):
            continue
        if not isinstance(item.target, ast.Name):
            raise ValueError(f"Expected a named field in {model.name}")
        name = item.target.id
        if name in fields:
            raise ValueError(f"Duplicate field {model.name}.{name}")
        fields[name] = ast.unparse(item.annotation)
    return fields


def _schema_versions(node):
    """Read class keys and literal values without importing generated code."""
    if not isinstance(node, ast.Dict):
        raise ValueError("SCHEMA_VERSIONS must be a dictionary literal")
    versions = {}
    for key, value in zip(node.keys, node.values, strict=True):
        if not isinstance(key, ast.Name) or key.id in versions:
            raise ValueError("SCHEMA_VERSIONS requires unique model class keys")
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            raise ValueError(f"SCHEMA_VERSIONS[{key.id}] must be a string literal")
        versions[key.id] = value.value
    return versions


def _declarations(source):
    definitions = {}
    aliases = {}
    versions = None
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef):
            if node.name in definitions:
                raise ValueError(f"Duplicate model {node.name}")
            definitions[node.name] = _fields(node)
        elif isinstance(node, ast.Assign):
            name = node.targets[0].id
            if name == "SCHEMA_VERSIONS":
                if versions is not None:
                    raise ValueError("Duplicate SCHEMA_VERSIONS declaration")
                versions = _schema_versions(node.value)
            else:
                aliases[name] = ast.unparse(node.value)

    return definitions, aliases, versions


class _SchemaChecker:
    """Compare each schema with its declared type and recursively check inline types."""

    def __init__(self, document, source):
        self.definitions, self.aliases, versions = _declarations(source)
        self.schemas = document["components"]["schemas"]
        expected = {}
        for name, schema in self.schemas.items():
            properties = schema.get("properties", {})
            if "schemaVersion" in properties:
                version = properties["schemaVersion"].get("const")
                if not isinstance(version, str) or not version:
                    raise ValueError(
                        f"{name}.schemaVersion requires a nonempty string const"
                    )
                expected[name] = version
        if versions != expected:
            raise ValueError(
                f"SCHEMA_VERSIONS: expected {expected!r}, got {versions!r}"
            )

    @staticmethod
    def _fail(hint, path):
        raise ValueError(f"{path}: unsupported or missing generated type {hint!r}")

    def _object(self, schema, hint, path):
        fields = self.definitions.get(hint)
        properties = schema["properties"]
        required = set(schema.get("required", []))
        if (
            fields is None
            or fields.keys() != properties.keys()
            or not required <= properties.keys()
        ):
            self._fail(hint, path)
        for field, prop in properties.items():
            annotation = fields[field]
            if field not in required:
                if not annotation.startswith("NotRequired["):
                    raise ValueError(f"{path}.{field}: expected an optional field")
                annotation = annotation[len("NotRequired[") : -1]
            self.check(prop, annotation, f"{path}.{field}")

    def _mapping(self, schema, hint, path):
        if not hint.startswith("dict[str, "):
            self._fail(hint, path)
        values = schema.get("additionalProperties")
        if isinstance(values, dict):
            self.check(values, hint[len("dict[str, ") : -1], path + ".*")
        elif hint != "dict[str, object]":
            self._fail(hint, path)

    def _union(self, choices, hint, path):
        alternatives = self.aliases.get(hint, "").split(" | ")
        if len(alternatives) != len(choices):
            self._fail(hint, path)
        for item, choice in zip(choices, alternatives, strict=True):
            self.check(item, choice, path + "." + choice)

    def check(self, schema, hint, path):
        if any(
            key in schema for key in ("allOf", "anyOf", "patternProperties", "nullable")
        ):
            self._fail(hint, path)
        kind = schema.get("type")
        if "$ref" in schema:
            name = schema["$ref"].removeprefix("#/components/schemas/")
            if name not in self.schemas or hint != name:
                self._fail(hint, path)
        elif kind == "object" and "properties" in schema:
            self._object(schema, hint, path)
        elif kind == "object":
            self._mapping(schema, hint, path)
        elif kind == "array":
            if not hint.startswith("list["):
                self._fail(hint, path)
            self.check(schema["items"], hint[5:-1], path + "[]")
        elif kind is None and "oneOf" in schema:
            self._union(schema["oneOf"], hint, path)
        else:
            self._scalar(schema, hint, path)

    def _scalar(self, schema, hint, path):
        kind = schema.get("type")
        if kind == ["string", "null"]:
            expected = "str | None"
        else:
            if kind is None and isinstance(schema.get("const"), str):
                kind = "string"
            expected = {"string": "str", "integer": "int", "boolean": "bool"}.get(kind)
        if expected != hint:
            self._fail(hint, path)


def _check_probe(checker, document, path, name):
    expected = f"GET {path} must define a 200 application/json object schema"
    try:
        operation = document["paths"][path]["get"]
        content = operation["responses"]["200"]["content"]
        schema = content["application/json"]["schema"]
    except (KeyError, TypeError) as error:
        raise ValueError(expected) from error
    if operation.get("operationId") != name:
        raise ValueError(f"GET {path} must use operationId {name}")
    if (
        not isinstance(schema, dict)
        or schema.get("type") != "object"
        or not isinstance(schema.get("properties"), dict)
        or not schema["properties"]
    ):
        raise ValueError(expected)
    model = name.capitalize() + "200Response"
    checker.check(schema, model, f"GET {path} {model}")


def check_document(document, source):
    checker = _SchemaChecker(document, source)
    for name, schema in checker.schemas.items():
        checker.check(schema, name, name)
    _check_probe(checker, document, "/healthz", "health")
    _check_probe(checker, document, "/readyz", "ready")


if __name__ == "__main__":
    check_document(
        json.loads(Path(sys.argv[1]).read_bytes()), Path(sys.argv[2]).read_bytes()
    )
