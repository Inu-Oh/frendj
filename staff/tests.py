import csv
import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib import messages
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.db import IntegrityError
from django.test import RequestFactory, TestCase
from django.template.loader import render_to_string
from django.urls import reverse

from accounts.models import Profile
from frendj.models import Distractor, Module, Phrase, Translation, UserPhraseStrength


class StaffViewTests(TestCase):
    def setUp(self):
        self.staff_user = get_user_model().objects.create_superuser(
            username="staff-admin",
            email="staff-admin@example.com",
            password="password",
        )
        Profile.objects.create(user=self.staff_user, name="Staff Admin")
        self.client.force_login(self.staff_user)
        self.module = Module.objects.create(name="Basics")

    def test_invalid_module_levels_fail_model_validation(self):
        for level in (0, 11, "invalid"):
            with self.subTest(level=level):
                module = Module(name="Level Check", level=level)
                self.assertFalse(module.is_valid_module())

    def create_staff_user_with_permission(self, codename):
        user = get_user_model().objects.create_user(
            username=f"staff-{codename}",
            email=f"staff-{codename}@example.com",
            password="password",
            is_staff=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="frendj",
            codename=codename,
        )
        user.user_permissions.add(permission)
        self.client.force_login(user)
        return user

    def test_staff_required_mixin_redirects_non_staff_users(self):
        user = get_user_model().objects.create_user(
            username="learner",
            email="learner@example.com",
            password="password",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("staff:add_module"))

        self.assertRedirects(
            response,
            reverse("frendj:home"),
            fetch_redirect_response=False,
        )

    def test_staff_menu_shows_annotated_phrase_counts(self):
        Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=self.module,
        )
        Phrase.objects.create(
            language="French",
            phrase="salut",
            module=self.module,
        )
        empty_module = Module.objects.create(name="Greetings")

        response = self.client.get(reverse("staff:manage_content"))

        self.assertEqual(response.status_code, 200)
        module_counts = {
            module.pk: module.phrase_count
            for module in response.context["modules"]
        }
        self.assertEqual(module_counts[self.module.pk], 2)
        self.assertEqual(module_counts[empty_module.pk], 0)
        self.assertContains(response, "Basics (2)")
        self.assertContains(response, "Greetings (0)")

    def test_modules_page_orders_by_level_and_displays_level(self):
        hardest = Module.objects.create(name="Alpha Module", level=9)
        easiest = Module.objects.create(name="Zulu Module", level=2)

        response = self.client.get(reverse("frendj:modules"))

        ordered_modules = list(response.context["modules"])
        self.assertLess(
            ordered_modules.index(easiest),
            ordered_modules.index(hardest),
        )
        self.assertContains(response, "Basic (2)")

    def test_create_module_saves_and_redirects_to_add_phrase(self):
        response = self.client.post(
            reverse("staff:add_module"),
            {"name": "Greetings", "level": 1},
        )
        module = Module.objects.get(name="Greetings")

        self.assertRedirects(
            response,
            reverse("staff:add_phrase", kwargs={"pk": module.pk}),
            fetch_redirect_response=False,
        )

    def test_create_phrase_creates_user_strengths_for_each_user(self):
        learner = get_user_model().objects.create_user(
            username="phrase-learner",
            email="phrase-learner@example.com",
            password="password",
        )

        response = self.client.post(
            reverse("staff:add_phrase", kwargs={"pk": self.module.pk}),
            {"phrase": "Bonjour", "language": "French"},
        )
        phrase = Phrase.objects.get(phrase="Bonjour", module=self.module)

        self.assertRedirects(
            response,
            reverse("staff:add_phrase", kwargs={"pk": self.module.pk}),
            fetch_redirect_response=False,
        )
        strengths = UserPhraseStrength.objects.filter(phrase=phrase)
        self.assertEqual(strengths.count(), 2)
        self.assertSetEqual(
            set(strengths.values_list("user_id", flat=True)),
            {self.staff_user.pk, learner.pk},
        )
        for strength in strengths:
            self.assertEqual(strength.views, 0)
            self.assertEqual(strength.scores, [])
            self.assertEqual(strength.strength, 0)

    def test_create_translation_sets_the_opposite_language(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=self.module,
        )
        url = reverse("staff:add_translation", kwargs={"pk": phrase.pk})

        get_response = self.client.get(url)
        response = self.client.post(url, {"translation": "hello"})
        translation = Translation.objects.get(phrase=phrase)

        self.assertEqual(get_response.context["translation_language"], "English")
        self.assertRedirects(response, url, fetch_redirect_response=False)
        self.assertEqual(translation.language, "English")

    def test_create_distractor_accepts_add_permission(self):
        self.create_staff_user_with_permission("add_distractor")

        response = self.client.post(
            reverse("staff:add_distractor"),
            {"language": "French", "word": "bonjour", "core_vocab": "on"},
        )

        self.assertRedirects(
            response,
            reverse("staff:manage_content"),
            fetch_redirect_response=False,
        )
        self.assertTrue(
            Distractor.objects.filter(
                language="French",
                word="bonjour",
                core_vocab=True,
            ).exists()
        )

    def test_update_module_accepts_change_permission(self):
        self.create_staff_user_with_permission("change_module")

        response = self.client.post(
            reverse("staff:edit_module", kwargs={"pk": self.module.pk}),
            {"name": "Foundations", "level": 4},
        )

        self.assertRedirects(
            response,
            reverse("staff:manage_content"),
            fetch_redirect_response=False,
        )
        self.module.refresh_from_db()
        self.assertEqual(self.module.name, "Foundations")
        self.assertEqual(self.module.level, 4)

    def test_update_phrase_saves_and_redirects(self):
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=self.module,
        )

        response = self.client.post(
            reverse("staff:edit_phrase", kwargs={"pk": phrase.pk}),
            {
                "phrase": "salut",
                "module": self.module.pk,
                "language": "French",
            },
        )

        self.assertRedirects(
            response,
            reverse("staff:manage_content"),
            fetch_redirect_response=False,
        )
        phrase.refresh_from_db()
        self.assertEqual(phrase.phrase, "salut")

    def test_update_translation_recomputes_language_for_new_phrase(self):
        french_phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=self.module,
        )
        english_phrase = Phrase.objects.create(
            language="English",
            phrase="hello",
            module=self.module,
        )
        translation = Translation.objects.create(
            language="English",
            translation="hello",
            phrase=french_phrase,
        )

        response = self.client.post(
            reverse("staff:edit_translation", kwargs={"pk": translation.pk}),
            {"translation": "bonjour", "phrase": english_phrase.pk},
        )

        self.assertRedirects(
            response,
            reverse("staff:manage_content"),
            fetch_redirect_response=False,
        )
        translation.refresh_from_db()
        self.assertEqual(translation.phrase, english_phrase)
        self.assertEqual(translation.language, "French")

    def test_update_distractor_saves_changes(self):
        distractor = Distractor.objects.create(
            language="French",
            word="bonjour",
            core_vocab=False,
        )

        response = self.client.post(
            reverse("staff:edit_distractor", kwargs={"pk": distractor.pk}),
            {"language": "French", "word": "salut", "core_vocab": "on"},
        )

        self.assertRedirects(
            response,
            reverse("staff:manage_content"),
            fetch_redirect_response=False,
        )
        distractor.refresh_from_db()
        self.assertEqual(distractor.word, "salut")
        self.assertTrue(distractor.core_vocab)


class PhraseCsvTestViewTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="password",
        )
        Profile.objects.create(user=user, name="Admin")
        self.client.force_login(user)

    def post_csv(self, csv_content, delete_missing=False):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        csv_path = Path(temp_dir.name) / "phrases.csv"
        csv_path.write_text(csv_content, encoding="utf-8")
        patcher = patch("staff.views.PHRASE_CSV_PATH", str(csv_path))
        patcher.start()
        self.addCleanup(patcher.stop)
        data = {"delete_missing": "on"} if delete_missing else {}
        return self.client.post(reverse("staff:phrase_csv_test"), data)

    def post_rows(self, *rows):
        csv_file = StringIO()
        csv_writer = csv.writer(csv_file)
        csv_writer.writerow(
            [
                "phrase_id",
                "module_level",
                "module_name",
                "phrase",
                "phrase_lang",
                "translations",
            ]
        )
        for phrase_id, module_name, phrase, language, translations in rows:
            csv_writer.writerow(
                [
                    phrase_id,
                    1,
                    module_name,
                    phrase,
                    language,
                    json.dumps(translations),
                ]
            )
        return self.post_csv(csv_file.getvalue())

    def test_get_renders_the_test_form(self):
        response = self.client.get(reverse("staff:phrase_csv_test"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "staff/phrase_csv_test.html")
        self.assertIsNotNone(response.context["test_form"])

    def test_post_redirects_to_update_when_csv_is_valid(self):
        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',1,Basics,bonjour,English,"[""hello"", ""hi""]"\n'
        )

        self.assertRedirects(
            response,
            reverse("staff:phrase_import"),
            fetch_redirect_response=False,
        )
        self.assertIs(
            self.client.session["phrase_csv_delete_missing"],
            False,
        )

    def test_post_preserves_selected_delete_missing_option(self):
        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',1,Basics,bonjour,English,"[""hello""]"\n',
            delete_missing=True,
        )

        self.assertEqual(response.status_code, 302)
        self.assertIs(
            self.client.session["phrase_csv_delete_missing"],
            True,
        )

    def test_post_reports_malformed_row(self):
        session = self.client.session
        session["phrase_csv_delete_missing"] = True
        session.save()

        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ",1,Basics,bonjour,English\n"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "There was an error reading row 2")
        self.assertEqual(response.context["error_sections"][0]["title"], "CSV file")
        self.assertNotIn("phrase_csv_delete_missing", self.client.session)

    def test_post_accepts_blank_id_for_new_phrase(self):
        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',1,Basics,bonjour,English,"[""hello""]"\n'
        )

        self.assertRedirects(
            response,
            reverse("staff:phrase_import"),
            fetch_redirect_response=False,
        )

    def test_post_rejects_invalid_module_levels(self):
        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',11,Basics,bonjour,French,"[""hello""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        section = next(
            section
            for section in response.context["error_sections"]
            if section["title"] == "Module level column"
        )
        self.assertIn("level from 1 through 10", " ".join(section["messages"]))

    def test_post_rejects_different_levels_for_the_same_module(self):
        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',2,Basics,bonjour,French,"[""hello""]"\n'
            ',3,Basics,salut,French,"[""hello""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "same module must use the same level")

    def test_post_rejects_inconsistent_module_name_capitalization(self):
        response = self.post_rows(
            ("", "Books And Language", "bonjour", "French", ["hello"]),
            ("", "Books and Language", "salut", "French", ["hi"]),
        )

        self.assertEqual(response.status_code, 200)
        section = next(
            section
            for section in response.context["error_sections"]
            if section["title"] == "Module name column"
        )
        self.assertIn(
            "Rows for the same module must use identical capitalization",
            " ".join(section["messages"]),
        )

    def test_post_rejects_blank_module_level(self):
        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',,Basics,bonjour,French,"[""hello""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "level from 1 through 10")

    def test_post_rejects_csv_without_module_level_column(self):
        response = self.post_csv(
            "phrase_id,module_name,phrase,phrase_lang,translations\n"
            ',Basics,bonjour,French,"[""hello""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "CSV header must be")
        self.assertIn("CSV file", {
            section["title"] for section in response.context["error_sections"]
        })

    def test_post_rejects_module_level_column_out_of_position(self):
        response = self.post_csv(
            "phrase_id,module_name,phrase,phrase_lang,translations,module_level\n"
            ',Basics,bonjour,French,"[""hello""]",1\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "CSV header must be")

    def test_post_reports_field_errors_without_key_or_type_errors(self):
        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            'not-an-id,1,,!,German,"""hello"""\n'
            '999999,1,A very long module name,bonjour,English,"[]"\n'
        )

        self.assertEqual(response.status_code, 200)
        section_titles = {
            section["title"] for section in response.context["error_sections"]
        }
        self.assertIn("Phrase ID column", section_titles)
        self.assertIn("Module name column", section_titles)
        self.assertIn("Phrase column", section_titles)
        self.assertIn("Phrase language column", section_titles)
        self.assertIn("Translation column", section_titles)

    def test_post_reports_duplicate_new_phrases(self):
        module = Module.objects.create(name="Basics")
        Phrase.objects.create(
            phrase="bonjour",
            language="English",
            module=module,
        )
        response = self.post_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',1,Basics,BONJOUR,English,"[""hello""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Duplicate phrases")
        self.assertContains(response, "BONJOUR")

    def test_post_reports_module_names_with_disallowed_characters(self):
        response = self.post_rows(("", "Basics_test", "bonjour", "English", ["hello"]))

        self.assertEqual(response.status_code, 200)
        section = next(
            section
            for section in response.context["error_sections"]
            if section["title"] == "Module name column"
        )
        self.assertIn("characters that are not allowed", " ".join(section["messages"]))
        self.assertIn('"Basics_test" at row 2', " ".join(section["messages"]))

    def test_post_reports_translations_with_disallowed_characters(self):
        response = self.post_rows(("", "Basics", "bonjour", "English", ["hello_world"]))

        self.assertEqual(response.status_code, 200)
        section = next(
            section
            for section in response.context["error_sections"]
            if section["title"] == "Translation column"
        )
        self.assertIn("non-alphabetic characters", " ".join(section["messages"]))
        self.assertIn('"hello_world" at row 2', " ".join(section["messages"]))

    def test_post_reports_phrases_longer_than_248_characters(self):
        phrase = "a" * 249
        response = self.post_rows(("", "Basics", phrase, "English", ["hello"]))

        self.assertEqual(response.status_code, 200)
        section = next(
            section
            for section in response.context["error_sections"]
            if section["title"] == "Phrase column"
        )
        self.assertIn("longer than 248", " ".join(section["messages"]))
        self.assertIn(f'"{phrase}" at row 2', " ".join(section["messages"]))

    def test_post_reports_translations_longer_than_248_characters(self):
        translation = "a" * 249
        response = self.post_rows(
            ("", "Basics", "bonjour", "English", [translation])
        )

        self.assertEqual(response.status_code, 200)
        section = next(
            section
            for section in response.context["error_sections"]
            if section["title"] == "Translation column"
        )
        self.assertIn("longer than 248", " ".join(section["messages"]))
        self.assertIn(f'"{translation}" at row 2', " ".join(section["messages"]))

    def test_post_reports_empty_translation_entries_as_blank(self):
        response = self.post_rows(("", "Basics", "bonjour", "English", [""]))

        self.assertEqual(response.status_code, 200)
        section = next(
            section
            for section in response.context["error_sections"]
            if section["title"] == "Translation column"
        )
        messages = " ".join(section["messages"])
        self.assertIn("rows missing translations: 2", messages)
        self.assertNotIn("non-alphabetic characters", messages)

    def test_post_reports_duplicate_translations_in_a_row(self):
        response = self.post_rows(
            ("", "Basics", "bonjour", "English", ["hello", "hello"])
        )

        self.assertEqual(response.status_code, 200)
        section = next(
            section
            for section in response.context["error_sections"]
            if section["title"] == "Translation column"
        )
        messages = " ".join(section["messages"])
        self.assertIn("duplicate equivalent translations", messages)
        self.assertIn('"hello" at row 2', messages)


class DistractorCsvTestViewTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="password",
        )
        Profile.objects.create(user=user, name="Admin")
        self.client.force_login(user)

    def post_csv(self, csv_content, delete_missing=False):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        csv_path = Path(temp_dir.name) / "distractors.csv"
        csv_path.write_text(csv_content, encoding="utf-8")
        patcher = patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path))
        patcher.start()
        self.addCleanup(patcher.stop)
        data = {"delete_missing": "on"} if delete_missing else {}
        return self.client.post(reverse("staff:distractor_csv_test"), data)

    def test_get_renders_the_test_form(self):
        response = self.client.get(reverse("staff:distractor_csv_test"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "staff/distractor_csv_test.html")
        self.assertIsNotNone(response.context["test_form"])

    def test_post_redirects_to_update_when_csv_is_valid(self):
        response = self.post_csv(
            "distractor_id,language,core_vocab,word\n"
            ",English,FALSE,bonjour\n"
        )

        self.assertRedirects(
            response,
            reverse("staff:distractor_import"),
            fetch_redirect_response=False,
        )
        self.assertIs(
            self.client.session["distractor_csv_delete_missing"],
            False,
        )

    def test_post_preserves_selected_delete_missing_option(self):
        response = self.post_csv(
            "distractor_id,language,core_vocab,word\n"
            ",English,FALSE,bonjour\n",
            delete_missing=True,
        )

        self.assertEqual(response.status_code, 302)
        self.assertIs(
            self.client.session["distractor_csv_delete_missing"],
            True,
        )

    def test_post_reports_malformed_row(self):
        response = self.post_csv(
            "distractor_id,language,core_vocab,word\n"
            ",English,FALSE\n"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "There was an error reading row 2")
        self.assertEqual(response.context["error_sections"][0]["title"], "CSV file")

    def test_post_reports_non_integer_and_unknown_ids_and_field_errors(self):
        response = self.post_csv(
            "distractor_id,language,core_vocab,word\n"
            "not-an-id,English,FALSE,bonjour\n"
            "999999,French,FALSE,salut\n"
            ",German,maybe,bonjour!\n"
            ",French,FALSE,abcdefghijklmnopqrstuvwxy\n"
        )

        self.assertEqual(response.status_code, 200)
        section_titles = {
            section["title"] for section in response.context["error_sections"]
        }
        self.assertIn("Distractor ID column", section_titles)
        self.assertIn("Distractor column", section_titles)
        self.assertIn("Language column", section_titles)
        self.assertIn("Core vocabulary column", section_titles)
        self.assertContains(response, "not-an-id")

    def test_post_reports_duplicate_new_distractors(self):
        response = self.post_csv(
            "distractor_id,language,core_vocab,word\n"
            ",English,FALSE,bonjour\n"
            ",English,TRUE,bonjour\n"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Duplicate distractors")
        self.assertContains(response, "bonjour")


class PhraseCsvImportViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="password",
        )
        Profile.objects.create(user=self.user, name="Admin")
        self.client.force_login(self.user)

    def set_delete_missing(self, delete_missing):
        session = self.client.session
        session["phrase_csv_delete_missing"] = delete_missing
        session.save()

    def get_csv(self, csv_content, delete_missing=True):
        self.set_delete_missing(delete_missing)
        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "phrases.csv"
            csv_path.write_text(csv_content, encoding="utf-8")
            with patch("staff.views.PHRASE_CSV_PATH", str(csv_path)):
                return self.client.get(reverse("staff:phrase_import"))

    def test_get_redirects_to_test_when_delete_choice_is_missing(self):
        response = self.client.get(reverse("staff:phrase_import"))

        self.assertRedirects(
            response,
            reverse("staff:phrase_csv_test"),
            fetch_redirect_response=False,
        )
        messages_text = " ".join(
            str(message) for message in get_messages(response.wsgi_request)
        )
        self.assertIn("Run the phrase CSV test", messages_text)

    def test_post_does_not_update_when_delete_choice_is_missing(self):
        module = Module.objects.create(name="Basics")
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )

        response = self.client.post(reverse("staff:phrase_import"))

        phrase.refresh_from_db()
        self.assertEqual(phrase.phrase, "bonjour")
        self.assertRedirects(
            response,
            reverse("staff:phrase_csv_test"),
            fetch_redirect_response=False,
        )

    def test_post_does_not_update_when_module_level_is_missing_or_invalid(self):
        module = Module.objects.create(name="Basics", level=1)
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        csv_files = (
            (
                "phrase_id,module_name,phrase,phrase_lang,translations\n"
                f'{phrase.pk},Basics,Bonjour,French,"[""hello""]"\n'
            ),
            (
                "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
                f'{phrase.pk},,Basics,Bonjour,French,"[""hello""]"\n'
            ),
            (
                "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
                f'{phrase.pk},11,Basics,Bonjour,French,"[""hello""]"\n'
            ),
        )

        for csv_content in csv_files:
            with self.subTest(csv_content=csv_content):
                self.set_delete_missing(False)
                with TemporaryDirectory() as csv_dir, TemporaryDirectory() as export_dir:
                    csv_path = Path(csv_dir) / "phrases.csv"
                    csv_path.write_text(csv_content, encoding="utf-8")
                    with (
                        patch("staff.views.PHRASE_CSV_PATH", str(csv_path)),
                        patch("staff.views.settings.BASE_DIR", export_dir),
                    ):
                        response = self.client.post(
                            reverse("staff:phrase_import"),
                        )

                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(
                    response,
                    "staff/phrase_error_redirect.html",
                )
                phrase.refresh_from_db()
                module.refresh_from_db()
                self.assertEqual(phrase.phrase, "bonjour")
                self.assertEqual(module.level, 1)

    def test_get_summarizes_added_edited_and_deleted_phrases(self):
        module = Module.objects.create(name="Basics")
        edited = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        deleted = Phrase.objects.create(
            language="French",
            phrase="obsolete",
            module=module,
        )
        Translation.objects.create(
            language="English",
            translation="hello",
            phrase=edited,
        )

        response = self.get_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{edited.id},1,Greetings,Bonjour!,French,"[""hello"", ""salut""]"\n'
            ',1,Basics,Nouveau,French,"[""welcome""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "staff/phrase_import.html")
        self.assertEqual(response.context["stored_phrase_count"], 2)
        self.assertEqual(response.context["new_phrase_count"], 1)
        self.assertEqual(response.context["added_phrases"], [("Nouveau", "French")])
        self.assertEqual(response.context["phrases_edited"], 1)
        self.assertEqual(response.context["total_changes_to_phrases"], 3)
        self.assertEqual(len(response.context["phrase_changes"]), 3)
        self.assertEqual(response.context["deleted_phrase_count"], 1)
        self.assertEqual(response.context["phrases_to_be_deleted"], [deleted])
        self.assertContains(response, "The following 1 phrases will be deleted")
        self.assertContains(response, "change phrase) -&gt; Bonjour!")
        self.assertContains(response, "Total changes made to phrase objects: 3")

    def test_get_previews_module_level_changes(self):
        module = Module.objects.create(name="Basics", level=1)
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )

        response = self.get_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{phrase.pk},4,Basics,bonjour,French,"[""hello""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["modules_edited"], 1)
        self.assertEqual(
            response.context["module_level_changes"],
            ["Basics: Basic (1) -> Easy (4)"],
        )
        self.assertContains(response, "Module levels that will be updated: 1")

    def test_get_summarizes_deleted_modules_separately(self):
        retained_module = Module.objects.create(name="Basics")
        deleted_module = Module.objects.create(name="Obsolete")
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=retained_module,
        )

        response = self.get_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{phrase.id},1,Basics,bonjour,French,"[""hello""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["modules_to_be_deleted"],
            ["Obsolete"],
        )
        self.assertEqual(response.context["deleted_modules_count"], 1)
        self.assertContains(response, "The following 1 modules will be deleted")
        self.assertContains(response, "Obsolete")

    def test_get_preview_shows_when_missing_content_will_be_retained(self):
        module = Module.objects.create(name="Basics")
        omitted_module = Module.objects.create(name="Obsolete")
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        omitted_phrase = Phrase.objects.create(
            language="French",
            phrase="obsolete",
            module=omitted_module,
        )

        response = self.get_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{phrase.pk},1,Basics,bonjour,French,"[""hello""]"\n',
            delete_missing=False,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["delete_missing"])
        self.assertEqual(response.context["deleted_phrase_count"], 0)
        self.assertEqual(response.context["deleted_modules_count"], 0)
        self.assertEqual(response.context["phrases_to_be_deleted"], [])
        self.assertEqual(response.context["modules_to_be_deleted"], [])
        self.assertContains(response, "Deletion disabled")
        self.assertContains(response, "will be retained")

    def test_get_previews_case_only_module_name_changes(self):
        module = Module.objects.create(name="Food And Care For All")
        phrase = Phrase.objects.create(
            language="French",
            phrase="Bonjour",
            module=module,
        )
        Translation.objects.create(
            language="English",
            translation="Hello",
            phrase=phrase,
        )

        response = self.get_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{phrase.id},1,Food and Care For All,Bonjour,French,"[""Hello""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_changes_to_phrases"], 0)
        self.assertEqual(response.context["phrases_edited"], 0)
        self.assertEqual(
            response.context["module_name_changes"],
            ["Food And Care For All -> Food and Care For All"],
        )
        self.assertEqual(response.context["modules_edited"], 1)
        self.assertContains(response, "Module names that will be updated: 1")
        self.assertContains(
            response,
            "Food And Care For All -&gt; Food and Care For All",
        )

    def test_get_maps_translations_to_their_own_phrases(self):
        module = Module.objects.create(name="Basics")
        first_phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        second_phrase = Phrase.objects.create(
            language="French",
            phrase="merci",
            module=module,
        )
        Translation.objects.create(
            language="English",
            translation="hello",
            phrase=first_phrase,
        )
        Translation.objects.create(
            language="English",
            translation="thank you",
            phrase=second_phrase,
        )

        response = self.get_csv(
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{first_phrase.pk},1,Basics,bonjour,French,"[""hello""]"\n'
            f'{second_phrase.pk},1,Basics,merci,French,"[""thank you""]"\n'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phrase_changes"], [])
        self.assertEqual(response.context["total_changes_to_phrases"], 0)

    def test_get_renders_redirect_notice_for_empty_or_invalid_csv(self):
        csv_files = (
            "",
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',1,Basics,bonjour,French,"{}"\n',
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            ',1,Basics,bonjour,French,"[]"\n',
        )
        for csv_content in csv_files:
            with self.subTest(csv_content=csv_content):
                response = self.get_csv(csv_content)

                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(
                    response,
                    "staff/phrase_error_redirect.html",
                )
                self.assertContains(response, "One or more errors were encountered")
                self.assertContains(response, "Phrase Test page")
                self.assertContains(
                    response,
                    f'content="5;url={reverse("staff:phrase_csv_test")}"',
                )

    def test_post_redirects_with_visible_integrity_error_message(self):
        self.set_delete_missing(True)
        module = Module.objects.create(name="Basics")
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        UserPhraseStrength.objects.create(user=self.user, phrase=phrase)
        Translation.objects.create(
            language="English",
            translation="old",
            phrase=phrase,
        )
        csv_content = (
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{phrase.id},1,Basics,bonjour,French,"[""hello""]"\n'
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "phrases.csv"
            csv_path.write_text(csv_content, encoding="utf-8")
            with (
                patch("staff.views.PHRASE_CSV_PATH", str(csv_path)),
                patch.object(
                    Translation.objects,
                    "create",
                    side_effect=IntegrityError("simulated conflict"),
                ),
            ):
                response = self.client.post(
                    reverse("staff:phrase_import"),
                    follow=True,
                )

        self.assertEqual(
            response.redirect_chain,
            [(reverse("frendj:glossary"), 302)],
        )
        self.assertContains(response, "The phrase update was not applied")
        self.assertContains(response, "simulated conflict")
        self.assertTrue(
            Translation.objects.filter(phrase=phrase, translation="old").exists()
        )

    def test_post_creates_updates_deletes_and_exports_phrase_rows(self):
        self.set_delete_missing(True)
        module = Module.objects.create(name="Basics")
        updated = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=None,
        )
        UserPhraseStrength.objects.create(user=self.user, phrase=updated)
        Translation.objects.create(
            language="English",
            translation="hello",
            phrase=updated,
        )

        old_module = Module.objects.create(name="Oldmodule")
        deleted = Phrase.objects.create(
            language="French",
            phrase="obsolete",
            module=old_module,
        )
        UserPhraseStrength.objects.create(user=self.user, phrase=deleted)
        Translation.objects.create(
            language="English",
            translation="outdated",
            phrase=deleted,
        )

        csv_content = (
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{updated.id},4,Basics,Bonjour!,French,"[""Hello"", ""Salut""]"\n'
            ',7,New Module,Nouveau,French,"[""Bienvenue""]"\n'
        )
        with TemporaryDirectory() as csv_dir, TemporaryDirectory() as export_dir:
            csv_path = Path(csv_dir) / "phrases.csv"
            csv_path.write_text(csv_content, encoding="utf-8")
            with (
                patch("staff.views.PHRASE_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", export_dir),
            ):
                response = self.client.post(
                    reverse("staff:phrase_import"),
                    follow=True,
                )
            export_files = list(Path(export_dir).glob("database_export_*.csv"))
            self.assertEqual(len(export_files), 1)
            with export_files[0].open(encoding="utf-8-sig", newline="") as export:
                exported_rows = list(csv.DictReader(export))

        updated.refresh_from_db()
        module.refresh_from_db()
        self.assertEqual(updated.phrase, "Bonjour!")
        self.assertEqual(updated.module, module)
        self.assertEqual(module.level, 4)
        self.assertEqual(
            set(updated.phrase_translations.values_list("translation", flat=True)),
            {"Hello", "Salut"},
        )
        self.assertFalse(Phrase.objects.filter(pk=deleted.pk).exists())
        self.assertFalse(Module.objects.filter(pk=old_module.pk).exists())
        self.assertTrue(Module.objects.filter(name="New Module").exists())
        self.assertEqual(Module.objects.get(name="New Module").level, 7)
        new_phrase = Phrase.objects.get(phrase="Nouveau")
        self.assertEqual(new_phrase.module.name, "New Module")
        self.assertEqual(
            list(new_phrase.phrase_translations.values_list("translation", flat=True)),
            ["Bienvenue"],
        )
        self.assertTrue(
            UserPhraseStrength.objects.filter(
                user=self.user,
                phrase=new_phrase,
            ).exists()
        )
        self.assertEqual(len(exported_rows), 2)
        self.assertEqual(
            list(exported_rows[0]),
            [
                "phrase_id",
                "module_level",
                "module_name",
                "phrase",
                "phrase_lang",
                "translations",
            ],
        )
        exported_updated = next(
            row for row in exported_rows if row["phrase_id"] == str(updated.pk)
        )
        self.assertEqual(exported_updated["phrase"], "Bonjour!")
        self.assertEqual(exported_updated["module_level"], "4")
        self.assertCountEqual(
            json.loads(exported_updated["translations"]),
            ["Hello", "Salut"],
        )
        exported_new = next(
            row for row in exported_rows if row["phrase_id"] == str(new_phrase.pk)
        )
        self.assertEqual(exported_new["module_name"], "New Module")
        self.assertEqual(exported_new["module_level"], "7")
        self.assertEqual(exported_new["phrase"], "Nouveau")
        self.assertContains(response, "Phrases added: 1")
        self.assertContains(response, "Modules updated: 1")
        self.assertContains(response, "Phrases deleted: 1")
        self.assertContains(response, "alert-success")

    def test_post_updates_module_name_when_capitalization_changes(self):
        self.set_delete_missing(False)
        module = Module.objects.create(name="Food And Care For All", level=1)
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        Translation.objects.create(
            language="English",
            translation="hello",
            phrase=phrase,
        )
        csv_content = (
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{phrase.pk},1,Food And Care for All,bonjour,French,"[""hello""]"\n'
        )

        with TemporaryDirectory() as csv_dir, TemporaryDirectory() as export_dir:
            csv_path = Path(csv_dir) / "phrases.csv"
            csv_path.write_text(csv_content, encoding="utf-8")
            with (
                patch("staff.views.PHRASE_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", export_dir),
            ):
                response = self.client.post(
                    reverse("staff:phrase_import"),
                    follow=True,
                )

        module.refresh_from_db()
        phrase.refresh_from_db()
        self.assertEqual(module.name, "Food And Care for All")
        self.assertEqual(phrase.module_id, module.pk)
        self.assertEqual(Module.objects.count(), 1)
        self.assertContains(response, "Modules updated: 1")
        self.assertContains(response, "Phrase modules edited: 0")

    def test_post_keeps_omitted_phrases_modules_and_related_content_when_unchecked(self):
        self.set_delete_missing(False)
        module = Module.objects.create(name="Basics")
        omitted_module = Module.objects.create(name="Oldmodule")
        included_phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        omitted_phrase = Phrase.objects.create(
            language="French",
            phrase="obsolete",
            module=omitted_module,
        )
        omitted_translation = Translation.objects.create(
            language="English",
            translation="outdated",
            phrase=omitted_phrase,
        )
        omitted_strength = UserPhraseStrength.objects.create(
            user=self.user,
            phrase=omitted_phrase,
        )
        Translation.objects.create(
            language="English",
            translation="hello",
            phrase=included_phrase,
        )
        csv_content = (
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{included_phrase.pk},1,Basics,bonjour,French,"[""hello""]"\n'
        )

        with TemporaryDirectory() as csv_dir, TemporaryDirectory() as export_dir:
            csv_path = Path(csv_dir) / "phrases.csv"
            csv_path.write_text(csv_content, encoding="utf-8")
            with (
                patch("staff.views.PHRASE_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", export_dir),
            ):
                response = self.client.post(
                    reverse("staff:phrase_import"),
                    follow=True,
                )

        self.assertTrue(Phrase.objects.filter(pk=omitted_phrase.pk).exists())
        self.assertTrue(Module.objects.filter(pk=omitted_module.pk).exists())
        self.assertTrue(
            Translation.objects.filter(pk=omitted_translation.pk).exists()
        )
        self.assertTrue(
            UserPhraseStrength.objects.filter(pk=omitted_strength.pk).exists()
        )
        self.assertContains(response, "Phrases deleted: 0")
        self.assertContains(response, "Phrase progress trackers deleted: 0")

    def test_post_updates_translation_language_when_phrase_language_changes(self):
        self.set_delete_missing(False)
        module = Module.objects.create(name="Basics")
        phrase = Phrase.objects.create(
            language="French",
            phrase="bonjour",
            module=module,
        )
        translation = Translation.objects.create(
            language="English",
            translation="hello",
            phrase=phrase,
        )
        csv_content = (
            "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
            f'{phrase.pk},1,Basics,bonjour,English,"[""hello""]"\n'
        )

        with TemporaryDirectory() as csv_dir, TemporaryDirectory() as export_dir:
            csv_path = Path(csv_dir) / "phrases.csv"
            csv_path.write_text(csv_content, encoding="utf-8")
            with (
                patch("staff.views.PHRASE_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", export_dir),
            ):
                response = self.client.post(
                    reverse("staff:phrase_import"),
                    follow=True,
                )

        phrase.refresh_from_db()
        translation.refresh_from_db()
        self.assertEqual(phrase.language, "English")
        self.assertEqual(translation.language, "French")
        self.assertContains(response, "Translation languages edited: 1")

    def test_glossary_displays_success_message_after_redirect(self):
        message_text = "Phrases added: 1\nModules added: 0"
        request = RequestFactory().get(reverse("frendj:glossary"))
        request.user = self.user
        request.session = self.client.session
        request._messages = FallbackStorage(request)
        messages.success(request, message_text)
        html = render_to_string(
            "frendj/glossary.html",
            {"profile": None, "phrase_data": [], "search": ""},
            request=request,
        )

        self.assertIn("Phrases added: 1", html)
        self.assertIn("Modules added: 0", html)
        self.assertIn("alert-success", html)

    def test_post_redirects_with_visible_export_error_message(self):
        self.set_delete_missing(False)
        with TemporaryDirectory() as csv_dir, TemporaryDirectory() as export_dir:
            csv_path = Path(csv_dir) / "phrases.csv"
            csv_path.write_text(
                "phrase_id,module_level,module_name,phrase,phrase_lang,translations\n"
                ',1,Basics,bonjour,French,"[""hello""]"\n',
                encoding="utf-8",
            )
            with (
                patch("staff.views.PHRASE_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", export_dir),
                patch("staff.views.os.replace", side_effect=OSError("disk full")),
            ):
                response = self.client.post(
                    reverse("staff:phrase_import"),
                    follow=True,
                )
            remaining_temp_files = list(Path(export_dir).glob(".database_export_*.tmp"))

        self.assertEqual(
            response.redirect_chain,
            [(reverse("frendj:glossary"), 302)],
        )
        self.assertContains(response, "database update committed")
        self.assertContains(response, "phrase CSV export failed")
        self.assertEqual(remaining_temp_files, [])


class DistractorCsvImportViewTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="password",
        )
        Profile.objects.create(user=user, name="Admin")
        self.client.force_login(user)

    def set_delete_missing(self, delete_missing):
        session = self.client.session
        session["distractor_csv_delete_missing"] = delete_missing
        session.save()

    def test_get_redirects_to_test_when_delete_choice_is_missing(self):
        response = self.client.get(reverse("staff:distractor_import"))

        self.assertRedirects(
            response,
            reverse("staff:distractor_csv_test"),
            fetch_redirect_response=False,
        )
        messages_text = " ".join(
            str(message) for message in get_messages(response.wsgi_request)
        )
        self.assertIn("Run the distractor CSV test", messages_text)

    def test_post_does_not_update_when_delete_choice_is_missing(self):
        distractor = Distractor.objects.create(
            language="English",
            core_vocab=False,
            word="original",
        )

        response = self.client.post(reverse("staff:distractor_import"))

        distractor.refresh_from_db()
        self.assertEqual(distractor.word, "original")
        self.assertRedirects(
            response,
            reverse("staff:distractor_csv_test"),
            fetch_redirect_response=False,
        )

    def test_validation_error_shows_notice_before_redirecting_to_test(self):
        self.set_delete_missing(True)
        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "id,language,core_vocab,distractor\n,German,FALSE,bonjour\n",
                encoding="utf-8",
            )
            with (
                patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)),
                patch.object(Distractor.objects, "all", return_value=[]),
            ):
                response = self.client.get(reverse("staff:distractor_import"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "staff/distractor_error_redirect.html")
        self.assertContains(response, "One or more errors were encountered")
        self.assertContains(
            response,
            f'content="5;url={reverse("staff:distractor_csv_test")}"',
        )

    def test_get_summarizes_added_edited_and_deleted_distractors(self):
        self.set_delete_missing(True)
        edited = Distractor.objects.create(
            language="English",
            core_vocab=False,
            word="original",
        )
        deleted = Distractor.objects.create(
            language="French",
            core_vocab=False,
            word="obsolete",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                f"{edited.id},French,TRUE,revised\n"
                ",English,FALSE,nouveau\n",
                encoding="utf-8",
            )
            with patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)):
                response = self.client.get(reverse("staff:distractor_import"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "staff/distractor_import.html")
        self.assertEqual(response.context["stored_distractor_count"], 2)
        self.assertEqual(response.context["new"], 1)
        self.assertEqual(response.context["added_distractors"], [("nouveau", "English")])
        self.assertEqual(response.context["distractor_edit_count"], 1)
        self.assertEqual(response.context["total_edits"], 3)
        self.assertEqual(response.context["to_be_deleted"], 1)
        self.assertEqual(response.context["distractors_to_be_deleted"], [deleted])
        self.assertContains(response, "The following 1 distractors will be edited")
        self.assertContains(response, "Total changes that will be made: 3")

    def test_get_preview_does_not_list_missing_distractors_when_delete_is_unchecked(self):
        self.set_delete_missing(False)
        Distractor.objects.create(
            language="French",
            core_vocab=False,
            word="obsolete",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                ",English,FALSE,nouveau\n",
                encoding="utf-8",
            )
            with patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)):
                response = self.client.get(reverse("staff:distractor_import"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["to_be_deleted"], 0)
        self.assertEqual(response.context["distractors_to_be_deleted"], [])

    def test_get_shows_redirect_notice_for_empty_or_invalid_csv(self):
        self.set_delete_missing(False)
        for csv_content in ("", "distractor_id,language,core_vocab,word\n,French,FALSE,bonjour!\n"):
            with self.subTest(csv_content=csv_content), TemporaryDirectory() as temp_dir:
                csv_path = Path(temp_dir) / "distractors.csv"
                csv_path.write_text(csv_content, encoding="utf-8")
                with patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)):
                    response = self.client.get(reverse("staff:distractor_import"))

                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(
                    response,
                    "staff/distractor_error_redirect.html",
                )
                self.assertContains(response, "One or more errors were encountered")

    def test_post_rolls_back_updates_when_a_later_mutation_fails(self):
        self.set_delete_missing(True)
        distractor = Distractor.objects.create(
            language="English",
            core_vocab=False,
            word="original",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                f"{distractor.id},English,FALSE,changed\n"
                ",English,FALSE,bonjour\n",
                encoding="utf-8",
            )

            with (
                patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)),
                patch.object(
                    Distractor.objects,
                    "create",
                    side_effect=RuntimeError("CSV mutation failed"),
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "CSV mutation failed"):
                    self.client.post(reverse("staff:distractor_import"))

        distractor.refresh_from_db()
        self.assertEqual(distractor.word, "original")

    def test_post_reports_committed_database_when_export_fails(self):
        self.set_delete_missing(False)
        distractor = Distractor.objects.create(
            language="English",
            core_vocab=False,
            word="original",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                f"{distractor.id},English,TRUE,changed\n",
                encoding="utf-8",
            )

            with (
                patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", temp_dir),
                patch(
                    "staff.views.os.replace",
                    side_effect=OSError("disk full"),
                ),
            ):
                response = self.client.post(reverse("staff:distractor_import"))

            remaining_temp_files = list(Path(temp_dir).glob(".distractor_export_*.tmp"))

        distractor.refresh_from_db()
        self.assertEqual(distractor.word, "changed")
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse("frendj:glossary"),
            fetch_redirect_response=False,
        )
        message_text = " ".join(
            str(message) for message in get_messages(response.wsgi_request)
        )
        self.assertIn("database update committed", message_text)
        self.assertIn("export failed", message_text)
        self.assertEqual(remaining_temp_files, [])

    def test_post_creates_updates_and_deletes_distractors(self):
        self.set_delete_missing(True)
        updated = Distractor.objects.create(
            language="English",
            core_vocab=False,
            word="original",
        )
        deleted = Distractor.objects.create(
            language="French",
            core_vocab=False,
            word="obsolete",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                f"{updated.id},English,TRUE,changed\n"
                ",French,FALSE,nouveau\n",
                encoding="utf-8",
            )

            with (
                patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", temp_dir),
            ):
                response = self.client.post(reverse("staff:distractor_import"))

        updated.refresh_from_db()
        self.assertEqual(updated.word, "changed")
        self.assertTrue(updated.core_vocab)
        self.assertFalse(Distractor.objects.filter(id=deleted.id).exists())
        self.assertTrue(
            Distractor.objects.filter(
                language="French",
                word="nouveau",
                core_vocab=False,
            ).exists()
            ,
            list(Distractor.objects.values("id", "language", "word", "core_vocab")),
        )
        self.assertEqual(response.status_code, 302)

    def test_post_keeps_missing_distractors_when_delete_is_unchecked(self):
        self.set_delete_missing(False)
        missing = Distractor.objects.create(
            language="French",
            core_vocab=False,
            word="obsolete",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                ",English,FALSE,nouveau\n",
                encoding="utf-8",
            )

            with (
                patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", temp_dir),
            ):
                response = self.client.post(reverse("staff:distractor_import"))

        self.assertTrue(Distractor.objects.filter(pk=missing.pk).exists())
        self.assertTrue(
            Distractor.objects.filter(
                language="English",
                word="nouveau",
                core_vocab=False,
            ).exists()
        )
        self.assertEqual(response.status_code, 302)

    def test_post_rejects_duplicate_final_distractor_keys(self):
        self.set_delete_missing(False)
        first = Distractor.objects.create(
            language="English",
            core_vocab=False,
            word="first",
        )
        second = Distractor.objects.create(
            language="French",
            core_vocab=False,
            word="second",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                f"{first.id},English,FALSE,duplicate\n"
                f"{second.id},English,FALSE,duplicate\n",
                encoding="utf-8",
            )

            with patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)):
                response = self.client.post(reverse("staff:distractor_import"))

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.word, "first")
        self.assertEqual(second.word, "second")
        self.assertTemplateUsed(
            response,
            "staff/distractor_error_redirect.html",
        )

    def test_post_allows_new_row_replacing_an_absent_database_key(self):
        self.set_delete_missing(True)
        replaced = Distractor.objects.create(
            language="French",
            core_vocab=False,
            word="bonjour",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                ",French,FALSE,bonjour\n",
                encoding="utf-8",
            )

            with (
                patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)),
                patch("staff.views.settings.BASE_DIR", temp_dir),
            ):
                response = self.client.post(reverse("staff:distractor_import"))

        self.assertFalse(Distractor.objects.filter(id=replaced.id).exists())
        self.assertTrue(
            Distractor.objects.filter(
                language="French",
                word="bonjour",
                core_vocab=False,
            ).exists()
        )
        self.assertEqual(response.status_code, 302)

    def test_post_reports_key_conflict_when_delete_is_unchecked(self):
        self.set_delete_missing(False)
        existing = Distractor.objects.create(
            language="French",
            core_vocab=False,
            word="bonjour",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                ",French,FALSE,bonjour\n",
                encoding="utf-8",
            )

            with patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)):
                response = self.client.post(reverse("staff:distractor_import"))

        existing.refresh_from_db()
        self.assertEqual(existing.word, "bonjour")
        self.assertEqual(
            Distractor.objects.filter(
                language="French",
                word="bonjour",
                core_vocab=False,
            ).count(),
            1,
        )
        self.assertRedirects(
            response,
            reverse("staff:distractor_csv_test"),
            fetch_redirect_response=False,
        )
        messages_text = " ".join(
            str(message) for message in get_messages(response.wsgi_request)
        )
        self.assertIn("database data conflicts", messages_text)

    def test_post_redirects_to_test_when_database_integrity_conflicts(self):
        self.set_delete_missing(False)
        distractor = Distractor.objects.create(
            language="English",
            core_vocab=False,
            word="original",
        )

        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "distractors.csv"
            csv_path.write_text(
                "distractor_id,language,core_vocab,word\n"
                f"{distractor.id},English,FALSE,changed\n",
                encoding="utf-8",
            )

            with (
                patch("staff.views.DISTRACTOR_CSV_PATH", str(csv_path)),
                patch.object(
                    Distractor,
                    "save",
                    side_effect=IntegrityError("unique conflict"),
                ),
            ):
                response = self.client.post(reverse("staff:distractor_import"))

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse("staff:distractor_csv_test"),
            fetch_redirect_response=False,
        )