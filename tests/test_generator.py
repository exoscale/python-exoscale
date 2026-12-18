from exoscale.api.generator import create_client_class

NAME = {"type": "string"}
ID_OR_NAME = {
    "oneOf": [{"type": "integer"}, {"$ref": "#/components/schemas/name"}]
}
THING = {
    "type": "object",
    "description": "A thing",
    "properties": {"label": {"anyOf": [{"type": "string"}, {"type": "null"}]}},
}

SPEC = {
    "servers": [{"url": "http://localhost"}],
    "components": {
        "schemas": {"name": NAME, "id-or-name": ID_OR_NAME, "thing": THING}
    },
    "paths": {
        "/thing/{id}": {
            "post": {
                "operationId": "create-thing",
                "summary": "Create a thing",
                "parameters": [
                    {
                        "name": "id",
                        "in": "path",
                        "required": True,
                        "schema": {"$ref": "#/components/schemas/id-or-name"},
                    }
                ],
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "properties": {
                                    "target": ID_OR_NAME,
                                    "parent": {
                                        "allOf": [
                                            {
                                                "$ref": "#/components/schemas/thing"
                                            }
                                        ]
                                    },
                                    "extra": {"description": "Anything"},
                                }
                            }
                        }
                    }
                },
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/thing"
                                }
                            }
                        }
                    }
                },
            }
        }
    },
}


def test_composed_schemas_do_not_crash_the_generator():
    doc = create_client_class(SPEC).create_thing.__doc__
    assert "id (int | str)." in doc
    assert "target (int | str)." in doc
    assert "parent (dict)." in doc
    assert "extra (Any): Anything." in doc
    assert "**label** (str)." in doc
