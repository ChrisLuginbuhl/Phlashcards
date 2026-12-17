"""
Phlashcards — Chris Luginbuhl

A personal flashcard app. Cards live in Airtable; newer cards come up often, then less often as you see them
(inspired by the Pimsleur courses). Each card can carry Claude-written recall prompts: blanks to fill in for
short cards, a few questions for longer ones.

Access: there are no accounts. Open the app once with ?key=<ACCESS_KEY> (e.g. from a home-screen icon);
the browser then remembers you for 400 days.

Environment variables:
    AIRTABLE_API_KEY   Airtable personal access token (scopes data.records:read + data.records:write, this base only)
    AIRTABLE_BASE_ID   e.g. apphxdXhxDW6p0jWU
    ACCESS_KEY         a long random string; anyone with it can use the app
    APP_SECRET_KEY     another long random string; signs the login cookie (keep it the same across restarts)
    EXCLUDED_TAGS      optional, space-separated (default "Language")
    APP_TIMEZONE       optional (default America/Vancouver)
"""

from __future__ import annotations

import datetime as dt
import hmac
import os
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from loguru import logger
from werkzeug.middleware.proxy_fix import ProxyFix

import global_constants as gc
from deck import Card, Deck, split_tags
from forms import ActionForm, CardForm, SkipForm
from render import body_html, clean_html, image_urls, is_html, parse_recall, plain_to_html

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # Airtable's limit for direct uploads


def create_app(table=None, config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)  # PythonAnywhere terminates HTTPS in front of us
    app.config.update(
        SECRET_KEY=os.environ.get("APP_SECRET_KEY"),
        ACCESS_KEY=os.environ.get("ACCESS_KEY"),
        PERMANENT_SESSION_LIFETIME=dt.timedelta(days=400),
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=40 * 1024 * 1024,
        WTF_CSRF_TIME_LIMIT=None,  # forms left open on the phone for hours still submit
    )
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"] or not app.config["ACCESS_KEY"]:
        raise RuntimeError("Set APP_SECRET_KEY and ACCESS_KEY environment variables.")

    if table is None:
        from pyairtable import Api
        table = Api(os.environ["AIRTABLE_API_KEY"]).table(os.environ["AIRTABLE_BASE_ID"], gc.CARDS_TABLE)

    tz = ZoneInfo(os.environ.get("APP_TIMEZONE", "America/Vancouver"))
    excluded = set(split_tags(os.environ.get("EXCLUDED_TAGS", gc.EXCLUDED_TAGS_DEFAULT)))
    deck = Deck(table, excluded, today_fn=lambda: dt.datetime.now(tz).date())
    app.extensions["deck"] = deck

    # ---- access ------------------------------------------------------------------
    @app.before_request
    def require_key():
        if request.endpoint == "static":
            return None
        key = request.args.get("key")
        if key is not None:
            if hmac.compare_digest(key, app.config["ACCESS_KEY"]):
                session.clear()
                session["ok"] = True
                session.permanent = True
                args = {k: v for k, v in request.args.items() if k != "key"}
                return redirect(url_for(request.endpoint, **(request.view_args or {}), **args))
            abort(403)
        if not session.get("ok"):
            abort(403)
        return None

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("403.html"), 403

    @app.context_processor
    def inject():
        return {"deck_error": deck.last_error}

    def get_card_or_404(card_id: int) -> Card:
        card = deck.by_card_id(card_id)
        if not card:
            abort(404)
        return card

    def card_view(card: Card):
        recall = parse_recall(card.questions)
        images = image_urls(card.images)
        if card.img_url and not images:
            images = [{"src": card.img_url, "full": card.img_url, "name": "image"}]
        has_text = bool(card.body and card.body.strip())
        return render_template(
            "card.html",
            card=card,
            body=body_html(card.body),
            recall=recall,
            images=images,
            image_prompt=bool(images) and not has_text,  # image-only card: title is the prompt
            skip_form=SkipForm(),
            action_form=ActionForm(),
        )

    # ---- review ------------------------------------------------------------------
    @app.route("/")
    def show_next():
        try:
            card = deck.pick_next()
        except Exception:
            return render_template("message.html", heading="Can't reach Airtable",
                                   text="Check your connection and try again."), 503
        if not card:
            return render_template("message.html", heading="Nothing due",
                                   text="Every card is skipped or archived for now.")
        deck.record_view(card)
        return card_view(card)

    @app.route("/card/<int:card_id>")
    def show_card(card_id):
        card = get_card_or_404(card_id)
        deck.record_view(card)
        return card_view(card)

    @app.post("/card/<int:card_id>/skip")
    def skip_card(card_id):
        card = get_card_or_404(card_id)
        form = SkipForm()
        if form.validate_on_submit() and deck.skip(card, form.days.data):
            flash(f"“{card.title}” skipped for {form.days.data} day{'s' if form.days.data != 1 else ''}.")
        return redirect(url_for("show_next"))

    @app.post("/card/<int:card_id>/flag")
    def flag_card(card_id):
        card = get_card_or_404(card_id)
        if ActionForm().validate_on_submit() and deck.set_flag(card, not card.flagged):
            flash("Flagged to fix later." if card.flagged else "Flag removed.")
        return redirect(request.referrer or url_for("show_card", card_id=card_id))

    @app.post("/card/<int:card_id>/archive")
    def archive_card(card_id):
        card = get_card_or_404(card_id)
        if ActionForm().validate_on_submit() and deck.archive(card):
            flash(f"“{card.title}” archived.")
        return redirect(url_for("show_next"))

    # ---- browsing ----------------------------------------------------------------
    @app.route("/cards")
    def list_cards():
        deck.ensure_loaded()
        tag = request.args.get("tag", "")
        show = request.args.get("show", "")
        cards = sorted(deck.cards.values(), key=lambda c: c.card_id, reverse=True)
        if show == "archived":
            cards = [c for c in cards if c.archived]
        else:
            cards = [c for c in cards if not c.archived]
        if show == "flagged":
            cards = [c for c in cards if c.flagged]
        if tag:
            cards = [c for c in cards if tag.lower() in (t.lower() for t in c.tags)]
        all_tags = sorted({t for c in deck.cards.values() if not c.archived for t in c.tags}, key=str.lower)
        return render_template("cards.html", cards=cards, all_tags=all_tags, tag=tag, show=show,
                               eligible_ids={c.rec_id for c in deck.eligible()},
                               action_form=ActionForm(), refresh_minutes=gc.DECK_MAX_AGE_MINUTES)

    @app.post("/reload")
    def reload_deck():
        if ActionForm().validate_on_submit():
            deck.ensure_loaded(force=True)
            flash(f"Reloaded {len(deck.cards)} cards from Airtable.")
        return redirect(request.referrer or url_for("list_cards"))

    # ---- add / edit --------------------------------------------------------------
    def fields_from_form(form: CardForm) -> dict:
        body = form.body.data or ""
        body = clean_html(body) if is_html(body) else body
        if body.strip() in ("", "<p></p>", "<p><br></p>"):
            body = ""
        return {
            gc.F_TITLE: form.title.data.strip(),
            gc.F_BODY: body,
            gc.F_TAGS: " ".join(split_tags(form.tags.data)),
            gc.F_QUESTIONS: (form.questions.data or "").strip(),
            gc.F_INITIAL_FREQUENCY: form.initial_frequency.data,
            gc.F_FREQUENCY_DECAY: form.frequency_decay.data,
            gc.F_SKIP_UNTIL: form.skip_until.data.isoformat() if form.skip_until.data else None,
            gc.F_FLAGGED: bool(form.flagged.data),
        }

    def attach_images(rec_id: str, form: CardForm, existing: list[dict]) -> list[str]:
        """Upload new image files and/or an image web address. Returns problems to report."""
        problems = []
        if form.image_url.data:
            keep = [{"id": a["id"]} for a in existing if a.get("id")]
            try:
                table.update(rec_id, {gc.F_IMAGES: keep + [{"url": form.image_url.data}]})
            except Exception as e:
                problems.append(f"Couldn't copy the image from that address ({e.__class__.__name__}).")
        for f in form.new_images.data or []:
            if not getattr(f, "filename", ""):
                continue
            data = f.read()
            if len(data) > MAX_UPLOAD_BYTES:
                problems.append(f"{f.filename} is over 5 MB; resize it and try again.")
                continue
            try:
                table.upload_attachment(rec_id, gc.F_IMAGES, f.filename, content=data,
                                        content_type=f.mimetype or "image/jpeg")
            except Exception as e:
                problems.append(f"Couldn't upload {f.filename} ({e.__class__.__name__}).")
        return problems

    @app.route("/new", methods=["GET", "POST"])
    def new_card():
        form = CardForm()
        if form.validate_on_submit():
            fields = fields_from_form(form)
            fields.update({gc.F_NUM_VIEWS: 0, gc.F_AUTHOR: "Chris"})
            fields = {k: v for k, v in fields.items() if v not in (None, "")}
            rec = table.create(fields)
            problems = attach_images(rec["id"], form, [])
            if form.new_images.data or form.image_url.data:
                rec = table.get(rec["id"])
            card = deck.replace(rec)
            for p in problems:
                flash(p)
            flash("Card created.")
            return redirect(url_for("show_card", card_id=card.card_id))
        return render_template("edit.html", form=form, card=None, body_for_editor="")

    @app.route("/edit/<int:card_id>", methods=["GET", "POST"])
    def edit_card(card_id):
        cached = get_card_or_404(card_id)
        rec = table.get(cached.rec_id)  # edit the live record, not a cached copy
        card = Card.from_record(rec)
        form = CardForm()
        if form.validate_on_submit():
            fields = fields_from_form(form)
            rec = table.update(card.rec_id, fields)
            problems = attach_images(card.rec_id, form, rec.get("fields", {}).get(gc.F_IMAGES, []))
            if form.new_images.data or form.image_url.data:
                rec = table.get(card.rec_id)
            deck.replace(rec)
            for p in problems:
                flash(p)
            flash("Card saved.")
            return redirect(url_for("show_card", card_id=card_id))
        if request.method == "GET":
            form.title.data = card.title
            form.tags.data = " ".join(card.tags)
            form.questions.data = card.questions
            form.initial_frequency.data = card.initial_frequency
            form.frequency_decay.data = card.frequency_decay
            form.skip_until.data = card.skip_until if card.skip_until and card.skip_until > deck.today() else None
            form.flagged.data = card.flagged
        body_for_editor = clean_html(card.body) if is_html(card.body) else plain_to_html(card.body)
        return render_template("edit.html", form=form, card=card, body_for_editor=body_for_editor,
                               images=image_urls(card.images))

    @app.route("/about")
    def about():
        return render_template("about.html", deck=deck)

    logger.info("Phlashcards ready")
    return app


if __name__ == "__main__":
    # Local testing: http://127.0.0.1:5001/?key=<ACCESS_KEY>
    application = create_app(config={"SESSION_COOKIE_SECURE": False})
    application.run(host="127.0.0.1", port=5001, debug=False)
