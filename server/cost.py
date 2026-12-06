"""Claude çağrılarının tahmini maliyeti: usage token sayıları günlük toplanır (data/cost.json)."""
import json
import os
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import anthropic

# $/MTok (girdi, çıktı). shortcut: listede olmayan model haiku fiyatıyla sayılır, model eklenince buraya yaz
PRICES = {"claude-haiku-5-5": (0.10, 0.50)}


def usd(model: str, u) -> float:
    pin, pout = PRICES.get(model, PRICES["claude-haiku-5-5"])
    # önbellek yazma 1.25x, okuma 0.1x girdi fiyatı
    tin = (u.input_tokens + 1.25 * (getattr(u, "cache_creation_input_tokens", 0) or 0)
           + 0.1 * (getattr(u, "cache_read_input_tokens", 0) or 0))
    return (tin * pin + u.output_tokens * pout) / 1e6


class Cost:
    def __init__(self, path: Path):
        self.path = Path(path)
        try:
            self.days = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            self.days = {}

    def add(self, model: str, usage, day: str | None = None) -> None:
        day = day or date.today().isoformat()
        self.days[day] = self.days.get(day, 0.0) + usd(model, usage)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.days), "utf-8")
        os.replace(tmp, self.path)

    def today(self) -> float:
        return self.days.get(date.today().isoformat(), 0.0)

    def month(self) -> float:
        m = date.today().isoformat()[:7]
        return sum(v for k, v in self.days.items() if k.startswith(m))


def metered(factory, on_usage, on_auth_error):
    """İstemci fabrikasını sarar: her yanıtın usage'ı on_usage'a, 401 on_auth_error'a gider."""
    def make(key):
        client = factory(key)

        async def create(**kw):
            try:
                r = await client.messages.create(**kw)
            except anthropic.AuthenticationError:
                on_auth_error()
                raise
            if getattr(r, "usage", None) is not None:
                on_usage(kw.get("model", ""), r.usage)
            return r
        return SimpleNamespace(messages=SimpleNamespace(create=create))
    return make
