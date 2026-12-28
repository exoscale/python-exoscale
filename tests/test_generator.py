from copy import deepcopy

import pytest

from exoscale.api.generator import create_client_class
from exoscale.api.v2 import api_spec


@pytest.mark.parametrize(
    "operation_id,schema,expected",
    [
        (
            "list-instances",
            {"oneOf": [{"type": "string"}, {"type": "object"}]},
            "dict",
        ),
        ("list-instances", {"type": "object"}, "dict"),
        ("list-other", {"type": "string"}, "str"),
    ],
)
def test_instance_labels_advertise_only_the_map(
    operation_id, schema, expected
):
    spec = deepcopy(api_spec)
    operation = spec["paths"]["/instance"]["get"]
    operation["operationId"] = operation_id
    labels = next(p for p in operation["parameters"] if p["name"] == "labels")
    labels["schema"] = schema
    method = getattr(create_client_class(spec), operation_id.replace("-", "_"))
    assert f"labels ({expected})." in method.__doc__
