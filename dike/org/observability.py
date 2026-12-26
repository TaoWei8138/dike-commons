"""
org/observability.py — 可观测性 (Observability)

每个有后果的动作都应可观测、可度量。事件总线让外部观察者（审计员、仪表盘、
未来的优化型 Agent）订阅组织行为 —— 这是"透明度"与"自我改进"的基础设施。

Every consequential action should be observable and measurable. The event bus lets
external observers (auditors, dashboards, future optimizer agents) subscribe to
organizational behavior — the substrate of transparency and self-improvement.
"""

from __future__ import annotations

from typing import Callable

from dike.org.contracts import OrgEvent, Outcome

EventHandler = Callable[[OrgEvent], None]
MetricHandler = Callable[[Outcome], None]


class EventBus:
    """轻量发布/订阅总线。组织内动作在此广播事件与度量。
    A lightweight pub/sub bus. Organizational actions broadcast events & metrics here."""

    def __init__(self) -> None:
        self._event_subs: list[EventHandler] = []
        self._metric_subs: list[MetricHandler] = []

    def subscribe_events(self, handler: EventHandler) -> None:
        self._event_subs.append(handler)

    def subscribe_metrics(self, handler: MetricHandler) -> None:
        self._metric_subs.append(handler)

    def publish_event(self, event: OrgEvent) -> None:
        for handler in list(self._event_subs):
            handler(event)

    def publish_metric(self, outcome: Outcome) -> None:
        for handler in list(self._metric_subs):
            handler(outcome)
