"""Consultant profile: who you are, what you sell and at what price.

Prices and service names only ever come from this file. The model never
invents a price, so a draft proposal cannot quote a number you did not set.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(ValueError):
    """Raised when the consultant profile is missing something it needs."""


@dataclass
class Phase:
    name: str
    weeks: int
    deliverables: list[str]


@dataclass
class Service:
    key: str
    name: str
    summary: str
    keywords: list[str]
    price: float
    price_note: str
    min_budget: float
    phases: list[Phase] = field(default_factory=list)

    @property
    def total_weeks(self) -> int:
        return sum(p.weeks for p in self.phases)


@dataclass
class ConsultantProfile:
    name: str
    business: str
    email_signature: str
    currency_symbol: str
    proposal_valid_days: int
    services: list[Service]

    def service(self, key: str) -> Service | None:
        return next((s for s in self.services if s.key == key), None)


def _require(data: dict, key: str, where: str):
    if key not in data or data[key] in (None, "", []):
        raise ConfigError(f"{where}: '{key}' is required")
    return data[key]


def parse_profile(data: dict) -> ConsultantProfile:
    services = []
    keys = set()
    for i, raw in enumerate(_require(data, "services", "profile")):
        where = f"services[{i}]"
        key = _require(raw, "key", where)
        if key in keys:
            raise ConfigError(f"{where}: duplicate service key '{key}'")
        keys.add(key)
        price = float(_require(raw, "price", where))
        if price <= 0:
            raise ConfigError(f"{where}: price must be above 0")
        phases = [
            Phase(
                name=_require(p, "name", f"{where}.phases[{j}]"),
                weeks=int(_require(p, "weeks", f"{where}.phases[{j}]")),
                deliverables=list(p.get("deliverables", [])),
            )
            for j, p in enumerate(_require(raw, "phases", where))
        ]
        services.append(
            Service(
                key=key,
                name=_require(raw, "name", where),
                summary=_require(raw, "summary", where),
                keywords=[k.lower() for k in _require(raw, "keywords", where)],
                price=price,
                price_note=raw.get("price_note", "fixed fee"),
                min_budget=float(raw.get("min_budget", 0)),
                phases=phases,
            )
        )
    return ConsultantProfile(
        name=_require(data, "name", "profile"),
        business=_require(data, "business", "profile"),
        email_signature=_require(data, "email_signature", "profile"),
        currency_symbol=data.get("currency_symbol", "£"),
        proposal_valid_days=int(data.get("proposal_valid_days", 30)),
        services=services,
    )


def load_profile(path: str | Path) -> ConsultantProfile:
    path = Path(path)
    if not path.exists():
        raise ConfigError(
            f"{path} not found. Copy config/consultant.example.json and edit it."
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    return parse_profile(data)
