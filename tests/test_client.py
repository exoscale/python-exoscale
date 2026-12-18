import json

import requests
from unittest.mock import MagicMock, patch

from exoscale.api.exceptions import (
    ExoscaleAPIAuthException,
    ExoscaleAPIClientException,
    ExoscaleAPIServerException,
)
from exoscale.api.v2 import Client, _poll_interval

import pytest


def test_client_creation():
    c = Client("key", "secret", zone="at-vie-1")
    assert hasattr(c, "list_zones")

    # incorrect zone
    with pytest.raises(TypeError) as exc:
        Client("key", "secret", zone="us-east-1")
    assert "Invalid zone" in str(exc.value)

    # unhandled kwarg
    with pytest.raises(TypeError) as exc:
        Client("key", "secret", region="ch-dk-2")
    assert "Unhandled keyword argument" in str(exc.value)

    # create with custom URL
    c = Client("key", "secret", url="http://localhost:8000/v2")
    assert hasattr(c, "list_zones")


def test_client_error_handling(requests_mock):
    client = Client(key="EXOtest", secret="sdsd")

    # Mock a 403 authentication error
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/instance/85664334-0fd5-47bd-94a1-b4f40b1d2eb7",
        status_code=403,
        text='{"message":"Invalid request signature"}',
    )
    try:
        client_with_wrong_key = Client(key="EXOtest", secret="wrong_secret")
        client_with_wrong_key.get_instance(
            id="85664334-0fd5-47bd-94a1-b4f40b1d2eb7"
        )
    except ExoscaleAPIAuthException as e:
        assert "Authentication error 403" in str(e)
        assert '{"message":"Invalid request signature"}' in str(e)

    # Mock a 404 client error
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/instance/85664334-0fd5-47bd-94a1-b4f40b1d2eb7",
        status_code=404,
        text='{"message":"Instance not found"}',
    )
    try:
        client.get_instance(id="85664334-0fd5-47bd-94a1-b4f40b1d2eb7")
    except ExoscaleAPIClientException as e:
        assert "Client error 404" in str(e)
        assert '{"message":"Instance not found"}' in str(e)

    # Mock a 503 server error
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/template",
        status_code=503,
        text='{"message":"Endpoint template temporarily unavailable"}',
    )
    try:
        client.list_templates()
    except ExoscaleAPIServerException as e:
        assert "Server error 503" in str(e)
        assert (
            '{"message":"Endpoint template temporarily unavailable"}' in str(e)
        )


def _authenticity(request):
    return request.headers.get("Authorization") is not None


def _expect_anonymous_retry(requests_mock, status):
    """Operations marked with an empty security requirement in the OpenAPI
    spec are signed like any other request and, when the API rejects the
    credentials (HTTP 401 or 403), are retried once without them."""
    client = Client(key="EXOtest", secret="sdsd")
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/zone",
        [
            {"status_code": status, "text": '{"message":"forbidden"}'},
            {"status_code": 200, "text": '{"zones": [{"name": "ch-gva-2"}]}'},
        ],
    )
    assert client.list_zones() == {"zones": [{"name": "ch-gva-2"}]}
    assert len(requests_mock.request_history) == 2
    assert _authenticity(requests_mock.request_history[0])
    assert not _authenticity(requests_mock.request_history[1])


def test_anonymous_operation_retries_unsigned_on_unauthorized(requests_mock):
    _expect_anonymous_retry(requests_mock, 401)


def test_anonymous_operation_retries_unsigned_on_forbidden(requests_mock):
    _expect_anonymous_retry(requests_mock, 403)


def test_anonymous_retry_uses_a_fresh_unsigned_client(requests_mock):
    """The unsigned retry must not reuse the signed session: a fresh
    client is built from client_class, used once and closed, while the
    signed session keeps its credentials."""
    client = Client(key="EXOtest", secret="sdsd")
    created, closed = [], []
    base = type(client).client_class

    class TrackingSession(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

        def close(self):
            closed.append(self)
            super().close()

    client.client_class = TrackingSession
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/zone",
        [
            {"status_code": 401, "text": '{"message":"unauthorized"}'},
            {"status_code": 200, "text": '{"zones": [{"name": "ch-gva-2"}]}'},
        ],
    )
    assert client.list_zones() == {"zones": [{"name": "ch-gva-2"}]}
    assert len(created) == 1
    assert created[0] is not client.http_client
    assert _authenticity(requests_mock.request_history[0])
    assert not _authenticity(requests_mock.request_history[1])
    assert closed == created
    assert client.http_client.auth is not None


def test_anonymous_operation_does_not_retry_on_other_errors(requests_mock):
    client = Client(key="EXOtest", secret="sdsd")
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/zone",
        status_code=500,
        text='{"message":"internal error"}',
    )
    try:
        client.list_zones()
    except ExoscaleAPIServerException:
        pass
    else:
        raise AssertionError("exception not raised")
    assert len(requests_mock.request_history) == 1


def test_anonymous_operation_does_not_retry_when_signed_succeeds(
    requests_mock,
):
    client = Client(key="EXOtest", secret="sdsd")
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/zone",
        status_code=200,
        text='{"zones": [{"name": "ch-gva-2"}]}',
    )
    assert client.list_zones() == {"zones": [{"name": "ch-gva-2"}]}
    assert len(requests_mock.request_history) == 1
    assert _authenticity(requests_mock.request_history[0])


def test_anonymous_operation_raises_when_retry_is_rejected(requests_mock):
    client = Client(key="EXOtest", secret="sdsd")
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/zone",
        [{"status_code": 403, "text": '{"message":"forbidden"}'}] * 2,
    )
    try:
        client.list_zones()
    except ExoscaleAPIAuthException as e:
        assert "Authentication error 403" in str(e)
    else:
        raise AssertionError("exception not raised")
    assert len(requests_mock.request_history) == 2
    assert not _authenticity(requests_mock.request_history[1])


def test_non_anonymous_operation_does_not_retry_on_credentials_rejected(
    requests_mock,
):
    client = Client(key="EXOtest", secret="sdsd")
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/instance/85664334-0fd5-47bd-94a1-b4f40b1d2eb7",
        [{"status_code": 403, "text": '{"message":"forbidden"}'}] * 2,
    )
    try:
        client.get_instance(id="85664334-0fd5-47bd-94a1-b4f40b1d2eb7")
    except ExoscaleAPIAuthException:
        pass
    else:
        raise AssertionError("exception not raised")
    assert len(requests_mock.request_history) == 1
    assert _authenticity(requests_mock.request_history[0])


def test_request_timeout_forwarded():
    client = Client(
        key="EXOtest", secret="sdsd", url="http://localhost:8000/v2", timeout=5
    )

    response = MagicMock(status_code=200)
    response.json.return_value = {"zones": []}
    with patch(
        "requests.Session.request", return_value=response
    ) as session_request:
        client.list_zones()
        assert session_request.call_args.kwargs["timeout"] == 5

        client.list_instances()
        assert session_request.call_args.kwargs["timeout"] == 5


def test_request_timeout_default_none():
    client = Client(key="EXOtest", secret="sdsd")
    assert client.timeout is None

    response = MagicMock(status_code=200)
    response.json.return_value = []
    with patch(
        "requests.Session.request", return_value=response
    ) as session_request:
        client.list_zones()
        assert session_request.call_args.kwargs["timeout"] is None

        client.list_instances()
        assert session_request.call_args.kwargs["timeout"] is None


def test_anonymous_retry_respects_timeout():
    client = Client(
        key="EXOtest", secret="sdsd", url="http://localhost:8000/v2", timeout=5
    )
    rejected = MagicMock(status_code=401)
    rejected.text = "unauthorized"
    ok = MagicMock(status_code=200)
    ok.json.return_value = {"zones": []}
    with patch(
        "requests.Session.request", side_effect=[rejected, ok]
    ) as session_request:
        client.list_zones()
        assert len(session_request.call_args_list) == 2
        # signed request and anonymous retry both use the timeout
        assert session_request.call_args_list[0].kwargs["timeout"] == 5
        assert session_request.call_args_list[1].kwargs["timeout"] == 5


def test_wait_interval():
    assert _poll_interval(25) == 3
    assert 3 < _poll_interval(33) < 4
    assert 8 < _poll_interval(120) < 9
    assert 40 < _poll_interval(600) < 41
    assert _poll_interval(1000) == 60
    assert _poll_interval(999999) == 60


def test_operation_poll_failure(requests_mock):
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/operation/e2047130-b86e-11ef-83b3-0d8312b2c2d7",  # noqa
        status_code=200,
        text='{"id": "4c5547c0-b870-11ef-83b3-0d8312b2c2d7", "state": "failure", "reason": "unknown", "reference": {"id": "97d7426f-8b25-4591-91d5-4a19e9a1d61a", "link": "/v2/sks-cluster/97d7426f-8b25-4591-91d5-4a19e9a1d61a", "command": "get-sks-cluster"}}',  # noqa
    )

    client = Client(key="EXOtest", secret="sdsd")
    try:
        client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
    except ExoscaleAPIServerException as e:
        assert "Operation error: failure" in str(e)
    else:
        raise AssertionError("exception not raised")


def test_operation_invalid_state(requests_mock):
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/operation/e2047130-b86e-11ef-83b3-0d8312b2c2d7",  # noqa
        status_code=200,
        text='{"id": "4c5547c0-b870-11ef-83b3-0d8312b2c2d7", "state": "weird", "reference": {"id": "97d7426f-8b25-4591-91d5-4a19e9a1d61a", "link": "/v2/sks-cluster/97d7426f-8b25-4591-91d5-4a19e9a1d61a", "command": "get-sks-cluster"}}',  # noqa
    )

    client = Client(key="EXOtest", secret="sdsd")
    try:
        client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
    except ExoscaleAPIServerException as e:
        assert "Invalid operation state: weird" in str(e)
    else:
        raise AssertionError("exception not raised")


def _mock_poll_response(poll_counts, status_code=200, result="success"):
    return [
        {
            "status_code": status_code,
            "text": '{"id": "4c5547c0-b870-11ef-83b3-0d8312b2c2d7", "state": "pending", "reference": {"id": "97d7426f-8b25-4591-91d5-4a19e9a1d61a", "link": "/v2/sks-cluster/97d7426f-8b25-4591-91d5-4a19e9a1d61a", "command": "get-sks-cluster"}}',  # noqa
        }
    ] * (poll_counts - 1) + [
        {
            "status_code": status_code,
            "text": json.dumps(
                {
                    "id": "4c5547c0-b870-11ef-83b3-0d8312b2c2d7",
                    "state": result,
                    "reason": "some reason",
                    "reference": {
                        "id": "97d7426f-8b25-4591-91d5-4a19e9a1d61a",
                        "link": "/v2/sks-cluster/97d7426f-8b25-4591-91d5-4a19e9a1d61a",  # noqa
                        "command": "get-sks-cluster",
                    },
                }
            ),
        }
    ]


def test_wait_time_success(requests_mock):
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/operation/e2047130-b86e-11ef-83b3-0d8312b2c2d7",  # noqa
        _mock_poll_response(3),
    )
    with (
        patch(
            "exoscale.api.v2._time",
            side_effect=[
                0,  # start of poll
                1,  # duration of first loop: 1s
                5,  # duration of second loop: 4s
            ],
        ) as time,
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
        assert len(time.call_args_list) == 3
        assert len(sleep.call_args_list) == 2


def test_wait_time_poll_errors(requests_mock):
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/operation/e2047130-b86e-11ef-83b3-0d8312b2c2d7",  # noqa
        _mock_poll_response(6, status_code=500),
    )
    with (
        patch(
            "exoscale.api.v2._time",
            side_effect=[
                0,  # start of poll
                1,  # after 1st poll error
                2,  # after 2nd poll error
                3,  # after 3rd poll error
                4,  # after 4th poll error
                5,  # after 5th poll error
            ],
        ) as time,
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        try:
            client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
        except ExoscaleAPIServerException:
            pass
        else:
            raise AssertionError("Exception not raised")
        assert len(time.call_args_list) == 6
        assert len(sleep.call_args_list) == 4


def test_wait_time_enforced_during_server_errors():
    get_operation = MagicMock(
        side_effect=ExoscaleAPIServerException("Server error 503: boom")
    )
    with (
        patch("exoscale.api.v2.Client.get_operation", get_operation),
        patch("exoscale.api.v2._time", side_effect=[0, 5, 12]),
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        try:
            client.wait(
                operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7",
                max_wait_time=10,
            )
        except ExoscaleAPIClientException as e:
            assert "Operation max wait time reached" in str(e)
        else:
            raise AssertionError("Exception not raised")
        # aborted by the wall-clock cap, not the 5-error threshold
        assert get_operation.call_count == 2
        assert len(sleep.call_args_list) == 1


def test_wait_time_enforced_during_request_errors():
    get_operation = MagicMock(
        side_effect=requests.exceptions.ReadTimeout("timed out")
    )
    with (
        patch("exoscale.api.v2.Client.get_operation", get_operation),
        patch("exoscale.api.v2._time", side_effect=[0, 5, 12]),
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        try:
            client.wait(
                operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7",
                max_wait_time=10,
            )
        except ExoscaleAPIClientException as e:
            assert "Operation max wait time reached" in str(e)
        else:
            raise AssertionError("Exception not raised")
        # aborted by the wall-clock cap, not the 5-error threshold
        assert get_operation.call_count == 2
        assert len(sleep.call_args_list) == 1


def test_wait_time_request_timeout():
    with (
        patch(
            "exoscale.api.v2.Client.get_operation",
            MagicMock(
                side_effect=requests.exceptions.ReadTimeout("timed out")
            ),
        ),
        patch("exoscale.api.v2._time", side_effect=[0, 1, 2, 3, 4, 5]),
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        try:
            client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
        except ExoscaleAPIServerException as e:
            assert "Request timeout while polling operation" in str(e)
        else:
            raise AssertionError("Exception not raised")
        assert len(sleep.call_args_list) == 4


def test_wait_time_request_error():
    with (
        patch(
            "exoscale.api.v2.Client.get_operation",
            MagicMock(
                side_effect=requests.exceptions.ConnectionError("conn fail")
            ),
        ),
        patch("exoscale.api.v2._time", side_effect=[0, 1, 2, 3, 4, 5]),
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        try:
            client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
        except ExoscaleAPIServerException as e:
            assert "Connection error while polling operation" in str(e)
        else:
            raise AssertionError("Exception not raised")
        assert len(sleep.call_args_list) == 4


def test_wait_propagates_non_transient_request_error():
    # A malformed endpoint URL raises MissingSchema, a deterministic
    # client error: it must propagate immediately, not be retried.
    get_operation = MagicMock(
        side_effect=requests.exceptions.MissingSchema(
            "Invalid URL 'localhost:8000/v2/operation/x': No scheme supplied."
        )
    )
    with (
        patch("exoscale.api.v2.Client.get_operation", get_operation),
        patch("exoscale.api.v2._time", side_effect=[0]),
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        try:
            client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
        except requests.exceptions.MissingSchema:
            pass
        else:
            raise AssertionError("Exception not raised")
        assert get_operation.call_count == 1
        assert len(sleep.call_args_list) == 0


def test_wait_time_mixed_poll_errors_share_counter():
    server_error = ExoscaleAPIServerException("Server error 503: boom")
    timeout_error = requests.exceptions.ReadTimeout("timed out")
    with (
        patch(
            "exoscale.api.v2.Client.get_operation",
            MagicMock(
                side_effect=[
                    server_error,
                    timeout_error,
                    server_error,
                    timeout_error,
                    server_error,
                ]
            ),
        ),
        patch("exoscale.api.v2._time", side_effect=[0, 1, 2, 3, 4, 5]),
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        try:
            client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
        except ExoscaleAPIServerException as e:
            # abort message reflects the last failing error type
            assert "Server error while polling operation" in str(e)
        else:
            raise AssertionError("Exception not raised")
        assert len(sleep.call_args_list) == 4


def test_wait_recovers_from_transient_request_errors():
    operation_result = {
        "id": "4c5547c0-b870-11ef-83b3-0d8312b2c2d7",
        "state": "success",
        "reason": None,
        "reference": {
            "id": "97d7426f-8b25-4591-91d5-4a19e9a1d61a",
            "link": "/v2/sks-cluster/97d7426f-8b25-4591-91d5-4a19e9a1d61a",
            "command": "get-sks-cluster",
        },
    }
    with (
        patch(
            "exoscale.api.v2.Client.get_operation",
            MagicMock(
                side_effect=[
                    requests.exceptions.ConnectionError("conn fail"),
                    requests.exceptions.ReadTimeout("timed out"),
                    operation_result,
                ]
            ),
        ),
        patch("exoscale.api.v2._time", side_effect=[0, 1, 2]),
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        result = client.wait(
            operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7"
        )
        assert result["state"] == "success"
        assert len(sleep.call_args_list) == 2


def test_wait_time_failure(requests_mock):
    requests_mock.get(
        "https://api-ch-gva-2.exoscale.com/v2/operation/e2047130-b86e-11ef-83b3-0d8312b2c2d7",  # noqa
        _mock_poll_response(3, result="failure"),
    )
    with (
        patch(
            "exoscale.api.v2._time",
            side_effect=[
                0,  # start of poll
                1,  # duration of first loop: 1s
                5,  # duration of second loop: 4s
            ],
        ) as time,
        patch("exoscale.api.v2._sleep") as sleep,
    ):
        client = Client(key="EXOtest", secret="sdsd")
        try:
            client.wait(operation_id="e2047130-b86e-11ef-83b3-0d8312b2c2d7")
        except ExoscaleAPIServerException as e:
            assert "Operation error" in str(e)
        else:
            raise AssertionError("Exception not raised")
        assert len(time.call_args_list) == 3
        assert len(sleep.call_args_list) == 2


def test_list_instances_labels_oneof():
    client = Client(key="EXOtest", secret="sdsd")
    assert "labels (str | dict)" in client.list_instances.__doc__

    response = MagicMock(status_code=200)
    response.json.return_value = {"instances": []}
    with patch(
        "requests.Session.request", return_value=response
    ) as session_request:
        client.list_instances(labels="env=prod team=sre")
        params = session_request.call_args.kwargs["params"]
        assert params == {"labels": "env=prod team=sre"}

        client.list_instances(labels={"env": "prod", "team": "sre"})
        params = session_request.call_args.kwargs["params"]
        assert params == {"labels[env]": "prod", "labels[team]": "sre"}


if __name__ == "__main__":
    pytest.main()
