# Phlashcards

A personal flashcard app (Python 3.13, Flask 3, Airtable). Newer cards come up often, then less often as you
see them, inspired by the Pimsleur courses. Cards can carry Claude-written recall prompts: tap-to-reveal blanks
for short cards, a few questions for longer ones. Image-only cards show the title as the prompt and hide the
picture until you tap Reveal.

## How cards get in
- **Phone, by voice or paste:** the "New Card" and "Send Cards" iOS Shortcuts (Notes → Airtable).
- **Phone, images:** the "New Image Card" Shortcut (Photos share sheet → Airtable).
- **Here:** the New and Edit pages (rich-text editor, image upload or image web address).
- **Airtable:** edit anything directly; the app picks changes up within 45 minutes, or tap *Reload* on the Cards page.

## Airtable fields used (cards_table)
`card_id` `title` `body` `tags` `images` `img_url` `questions` `questions_written_at` `body_modified`
`num_views` `initial_frequency` `frequency_decay` `skip_until` `archived` `flagged` `author` `date_created`

`questions` holds either `{"type":"blanks","text":"… [[hidden phrase]] …"}`,
`{"type":"questions","items":["…","…"]}`, or plain text with one question per line.

## API budget
Airtable's Free plan allows 1000 API calls per workspace per month. The app loads all cards in one call
(100 cards per call) and keeps them for 45 minutes; showing a card costs nothing; view counts are saved in one
call every 5 cards; skip, flag, archive and edits are saved straight away. A 5-card daily session uses about 2–3 calls.

## Deploying on PythonAnywhere
1. **Code:** in a Bash console: `git clone https://github.com/ChrisLuginbuhl/Phlashcards.git` (or `git pull`).
2. **Virtualenv:** `mkvirtualenv phlash --python=python3.13` then `pip install -r ~/Phlashcards/requirements.txt pillow`,
   then `python ~/Phlashcards/tools/make_icon.py` to draw the home-screen icon.
3. **Web app:** Web tab → Add a new web app → Manual configuration → Python 3.13.
   Set *Source code* and *Working directory* to `/home/<you>/Phlashcards`, *Virtualenv* to `/home/<you>/.virtualenvs/phlash`.
4. **Secrets:** create `/home/<you>/Phlashcards/.env` (never commit it):
   ```
   AIRTABLE_API_KEY=pat...
   AIRTABLE_BASE_ID=apphxdXhxDW6p0jWU
   ACCESS_KEY=<long random string>
   APP_SECRET_KEY=<another long random string>
   ```
   Make the random strings with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.
5. **WSGI file** (Web tab → WSGI configuration file): replace its contents with
   ```python
   import sys, os
   path = '/home/<you>/Phlashcards'
   if path not in sys.path:
       sys.path.insert(0, path)
   with open(os.path.join(path, '.env')) as f:
       for line in f:
           if '=' in line and not line.lstrip().startswith('#'):
               k, v = line.strip().split('=', 1)
               os.environ.setdefault(k, v)
   from main import create_app
   application = create_app()
   ```
6. **Security:** Web tab → turn on *Force HTTPS*, and turn **off** *Password protection* (that was the second login).
7. **Reload** the web app, then open `https://<you>.pythonanywhere.com/?key=<ACCESS_KEY>` on your phone and
   Add to Home Screen. The key is stripped from the address after the first visit; the phone stays signed in for 400 days.
   If you ever leak the key, change `ACCESS_KEY` and reload.

## Local testing
`pip install -r requirements.txt pytest` then `python -m pytest tests` (no Airtable needed),
or with real credentials in your environment: `python main.py` and open `http://127.0.0.1:5001/?key=<ACCESS_KEY>`.

## License
[CC BY-NC-SA 4.0](http://creativecommons.org/licenses/by-nc-sa/4.0/)
