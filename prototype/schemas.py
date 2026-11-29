"""A small JSON-schema-subset validator shared by the agent contracts.

Supports only the constructs these contracts actually use: type, enum,
pattern, minimum/maximum, minLength/maxLength, minItems/maxItems, items,
required, properties, additionalProperties (False rejects unknown keys; a
schema validates every otherwise-unlisted key), and the if/then/else
conditional (a required key that depends on another field's value).
Deliberately not a full JSON Schema engine: the contracts are small,
explicit, and read here in full.
"""

import math
import re


class SchemaError(ValueError):
    pass


_TYPES = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "object": dict,
    "array": list,
    "null": type(None),
}


def validate(value, schema, path="value"):
    """Return the value unchanged, or raise SchemaError naming the offending path."""
    expected = schema.get("type")
    if expected is not None:
        if isinstance(value, bool) and expected != "boolean":
            raise SchemaError(path + " must be " + expected)
        if not isinstance(value, _TYPES[expected]):
            raise SchemaError(path + " must be " + expected)
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(path + " must be one of " + ", ".join(map(repr, schema["enum"])))
    if isinstance(value, str):
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            raise SchemaError(path + " has an invalid shape")
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise SchemaError(path + " is too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise SchemaError(path + " is too long")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value):
            raise SchemaError(path + " must be finite")
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError(path + " is below its minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError(path + " is above its maximum")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise SchemaError(path + " has too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise SchemaError(path + " has too many items")
        item_schema = schema.get("items")
        if item_schema:
            for index, item in enumerate(value):
                validate(item, item_schema, "%s[%d]" % (path, index))
    if isinstance(value, dict):
        # Conditional subschemas (JSON Schema if/then/else subset). Added for
        # the revised Verdict contract: an insufficient verdict must carry a
        # request, and a shape that depends on another field's value cannot be
        # expressed by `required` alone. Evaluation is non-throwing: `if` is a
        # test, so a SchemaError from it means "not matched", not "invalid".
        if_schema = schema.get("if")
        if if_schema is not None:
            try:
                validate(value, if_schema, path)
                matched = True
            except SchemaError:
                matched = False
            branch = "then" if matched else "else"
            if branch in schema:
                validate(value, schema[branch], path + "[" + branch + "]")
        for key in schema.get("required", ()):
            if key not in value:
                raise SchemaError(path + " is missing " + key)
        properties = schema.get("properties", {})
        for key, item_schema in properties.items():
            if key in value:
                validate(value[key], item_schema, path + "." + key)
        extra = set(value) - set(properties)
        if extra:
            additional = schema.get("additionalProperties", True)
            if additional is False:
                raise SchemaError(path + " has unknown keys: " + ", ".join(sorted(extra)))
            if isinstance(additional, dict):
                for key in extra:
                    validate(value[key], additional, path + "." + key)
    return value
