"""Independent, in-memory implementation of the sample API."""
import pytest


@pytest.fixture
def api_request():
    def send(method, path, params, body, auth):
        if (method, path) != ("POST", "/answers"):
            return 404
        if auth != "valid":
            return 401 if auth == "missing" else 403
        limit = params["query"].get("limit")
        if type(limit) is not int or not 1 <= limit <= 10:
            return 422
        if not isinstance(body, dict):
            return 422
        prompt = body.get("prompt")
        if not isinstance(prompt, str) or not 1 <= len(prompt) <= 64:
            return 422
        return 200 if isinstance(body.get("stream", False), bool) else 422

    return send
