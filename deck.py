"""
The deck: all cards held in memory, the weighted choice of the next card, and batched writes back to Airtable.

API calls are the scarce resource (Airtable Free plan: 1000 per workspace per month), so:
- the whole table is loaded in one request (100 cards per request) and kept for DECK_MAX_AGE_MINUTES;
- showing a card costs no API call;
- view counts are queued and written in one batch every FLUSH_VIEWS_EVERY cards;
- skip, flag and archive are written immediately, because you expect them to stick.
"""

from __future__ import annotations

import datetime as dt
import math
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from loguru import logger

import global_constants as gc


@dataclass
class Card:
    rec_id: str
    card_id: int
    title: str = ""
    body: str = ""
    tags: list[str] = field(default_factory=list)
    images: list[dict] = field(default_factory=list)
    img_url: str = ""
    questions: str = ""
    num_views: int = 0
    initial_frequency: int = gc.INITIAL_FREQUENCY_DEFAULT
    frequency_decay: int = gc.FREQUENCY_DECAY_DEFAULT
    skip_until: dt.date | None = None
    archived: bool = False
    flagged: bool = False
    date_created: str = ""

    @classmethod
    def from_record(cls, rec: dict) -> "Card":
        f = rec.get("fields", {})
        return cls(
            rec_id=rec["id"],
            card_id=int(f.get(gc.F_CARD_ID) or 0),
            title=(f.get(gc.F_TITLE) or "").strip(),
            body=f.get(gc.F_BODY) or "",
            tags=split_tags(f.get(gc.F_TAGS)),
            images=f.get(gc.F_IMAGES) or [],
            img_url=f.get(gc.F_IMG_URL) or "",
            questions=f.get(gc.F_QUESTIONS) or "",
            num_views=int(f.get(gc.F_NUM_VIEWS) or 0),
            initial_frequency=int(f.get(gc.F_INITIAL_FREQUENCY) or gc.INITIAL_FREQUENCY_DEFAULT),
            frequency_decay=int(f.get(gc.F_FREQUENCY_DECAY) or gc.FREQUENCY_DECAY_DEFAULT),
            skip_until=parse_date(f.get(gc.F_SKIP_UNTIL)),
            archived=bool(f.get(gc.F_ARCHIVED)),
            flagged=bool(f.get(gc.F_FLAGGED)),
            date_created=f.get(gc.F_DATE_CREATED) or "",
        )

    @property
    def weight(self) -> float:
        return get_weight(self.initial_frequency, self.num_views, self.frequency_decay)


def split_tags(raw) -> list[str]:
    if not raw:
        return []
    return [t for t in str(raw).replace(",", " ").split() if t]


def parse_date(raw) -> dt.date | None:
    if not raw:
        return None
    try:
        return dt.date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def get_weight(initial_freq: int, num_views: int, decay_rate: int) -> float:
    """Chance of a card being picked. Falls exponentially with views; decay_rate 1 (slow) to 10 (fast)."""
    num_views = min(max(num_views, 0), gc.MAX_INFREQUENCY)
    decay_rate = min(max(decay_rate, 1), gc.FREQUENCY_DECAY_RATE_MAX)
    initial_freq = min(max(initial_freq, 1), gc.INITIAL_FREQUENCY_MAX)
    return initial_freq * math.exp(-num_views / (gc.FREQUENCY_DECAY_RATE_MAX - decay_rate + 1))


class Deck:
    def __init__(self, table, excluded_tags: set[str], today_fn, max_age_minutes: float = gc.DECK_MAX_AGE_MINUTES):
        self.table = table
        self.excluded_tags = {t.lower() for t in excluded_tags}
        self.today = today_fn
        self.max_age = max_age_minutes * 60
        self.cards: dict[str, Card] = {}
        self.loaded_at = 0.0
        self.recent: deque[str] = deque(maxlen=gc.RECENT_MEMORY)
        self.pending_views: dict[str, int] = {}
        self.views_since_flush = 0
        self.lock = threading.RLock()
        self.last_error: str | None = None

    # ---- loading -------------------------------------------------------------
    def ensure_loaded(self, force: bool = False) -> None:
        with self.lock:
            if not force and self.cards and time.time() - self.loaded_at < self.max_age:
                return
            self.flush_views()
            try:
                records = self.table.all(fields=gc.DECK_FIELDS)
            except Exception as e:  # network or API error: keep serving the old deck if we have one
                self.last_error = f"Couldn't reach Airtable ({e.__class__.__name__}). Showing saved cards."
                logger.error(f"Deck load failed: {e!r}")
                if not self.cards:
                    raise
                return
            self.cards = {r["id"]: Card.from_record(r) for r in records}
            self.loaded_at = time.time()
            self.last_error = None
            logger.info(f"Loaded {len(self.cards)} cards from Airtable")

    def by_card_id(self, card_id: int) -> Card | None:
        self.ensure_loaded()
        return next((c for c in self.cards.values() if c.card_id == card_id), None)

    # ---- choosing ------------------------------------------------------------
    def is_eligible(self, card: Card) -> bool:
        if card.archived:
            return False
        if card.skip_until and card.skip_until > self.today():
            return False
        if self.excluded_tags and {t.lower() for t in card.tags} & self.excluded_tags:
            return False
        return bool(card.title or card.body or card.images)

    def eligible(self) -> list[Card]:
        self.ensure_loaded()
        return [c for c in self.cards.values() if self.is_eligible(c)]

    def pick_next(self) -> Card | None:
        with self.lock:
            pool = self.eligible()
            if not pool:
                return None
            fresh = [c for c in pool if c.rec_id not in self.recent]
            if fresh:
                pool = fresh
            weights = [c.weight for c in pool]
            if sum(weights) <= 0:
                return random.choice(pool)
            return random.choices(pool, weights=weights, k=1)[0]

    # ---- recording -----------------------------------------------------------
    def record_view(self, card: Card) -> None:
        with self.lock:
            card.num_views += 1
            self.recent.append(card.rec_id)
            self.pending_views[card.rec_id] = card.num_views
            self.views_since_flush += 1
            if self.views_since_flush >= gc.FLUSH_VIEWS_EVERY:
                self.flush_views()

    def flush_views(self) -> None:
        with self.lock:
            if not self.pending_views:
                return
            updates = [{"id": rid, "fields": {gc.F_NUM_VIEWS: n}} for rid, n in self.pending_views.items()]
            try:
                self.table.batch_update(updates)
                logger.info(f"Saved view counts for {len(updates)} cards")
                self.pending_views.clear()
                self.views_since_flush = 0
            except Exception as e:
                logger.error(f"Saving view counts failed, will retry later: {e!r}")

    def _write(self, card: Card, fields: dict) -> bool:
        try:
            self.table.update(card.rec_id, fields)
            return True
        except Exception as e:
            logger.error(f"Update of card {card.card_id} failed: {e!r}")
            self.last_error = "Couldn't save that change to Airtable. Try again."
            return False

    def skip(self, card: Card, days: int) -> bool:
        until = self.today() + dt.timedelta(days=days)
        if self._write(card, {gc.F_SKIP_UNTIL: until.isoformat()}):
            card.skip_until = until
            return True
        return False

    def set_flag(self, card: Card, flagged: bool) -> bool:
        if self._write(card, {gc.F_FLAGGED: flagged}):
            card.flagged = flagged
            return True
        return False

    def archive(self, card: Card) -> bool:
        if self._write(card, {gc.F_ARCHIVED: True}):
            card.archived = True
            return True
        return False

    def replace(self, record: dict) -> Card:
        """Put a freshly created or edited record into the deck without reloading everything."""
        with self.lock:
            card = Card.from_record(record)
            if card.rec_id in self.pending_views:  # keep a view count we haven't saved yet
                card.num_views = max(card.num_views, self.pending_views[card.rec_id])
            self.cards[card.rec_id] = card
            return card
