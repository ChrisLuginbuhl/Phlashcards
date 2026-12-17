"""Tunable settings for Phlashcards. Secrets and deployment settings come from environment variables (see readme)."""

# Scheduling
INITIAL_FREQUENCY_DEFAULT = 5
INITIAL_FREQUENCY_MAX = 10
FREQUENCY_DECAY_DEFAULT = 5
FREQUENCY_DECAY_RATE_MAX = 10
MAX_INFREQUENCY = 20          # num_views above which a card's frequency stops declining
RECENT_MEMORY = 3             # don't repeat any of the last N cards shown (if the deck is big enough)

# Airtable API usage (Free plan: 1000 calls per workspace per month)
DECK_MAX_AGE_MINUTES = 45     # reload the whole deck (1 call per 100 cards) after this long.
                              # Must stay under ~2 h, when Airtable image links expire.
FLUSH_VIEWS_EVERY = 5         # save view counts to Airtable after this many cards (1 call per 10 cards)

# Tags whose cards never come up in the review rotation (they still show in the card list)
EXCLUDED_TAGS_DEFAULT = "Language"

# Airtable table and field names
CARDS_TABLE = "cards_table"
F_CARD_ID = "card_id"
F_TITLE = "title"
F_BODY = "body"
F_TAGS = "tags"
F_IMAGES = "images"
F_IMG_URL = "img_url"          # older single-image link field, still displayed
F_QUESTIONS = "questions"
F_NUM_VIEWS = "num_views"
F_INITIAL_FREQUENCY = "initial_frequency"
F_FREQUENCY_DECAY = "frequency_decay"
F_SKIP_UNTIL = "skip_until"
F_ARCHIVED = "archived"
F_FLAGGED = "flagged"
F_AUTHOR = "author"
F_DATE_CREATED = "date_created"

DECK_FIELDS = [
    F_CARD_ID, F_TITLE, F_BODY, F_TAGS, F_IMAGES, F_IMG_URL, F_QUESTIONS, F_NUM_VIEWS,
    F_INITIAL_FREQUENCY, F_FREQUENCY_DECAY, F_SKIP_UNTIL, F_ARCHIVED, F_FLAGGED, F_DATE_CREATED,
]
