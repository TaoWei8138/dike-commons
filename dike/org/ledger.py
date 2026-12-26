"""In-memory simulation log. Link checks do not authenticate the events."""

from __future__ import annotations

import hashlib
import json
import time
from abc import ABC, abstractmethod
from typing import Any, Optional

from pydantic import BaseModel, Field

from dike.org.contracts import OrgEvent


class LedgerEntry(BaseModel):
    """One recorded event and its predecessor reference."""

    index: int
    prev_hash: str
    event_type: str
    payload_hash: str
    timestamp: float = Field(default_factory=time.time)
    subject: Optional[str] = None  # 该记录关于哪个实体 (for history_of queries)
    # 原始事件 dict（不同 ledger 实现可能填充；invariant 等需要读 payload 时用）
    # Raw event dict (different ledger impls may populate; used by invariants that need payload).
    event_dict: Optional[dict[str, Any]] = None
    payload_json: Optional[str] = None  # Serialized event


class Ledger(ABC):
    """Record and look up events for a simulated organization."""

    @abstractmethod
    def append(self, event: OrgEvent, subject: Optional[str] = None) -> LedgerEntry:
        """Append an event and return its record."""

    @abstractmethod
    def verify(self) -> bool:
        """Check consistency of predecessor links."""

    @abstractmethod
    def history_of(self, subject: str) -> list[LedgerEntry]:
        """List the events for a subject."""

    @abstractmethod
    def query(self, **filters: Any) -> list[LedgerEntry]:
        """Filter events by field."""

    @abstractmethod
    def tail_hash(self) -> str:
        """Return the latest payload reference."""


class InMemoryLedger(Ledger):
    """Keep a per-round event list in memory. No persistent storage."""

    def __init__(self) -> None:
        self._entries: list[LedgerEntry] = []
        self._tail = "0" * 64

    def append(self, event: OrgEvent, subject: Optional[str] = None) -> LedgerEntry:
        payload = json.dumps(
            {"type": event.type, "actor": event.actor, "payload": event.payload, "ts": event.timestamp},
            sort_keys=True,
        ).encode()
        payload_hash = hashlib.sha256(payload).hexdigest()
        event_dict = {
            "type": event.type,
            "actor": event.actor,
            "payload": event.payload,
            "ts": event.timestamp,
            "subject": subject,
        }
        entry = LedgerEntry(
            index=len(self._entries),
            prev_hash=self._tail,
            event_type=event.type,
            payload_hash=payload_hash,
            subject=subject,
            event_dict=event_dict,
            payload_json=payload.decode("utf-8"),
        )
        self._entries.append(entry)
        self._tail = payload_hash
        event.ledger_ref = payload_hash
        return entry

    def verify(self) -> bool:
        tail = "0" * 64
        for entry in self._entries:
            if entry.prev_hash != tail:
                return False
            tail = entry.payload_hash
        return True

    def history_of(self, subject: str) -> list[LedgerEntry]:
        return [e for e in self._entries if e.subject == subject]

    def query(self, **filters: Any) -> list[LedgerEntry]:
        result = self._entries
        for key, value in filters.items():
            result = [e for e in result if getattr(e, key, None) == value]
        return result

    def tail_hash(self) -> str:
        return self._tail
