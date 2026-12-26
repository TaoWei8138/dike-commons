"""
org/memory.py — 组织记忆与知识 (Organizational memory & knowledge)

组织随时间积累制度化知识：过往决策、结果、经验教训、政策演变。这是组织长期
演进与"自我改进"的基质。本文件定义契约 + 开箱即用的内存实现；生产可替换为
向量库、图数据库或 RAG 系统。

The org accumulates institutional knowledge over time: past decisions, outcomes, lessons
learned, policy evolution. This is the substrate of long-term evolution and self-improvement.
This file defines the contract + an out-of-the-box in-memory impl; production may swap in a
vector store, graph database, or RAG system.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod

from pydantic import BaseModel, Field


class KnowledgeRecord(BaseModel):
    """一条制度化知识。A unit of institutional knowledge."""

    id: str
    content: str
    source: str  # 谁/什么产生了它 (who/what produced it)
    kind: str = "note"  # "decision" | "outcome" | "lesson" | "policy" | ...
    tags: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    created: float = Field(default_factory=time.time)


class KnowledgeStore(ABC):
    """知识存储抽象：记忆 / 回忆 / 综合。
    Abstract knowledge store: remember / recall / synthesize."""

    @abstractmethod
    def remember(self, record: KnowledgeRecord) -> KnowledgeRecord:
        """写入一条知识。"""

    @abstractmethod
    def recall(self, query: str, limit: int = 10) -> list[KnowledgeRecord]:
        """按查询召回相关记忆。"""

    @abstractmethod
    def synthesize(self, topic: str) -> str:
        """就某主题综合现有记忆（未来可由 LLM 实现）。"""


class InMemoryKnowledgeStore(KnowledgeStore):
    """开箱即用的内存知识库（关键词召回）。任何组织可立即部署。
    Out-of-the-box in-memory knowledge store (keyword recall)."""

    def __init__(self) -> None:
        self._records: list[KnowledgeRecord] = []

    def remember(self, record: KnowledgeRecord) -> KnowledgeRecord:
        self._records.append(record)
        return record

    def recall(self, query: str, limit: int = 10) -> list[KnowledgeRecord]:
        q = query.lower()
        scored: list[tuple[KnowledgeRecord, int]] = []
        for r in self._records:
            tag_hit = sum(1 for t in r.tags if t.lower() in q)
            content_hit = 1 if q in r.content.lower() else 0
            score = tag_hit + content_hit
            if score > 0:
                scored.append((r, score))
        scored.sort(key=lambda x: -x[1])
        return [r for r, _ in scored[:limit]]

    def synthesize(self, topic: str) -> str:
        recs = self.recall(topic)
        return f"[{len(recs)} records synthesized on '{topic}']"
