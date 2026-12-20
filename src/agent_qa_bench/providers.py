"""Explicit opt-in HTTP transports. No network activity on import."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .chaos_proxy import Response


def http_json(url, headers=None, timeout=15):
    def post(payload):
        req = Request(url, data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", **(headers or {})})
        start = time.monotonic()
        try:
            stream = urlopen(req, timeout=timeout)
        except HTTPError as exc:
            stream = exc
        except URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise TimeoutError from exc
            raise
        with stream:
            body = stream.read().decode("utf-8")
            elapsed = round((time.monotonic() - start) * 1000)
            return Response(stream.status, body, {"Retry-After": stream.headers.get("Retry-After", "")},
                            elapsed)
    return post


def openai(api_key, model):
    send = http_json("https://api.openai.com/v1/chat/completions",
                     {"Authorization": f"Bearer {api_key}"})
    return lambda prompt: send({"model": model, "messages": [{"role": "user", "content": prompt}]})


def gemini(api_key, model):
    url = "https://generativelanguage.googleapis.com/v1beta/models/"
    send = http_json(url + quote(model, safe="") + ":generateContent", {"x-goog-api-key": api_key})
    return lambda prompt: send({"contents": [{"parts": [{"text": prompt}]}]})
