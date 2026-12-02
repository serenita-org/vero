import ast
from pathlib import Path

import pytest

from tests.beacon_api_spec import BeaconAPISpec, _validate_parameters

# These requests intentionally bypass BeaconNode._make_request: genesis uses a
# temporary session during startup, while events keeps an SSE connection open.
_DIRECT_SESSION_OPERATIONS = {
    ("GET", "/eth/v1/beacon/genesis"),
    ("GET", "/eth/v1/events"),
}


def _make_request_operations(tree: ast.AST) -> set[tuple[str, str]]:
    operations: set[tuple[str, str]] = set()
    for call in ast.walk(tree):
        if (
            not isinstance(call, ast.Call)
            or not isinstance(call.func, ast.Attribute)
            or call.func.attr != "_make_request"
        ):
            continue

        keywords = {keyword.arg: keyword.value for keyword in call.keywords}
        method = ast.literal_eval(keywords["method"])
        endpoint = ast.literal_eval(keywords["endpoint"])
        operations.add((method, endpoint))

    return operations


def _provider_operations() -> set[tuple[str, str]]:
    root = Path(__file__).parents[2]
    operations = set(_DIRECT_SESSION_OPERATIONS)

    for source_path in (
        root / "src/providers/beacon_node.py",
        root / "src/providers/vero.py",
    ):
        tree = ast.parse(source_path.read_text())
        operations.update(_make_request_operations(tree))

    return operations


def test_all_provider_operations_exist_in_spec(
    beacon_api_spec: BeaconAPISpec | None,
) -> None:
    if beacon_api_spec is None:
        pytest.skip("--beacon-api-spec-path is not provided")

    for method, path in _provider_operations():
        beacon_api_spec.operation_for(method, path)


@pytest.mark.parametrize("value", ["true", "false"])
def test_boolean_header_wire_value(value: str) -> None:
    operation = {
        "parameters": [
            {
                "name": "Example-Boolean",
                "in": "header",
                "required": True,
                "schema": {"type": "boolean"},
            }
        ]
    }

    _validate_parameters(
        operation,
        "header",
        {"example-boolean": value},
    )
