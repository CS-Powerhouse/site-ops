"""The JSON object a request carries, or a 400 saying it did not carry one."""
from __future__ import annotations

from typing import Any

from flask import request
from werkzeug.exceptions import BadRequest


def json_body(silent: bool = False) -> dict[str, Any]:
    """The request's JSON object; an empty body is `{}`.

    A body that is not JSON, or is JSON of another shape (a list, a number),
    raises BadRequest -- the app answers 400 -- rather than reaching a route
    that calls `.get` on it and fails with a 500. `silent=True` keeps the older
    routes that ignored a bad body: it reads as `{}`.
    """
    try:
        body = request.get_json(force=silent, silent=silent)
    except BadRequest:
        raise
    except Exception as exc:  # Flask raises UnsupportedMediaType (415) for a non-JSON content type
        raise BadRequest("The request body must be JSON.") from exc
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise BadRequest("The request body must be a JSON object.")
    return body
