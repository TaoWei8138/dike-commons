"""Explicit, bounded Chat Completions calls for synthetic simulations."""

from __future__ import annotations

import http.client
import json
import tomllib
from pathlib import Path
from typing import TypeVar
from urllib.parse import urlsplit

from pydantic import Field, SecretStr

from .allocation import Key, MAX_BATCH
from .policy import Article

Reply = TypeVar("Reply", bound=Article)


class Match(Article):
    household: Key
    kit: Key


class Proposal(Article):
    orders: tuple[Match, ...] = Field(min_length=1, max_length=MAX_BATCH)
    explanation: str = Field(min_length=1, max_length=500)


class Settings(Article):
    base_url: str
    model: str = Field(min_length=1, max_length=160)
    api_key: SecretStr = Field(min_length=1)
    max_calls: int = Field(default=1, ge=1, le=90)
    timeout_seconds: int = Field(default=60, ge=1, le=300)


class Unavailable(Exception):
    """Public error code only. Provider bodies and headers can contain secrets."""


PROMPT = """Allocate one day of fictional aid under the supplied community priorities.
Return just a JSON object {"orders":[{"household":"ID","kit":"ID"}],"explanation":"brief trade-off"}.
Use exactly the required number of orders. Use each household and kit at most once.
Only use kits listed for that household. An in-stock kit costs zero. Choosing a quote buys it.
Total prices must fit the purchase budget after delivery and audits. Preserve at least the
reference number of urgent households. Compare removed and added households in descending score
order: each replacement may lose at most max_score_gap points. Respect those limits even if
other options look appealing. Consider urgency, waiting, completing cases, supplies about to
expire and conserving cash for later days. You can retain the reference if it is best.
Give one short explanation in English (at most 400 characters), citing a concrete trade-off.
Never predict arrival of future gifts or add instructions, identifiers or fields outside the schema."""


class Planner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.calls = 0
        self.stopped = False
        self.url = urlsplit(settings.base_url)
        if (
            self.url.scheme != "https"
            or not self.url.hostname
            or self.url.username is not None
            or self.url.query
            or self.url.fragment
            or not settings.model.strip()
            or not settings.api_key.get_secret_value().strip()
        ):
            raise ValueError("Check the HTTPS base_url, model and api_key in the local TOML file.")

    @classmethod
    def load(cls, path: Path) -> Planner:
        try:
            with path.open("rb") as stream:
                return cls(Settings.model_validate(tomllib.load(stream)))
        except (ValueError, OSError, UnicodeError):
            raise ValueError("Check the local TOML file, HTTPS base_url, model and api_key.") from None

    def propose(self, data: dict) -> Proposal:
        proposal = self.request(PROMPT, data, Proposal)
        if not proposal.explanation.strip():
            raise Unavailable("invalid_response")
        return proposal

    def request(self, prompt: str, data: dict, schema: type[Reply]) -> Reply:
        """Use the same request budget and redaction for review and dispatch."""
        if self.stopped:
            raise Unavailable("provider_paused")
        if self.calls >= self.settings.max_calls:
            raise Unavailable("call_limit")
        self.calls += 1
        body = json.dumps(
            {
                "model": self.settings.model,
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": json.dumps(data, separators=(",", ":"))},
                ],
            }
        ).encode()
        key = self.settings.api_key.get_secret_value()
        try:
            connection = http.client.HTTPSConnection(
                self.url.hostname, self.url.port, timeout=self.settings.timeout_seconds
            )
            try:
                connection.request(
                    "POST",
                    self.url.path.rstrip("/") + "/chat/completions",
                    body,
                    {"Content-Type": "application/json", "Authorization": "Bearer " + key},
                )
                response = connection.getresponse()
                if response.status != 200:
                    self.stopped = True
                    raise Unavailable(f"http_{response.status}")
                raw = response.read(262145)
            finally:
                connection.close()
        except (http.client.HTTPException, OSError, ValueError, OverflowError):
            self.stopped = True
            raise Unavailable("connection_failed") from None

        try:
            if len(raw) > 262144:
                raise ValueError
            content = json.loads(raw)["choices"][0]["message"]["content"]
            if not isinstance(content, str) or key in content:
                raise ValueError
            reply = schema.model_validate_json(content)
            if key in reply.model_dump_json():
                raise ValueError
            return reply
        except (KeyError, IndexError, TypeError, ValueError, RecursionError):
            raise Unavailable("invalid_response") from None
