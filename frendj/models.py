import math

from django.conf import settings
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
from django.core.validators import (
    MaxValueValidator,
    MinLengthValidator,
    MinValueValidator,
)
from django.db import models
from django.db.models.functions import Lower


class Module(models.Model):
    LEVEL_CHOICES = [
        (1, "Basic (1)"),
        (2, "Basic (2)"),
        (3, "Easy (3)"),
        (4, "Easy (4)"),
        (5, "Pro (5)"),
        (6, "Pro (6)"),
        (7, "Legend (7)"),
        (8, "Legend (8)"),
        (9, "Master (9)"),
        (10, "Master (10)"),
    ]

    name = models.CharField(
        unique=True,
        max_length=24,
        validators=[MinLengthValidator(3, "Name is too short")]
    )
    level = models.IntegerField(
        choices=LEVEL_CHOICES,
        default=1,
        validators=[
            MinValueValidator(1, "Level must be at least 1"),
            MaxValueValidator(10, "Level must be at most 10")
        ]
    )

    def is_valid_module(self):
        try:
            self.full_clean()
        except ValidationError:
            return False
        return True

    def __str__(self):
        return self.name + f' (Level {self.level})'


class Phrase(models.Model):
    FRENCH = "French"
    ENGLISH = "English"
    LANGUAGES = [
        (FRENCH, "French"),
        (ENGLISH, "English")
    ]
    language = models.CharField(max_length=12, choices=LANGUAGES, default=FRENCH)
    phrase = models.CharField(
        max_length=248,
        validators=[MinLengthValidator(1, "Phrase is too short")]
    )
    phrase_strength = models.ManyToManyField(settings.AUTH_USER_MODEL,
        through='UserPhraseStrength')
    module = models.ForeignKey(Module, null=True, on_delete=models.SET_NULL,
        related_name='phrases_in_module')
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta: # Converted from unique_together to Meta.indexes - run: python -Wa manage.py test
        constraints = [ # models.functions.Lower('name'),
            models.UniqueConstraint(
                fields=['phrase', 'language'],
                name='unique_phrase_language'
            )
        ]

    def is_valid_phrase(self):
        language_test = self.language in ["French", "English"]
        phrase_test = 1 <= len(self.phrase) <= 248
        module_test = Module.objects.filter(name=self.module.name).exists()
        module_name_test = (3 <= len(self.module.name) <= 24)
        return language_test and phrase_test and module_test and module_name_test

    def __str__(self):
        return self.phrase


class Translation(models.Model):
    FRENCH = "French"
    ENGLISH = "English"
    LANGUAGES = [
        (FRENCH, "French"),
        (ENGLISH, "English")
    ]
    language = models.CharField(max_length=12, choices=LANGUAGES, default=FRENCH)
    translation = models.CharField(
        max_length=248,
        validators=[MinLengthValidator(1, "Translation is too short")]
    )
    phrase = models.ForeignKey(Phrase, on_delete=models.CASCADE,
        related_name='phrase_translations')
    
    # For creation and update times, rely to phrase datetime data
    
    def is_valid_translation(self):
        valid_languages = ["French", "English"]
        translation_language_test = self.language in valid_languages
        phrase_language_test = self.phrase.language in valid_languages
        comparative_language_test = self.language != self.phrase.language
        translation_length_test = 1 <= len(self.translation) <= 248
        phrase_exists_test = Phrase.objects.filter(phrase=self.phrase.phrase).exists()
        phrase_length_test = 1 <= len(self.phrase.phrase) <= 248
        module_name_test = 3 <= len(self.phrase.module.name) <= 24
        return (translation_language_test and phrase_language_test
                and comparative_language_test and translation_length_test
                and phrase_exists_test and phrase_length_test and module_name_test)

    def __str__(self):
        return f'{self.translation} ({self.phrase})'


class Distractor(models.Model):
    FRENCH = "French"
    ENGLISH = "English"
    LANGUAGES = [
        (FRENCH, "French"),
        (ENGLISH, "English")
    ]
    language = models.CharField(max_length=12, choices=LANGUAGES, default=FRENCH)
    word = models.CharField(
        max_length=24,
        validators=[MinLengthValidator(1, "Distractor word is too short")]
    )
    core_vocab = models.BooleanField(default=False)

    updated_at = models.DateTimeField(auto_now=True)

    def is_valid_distractor(self):
        valid_languages = ["French", "English"]
        distractor_language_test = self.language in valid_languages
        distractor_length_test = 1 <= len(self.word) <= 24
        core_val_test = self.core_vocab in [True, False]
        return (distractor_language_test and distractor_length_test
                and core_val_test)

    def __str__(self):
        return f'{self.word} ({self.language[:2].upper()})'

    class Meta: constraints = [
        models.UniqueConstraint(
            'language',
            Lower('word'),
            name='unique_distractor_language_word'
        )
    ]


class UserPhraseStrength(models.Model):
    MAX_SCORES = 7

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='user_phrase_strength')
    phrase = models.ForeignKey(Phrase, on_delete=models.CASCADE)
    learned = models.BooleanField(default=False)
    views = models.IntegerField(default=0)
    scores = models.JSONField(default=list)
    strength = models.IntegerField(default=0)

    updated_at = models.DateTimeField(auto_now=True)
    last_tested_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'phrase'], name='unique_user_phrase_strength')
        ]

    def record_score(self, score: float) -> None:
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
            or not 0 <= score <= 100
        ):
            raise ValidationError("Score must be a finite number between 0 and 100.")

        self.scores = [*self.scores, score][-self.MAX_SCORES:]
        self.views += 1
        self.strength = round(sum(self.scores) / len(self.scores))
    
    def is_valid_user_phrase_strength(self):
        User = get_user_model()
        user_test = User.objects.filter(username=self.user.username).exists()
        phrase_test = Phrase.objects.filter(phrase=self.phrase.phrase).exists()
        phrase_length_test = 1 <= len(self.phrase.phrase) <= 248
        phrase_language_test = self.phrase.language in ["French", "English"]
        learned_test = self.learned in [True, False]
        views_count_test = self.views >= 0
        scores_test = (
            isinstance(self.scores, list)
            and len(self.scores) <= self.MAX_SCORES
            and all(
                isinstance(score, (int, float))
                and not isinstance(score, bool)
                and math.isfinite(score)
                and 0 <= score <= 100
                for score in self.scores
            )
        )
        strength_score_test = 0 <= self.strength <= 100
        return (user_test and phrase_test and phrase_length_test and learned_test
                and views_count_test and scores_test and strength_score_test
                and phrase_language_test)

    def __str__(self):
        return f'{self.user.username}  "{self.phrase.phrase}"'