# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Compare generated Python type declarations with the pinned JSON document."""

import ast
import json
import sys
from pathlib import Path


def _declarations(source):
    definitions = {}
    aliases = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef):
            definitions[node.name] = {
                item.target.id: ast.unparse(item.annotation)
                for item in node.body
                if isinstance(item, ast.AnnAssign)
            }
        elif isinstance(node, ast.Assign):
            aliases[node.targets[0].id] = ast.unparse(node.value)

    return definitions, aliases


class _SchemaChecker:
    """Compare each schema with its declared type and recursively check inline types."""

    def __init__(self, document, source):
        self.definitions, self.aliases = _declarations(source)
        self.schemas = document["components"]["schemas"]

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


def check_models(document, source):
    checker = _SchemaChecker(document, source)
    for name, schema in checker.schemas.items():
        checker.check(schema, name, name)
    for route in document["paths"].values():
        for operation in route.values():
            if operation["operationId"] in ("health", "ready"):
                model = operation["operationId"].capitalize() + "200Response"
                content = operation["responses"]["200"]["content"]
                checker.check(content["application/json"]["schema"], model, model)


if __name__ == "__main__":
    check_models(
        json.loads(Path(sys.argv[1]).read_bytes()), Path(sys.argv[2]).read_bytes()
    )
