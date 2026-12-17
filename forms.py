from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, MultipleFileField
from wtforms import BooleanField, DateField, HiddenField, IntegerField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, NumberRange, Optional, URL

import global_constants as gc


class CardForm(FlaskForm):
    title = StringField("Title", validators=[DataRequired()])
    body = HiddenField("Card text")  # filled from the rich-text editor on submit
    tags = StringField("Tags (separate with spaces)", validators=[Optional()])
    new_images = MultipleFileField(
        "Add images (5 MB max each)",
        validators=[FileAllowed(["jpg", "jpeg", "png", "gif", "webp", "heic"], "Images only")],
    )
    image_url = StringField("…or copy an image from a web address", validators=[Optional(), URL()])
    questions = TextAreaField(
        "Recall prompts (written by Claude; you can edit — or type one question per line)",
        validators=[Optional()],
    )
    initial_frequency = IntegerField(
        f"Initial frequency (1 = rare … {gc.INITIAL_FREQUENCY_MAX} = very often)",
        default=gc.INITIAL_FREQUENCY_DEFAULT,
        validators=[NumberRange(min=1, max=gc.INITIAL_FREQUENCY_MAX)],
    )
    frequency_decay = IntegerField(
        f"Frequency decay (1 = slow … {gc.FREQUENCY_DECAY_RATE_MAX} = fast)",
        default=gc.FREQUENCY_DECAY_DEFAULT,
        validators=[NumberRange(min=1, max=gc.FREQUENCY_DECAY_RATE_MAX)],
    )
    skip_until = DateField("Don't show before", validators=[Optional()])
    flagged = BooleanField("Flagged for fixing")
    submit = SubmitField("Save card")


class SkipForm(FlaskForm):
    days = IntegerField("Days", default=1, validators=[DataRequired(), NumberRange(min=1, max=3650)])


class ActionForm(FlaskForm):
    """Empty form: just carries the CSRF token for flag/archive buttons."""
