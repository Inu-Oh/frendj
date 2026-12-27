from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.db.utils import DataError
from django.db.models import QuerySet
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile
from .models import Module, Phrase, Translation, Distractor, UserPhraseStrength
from .views import (
    eval_answer,
    feedback,
    get_distractors,
    PLUS_2_XP,
    PLUS_5_XP,
    PLUS_9_XP,
    QUIZ_LENGTH,
)


User = get_user_model()


def assert_single_tracker_fetch(test_case, queries):
    table_name = UserPhraseStrength._meta.db_table
    reads = [
        query["sql"]
        for query in queries
        if query["sql"].lstrip().upper().startswith("SELECT")
        and table_name in query["sql"]
    ]
    test_case.assertEqual(len(reads), 1, reads)


class EvalAnswerTests(TestCase):
    def test_reordered_bigrams_receive_a_partial_score(self):
        score = eval_answer("a b a c a", "a c a b a")

        self.assertEqual(score, 50.0)

    def test_spelling_mismatch_receives_partial_credit_without_accent_penalty(self):
        score = eval_answer(
            "To dois étre vraiment spécial.",
            "Tu dois être vraiment spécial.",
        )
        score_without_accents = eval_answer(
            "To dois etre vraiment special.",
            "Tu dois etre vraiment special.",
        )

        self.assertEqual(score, 75.0)
        self.assertEqual(score, score_without_accents)


class HomeViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="home-user",
            email="home-user@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(user=self.user, name="Home User")
        self.client.force_login(self.user)

    def test_get_clears_quiz_session_data_and_resets_quiz_counts(self):
        session_data = {
            "phrase_id": 12,
            "xp_reward": 5,
            "response_accuracy": False,
            "user_phrase_strength_id": 34,
            "feedback_html": "<p>Feedback</p>",
            "matched_translation": "Bonjour",
            "view_name": "frendj:practice",
            "module_strength": 0,
            "test_count": 8,
            "correct_count": 6,
        }
        session = self.client.session
        session.update(session_data)
        session.save()

        response = self.client.get(reverse("frendj:home"))

        self.assertEqual(response.status_code, 200)
        session = self.client.session
        for key in session_data:
            if key not in {"test_count", "correct_count"}:
                self.assertNotIn(key, session)
        self.assertEqual(session["test_count"], 1)
        self.assertEqual(session["correct_count"], 0)

    def test_get_consumes_quiz_completion_message_once(self):
        session = self.client.session
        session["quiz_complete_msg"] = "Practice quiz done!"
        session.save()

        response = self.client.get(reverse("frendj:home"))

        self.assertContains(response, "Practice quiz done!")
        self.assertNotIn("quiz_complete_msg", self.client.session)

        response = self.client.get(reverse("frendj:home"))

        self.assertNotContains(response, "Practice quiz done!")

    def test_get_displays_and_consumes_module_completion_message_once(self):
        session = self.client.session
        session["module_complete_msg"] = "<p>Module learning done!</p>"
        session.save()

        response = self.client.get(reverse("frendj:home"))

        self.assertContains(response, "Module Complete")
        self.assertContains(response, "Module learning done!")
        self.assertNotIn("module_complete_msg", self.client.session)

        response = self.client.get(reverse("frendj:home"))

        self.assertNotContains(response, "Module learning done!")

    def test_context_calculates_only_current_users_progress(self):
        module = Module.objects.create(name="Home Test")
        learned_phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        unlearned_phrase = Phrase.objects.create(
            language="French",
            phrase="salut",
            module=module,
        )
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=learned_phrase,
            learned=True,
        )
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=unlearned_phrase,
            learned=False,
        )
        another_user = User.objects.create_user(
            username="another-home-user",
            email="another-home-user@example.com",
            password="password",
        )
        UserPhraseStrength.objects.create(
            user=another_user,
            phrase=learned_phrase,
            learned=False,
        )

        response = self.client.get(reverse("frendj:home"))

        self.assertEqual(response.context["profile"], self.profile)
        self.assertEqual(response.context["learned_phrase_count"], 1)
        self.assertEqual(response.context["unlearned_phrase_count"], 1)
        self.assertEqual(response.context["progress"], 50)


class LearnViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="learn-user",
            email="learn-user@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(user=self.user, name="Learn User")
        self.module = Module.objects.create(name="Learn Module")
        self.client.force_login(self.user)
        self.url = reverse("frendj:learn", kwargs={"pk": self.module.pk})

    def create_phrase_strength(self, phrase_text, *, learned=False, strength=0):
        phrase = Phrase.objects.create(
            language="French",
            phrase=phrase_text,
            module=self.module,
        )
        return UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=learned,
            strength=strength,
        )

    def test_get_displays_an_unlearned_phrase_and_module_progress(self):
        learned = self.create_phrase_strength(
            "Bonjour",
            learned=True,
            strength=88,
        )
        unlearned = self.create_phrase_strength("Salut")
        Translation.objects.create(
            language="English",
            translation="Hi",
            phrase=unlearned.phrase,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["profile"], self.profile)
        self.assertEqual(response.context["phrase"], unlearned.phrase)
        self.assertEqual(response.context["phrase_count"], 2)
        self.assertEqual(response.context["learned_count"], 1)
        self.assertEqual(response.context["unlearned_count"], 1)
        self.assertEqual(response.context["module_progress"], 50)
        self.assertEqual(response.context["module_strength"], 88)
        self.assertEqual(
            self.client.session["user_phrase_strength_id"],
            unlearned.pk,
        )
        self.assertNotEqual(learned.pk, unlearned.pk)

    def test_get_redirects_when_module_has_no_unlearned_phrases(self):
        self.create_phrase_strength("Bonjour", learned=True, strength=86)

        response = self.client.get(self.url, follow=True)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
        )
        self.assertContains(response, "Learn Module")
        self.assertContains(response, "module complete")
        self.assertContains(response, "Grade: 86%")
        self.assertNotIn("module_complete_msg", self.client.session)

    def test_get_finishes_when_only_untranslated_phrases_remain(self):
        learned = self.create_phrase_strength(
            "Bonjour",
            learned=True,
            strength=86,
        )
        self.create_phrase_strength("Sans traduction")

        response = self.client.get(self.url, follow=True)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
        )
        self.assertContains(response, "Grade: 86%")
        self.assertEqual(learned.strength, 86)

    def test_invalid_post_keeps_the_current_phrase(self):
        first = self.create_phrase_strength("Bonjour")
        current = self.create_phrase_strength("Salut")
        session = self.client.session
        session["user_phrase_strength_id"] = current.pk
        session.save()

        original_order_by = QuerySet.order_by

        def order_unlearned_by_pk(queryset, *field_names):
            if field_names == ("?",):
                return original_order_by(queryset, "pk")
            return original_order_by(queryset, *field_names)

        with patch.object(
            QuerySet,
            "order_by",
            autospec=True,
            side_effect=order_unlearned_by_pk,
        ):
            response = self.client.post(self.url, {"answer": ""})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], current.phrase)
        self.assertEqual(
            self.client.session["user_phrase_strength_id"],
            current.pk,
        )
        self.assertTrue(response.context["form"].has_error("answer", "required"))
        self.assertNotEqual(first.pk, current.pk)

    def test_valid_post_updates_learning_state_and_awards_xp(self):
        strength = self.create_phrase_strength("Bonjour")
        Translation.objects.create(
            language="English",
            translation="Hello",
            phrase=strength.phrase,
        )
        session = self.client.session
        session["user_phrase_strength_id"] = strength.pk
        session.save()

        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(self.url, {"answer": "Hello"})
        assert_single_tracker_fetch(self, queries)

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertTrue(strength.learned)
        self.assertEqual(strength.views, 1)
        self.assertEqual(strength.scores, [eval_answer("Hello", "Hello")])
        self.assertEqual(strength.strength, 100)
        self.assertEqual(self.profile.xp, 5)
        self.assertTrue(self.client.session["response_accuracy"])
        self.assertEqual(self.client.session["view_name"], "frendj:learn")
        self.assertEqual(self.client.session["xp_reward"], 5)

    def test_failed_post_marks_phrase_learned_without_awarding_xp(self):
        strength = self.create_phrase_strength("Bonjour")
        Translation.objects.create(
            language="English",
            translation="Hello",
            phrase=strength.phrase,
        )
        session = self.client.session
        session["user_phrase_strength_id"] = strength.pk
        session.save()

        response = self.client.post(self.url, {"answer": "Goodbye"})

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertTrue(strength.learned)
        expected_score = eval_answer("Goodbye", "Hello")
        self.assertEqual(strength.views, 1)
        self.assertEqual(strength.scores, [expected_score])
        self.assertEqual(strength.strength, round(expected_score))
        self.assertEqual(self.profile.xp, 0)
        self.assertFalse(self.client.session["response_accuracy"])


class PracticeViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="practice-user",
            email="practice-user@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(user=self.user, name="Practice User")
        self.module = Module.objects.create(name="Practice Module")
        self.client.force_login(self.user)
        self.url = reverse("frendj:practice")

    def create_strength(
        self,
        phrase_text,
        *,
        strength=0,
        learned=True,
        tested=True,
    ):
        phrase = Phrase.objects.create(
            language="French",
            phrase=phrase_text,
            module=self.module,
        )
        strength_row = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=learned,
            strength=strength,
            last_tested_at=timezone.now() if tested else None,
        )
        Translation.objects.create(
            language="English",
            translation="Hello",
            phrase=phrase,
        )
        return strength_row

    def test_get_initializes_quiz_counts_and_selects_weakest_phrase(self):
        weaker = self.create_strength("Bonjour", strength=20)
        stronger = self.create_strength("Salut", strength=80)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], weaker.phrase)
        self.assertNotEqual(response.context["phrase"], stronger.phrase)
        self.assertEqual(response.context["profile"], self.profile)
        self.assertEqual(response.context["view_name"], "frendj:practice")
        self.assertEqual(response.context["test_count"], f"Card 1 of {QUIZ_LENGTH}")
        self.assertEqual(self.client.session["test_count"], 1)
        self.assertEqual(self.client.session["correct_count"], 0)

    def test_get_skips_learned_phrases_without_translations(self):
        eligible = self.create_strength("Bonjour", strength=20)
        untranslated = Phrase.objects.create(
            language="French",
            phrase="Sans traduction",
            module=self.module,
        )
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=untranslated,
            learned=True,
            strength=0,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], eligible.phrase)

    def test_get_redirects_home_without_an_eligible_phrase(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="Sans traduction",
            module=self.module,
        )
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=True,
        )

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )

    def test_get_redirects_home_when_learned_phrases_have_not_been_tested(self):
        self.create_strength("Untested", tested=False)

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )

    def test_invalid_post_keeps_current_phrase_and_session_counts(self):
        strength = self.create_strength("Bonjour")

        response = self.client.post(self.url, {"answer": ""})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], strength.phrase)
        self.assertTrue(response.context["form"].has_error("answer", "required"))
        self.assertEqual(self.client.session["test_count"], 1)
        self.assertEqual(self.client.session["correct_count"], 0)

    def test_passing_post_updates_strength_xp_and_session(self):
        strength = self.create_strength("Bonjour")
        session = self.client.session
        session["view_name"] = "frendj:practice"
        session["test_count"] = 3
        session["correct_count"] = 2
        session.save()

        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(self.url, {"answer": "Hello"})
        assert_single_tracker_fetch(self, queries)

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(strength.views, 1)
        self.assertEqual(strength.scores, [eval_answer("Hello", "Hello")])
        self.assertEqual(strength.strength, 100)
        self.assertEqual(self.profile.xp, PLUS_5_XP)
        self.assertTrue(self.client.session["response_accuracy"])
        self.assertEqual(self.client.session["xp_reward"], PLUS_5_XP)
        self.assertEqual(self.client.session["test_count"], 4)
        self.assertEqual(self.client.session["correct_count"], 3)

    def test_failed_post_updates_strength_without_xp(self):
        strength = self.create_strength("Bonjour")

        response = self.client.post(self.url, {"answer": "Goodbye"})

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(strength.views, 1)
        expected_score = eval_answer("Goodbye", "Hello")
        self.assertEqual(strength.scores, [expected_score])
        self.assertEqual(strength.strength, round(expected_score))
        self.assertEqual(self.profile.xp, 0)
        self.assertFalse(self.client.session["response_accuracy"])
        self.assertIsNone(self.client.session["xp_reward"])

    def test_get_finishes_quiz_after_quiz_length(self):
        session = self.client.session
        session["view_name"] = "frendj:practice"
        session["test_count"] = QUIZ_LENGTH + 1
        session["correct_count"] = 8
        session.save()

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )
        self.assertIn("8 out of 12", self.client.session["quiz_complete_msg"])
        self.assertNotIn("test_count", self.client.session)


class TilePracticeViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tile-practice-user",
            email="tile-practice-user@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(
            user=self.user,
            name="Tile Practice User",
        )
        self.module = Module.objects.create(name="Tile Practice Module")
        self.client.force_login(self.user)
        self.url = reverse("frendj:tilepractice")

    def create_strength(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="Bonjour",
            module=self.module,
        )
        strength = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=True,
            last_tested_at=timezone.now(),
        )
        Translation.objects.create(
            language="English",
            translation="Hello world",
            phrase=phrase,
        )
        return strength

    def test_get_forwards_word_bank_to_template(self):
        self.create_strength()

        with patch("frendj.views.get_distractors", return_value=["there"]):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(
            response.context["word_bank"],
            ["Hello", "world", "there"],
        )
        self.assertContains(response, "data-word-index=")

    def test_invalid_post_keeps_word_bank(self):
        strength = self.create_strength()

        with patch("frendj.views.get_distractors", return_value=["there"]):
            response = self.client.post(self.url, {"answer": ""})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], strength.phrase)
        self.assertCountEqual(
            response.context["word_bank"],
            ["Hello", "world", "there"],
        )

    def test_successful_post_awards_configured_xp_reward(self):
        self.create_strength()

        response = self.client.post(self.url, {"answer": "Hello world"})

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.xp, PLUS_2_XP)
        self.assertEqual(self.client.session["xp_reward"], PLUS_2_XP)
        self.assertEqual(self.client.session["view_name"], "frendj:tilepractice")


class ReviewViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="review-user",
            email="review-user@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(user=self.user, name="Review User")
        self.module = Module.objects.create(name="Review Module")
        self.client.force_login(self.user)
        self.url = reverse("frendj:review")

    def create_strength(
        self,
        phrase_text,
        *,
        learned=True,
        translated=True,
        tested=True,
    ):
        phrase = Phrase.objects.create(
            language="French",
            phrase=phrase_text,
            module=self.module,
        )
        strength = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=learned,
            last_tested_at=timezone.now() if tested else None,
        )
        if translated:
            Translation.objects.create(
                language="English",
                translation="Hello",
                phrase=phrase,
            )
        return strength

    def test_get_initializes_quiz_and_selects_oldest_eligible_phrase(self):
        older = self.create_strength("Bonjour")
        newer = self.create_strength("Salut")
        untested = self.create_strength("Jamais teste", tested=False)
        now = timezone.now()
        UserPhraseStrength.objects.filter(pk=older.pk).update(
            last_tested_at=now - timedelta(days=2),
        )
        UserPhraseStrength.objects.filter(pk=newer.pk).update(
            last_tested_at=now - timedelta(days=1),
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], older.phrase)
        self.assertEqual(response.context["profile"], self.profile)
        self.assertEqual(response.context["view_name"], "frendj:review")
        self.assertEqual(response.context["test_count"], f"Card 1 of {QUIZ_LENGTH}")
        self.assertEqual(self.client.session["test_count"], 1)
        self.assertEqual(self.client.session["correct_count"], 0)

    def test_get_redirects_home_when_no_suitable_phrases_exist(self):
        self.create_strength("Untranslated", translated=False)
        self.create_strength("Not learned", learned=False)

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )
        self.assertNotIn("quiz_complete_msg", self.client.session)

    def test_get_redirects_home_when_learned_phrases_have_not_been_tested(self):
        self.create_strength("Untested", tested=False)

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )

    def test_get_completes_quiz_and_home_displays_message_once(self):
        self.create_strength("Bonjour")
        session = self.client.session
        session["view_name"] = "frendj:review"
        session["test_count"] = QUIZ_LENGTH + 1
        session["correct_count"] = 8
        session.save()

        response = self.client.get(self.url, follow=True)

        self.assertRedirects(response, reverse("frendj:home"))
        self.assertContains(response, "Review quiz done!")
        self.assertContains(response, "8 out of 12")
        self.assertNotIn("quiz_complete_msg", self.client.session)

        response = self.client.get(reverse("frendj:home"))

        self.assertNotContains(response, "Review quiz done!")

    def test_passing_post_updates_strength_xp_and_quiz_counts(self):
        strength = self.create_strength("Bonjour")

        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(self.url, {"answer": "Hello"})
        assert_single_tracker_fetch(self, queries)

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(strength.views, 1)
        self.assertEqual(strength.scores, [eval_answer("Hello", "Hello")])
        self.assertEqual(strength.strength, 100)
        self.assertEqual(self.profile.xp, PLUS_5_XP)
        self.assertTrue(self.client.session["response_accuracy"])
        self.assertEqual(self.client.session["test_count"], 2)
        self.assertEqual(self.client.session["correct_count"], 1)
        self.assertIsNotNone(strength.last_tested_at)

    def test_invalid_post_does_not_update_last_tested_at(self):
        strength = self.create_strength("Bonjour")
        original_test_time = timezone.now() - timedelta(days=4)
        UserPhraseStrength.objects.filter(pk=strength.pk).update(
            last_tested_at=original_test_time,
        )

        response = self.client.post(self.url, {"answer": ""})

        self.assertEqual(response.status_code, 200)
        strength.refresh_from_db()
        self.assertEqual(strength.last_tested_at, original_test_time)
        self.assertTrue(response.context["form"].has_error("answer", "required"))


class TileReviewViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tile-review-user",
            email="tile-review-user@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(
            user=self.user,
            name="Tile Review User",
        )
        self.module = Module.objects.create(name="Tile Review Module")
        self.client.force_login(self.user)
        self.url = reverse("frendj:tilereview")

    def create_strength(self, phrase_text="Bonjour", translation_text="Hello"):
        phrase = Phrase.objects.create(
            language="French",
            phrase=phrase_text,
            module=self.module,
        )
        strength = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=True,
            last_tested_at=timezone.now() - timedelta(days=1),
        )
        Translation.objects.create(
            language="English",
            translation=translation_text,
            phrase=phrase,
        )
        return strength

    def test_get_initializes_tile_review_and_word_bank(self):
        strength = self.create_strength()

        with patch("frendj.views.get_distractors", return_value=["there"]):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], strength.phrase)
        self.assertEqual(response.context["view_name"], "frendj:tilereview")
        self.assertEqual(response.context["test_count"], f"Card 1 of {QUIZ_LENGTH}")
        self.assertCountEqual(
            response.context["word_bank"],
            ["Hello", "there"],
        )
        self.assertContains(response, "Tile Review")
        self.assertEqual(self.client.session["test_count"], 1)
        self.assertEqual(self.client.session["correct_count"], 0)

    def test_get_resets_quiz_counts_when_switching_from_another_view(self):
        self.create_strength()
        session = self.client.session
        session["view_name"] = "frendj:tilepractice"
        session["test_count"] = 8
        session["correct_count"] = 6
        session.save()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session["view_name"], "frendj:tilereview")
        self.assertEqual(self.client.session["test_count"], 1)
        self.assertEqual(self.client.session["correct_count"], 0)

    def test_passing_post_awards_tile_reward_and_updates_quiz_counts(self):
        strength = self.create_strength(translation_text="Hello world")

        response = self.client.post(self.url, {"answer": "Hello world"})

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(strength.views, 1)
        self.assertEqual(strength.strength, 100)
        self.assertEqual(self.profile.xp, PLUS_2_XP)
        self.assertTrue(self.client.session["response_accuracy"])
        self.assertEqual(self.client.session["view_name"], "frendj:tilereview")
        self.assertEqual(self.client.session["xp_reward"], PLUS_2_XP)
        self.assertEqual(self.client.session["test_count"], 2)
        self.assertEqual(self.client.session["correct_count"], 1)

    def test_invalid_post_keeps_current_phrase_and_word_bank(self):
        strength = self.create_strength()
        original_test_time = timezone.now() - timedelta(days=3)
        UserPhraseStrength.objects.filter(pk=strength.pk).update(
            last_tested_at=original_test_time,
        )

        with patch("frendj.views.get_distractors", return_value=["there"]):
            response = self.client.post(self.url, {"answer": ""})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], strength.phrase)
        self.assertCountEqual(
            response.context["word_bank"],
            ["Hello", "there"],
        )
        self.assertTrue(response.context["form"].has_error("answer", "required"))
        strength.refresh_from_db()
        self.assertEqual(strength.last_tested_at, original_test_time)

    def test_get_completes_tile_review_and_displays_message_once(self):
        self.create_strength()
        session = self.client.session
        session["view_name"] = "frendj:tilereview"
        session["test_count"] = QUIZ_LENGTH + 1
        session["correct_count"] = 8
        session.save()

        response = self.client.get(self.url, follow=True)

        self.assertRedirects(response, reverse("frendj:home"))
        self.assertContains(response, "Tile Review quiz done!")
        self.assertContains(response, "8 out of 12")
        self.assertNotIn("quiz_complete_msg", self.client.session)


class AccentViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="accent-user",
            email="accent-user@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(user=self.user, name="Accent User")
        self.module = Module.objects.create(name="Accent Module")
        self.client.force_login(self.user)
        self.url = reverse("frendj:accent")

    def create_strength(self, phrase_text, translation_text, *, learned=True):
        phrase = Phrase.objects.create(
            language="French",
            phrase=phrase_text,
            module=self.module,
        )
        strength = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=learned,
        )
        Translation.objects.create(
            language="English",
            translation=translation_text,
            phrase=phrase,
        )
        return strength

    def test_get_initializes_quiz_and_selects_stores_one_card(self):
        strength = self.create_strength("Bonjour", "Hello!")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], strength.phrase)
        self.assertEqual(response.context["profile"], self.profile)
        self.assertEqual(response.context["view_name"], "frendj:accent")
        self.assertEqual(response.context["test_count"], f"Card 1 of {QUIZ_LENGTH}")
        self.assertEqual(self.client.session["test_count"], 1)
        self.assertEqual(self.client.session["correct_count"], 0)
        self.assertEqual(
            self.client.session["user_phrase_strength_id"],
            strength.pk,
        )

    def test_get_redirects_home_when_no_suitable_phrase_exists(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="Sans traduction",
            module=self.module,
        )
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=True,
        )

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )

    def test_invalid_post_keeps_selected_phrase(self):
        strength = self.create_strength("Bonjour", "Hello!")
        session = self.client.session
        session["user_phrase_strength_id"] = strength.pk
        session.save()

        response = self.client.post(self.url, {"answer": ""})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], strength.phrase)
        self.assertTrue(response.context["form"].has_error("answer", "required"))
        self.assertEqual(
            self.client.session["user_phrase_strength_id"],
            strength.pk,
        )

    def test_exact_accent_and_punctuation_passes_and_awards_points(self):
        strength = self.create_strength("Merci", "C'est génial!")

        session = self.client.session
        session["user_phrase_strength_id"] = strength.pk
        session.save()

        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(self.url, {"answer": "C'est génial!"})
        assert_single_tracker_fetch(self, queries)

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(strength.views, 1)
        self.assertEqual(strength.scores, [eval_answer("C'est génial!", "C'est génial!")])
        self.assertEqual(strength.strength, 100)
        self.assertEqual(self.profile.xp, PLUS_9_XP)
        self.assertTrue(self.client.session["response_accuracy"])
        self.assertEqual(self.client.session["xp_reward"], PLUS_9_XP)
        self.assertEqual(self.client.session["raw_answer"], "C'est génial!")

    def test_missing_punctuation_fails_without_awarding_xp(self):
        strength = self.create_strength("Bonjour", "Hello!")

        session = self.client.session
        session["user_phrase_strength_id"] = strength.pk
        session.save()

        response = self.client.post(self.url, {"answer": "Hello"})

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(strength.views, 1)
        expected_score = eval_answer("Hello", "Hello!")
        self.assertEqual(strength.scores, [expected_score])
        self.assertEqual(strength.strength, round(expected_score))
        self.assertEqual(self.profile.xp, 0)
        self.assertFalse(self.client.session["response_accuracy"])
        self.assertIsNone(self.client.session["xp_reward"])

    def test_missing_accent_fails(self):
        strength = self.create_strength("Félicitations", "Café!")

        session = self.client.session
        session["user_phrase_strength_id"] = strength.pk
        session.save()

        response = self.client.post(self.url, {"answer": "Cafe!"})

        strength.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.client.session["response_accuracy"])
        self.assertEqual(
            strength.scores,
            [eval_answer("Cafe!", "Café!")],
        )

    def test_get_completes_quiz_after_quiz_length(self):
        self.create_strength("Bonjour", "Hello")
        session = self.client.session
        session["view_name"] = "frendj:accent"
        session["test_count"] = QUIZ_LENGTH + 1
        session["correct_count"] = 8
        session.save()

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )
        self.assertIn("8 out of 12", self.client.session["quiz_complete_msg"])
        self.assertNotIn("test_count", self.client.session)


class ModuleTestCase(TestCase):

    def setUp(self):
        
        # Create modules
        Module.objects.create(name="Good Module")
        Module.objects.create(name="No")
    
    def test_module_count(self):
        modules = Module.objects.all()
        self.assertEqual(modules.count(), 2)

    def test_valid_module(self):
        good_module = Module.objects.get(name="Good Module")
        self.assertTrue(good_module.is_valid_module())
    
    def test_invalid_module_too_short(self):
        short_name_module = Module.objects.get(name="No")
        self.assertFalse(short_name_module.is_valid_module())

    def test_unique_module_name(self):
        with self.assertRaises(IntegrityError):
            Module.objects.create(name="Good Module")

    def test_raise_error_module_name_too_long(self):
        Module.objects.get(name="Good Module")

        with self.assertRaises(DataError):
            Module.objects.create(name="I am too long to be a module name")


class PhraseTestCase(TestCase):

    def setUp(self):
        
        # Create modules
        good_module = Module.objects.create(name="Good Module")
        bad_module = Module.objects.create(name="No")

        # Create phrases
        Phrase.objects.create(language="French", phrase="Salut", module=good_module)
        Phrase.objects.create(language="English", phrase="Hi", module=good_module)
        Phrase.objects.create(language="Finnish", phrase="Moi", module=good_module)
        Phrase.objects.create(language="French", phrase="Coucou", module=bad_module)
        Phrase.objects.create(language="English", phrase="", module=good_module)

    def test_english_phrase_count(self):
        english_phrases = Phrase.objects.filter(language="English")
        self.assertEqual(english_phrases.count(), 2)
    
    def test_french_phrase_count(self):
        french_phrase = Phrase.objects.filter(language="French")
        self.assertEqual(french_phrase.count(), 2)
    
    def test_module_phrase_count(self):
        module = Module.objects.get(name="Good Module")
        self.assertEqual(module.phrases_in_module.count(), 4)

    def test_valid_phrase(self):
        phrase = Phrase.objects.get(phrase="Salut")
        self.assertTrue(phrase.is_valid_phrase())
    
    def test_invalid_phrase_too_short(self):
        short_phrase = Phrase.objects.get(phrase="")
        self.assertFalse(short_phrase.is_valid_phrase())

    def test_invalid_phrase_langauge(self):
        finnish_phrase = Phrase.objects.get(phrase="Moi")
        self.assertFalse(finnish_phrase.is_valid_phrase())
    
    def test_invalid_phrase_bad_module(self):
        bad_module_phrase = Phrase.objects.get(phrase="Coucou")
        self.assertFalse(bad_module_phrase.is_valid_phrase())
    
    def test_unique_phrase_per_langauge_constraint(self):
        good_module = Module.objects.get(name="Good Module")
        with self.assertRaises(IntegrityError) as context:
            Phrase.objects.create(language="French", phrase="Salut", module=good_module)

    def test_raise_error_phrase_too_long(self):
        good_module = Module.objects.get(name="Good Module")

        with self.assertRaises(DataError):
            Phrase.objects.create(
            language="French",
            phrase="Je suis une histoire trop longue pour cette appli. Je ne conforme pas aux regles qui sont inscrit dans les modeles de cet appli de Django. Il faut écrire combien lettre de plus. Je ne sais plus quoi d'écrire. Aide moi ma muse de finire cette phrase trop longue et banale.",
            module=good_module
        )


class TranslationTestCase(TestCase):
    
    def setUp(self):

        # Create modules
        good_module = Module.objects.create(name="Good Module")
        bad_module = Module.objects.create(name="No")

        # Create phrases
        salut = Phrase.objects.create(language="French", phrase="Salut", module=good_module)
        hi = Phrase.objects.create(language="English", phrase="Hi", module=good_module)
        moi = Phrase.objects.create(language="Finnish", phrase="Moi", module=good_module)
        coucou = Phrase.objects.create(language="French", phrase="Coucou", module=bad_module) 
        no_phrase = Phrase.objects.create(language="English", phrase="", module=good_module)

        # Create translations
        Translation.objects.create(language="English", translation="Hi", phrase=salut)
        Translation.objects.create(language="French", translation="Salut", phrase=hi)
        Translation.objects.create(language="French", translation="Coucou", phrase=hi)
        Translation.objects.create(language="French", translation="Coucou", phrase=moi)
        Translation.objects.create(language="English", translation="Kookoo", phrase=coucou)
        Translation.objects.create(language="French", translation="Rien", phrase=no_phrase)
        Translation.objects.create(language="Swedish", translation="Hey", phrase=salut)
        Translation.objects.create(language="English", translation="", phrase=hi)
        Translation.objects.create(language="French", translation="Bonjour", phrase=salut)

    def test_english_translation_count(self):
        english_translations = Translation.objects.filter(language="English")
        self.assertEqual(english_translations.count(), 3)
    
    def test_hi_translation_count(self):
        hi = Phrase.objects.get(phrase="Hi")
        self.assertEqual(hi.phrase_translations.count(), 3)
    
    def test_module_translation_count(self):
        module = Module.objects.get(name="Good Module")
        phrases = module.phrases_in_module.all()
        translations = Translation.objects.filter(phrase__in=phrases)
        self.assertEqual(translations.count(), 8)
    
    def test_valid_translation(self):
        salut = Translation.objects.get(translation="Salut")
        self.assertTrue(salut.is_valid_translation())
    
    def test_invalid_translation_wrong_translation_language(self):
        swedish_word = Translation.objects.get(translation="Hey")
        self.assertFalse(swedish_word.is_valid_translation())
    
    def test_invalid_translation_wrong_phrase_language(self):
        finnish_word = Phrase.objects.get(phrase="Moi")
        coucou_as_translation_of_moi = Translation.objects.get(
            translation="Coucou", phrase=finnish_word)
        self.assertFalse(coucou_as_translation_of_moi.is_valid_translation())
    
    def test_invalid_translation_same_language_as_phrase(self):
        bonjour_as_translation_of_salut = Translation.objects.get(translation="Bonjour")
        self.assertFalse(bonjour_as_translation_of_salut.is_valid_translation())
    
    def test_invalid_translation_too_short(self):
        no_translation = Translation.objects.get(translation="")
        self.assertFalse(no_translation.is_valid_translation())
    
    def test_invalid_translation_no_phrase(self):
        translation_without_phrase = Translation.objects.get(translation="Rien")
        self.assertFalse(translation_without_phrase.is_valid_translation())
    
    def test_invalid_translation_module_name_too_short(self):
        short_name_module_tranaslation = Translation.objects.get(translation="Kookoo")
        self.assertFalse(short_name_module_tranaslation.is_valid_translation())


class DistractorTestCase(TestCase):

    def setUp(self):

        # Create distractors
        Distractor.objects.create(language="English", word="hello", core_vocab=True)
        Distractor.objects.create(language="French", word="le", core_vocab=True)
        Distractor.objects.create(language="French", word="enregistrement", core_vocab=False)
        Distractor.objects.create(language="Korean", word="jamkkanmanyo", core_vocab=True)
        Distractor.objects.create(language="English", word="", core_vocab=False)

    def test_french_distractor_count(self):
        french_distractors = Distractor.objects.filter(language="French")
        self.assertEqual(french_distractors.count(), 2)

    def test_core_vocab_count(self):
        core_vocab_distractors = Distractor.objects.filter(core_vocab=True)
        self.assertEqual(core_vocab_distractors.count(), 3)

    def test_valid_translation(self):
        valid_distractor = Distractor.objects.get(word="le")
        self.assertTrue(valid_distractor.is_valid_distractor())

    def test_invalid_distractor_wrong_language(self):
        korean_distractor = Distractor.objects.get(word="jamkkanmanyo")
        self.assertFalse(korean_distractor.is_valid_distractor())

    def test_invalid_distractor_no_chars(self):
        blank_distructor = Distractor.objects.get(language="English", word="", core_vocab=False)
        self.assertFalse(blank_distructor.is_valid_distractor())

    def test_invalid_distractor_too_long(self):
        long_distractor = Distractor(language="French", word="anticonstitutionnellement")
        self.assertFalse(long_distractor.is_valid_distractor())


class GetDistractorsTests(TestCase):
    def test_selects_requested_counts_from_language_and_core_groups(self):
        english_core = [
            Distractor.objects.create(
                language="English",
                word=f"core{index}",
                core_vocab=True,
            ).word
            for index in range(2)
        ]
        english_non_core = [
            Distractor.objects.create(
                language="English",
                word=f"common{index}",
                core_vocab=False,
            ).word
            for index in range(3)
        ]
        Distractor.objects.create(
            language="French",
            word="bonjour",
            core_vocab=True,
        )

        with patch("frendj.views.randint", side_effect=[2, 3]):
            selected = get_distractors("English")

        self.assertCountEqual(selected, english_core + english_non_core)

    def test_returns_available_words_when_pool_is_smaller_than_requested(self):
        Distractor.objects.create(
            language="English",
            word="core",
            core_vocab=True,
        )
        Distractor.objects.create(
            language="English",
            word="common",
            core_vocab=False,
        )

        with patch("frendj.views.randint", side_effect=[3, 7]):
            selected = get_distractors("English")

        self.assertCountEqual(selected, ["core", "common"])


class TileLearnViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tile-learner",
            email="tile-learner@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(user=self.user, name="Tile Learner")
        self.module = Module.objects.create(name="Tile Module")
        self.client.force_login(self.user)

    def test_get_ends_tile_quiz_when_unlearned_phrases_have_no_translations(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="Bonjour",
            module=self.module,
        )
        UserPhraseStrength.objects.create(user=self.user, phrase=phrase)

        response = self.client.get(
            reverse("frendj:tiles", kwargs={"pk": self.module.id}),
            follow=True,
        )

        self.assertRedirects(
            response,
            reverse("frendj:home"),
        )
        session = self.client.session
        self.assertContains(response, "Tile Module")
        self.assertContains(response, "module complete")
        self.assertContains(response, "Grade: 0%")
        self.assertNotIn("quiz_complete_msg", session)
        self.assertNotIn("module_complete_msg", session)
        self.assertNotIn("user_phrase_strength_id", session)

    def test_get_ends_tile_quiz_when_module_has_no_unlearned_phrases(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="Bonjour",
            module=self.module,
        )
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
            learned=True,
            strength=88,
        )

        response = self.client.get(
            reverse("frendj:tiles", kwargs={"pk": self.module.id}),
            follow=True,
        )

        self.assertRedirects(
            response,
            reverse("frendj:home"),
        )
        self.assertContains(response, "Grade: 88%")

    def test_get_skips_untranslated_phrase_when_translated_one_is_available(self):
        untranslated_phrase = Phrase.objects.create(
            language="French",
            phrase="Sans traduction",
            module=self.module,
        )
        translated_phrase = Phrase.objects.create(
            language="French",
            phrase="Bonjour",
            module=self.module,
        )
        Translation.objects.create(
            language="English",
            translation="Hello world",
            phrase=translated_phrase,
        )
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=untranslated_phrase,
        )
        translated_strength = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=translated_phrase,
        )

        with patch("frendj.views.get_distractors", return_value=[]):
            response = self.client.get(
                reverse("frendj:tiles", kwargs={"pk": self.module.id})
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["user_phrase_strength"],
            translated_strength,
        )
        self.assertCountEqual(response.context["word_bank"], ["Hello", "world"])

    def test_invalid_post_keeps_the_current_phrase_and_word_bank(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="Bonjour",
            module=self.module,
        )
        Translation.objects.create(
            language="English",
            translation="Hello world",
            phrase=phrase,
        )
        strength = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
        )
        session = self.client.session
        session["user_phrase_strength_id"] = strength.pk
        session.save()

        with patch("frendj.views.get_distractors", return_value=[]):
            response = self.client.post(
                reverse("frendj:tiles", kwargs={"pk": self.module.pk}),
                {"answer": ""},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase"], phrase)
        self.assertCountEqual(response.context["word_bank"], ["Hello", "world"])
        self.assertTrue(response.context["form"].has_error("answer", "required"))
        self.assertEqual(
            self.client.session["user_phrase_strength_id"],
            strength.pk,
        )

    def test_post_redirects_to_tiles_when_session_has_no_current_phrase(self):
        url = reverse("frendj:tiles", kwargs={"pk": self.module.pk})

        response = self.client.post(url, {"answer": "Hello"})

        self.assertRedirects(response, url, fetch_redirect_response=False)

    def test_valid_post_marks_phrase_learned_and_awards_xp(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="Bonjour",
            module=self.module,
        )
        Translation.objects.create(
            language="English",
            translation="Hello world",
            phrase=phrase,
        )
        strength = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=phrase,
        )
        session = self.client.session
        session["user_phrase_strength_id"] = strength.pk
        session.save()

        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(
                reverse("frendj:tiles", kwargs={"pk": self.module.pk}),
                {"answer": "Hello world"},
            )
        assert_single_tracker_fetch(self, queries)

        self.assertRedirects(
            response,
            reverse("frendj:feedback"),
            fetch_redirect_response=False,
        )
        strength.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertTrue(strength.learned)
        self.assertEqual(strength.views, 1)
        self.assertEqual(strength.scores, [eval_answer("Hello world", "Hello world")])
        self.assertEqual(strength.strength, 100)
        self.assertEqual(self.profile.xp, 2)
        self.assertTrue(self.client.session["response_accuracy"])
        self.assertEqual(self.client.session["view_name"], "frendj:tiles")
        self.assertEqual(self.client.session["xp_reward"], 2)


class UserPhraseStrengthTestCase(TestCase):
    
    def setUp(self):
        
        # Create users
        foo = User.objects.create_user(username="foo", password="dj39&*d2", email="foo@cb-bc.gc.ca")
        bar = User.objects.create_user(username="bar", password="-13f23%^jd", email="bar@cb-bc.gc.ca")

        # Create modules
        good_module = Module.objects.create(name="Good Module")

        # Create phrases
        salut = Phrase.objects.create(language="French", phrase="Salut", module=good_module)
        hi = Phrase.objects.create(language="English", phrase="Hi", module=good_module)
        bonjour = Phrase.objects.create(language="French", phrase="Bonjour", module=good_module)
        moi = Phrase.objects.create(language="Finnish", phrase="Moi", module=good_module)
        coucou = Phrase.objects.create(language="French", phrase="Coucou", module=good_module) 
        blank_phrase = Phrase.objects.create(language="English", phrase="", module=good_module)

        # Create user phrase strength objects
        UserPhraseStrength.objects.create(user=foo, phrase=salut)
        UserPhraseStrength.objects.create(user=bar, phrase=salut, learned=True, views=1, strength=100)
        UserPhraseStrength.objects.create(user=foo, phrase=hi, learned=True, views=23, strength=0)
        UserPhraseStrength.objects.create(user=bar, phrase=hi, learned=True, views=-1, strength=0)
        UserPhraseStrength.objects.create(user=foo, phrase=bonjour, learned=True, views=1, scores=[-1], strength=0)
        UserPhraseStrength.objects.create(user=bar, phrase=coucou, learned=True, views=1, strength=-1)
        UserPhraseStrength.objects.create(user=foo, phrase=blank_phrase)
        UserPhraseStrength.objects.create(user=bar, phrase=moi)

    def test_user_phrase_strength_count_per_user(self):
        foo = User.objects.get(username="foo")
        user_phrase_strength_objects = foo.user_phrase_strength.all()
        self.assertEqual(user_phrase_strength_objects.count(), 4)

    def test_user_phrase_strength_count_per_phrase(self):
        salut = Phrase.objects.get(phrase="Salut")
        user_phrase_strength_objects = UserPhraseStrength.objects.filter(phrase=salut)
        self.assertEqual(user_phrase_strength_objects.count(), 2)
    
    def test_user_phrase_strength_defaults(self):
        foo = User.objects.get(username="foo")
        salut = Phrase.objects.get(phrase="Salut")
        user_phrase_strength = UserPhraseStrength.objects.get(user=foo, phrase=salut)
        self.assertEqual(user_phrase_strength.learned, False)
        self.assertEqual(user_phrase_strength.views, 0)
        self.assertEqual(user_phrase_strength.scores, [])
        self.assertEqual(user_phrase_strength.strength, 0)

    def test_record_score_updates_views_history_and_strength(self):
        user_phrase_strength = UserPhraseStrength.objects.get(
            user=User.objects.get(username="foo"),
            phrase=Phrase.objects.get(phrase="Salut"),
        )

        user_phrase_strength.record_score(75.5)
        user_phrase_strength.record_score(84.5)

        self.assertEqual(user_phrase_strength.views, 2)
        self.assertEqual(user_phrase_strength.scores, [75.5, 84.5])
        self.assertEqual(user_phrase_strength.strength, 80)

    def test_record_score_keeps_only_the_seven_most_recent_scores(self):
        user_phrase_strength = UserPhraseStrength.objects.get(
            user=User.objects.get(username="foo"),
            phrase=Phrase.objects.get(phrase="Salut"),
        )

        for score in range(1, 9):
            user_phrase_strength.record_score(score)

        self.assertEqual(user_phrase_strength.views, 8)
        self.assertEqual(user_phrase_strength.scores, [2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(user_phrase_strength.strength, 5)

    def test_record_score_rejects_out_of_range_value(self):
        user_phrase_strength = UserPhraseStrength.objects.get(
            user=User.objects.get(username="foo"),
            phrase=Phrase.objects.get(phrase="Salut"),
        )

        with self.assertRaises(ValidationError):
            user_phrase_strength.record_score(101)

    def test_valid_user_phrase_strength_default_values(self):
        foo = User.objects.get(username="foo")
        salut = Phrase.objects.get(phrase="Salut")
        user_phrase_strength = UserPhraseStrength.objects.get(user=foo, phrase=salut)
        self.assertTrue(user_phrase_strength.is_valid_user_phrase_strength())

    def test_valid_user_phrase_strength_w_perfect_score(self):
        bar = User.objects.get(username="bar")
        salut = Phrase.objects.get(phrase="Salut")
        user_phrase_strength = UserPhraseStrength.objects.get(user=bar, phrase=salut)
        self.assertTrue(user_phrase_strength.is_valid_user_phrase_strength())
    
    def test_valid_user_phrase_strength_w_low_score(self):
        foo = User.objects.get(username="foo")
        hi = Phrase.objects.get(phrase="Hi")
        user_phrase_strength = UserPhraseStrength.objects.get(user=foo, phrase=hi)
        self.assertTrue(user_phrase_strength.is_valid_user_phrase_strength())
    
    def test_invalid_user_phrase_strength_w_negative_views(self):
        bar = User.objects.get(username="bar")
        hi = Phrase.objects.get(phrase="Hi")
        user_phrase_strength = UserPhraseStrength.objects.get(user=bar, phrase=hi)
        self.assertFalse(user_phrase_strength.is_valid_user_phrase_strength())

    def test_invalid_user_phrase_strength_w_out_of_range_score(self):
        foo = User.objects.get(username="foo")
        bonjour = Phrase.objects.get(phrase="Bonjour")
        user_phrase_strength = UserPhraseStrength.objects.get(user=foo, phrase=bonjour)
        self.assertFalse(user_phrase_strength.is_valid_user_phrase_strength())
    
    def test_invalid_user_phrase_strength_w_negative_strength_score(self):
        bar = User.objects.get(username="bar")
        coucou = Phrase.objects.get(phrase="Coucou")
        user_phrase_strength = UserPhraseStrength.objects.get(user=bar, phrase=coucou)
        self.assertFalse(user_phrase_strength.is_valid_user_phrase_strength())
    
    def test_invalid_user_phrase_strength_w_blank_phrase(self):
        foo = User.objects.get(username="foo")
        blank_phrase = Phrase.objects.get(phrase="")
        user_phrase_strength = UserPhraseStrength.objects.get(user=foo, phrase=blank_phrase)
        self.assertFalse(user_phrase_strength.is_valid_user_phrase_strength())

    def test_invalid_user_phrase_strenght_w_wrong_phrase_langauge(self):
        bar = User.objects.get(username="bar")
        finnish_phrase = Phrase.objects.get(language="Finnish")
        user_phrase_strength = UserPhraseStrength.objects.get(user=bar, phrase=finnish_phrase)
        self.assertFalse(user_phrase_strength.is_valid_user_phrase_strength())


class ModulesViewTestCase(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(username="modules-user")
        Profile.objects.create(user=self.user, name="Modules User")
        self.client.force_login(self.user)

    def test_module_state_and_phrase_counts_are_for_current_user(self):
        open_module = Module.objects.create(name="Open Module")
        closed_module = Module.objects.create(name="Closed Module")
        empty_module = Module.objects.create(name="Empty Module")
        open_phrase = Phrase.objects.create(
            language="French", phrase="Bonjour", module=open_module
        )
        Phrase.objects.create(language="English", phrase="Hello", module=open_module)
        closed_phrase = Phrase.objects.create(
            language="French", phrase="Salut", module=closed_module
        )
        UserPhraseStrength.objects.create(user=self.user, phrase=open_phrase)
        UserPhraseStrength.objects.create(
            user=self.user, phrase=closed_phrase, learned=True
        )
        another_user = User.objects.create_user(username="another-user")
        UserPhraseStrength.objects.create(user=another_user, phrase=closed_phrase)

        response = self.client.get(reverse("frendj:modules"))

        self.assertEqual(response.status_code, 200)
        modules = {
            module.name: module for module in response.context["modules"]
        }
        self.assertTrue(modules["Open Module"].has_unlearned_phrase)
        self.assertEqual(modules["Open Module"].phrase_count, 2)
        self.assertFalse(modules["Closed Module"].has_unlearned_phrase)
        self.assertEqual(modules["Closed Module"].phrase_count, 1)
        self.assertFalse(modules["Empty Module"].has_unlearned_phrase)
        self.assertEqual(modules["Empty Module"].phrase_count, 0)
        self.assertEqual(response.context["progress"], 50)

    def test_modules_page_handles_users_without_phrase_strengths(self):
        module = Module.objects.create(name="No Progress Module")

        response = self.client.get(reverse("frendj:modules"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["progress"], 0)
        self.assertFalse(response.context["modules"][0].has_unlearned_phrase)

    def test_module_progress_rounds_instead_of_truncating(self):
        module = Module.objects.create(name="Low Progress Module")
        phrases = [
            Phrase.objects.create(
                language="French", phrase=f"Progress Phrase {index}", module=module
            )
            for index in range(6)
        ]
        UserPhraseStrength.objects.create(
            user=self.user, phrase=phrases[0], learned=True
        )

        response = self.client.get(reverse("frendj:modules"))
        annotated_module = next(
            item for item in response.context["modules"]
            if item.pk == module.pk
        )

        self.assertIsInstance(annotated_module.progress, int)
        self.assertEqual(annotated_module.progress, 17)

    def test_search_filters_modules_case_insensitively(self):
        Module.objects.create(name="French Basics")
        Module.objects.create(name="English Basics")

        response = self.client.get(
            reverse("frendj:modules"),
            {"search": "FRENCH"},
        )

        self.assertEqual(response.status_code, 200)
        names = [module.name for module in response.context["modules"]]
        self.assertEqual(names, ["French Basics"])
        self.assertEqual(response.context["search"], "FRENCH")

    def test_search_returns_modules_containing_matching_phrases(self):
        matching_module = Module.objects.create(name="Travel")
        other_module = Module.objects.create(name="Dining")
        Phrase.objects.create(
            language="French",
            phrase="Bonjour, comment allez-vous?",
            module=matching_module,
        )
        Phrase.objects.create(
            language="French",
            phrase="Bonjour, au revoir",
            module=matching_module,
        )
        Phrase.objects.create(
            language="French",
            phrase="Un verre d'eau",
            module=other_module,
        )

        response = self.client.get(
            reverse("frendj:modules"),
            {"search": "BONJOUR"},
        )

        names = [module.name for module in response.context["modules"]]
        self.assertEqual(names, ["Travel"])

class LoginStrengthDecaySignalTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="reset-user",
            email="reset-user@example.com",
            password="password",
        )
        self.other_user = User.objects.create_user(username="other-reset-user")
        module = Module.objects.create(name="Reset Test Module")
        self.phrases = [
            Phrase.objects.create(
                language="French", phrase=f"Phrase {index}", module=module
            )
            for index in range(5)
        ]

    def test_login_decays_only_eligible_phrases_by_elapsed_whole_days(self):
        now = timezone.now()
        decayed = UserPhraseStrength.objects.create(
            user=self.user, phrase=self.phrases[0], learned=True, strength=28
        )
        clamped = UserPhraseStrength.objects.create(
            user=self.user, phrase=self.phrases[1], learned=True, strength=26
        )
        recent = UserPhraseStrength.objects.create(
            user=self.user, phrase=self.phrases[2], learned=True, strength=80
        )
        unlearned = UserPhraseStrength.objects.create(
            user=self.user, phrase=self.phrases[3], learned=False, strength=60
        )
        other_user_phrase = UserPhraseStrength.objects.create(
            user=self.other_user, phrase=self.phrases[4], learned=True, strength=80
        )
        UserPhraseStrength.objects.filter(pk=decayed.pk).update(
            updated_at=now - timedelta(days=3, hours=12)
        )
        UserPhraseStrength.objects.filter(pk=clamped.pk).update(
            updated_at=now - timedelta(days=30)
        )
        UserPhraseStrength.objects.filter(pk=recent.pk).update(
            updated_at=now - timedelta(hours=12)
        )
        UserPhraseStrength.objects.filter(pk=decayed.pk).update(
            last_tested_at=now - timedelta(days=5)
        )
        UserPhraseStrength.objects.filter(pk=unlearned.pk).update(
            updated_at=now - timedelta(days=3)
        )
        UserPhraseStrength.objects.filter(pk=other_user_phrase.pk).update(
            updated_at=now - timedelta(days=3)
        )

        with patch("frendj.signals.timezone.now", return_value=now):
            response = self.client.post(
                reverse("accounts:login"),
                {"username": self.user.username, "password": "password"},
            )

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )
        decayed.refresh_from_db()
        clamped.refresh_from_db()
        recent.refresh_from_db()
        unlearned.refresh_from_db()
        other_user_phrase.refresh_from_db()
        self.assertEqual(decayed.strength, 25)
        self.assertEqual(decayed.updated_at, now)
        self.assertEqual(
            decayed.last_tested_at,
            now - timedelta(days=5),
        )
        self.assertEqual(clamped.strength, 0)
        self.assertEqual(clamped.updated_at, now)
        self.assertEqual(recent.strength, 80)
        self.assertEqual(unlearned.strength, 60)
        self.assertEqual(other_user_phrase.strength, 80)


class FeedbackViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="feedback-user",
            email="feedback-user@example.com",
            password="password",
        )
        self.profile = Profile.objects.create(user=self.user, name="Feedback User")
        self.module = Module.objects.create(name="Feedback Module")
        self.phrase = Phrase.objects.create(
            language="French",
            phrase="Bonjour",
            module=self.module,
        )
        Translation.objects.create(
            language="English",
            translation="Hello",
            phrase=self.phrase,
        )
        self.client.force_login(self.user)
        self.url = reverse("frendj:feedback")

    def set_feedback_session(self, **overrides):
        session = self.client.session
        data = {
            "view_name": "frendj:practice",
            "phrase_id": self.phrase.pk,
            "matched_translation": "Hello",
            "response_accuracy": True,
            "feedback_html": "<span>Correct</span>",
            "xp_reward": PLUS_5_XP,
            "test_count": 5,
        }
        data.update(overrides)
        session.update(data)
        session.save()

    def test_requires_login(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            f'{reverse("accounts:login")}?next={self.url}',
        )

    def test_missing_feedback_session_redirects_home(self):
        response = self.client.get(self.url)

        self.assertRedirects(response, reverse("frendj:home"))

    def test_invalid_view_name_redirects_home(self):
        self.set_feedback_session(view_name="not-a-view")

        response = self.client.get(self.url)

        self.assertRedirects(response, reverse("frendj:home"))

    def test_quiz_context_and_return_link(self):
        self.set_feedback_session()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["profile"], self.profile)
        self.assertEqual(response.context["phrase"], self.phrase)
        self.assertEqual(response.context["matched_translation"], "Hello")
        self.assertEqual(response.context["test_count"], "Card 4 of 12")
        self.assertEqual(response.context["progress"], 33)
        self.assertContains(response, reverse("frendj:practice"))

    def test_tile_practice_feedback_is_supported_and_returns_to_tile_practice(self):
        self.set_feedback_session(view_name="frendj:tilepractice")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["view_name"], "frendj:tilepractice")
        self.assertContains(response, reverse("frendj:tilepractice"))

    def test_tile_review_feedback_is_supported_and_returns_to_tile_review(self):
        self.set_feedback_session(view_name="frendj:tilereview")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["view_name"], "frendj:tilereview")
        self.assertContains(response, reverse("frendj:tilereview"))

    def test_module_context_uses_current_user_progress(self):
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=self.phrase,
            learned=True,
            strength=80,
        )
        other_module_phrase = Phrase.objects.create(
            language="French",
            phrase="Au revoir",
            module=self.module,
        )
        UserPhraseStrength.objects.create(
            user=self.user,
            phrase=other_module_phrase,
            learned=False,
        )
        self.set_feedback_session(view_name="frendj:learn")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase_count"], 2)
        self.assertEqual(response.context["learned_count"], 1)
        self.assertEqual(response.context["unlearned_count"], 1)
        self.assertEqual(response.context["progress"], 50)
        self.assertContains(
            response,
            reverse("frendj:learn", kwargs={"pk": self.module.pk}),
        )

    def test_missing_matched_translation_falls_back_to_first_translation(self):
        self.set_feedback_session(matched_translation=None)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["matched_translation"], "Hello")

    def test_invalid_test_count_falls_back_to_initial_card_progress(self):
        self.set_feedback_session(test_count="invalid")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["test_count"], "Card 0 of 12")
        self.assertEqual(response.context["progress"], 0)


class FeedbackTestCase(TestCase):

    def test_highlights_extra_answer_character(self):
        result = feedback("stresse", "stress")

        self.assertEqual(
            str(result),
            '<span class="text-success">'
            '<span class="text-danger">stresse</span></span>',
        )

    def test_highlights_misspelled_words_and_preserves_punctuation(self):
        result = feedback(
            "The quik, brown fox jump over lazy dog!",
            "The quick, brown fox jumps over lazy dog!",
        )
        self.assertEqual(
            str(result),
            '<span class="text-success">The '
            '<span class="text-danger">quik</span>, brown fox '
            '<span class="text-danger">jump</span> over lazy dog!</span>',
        )

    def test_highlights_wrong_word_when_reference_has_extra_character(self):
        result = feedback(
            "Ils font un salade.",
            "Ils font une salade.",
        )

        self.assertEqual(
            str(result),
            '<span class="text-success">Ils font '
            '<span class="text-danger">un</span> salade.</span>',
        )

    def test_returns_full_answer_in_red_when_a_word_is_missing(self):
        result = feedback(
            "I eat apple",
            "I eat an apple",
        )

        self.assertEqual(
            str(result),
            '<span class="text-danger">I eat apple</span>',
        )

    def test_returns_full_answer_in_red_when_consecutive_words_are_missing(self):
        result = feedback("I saw apple", "I saw a red apple")

        self.assertEqual(
            str(result),
            '<span class="text-danger">I saw apple</span>',
        )

    def test_returns_full_answer_in_red_when_words_at_start_and_end_are_missing(self):
        result = feedback(
            "eat",
            "I eat food",
        )

        self.assertEqual(
            str(result),
            '<span class="text-danger">eat</span>',
        )

    def test_returns_full_answer_in_red_when_final_word_is_missing(self):
        result = feedback(
            "You have such a beautiful.",
            "You have such a beautiful name.",
        )

        self.assertEqual(
            str(result),
            '<span class="text-danger">You have such a beautiful.</span>',
        )

    def test_returns_full_answer_in_red_for_translation_with_different_missing_words(self):
        result = feedback(
            "Nowadays nobody can imagine life without TV.",
            "These days no one can imagine a life without TV.",
        )

        self.assertEqual(
            str(result),
            '<span class="text-danger">'
            'Nowadays nobody can imagine life without TV.</span>',
        )

    def test_highlights_incorrect_apostrophe(self):
        result = feedback(
            "Don't make fun of me.",
            "Do not make fun of me.",
        )

        self.assertIn(
            '<span class="text-danger">&#x27;</span>',
            str(result),
        )

    def test_highlights_symbol_used_instead_of_question_mark(self):
        result = feedback(
            "Do you have a pen^",
            "Do you have a pen?",
        )

        self.assertIn(
            '<span class="text-danger">^</span>',
            str(result),
        )