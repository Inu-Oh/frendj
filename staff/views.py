import os
from collections import defaultdict
from csv import reader, DictWriter, Error as CSV_Error
from json import loads, dumps
from pathlib import Path
from re import compile, UNICODE
from tempfile import NamedTemporaryFile

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.functional import cached_property
from django.urls import reverse, reverse_lazy
from django.views.generic import UpdateView, CreateView, TemplateView

from frendj.models import Module, Phrase, Translation, Distractor, UserPhraseStrength
from frendj.views import get_profile
from accounts.models import Profile

from .forms import (
    DistractorForm,
    ModuleForm,
    CreatePhraseForm,
    CreateTranslationForm,
    UpdatePhraseForm,
    UpdateTranslationForm,
    CsvSubmitForm,
    PhraseTestForm,
    DistractorTestForm,
)

PHRASE_CSV_PATH = 'import_data.csv'
PHRASE_CSV_FIELDS = (
    "phrase_id",
    "module_level",
    "module_name",
    "phrase",
    "phrase_lang",
    "translations",
)
PHRASE_DELETE_MISSING_SESSION_KEY = 'phrase_csv_delete_missing'
DISTRACTOR_CSV_PATH = 'import_distractors.csv'
DISTRACTOR_DELETE_MISSING_SESSION_KEY = 'distractor_csv_delete_missing'
ALLOWED_DISTRACTOR = compile(r"(?=.*[^\W\d_])(?:[^\W\d_]|['-])+")
ALLOWED_PHRASE = compile(r"(?=.*[^\W\d_])(?:[^\W\d_]|[\d]|[^\w\d_])+", UNICODE)


# Mixin used to redirect non-staff users from staff pages to user home page
class StaffRequiredMixin:
    """Redirects non-staff users to the home page."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_staff:
            return redirect('frendj:home')
        return super().dispatch(request, *args, **kwargs)


# Main staff page with links to all admin forms
class StaffMenuView(LoginRequiredMixin, StaffRequiredMixin, TemplateView):
    """Admin staff menu to navigate adding and editing content."""

    template_name = 'staff/manage_content.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            'profile': get_object_or_404(Profile, user=self.request.user),
            'modules': Module.objects.annotate(
                phrase_count=Count('phrases_in_module')
            ).order_by('level', 'name'),
            'phrases': Phrase.objects.all().order_by('phrase'),
            'translations': Translation.objects.all().order_by('translation'),
            'distractors': Distractor.objects.all().order_by('word'),
        })    
        return context


# Four views for adding new content
class CreateModuleView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, CreateView):
    """Admin page. Adds new modules to the database."""

    model = Module
    form_class = ModuleForm
    permission_required = 'frendj.add_module'
    template_name = 'staff/add_module.html'

    def get_success_url(self):
        return reverse('staff:add_phrase', kwargs={'pk': self.object.pk})
    

class CreatePhraseView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, CreateView):
    """Admin page. Adds new phrases to the database."""

    model = Phrase
    form_class = CreatePhraseForm
    permission_required = 'frendj.add_phrase'
    template_name = 'staff/add_phrase.html'

    @cached_property
    def module(self):
        return get_object_or_404(Module, pk=self.kwargs['pk'])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            'module': self.module,
            'phrases': Phrase.objects.filter(module=self.module)
        })
        return context
    
    def form_valid(self, form):
        form.instance.module = self.module
        with transaction.atomic():
            response = super().form_valid(form)
            User = get_user_model()
            UserPhraseStrength.objects.bulk_create([
                UserPhraseStrength(
                    phrase=self.object,
                    user=user,
                    learned=False,
                    strength=0,
                    views=0,
                    scores=[]
                ) for user in User.objects.all()
            ])
        return response
            
    def get_success_url(self):
        return reverse('staff:add_phrase', kwargs={'pk': self.module.pk})


class CreateTranslationView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, CreateView):
    """Admin page. Adds new phrase translations to the database."""

    model = Translation
    form_class = CreateTranslationForm
    permission_required = 'frendj.add_translation'
    template_name = 'staff/add_translation.html'

    def get_phrase(self):
        return get_object_or_404(Phrase, pk=self.kwargs['pk'])

    def get_translation_language(self, phrase):
        return "French" if phrase.language == "English" else "English"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        phrase = self.get_phrase()
        context.update({
            'module': phrase.module,
            'current_phrase': phrase,
            'phrase_set': phrase.module.phrases_in_module,
            'translations': Translation.objects.filter(phrase=phrase),
            'translation_language': self.get_translation_language(phrase),
        })
        return context

    def form_valid(self, form):
        phrase = self.get_phrase()
        form.instance.phrase = phrase
        form.instance.language = self.get_translation_language(phrase)
        return super().form_valid(form)
    
    def get_success_url(self):
        return reverse('staff:add_translation', kwargs={'pk': self.kwargs['pk']})


class CreateDistractorView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, CreateView):
    """Admin page. Adds new distractor to the database."""

    model = Distractor
    form_class = DistractorForm
    permission_required = 'frendj.add_distractor'
    template_name = 'staff/edit_distractor.html'
    success_url = reverse_lazy('staff:manage_content')


# Four views for editing content
class UpdateModuleView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, UpdateView):
    """Admin page. Edits modules in the database."""

    model = Module
    form_class = ModuleForm
    permission_required = 'frendj.change_module'
    template_name = 'staff/edit_module.html'
    success_url = reverse_lazy('staff:manage_content')


class UpdatePhraseView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, UpdateView):
    """Admin page. Edits phrases in the database."""

    model = Phrase
    form_class = UpdatePhraseForm
    permission_required = 'frendj.change_phrase'
    template_name = 'staff/edit_phrase.html'
    success_url = reverse_lazy('staff:manage_content')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            'phrase': self.object,
            'module': self.object.module
        })
        return context


class UpdateTranslationView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, UpdateView):
    """Admin page. Edits phrase translations in the database."""

    model = Translation
    form_class = UpdateTranslationForm
    permission_required = 'frendj.change_translation'
    template_name = 'staff/edit_translation.html'
    success_url = reverse_lazy('staff:manage_content')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            'module': self.object.phrase.module,
            'phrase': self.object.phrase,
            'translation': self.object,
            'translation_language': self.object.language,
        })
        return context

    def form_valid(self, form):
        language = "French" if form.cleaned_data['phrase'].language == "English" else "English"
        form.instance.language = language
        return super().form_valid(form)


class UpdateDistractorView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, UpdateView):
    """Admin page. Edits distractors in the database."""
    model = Distractor
    form_class = DistractorForm
    permission_required = 'frendj.change_distractor'
    template_name = 'staff/edit_distractor.html'
    success_url = reverse_lazy('staff:manage_content')
    

# Two views for mass database updates from CSV to SQL
class PhraseCsvTestView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, TemplateView):
    """
    Admin page. Tests whether import_data.csv is correctly populated to mass edit data.
    Otherwise it provides feedback on errors that need correction.
    """

    permission_required = [
        'frendj.add_module',
        'frendj.add_phrase',
        'frendj.add_translation',
        'frendj.change_module',
        'frendj.change_phrase',
        'frendj.change_translation',
    ]
    form_class = PhraseTestForm
    template_name = 'staff/phrase_csv_test.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['profile'] = get_profile(self.request)
        context.setdefault('test_form', self.form_class())
        return context

    def post(self, request):
        request.session.pop(PHRASE_DELETE_MISSING_SESSION_KEY, None)
        test_form = self.form_class(request.POST, request.FILES)

        if not test_form.is_valid():
            context = self.get_context_data(test_form=test_form)
            return render(request, self.template_name, context)

        # Try to create from CSV file a list of dictionaries to verify data
        data_list = []
        csv_errors = []
        try:
            with open(PHRASE_CSV_PATH, newline="", encoding="utf-8-sig") as csvfile:
                data_reader = reader(csvfile)
                header = next(data_reader, None)
                if header != list(PHRASE_CSV_FIELDS):
                    csv_errors.append(
                        "The CSV header must be "
                        f"{','.join(PHRASE_CSV_FIELDS)}."
                    )
                else:
                    for row_num, row in enumerate(data_reader, start=2):
                        try:
                            if len(row) != len(PHRASE_CSV_FIELDS):
                                raise ValueError(
                                    f"Expected {len(PHRASE_CSV_FIELDS)} columns."
                                )
                            data_list.append({
                                'phrase_id': row[0] if row[0].strip() else None,
                                'module_level': row[1].strip(),
                                'module_name': row[2],
                                'phrase': row[3],
                                'phrase_lang': row[4],
                                'translations': loads(row[5]),
                            })
        # If an error occurs fromat an appropriate error message
                        except (ValueError, IndexError) as e:
                            csv_errors.append(
                                f"There was an error reading row {row_num} of the CSV. "
                                f"{e}. Correct the CSV before proceeding."
                            )
        except FileNotFoundError:
            csv_errors.append(f"The file {PHRASE_CSV_PATH} was not found.")
        except (OSError, CSV_Error) as e:
            csv_errors.append(
                f"There was an error reading {PHRASE_CSV_PATH}: {e}. Correct the CSV before proceeding."
            )

        # With critical error reading CSV redirect to show error message
        if csv_errors:
            context = {
                'profile': get_profile(request),
                'test_form': test_form,
                'error_sections': [
                    {'title': "CSV file", 'messages': csv_errors}
                ]
            }
            return render(request, self.template_name, context)

        # Check that phrase ID is entered correctly for updates - Set up base data to verify
        phrases = Phrase.objects.all()
        phrase_keys = {
            (p.phrase.strip().lower(), p.language.strip().lower())  for p in phrases
        }
        # Track lists of errors by type
        id_not_int_rows = []
        id_mismatch_rows = []
        module_name_blank_rows = []
        module_name_too_long_rows = []
        module_name_not_allowed_rows = []
        module_level_invalid_rows = []
        module_level_conflict_rows = []
        module_name_case_conflict_rows = []
        phrase_blank_rows = []
        phrase_too_long_rows = []
        phrase_not_allowed_rows = []
        phrase_duplicates = []
        language_error_rows = []
        translations_not_list_rows = []
        translations_not_allowed_rows = []
        translations_blank_rows = []
        translations_too_long_rows = []
        translations_duplicate_rows = []

        # Loop through CSV data to check each error type starting vith ID column
        module_levels_by_name = {}
        module_names_by_key = {}
        row = 1
        for item in data_list:
            row += 1
            raw_id = item['phrase_id']
            if raw_id is not None:
                try:
                    phrase_id = int(raw_id)
                except ValueError:
                    id_not_int_rows.append(f"{row} : {raw_id}")
                else:
                    if not phrases.filter(pk=phrase_id).exists():
                        id_mismatch_rows.append(f"ID {phrase_id} at row {row}")
            # Verify that module name is present for each phrase and not longer than 24 chars
            module_name = item['module_name']
            if not module_name:
                module_name_blank_rows.append(str(row))
            elif len(module_name) > 24:
                module_name_too_long_rows.append(f'"{module_name}" at row {row}')
            elif not ALLOWED_PHRASE.fullmatch(module_name):
                module_name_not_allowed_rows.append(f'"{module_name}" at row {row}')
            try:
                module_level = int(item['module_level'])
            except (TypeError, ValueError):
                module_level_invalid_rows.append(str(row))
            else:
                module_key = module_name.casefold()
                previous_name = module_names_by_key.get(module_key)
                if previous_name is not None and previous_name != module_name:
                    module_name_case_conflict_rows.append(str(row))
                module_names_by_key[module_key] = module_name
                if not 1 <= module_level <= 10:
                    module_level_invalid_rows.append(str(row))
                else:
                    previous_level = module_levels_by_name.get(module_key)
                    if previous_level is not None and previous_level != module_level:
                        module_level_conflict_rows.append(str(row))
                    module_levels_by_name[module_key] = module_level
            # Check that phrases are present and only contain alphabetic characters and punctuation
            phrase = item["phrase"]
            if not phrase:
                phrase_blank_rows.append(str(row))
            elif len(phrase) > 248:
                phrase_too_long_rows.append(f'"{phrase}" at row {row}')
            elif not ALLOWED_PHRASE.fullmatch(phrase):
                phrase_not_allowed_rows.append(f'"{phrase}" at row {row}')
            # Check that new phrase is unique in its language list
            if not raw_id:
                key = (
                    item['phrase'].strip().lower(),
                    item['phrase_lang'].strip().lower(),
                )
                if key in phrase_keys:
                    phrase_duplicates.append({'phrase': phrase, 'row': row})
                phrase_keys.add(key)
            # Verify that phrase language is either English or French
            if item['phrase_lang'] not in {"English", "French"}:
                language_error_rows.append(str(row))
            # Verify that translations are present and only include alphabetic chars and punctuation
            translations = item["translations"]
            duplicate_check = set()
            if type(translations) is not list:
                translations_not_list_rows.append(str(row))
            else:
                for translation in translations:
                    if not isinstance(translation, str):
                        translations_not_allowed_rows.append(
                            f'"{translation}" at row {row}'
                        )
                        continue
                    if not translation:
                        translations_blank_rows.append(str(row))
                        continue
                    if translation in duplicate_check:
                        translations_duplicate_rows.append(f'"{translation}" at row {row}')
                        continue
                    elif not ALLOWED_PHRASE.fullmatch(translation):
                        translations_not_allowed_rows.append(
                            f'"{translation}" at row {row}'
                        )
                        continue
                    elif len(translation) > 248:
                        translations_too_long_rows.append(f'"{translation}" at row {row}')
                        continue
                    duplicate_check.add(translation)

        # Track messages by category
        id_errors = []
        module_errors = []
        module_level_errors = []
        phrase_errors = []
        translations_errors = []
        error_sections = []

        # Format message if IDs are not entered correctly
        if id_not_int_rows:
            id_errors.append(
                "These rows contain phrase IDs that are not intagers: "
                + ", ".join(id_not_int_rows)
            )
        if id_mismatch_rows:
            id_errors.append(
                "Phrase IDs at the following rows don't exist in the database. Delete"
                " if it's a new phrase or correct if its already in the database: "
                + ", ".join(id_mismatch_rows)
            )
        if id_errors:
            id_errors.append("Correct all phrase IDs before running the test again.")
            error_sections.append({
                'title': "Phrase ID column",
                'messages': id_errors,
            })

        # Format message if module names or levels are not entered correctly
        if module_name_blank_rows:
            module_errors.append(
                "The following rows have blank values for module name: "
                + ", ".join(module_name_blank_rows)
            )
        if module_name_too_long_rows:
            module_errors.append(
                "The following rows have module names that are longer than the 24 character limit: "
                + ", ".join(module_name_too_long_rows)
            )
        if module_name_not_allowed_rows:
            module_errors.append(
                "Some rows have module names with characters that are not allowed."
                "Remove any chars other than alphanumeric and punctuation from the following: "
                + ", ".join(module_name_not_allowed_rows)
            )
        if module_name_case_conflict_rows:
            module_errors.append(
                "Rows for the same module must use identical capitalization. "
                "Conflicting rows: "
                + ", ".join(module_name_case_conflict_rows)
            )
        if module_errors:
            module_errors.append("Correct all module name errors before running the test again.")
            error_sections.append({
                'title': "Module name column",
                'messages': module_errors,
            })
        if module_level_invalid_rows:
            module_level_errors.append(
                "The following rows must contain a level from 1 through 10: "
                + ", ".join(module_level_invalid_rows)
            )
        if module_level_conflict_rows:
            module_level_errors.append(
                "Rows for the same module must use the same level. Conflicting rows: "
                + ", ".join(module_level_conflict_rows)
            )
        if module_level_errors:
            module_level_errors.append(
                "Correct all module level errors before running the test again."
            )
            error_sections.append({
                'title': "Module level column",
                'messages': module_level_errors,
            })
        
        # Fromat message if phrases are not present, only contain alphabetic chars, or are duplicates
        if phrase_blank_rows:
            phrase_errors.append(
                "The following rows are missing phrases: "
                + ", ".join(phrase_blank_rows)
            )
        if phrase_too_long_rows:
            phrase_errors.append(
                "The following phrases are longer than 248 charsacters and need to be shortened:"
                + ", ".join(phrase_too_long_rows)
            )
        if phrase_not_allowed_rows:
            phrase_errors.append(
                "The following rows have phrases with non-alphabetic / non-punctuation characters: "
                + ", ".join(phrase_not_allowed_rows)
            )
        if phrase_errors:
            phrase_errors.append("Correct all phrases before running the test again.")
            error_sections.append({
                'title': "Phrase column",
                'messages': phrase_errors,
            })
        
        # Format message if duplicate phrases are entered
        if phrase_duplicates:
            duplicate_messages = [
                "The following rows list phrases that are duplicates: "
                + ", ".join(f'"{d["phrase"]}" at row {d["row"]}' for d in phrase_duplicates),
                "Make sure there are no duplicates before testing again.",
            ]
            error_sections.append({
                'title': "Duplicate phrases",
                'messages': duplicate_messages,
            })

        # Format message if phrase language is other than Franch or English
        if language_error_rows:
            error_sections.append({
                'title': "Phrase language column",
                'messages': [
                    (
                        "Invalid language was entered in some rows. "
                        "Use either French or English, capitalized, to indicate the phrase language. "
                        "Correct this in the CSV before proceeding. Affected rows include: "
                        + ", ".join(language_error_rows) + "."
                    ),
                ],
            })

        # Format message if translations are blank, not well formatted, or include character that are not allowed
        if translations_not_list_rows:
            translations_errors.append(
                "Translations in the following rows are not formatted correctly: "
                + ", ".join(translations_not_list_rows)
                + ". Enter all translations in double quotation marks in square brackets. "
                "Example: [\"Translation one\", \"Two and\", \"Three\"]."
            )
        if translations_not_allowed_rows:
            translations_errors.append(
                "Translations in the following rows include non-alphabetic characters: "
                + ", ".join(translations_not_allowed_rows)
            )
        if translations_too_long_rows:
            translations_errors.append(
                "The following translations are longer than 248 characters and need to be shortened: "
                + ", ".join(translations_too_long_rows)
            )
        if translations_blank_rows:
            translations_errors.append(
                "The following rows missing translations: "
                + ", ".join(translations_blank_rows)
            )
        if translations_duplicate_rows:
            translations_errors.append(
                "The following rows have duplicate equivalent translations: "
                + ", ".join(translations_duplicate_rows)
            )
        if translations_errors:
            error_sections.append({
                'title': "Translation column",
                'messages': translations_errors,
            })

        # If there are any error messages redirect back to same page to give feedback
        if error_sections:
            context = {
                'profile': get_profile(request),
                'test_form': test_form,
                'error_sections': error_sections,
            }
            return render(request, self.template_name, context)

        # If check finds no errors redirect to update DB page with delete_missing key/value in session
        request.session[PHRASE_DELETE_MISSING_SESSION_KEY] = (
            test_form.cleaned_data['delete_missing']
        )
        return redirect(reverse_lazy('staff:phrase_import'))

class PhraseCsvImportView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, TemplateView):
    """
    Admin page. GET shows summary of changes that will be made to the database based on
    import_data.csv. If the CSV is free of errors, POST updates the SQL database.
    """

    permission_required = [
        'frendj.add_module',
        'frendj.add_phrase',
        'frendj.add_translation',
        'frendj.change_module',
        'frendj.change_phrase',
        'frendj.change_translation',
    ]
    form_class = CsvSubmitForm
    template_name = 'staff/phrase_import.html'

    @staticmethod
    def get_translation_language(phrase_language):
        return "English" if phrase_language == "French" else "French"

    # Try to create from CSV file a list of dictionaries to verify SQL data
    def try_to_read_csv(self, file_path):
        data_list = []
        error = False
        try:
            with open(file_path, newline="", encoding="utf-8-sig") as csvfile:
                data_reader = reader(csvfile)
                header = next(data_reader, None)
                if header != list(PHRASE_CSV_FIELDS):
                    return [], True
                for _, row in enumerate(data_reader, start=2):
                    try:
                        if len(row) != len(PHRASE_CSV_FIELDS):
                            raise ValueError(
                                f"Expected {len(PHRASE_CSV_FIELDS)} columns."
                            )
                        data_list.append({
                            'phrase_id': int(row[0].strip()) if row[0].strip() else None,
                            'module_level': row[1].strip(),
                            'module_name': row[2].strip(),
                            'phrase': row[3].strip(),
                            'phrase_lang': row[4].strip().title(),
                            'translations': loads(row[5]),
                        })
        # If an error occurs, redirect back to DistractorCsvTestView.
                    except (ValueError, IndexError):
                        error = True
                        break
        except (OSError, CSV_Error):
            error = True
        return data_list, error

    # Loop through CSV data to check each error type starting with ID column checks
    def check_csv_for_errors(self, data_list, phrases, error):
        phrase_by_id = {p.pk: p for p in phrases}
        final_keys = set()
        seen_ids = set()
        module_levels_by_name = {}
        module_names_by_key = {}
        row = 1
        for item in data_list:
            row += 1
            raw_id = item['phrase_id']
            if raw_id is not None:
                if raw_id in seen_ids or raw_id not in phrase_by_id:
                    error = True
                    break
                seen_ids.add(raw_id)
            # Verify that module name is present and not longer than 24 chars
            mod_name = item['module_name']
            if (
                not mod_name 
                or len(mod_name) > 24 
                or not ALLOWED_PHRASE.fullmatch(mod_name)
            ):
                error = True
                break
            try:
                module_level = int(item['module_level'])
            except (TypeError, ValueError):
                error = True
                break
            if not 1 <= module_level <= 10:
                error = True
                break
            module_key = mod_name.casefold()
            previous_name = module_names_by_key.get(module_key)
            if previous_name is not None and previous_name != mod_name:
                error = True
                break
            module_names_by_key[module_key] = mod_name
            previous_level = module_levels_by_name.get(module_key)
            if previous_level is not None and previous_level != module_level:
                error = True
                break
            module_levels_by_name[module_key] = module_level
            # Check that phrases ware entered, are unique and only contain 248 alphabetic characters
            p = item['phrase']
            phrase_language = item['phrase_lang']
            key = (p.strip().lower(), phrase_language.strip().lower())
            if (
                not p 
                or len(p) > 248 
                or not ALLOWED_PHRASE.fullmatch(p) 
                or key in final_keys
            ):
                error = True
                break
            final_keys.add(key)
            # Verify either English or French for language options
            if phrase_language.strip().title() not in {"French", "English"}:
                error = True
                break
            # Verify that all row have well formatted translations that include only alphabetic characters
            translations = item["translations"]
            duplicate_check = set()
            if not isinstance(translations, list) or not translations:
                error = True
                break
            for translation in translations:
                if (
                    not isinstance(translation, str)
                    or not translation
                    or len(translation) > 248
                    or not ALLOWED_PHRASE.fullmatch(translation)
                    or translation in duplicate_check
                ):
                    error = True
                    break
                duplicate_check.add(translation)

        return error

    # Compare CSV data with database content and get stats
    def build_import_preview(self, data_list, phrases, delete_missing):
        csv_phrase_ids = {
            item['phrase_id']
            for item in data_list
            if item['phrase_id'] is not None
        }
        translations = list(Translation.objects.filter(phrase_id__in=csv_phrase_ids))
        translations_by_phrase_id = defaultdict(list)
        for translation in translations:
            translations_by_phrase_id[translation.phrase_id].append(translation)
        phrase_by_id = {p.pk: p for p in phrases}
        phrase_changes = []
        phrases_edited = 0
        new = []
        stored_modules = {
            module.name.casefold(): module for module in Module.objects.all()
        }
        module_level_changes = []
        module_name_changes = []
        modules_edited = set()
        csv_module_names = {
            item['module_name'].casefold() for item in data_list
        }
        modules_to_be_added_by_name = {}
        for item in data_list:
            module_key = item['module_name'].casefold()
            if module_key not in stored_modules:
                module_level = int(item['module_level'])
                modules_to_be_added_by_name.setdefault(
                    module_key,
                    (
                        item['module_name'],
                        dict(Module.LEVEL_CHOICES)[module_level],
                        module_level,
                    ),
                )
            module = stored_modules.get(module_key)
            module_level = int(item['module_level'])
            if module and module.pk not in modules_edited:
                if module.name != item['module_name']:
                    module_name_changes.append(
                        f"{module.name} -> {item['module_name']}"
                    )
                if module.level != module_level:
                    module_level_changes.append(
                        f"{module.name}: {module.get_level_display()} -> "
                        f"{dict(Module.LEVEL_CHOICES)[module_level]}"
                    )
                if (
                    module.name != item['module_name']
                    or module.level != module_level
                ):
                    modules_edited.add(module.pk)
        modules_to_be_added = [
            (name, level_label)
            for name, level_label, _ in sorted(
                modules_to_be_added_by_name.values(),
                key=lambda module: (module[2], module[0].casefold()),
            )
        ]
        # Count all the items in the data list
        for item in data_list:
            # Count new items as those without a phrase ID
            if item['phrase_id'] is None:
                new.append((item["phrase"], item['phrase_lang']))
            # Track all changes to be made to phrases in the CSV
            else:
                phrase_to_be_edited = False
                phrase = phrase_by_id[item['phrase_id']]
                if phrase.language != item['phrase_lang']:
                    phrase_changes.append(f"{phrase} (change language): {phrase.language} -> {item['phrase_lang']}")
                    phrase_to_be_edited = True
                if phrase.phrase != item["phrase"]:
                    phrase_changes.append(f"{phrase} (change phrase) -> {item['phrase']}")
                    phrase_to_be_edited = True
                current_module_name = phrase.module.name if phrase.module else ""
                if current_module_name.casefold() != item['module_name'].casefold():
                    phrase_changes.append(f"{phrase} (change module): {current_module_name} -> {item['module_name']}")
                    phrase_to_be_edited = True
                # Create sets to compare changes to each phrase's translations
                old_translations = set()
                new_translations = set(item['translations'])
                phrase_translations = translations_by_phrase_id.get(phrase.pk, [])
                for translation in phrase_translations:
                    old_translations.add(translation.translation)
                if old_translations != new_translations:
                    phrase_changes.append(
                        f"{phrase.phrase} (change translations): "
                        f"{', '.join(sorted(old_translations))} -> "
                        f"{', '.join(sorted(new_translations))}"
                    )
                    phrase_to_be_edited = True
                translation_language = self.get_translation_language(item['phrase_lang'])
                if any(
                    translation.language != translation_language
                    for translation in phrase_translations
                ):
                    phrase_changes.append(
                        f"{phrase.phrase} (change translation languages) -> "
                        f"{translation_language}"
                    )
                    phrase_to_be_edited = True
                if phrase_to_be_edited:
                    phrases_edited += 1

        # Count and track the phrases and modules that will be deleted from the database
        if delete_missing:
            phrases_to_be_deleted = [p for p in phrases if p.pk not in csv_phrase_ids]
            stored_module_names = list(
                Module.objects.values_list('name', flat=True)
            )
            modules_to_be_deleted = [
                name for name in stored_module_names
                if name.casefold() not in csv_module_names
            ]
        else:
            modules_to_be_deleted = phrases_to_be_deleted = []

        return {
            'delete_missing': delete_missing,
            'stored_phrase_count': len(phrases),
            'new_phrase_count': len(new),
            'added_phrases': new,
            'total_changes_to_phrases': len(phrase_changes),
            'phrases_edited': phrases_edited,
            'phrase_changes': phrase_changes,
            'deleted_phrase_count': len(phrases_to_be_deleted),
            'phrases_to_be_deleted': phrases_to_be_deleted,
            'deleted_modules_count': len(modules_to_be_deleted),
            'modules_to_be_deleted': modules_to_be_deleted,
            'modules_to_be_added': modules_to_be_added,
            'modules_added_count': len(modules_to_be_added),
            'module_name_changes': module_name_changes,
            'module_level_changes': module_level_changes,
            'modules_edited': len(modules_edited),
        }

    def get(self, request):
        delete_missing = request.session.get(PHRASE_DELETE_MISSING_SESSION_KEY)
        if delete_missing is None:
            messages.error(
                request,
                "Run the phrase CSV test before proceeding with the update.",
            )
            return redirect(reverse_lazy('staff:phrase_csv_test'))

        # Check that phrase IDs are entered correctly for updates - Set up base data to verify
        data_list, error = self.try_to_read_csv(PHRASE_CSV_PATH)
        if error or not data_list:
            return render(request, 'staff/phrase_error_redirect.html')

        phrases = list(Phrase.objects.select_related("module"))
        if self.check_csv_for_errors(data_list, phrases, error):
            return render(request, 'staff/phrase_error_redirect.html')

        preview = self.build_import_preview(data_list, phrases, delete_missing)
        context = self.get_context_data(preview=preview)

        return render(request, self.template_name, context)

    def get_context_data(self, **kwargs):
        preview = kwargs.pop('preview', {})
        context = super().get_context_data(**kwargs)
        context.update(preview)
        context['profile'] = get_profile(self.request)
        context.setdefault('update_form', self.form_class())
        return context

    def post(self, request):
        delete_missing = request.session.pop(
            PHRASE_DELETE_MISSING_SESSION_KEY,
            None,
        )
        if delete_missing is None:
            messages.error(
                request,
                "Run the phrase CSV test before proceeding with the update.",
            )
            return redirect(reverse_lazy('staff:phrase_csv_test'))

        update_form = CsvSubmitForm(request.POST)
        if not update_form.is_valid():
            message = "Your request couldn't complete. Please try again. If error persists, contact the support team."
            context = {
                'profile': get_profile(request),
                'message': message,
            }
            return render(request, self.template_name, context)

        # Populate / update the database. First set up variables to track changes.
        added_phrases = 0
        added_modules = 0
        edited_modules = 0
        added_translations = 0
        added_strength_objs = 0
        edited_phrase_modules = 0
        edited_phrases = 0
        edited_phrase_objs = 0
        edited_phrase_languages = 0
        edited_translation_languages = 0
        
        # Final check for CSV errors before updating the database
        data_list, error = self.try_to_read_csv(PHRASE_CSV_PATH)
        try:
            with transaction.atomic():
                phrases = Phrase.objects.select_for_update()
                if not error:
                    error = self.check_csv_for_errors(data_list, phrases, error)

                if error or not data_list:
                    return render(request, 'staff/phrase_error_redirect.html')

                stored_phrase_ids = list(phrases.values_list('pk', flat=True))
                csv_phrase_ids = {
                    item['phrase_id'] for item in data_list if item['phrase_id'] is not None
                }
                missing_ids = [id_ for id_ in stored_phrase_ids if id_ not in csv_phrase_ids]
                translations = list(
                    Translation.objects.select_for_update()
                    .filter(phrase_id__in=csv_phrase_ids)
                    )
                stored_modules = list(Module.objects.select_for_update())
                csv_module_names = {
                    item['module_name'].casefold() for item in data_list
                }

                # Delete phrases with IDs missing from database before adding and editing
                # User phrase strength objects and translations are set to on_delete cascade with Phrase
                if delete_missing:
                    _, deleted_by_model = Phrase.objects.filter(id__in=missing_ids).delete()
                    deleted_phrases = deleted_by_model.get(Phrase._meta.label, 0)
                    deleted_translations = deleted_by_model.get(Translation._meta.label, 0)
                    deleted_strength_objs = deleted_by_model.get(UserPhraseStrength._meta.label, 0)

                    # Delete modules no longer listed in the CSV before adding and editing
                    deleted_modules = [
                        module for module in stored_modules
                        if module.name.casefold() not in csv_module_names
                    ]
                    for module in deleted_modules:
                        module.delete()
                    deleted_modules_count = len(deleted_modules)
                else:
                    deleted_phrases = deleted_translations = deleted_modules_count = deleted_strength_objs = 0

                # Compare new CSV data to database stored data and update the database
                modules_by_name = {
                    module.name.casefold(): module
                    for module in stored_modules
                    if module.name.casefold() in csv_module_names
                }
                translations_by_phrase = {}
                for translation in translations:
                    translations_by_phrase.setdefault(
                        translation.phrase_id, []
                    ).append(translation)

                for item in data_list:
                    module_name = item['module_name']
                    module_key = module_name.casefold()
                    module = modules_by_name.get(module_key)
                    if module is None:
                        module_level = int(item['module_level'])
                        module = Module.objects.create(
                            name=module_name,
                            level=module_level,
                        )
                        modules_by_name[module_key] = module
                        added_modules += 1
                    else:
                        module_level = int(item['module_level'])
                        module_fields = []
                        if module.name != module_name:
                            module.name = module_name
                            module_fields.append('name')
                        if module.level != module_level:
                            module.level = module_level
                            module_fields.append('level')
                        if module_fields:
                            module.save(update_fields=module_fields)
                            edited_modules += 1

                    phrase_id = item['phrase_id']
                    if phrase_id is not None:
                        phrase = phrases.get(pk=phrase_id)
                        phrase_obj_edited = False
                        if phrase.language != item['phrase_lang']:
                            phrase.language = item['phrase_lang']
                            edited_phrase_languages += 1
                            phrase_obj_edited = True
                        if phrase.phrase != item['phrase']:
                            phrase.phrase = item['phrase']
                            edited_phrases += 1
                            phrase_obj_edited = True
                        if phrase.module_id != module.pk:
                            phrase.module = module
                            edited_phrase_modules += 1
                            phrase_obj_edited = True
                        if phrase_obj_edited:
                            phrase.save()
                            edited_phrase_objs += 1

                        csv_translation_set = set(item['translations'])
                        phrase_translations = translations_by_phrase.get(
                            phrase.pk, []
                        )
                        stored_translation_set = {
                            translation.translation
                            for translation in phrase_translations
                        }
                        translation_language = self.get_translation_language(item['phrase_lang'])
                        for translation in phrase_translations:
                            if translation.translation not in csv_translation_set:
                                translation.delete()
                                deleted_translations += 1
                            elif translation.language != translation_language:
                                translation.language = translation_language
                                translation.save(update_fields=["language"])
                                edited_translation_languages += 1
                        for new_translation in csv_translation_set - stored_translation_set:
                            Translation.objects.create(
                                language=translation_language,
                                translation=new_translation,
                                phrase=phrase,
                            )
                            added_translations += 1
                    else:
                        phrase = Phrase.objects.create(
                            language=item['phrase_lang'],
                            phrase=item['phrase'],
                            module=module,
                        )
                        added_phrases += 1
                        translation_language = self.get_translation_language(item['phrase_lang'])
                        for translation in item['translations']:
                            Translation.objects.create(
                                language=translation_language,
                                translation=translation,
                                phrase=phrase,
                            )
                            added_translations += 1
                        # Create phrase strength objects for each user for the new phrase
                        User = get_user_model()
                        for user in User.objects.all():
                            UserPhraseStrength.objects.create(
                                phrase=phrase,
                                user=user,
                                learned=False,
                                strength=0,
                                views=0,
                                scores=[],
                            )
                            added_strength_objs += 1

        except IntegrityError as e:
            messages.error(
                request,
                f"The phrase update was not applied because database data conflicts: {e}",
            )
            return redirect(reverse_lazy('frendj:glossary'))

        # Write a new copy of distractors to CSV after the database transaction.
        temporary_export = None
        try:
            export_data = []
            updated_phrases = Phrase.objects.select_related(
                "module"
            ).prefetch_related("phrase_translations")
            for phrase in updated_phrases:
                export_data.append({
                    'phrase_id': phrase.pk,
                    'module_name': phrase.module.name if phrase.module_id else "",
                    'module_level': (
                        phrase.module.level if phrase.module_id else ""
                    ),
                    'phrase': phrase.phrase,
                    'phrase_lang': phrase.language,
                    'translations': dumps(
                        [translation.translation for translation in phrase.phrase_translations.all()],
                        ensure_ascii=False,
                    ),
                })

            export_dir = Path(settings.BASE_DIR)
            export_dir.mkdir(parents=True, exist_ok=True)
            now = timezone.now().strftime("%Y-%m-%d_%H-%M-%S")
            export_path = export_dir / f"database_export_{now}.csv"

            with NamedTemporaryFile(
                mode='w',
                newline='',
                encoding='utf-8-sig',
                dir=export_dir,
                prefix='.database_export_',
                suffix='.tmp',
                delete=False,
            ) as export:
                temporary_export = Path(export.name)
                writer = DictWriter(
                    export,
                    fieldnames=PHRASE_CSV_FIELDS
                )
                writer.writeheader()
                for phrase in export_data:
                    writer.writerow({
                            'phrase_id': phrase["phrase_id"],
                            'module_name': phrase["module_name"],
                            'phrase': phrase["phrase"],
                            'phrase_lang': phrase["phrase_lang"],
                            'translations': phrase["translations"],
                            'module_level': phrase["module_level"],
                        })
                export.flush()
                os.fsync(export.fileno())

            os.replace(temporary_export, export_path)
        except (OSError, CSV_Error) as e:
            if temporary_export is not None:
                try:
                    temporary_export.unlink(missing_ok=True)
                except OSError:
                    pass
            messages.error(
                request,
                f"The database update committed, but the phrase CSV export failed: {e}",
            )
            return redirect(reverse_lazy('frendj:glossary'))

        # Send this message only after both the database update and export complete.
        messages.success(
            request,
            (
                f"Modules added: {added_modules}\n"
                f"Modules updated: {edited_modules}\n"
                f"Modules deleted: {deleted_modules_count}\n"
                f"Phrases added: {added_phrases}\n"
                f"Phrase modules edited: {edited_phrase_modules}\n"
                f"Phrases edited: {edited_phrases}\n"
                f"Phrase objects edited: {edited_phrase_objs}\n"
                f"Phrase languages edited: {edited_phrase_languages}\n"
                f"Translation languages edited: {edited_translation_languages}\n"
                f"Phrases deleted: {deleted_phrases}\n"
                f"Translations added: {added_translations}\n"
                f"Translations deleted: {deleted_translations}\n"
                f"Phrase progress trackers added: {added_strength_objs}\n"
                f"Phrase progress trackers deleted: {deleted_strength_objs}"
            ),
        )
        
        return redirect(reverse_lazy('frendj:glossary'))


class DistractorCsvTestView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, TemplateView):
    """
    Admin page. Tests whether import_distractos.csv is correctly populated to mass
    edit DB data. Otherwise it provides feedback on errors that need correction.
    """

    permission_required = [
        'frendj.add_distractor',
        'frendj.change_distractor',
    ]
    form_class = DistractorTestForm
    template_name = 'staff/distractor_csv_test.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['profile'] = get_profile(self.request)
        context.setdefault('test_form', self.form_class())
        return context

    def post(self, request):
        request.session.pop(DISTRACTOR_DELETE_MISSING_SESSION_KEY, None)
        test_form = self.form_class(request.POST, request.FILES)

        if not test_form.is_valid():
            context = self.get_context_data(test_form=test_form)
            return render(request, self.template_name, context)

        # Try to create from CSV file a list of dictionaries to verify data
        data_list = []
        csv_errors = []
        try:
            with open(DISTRACTOR_CSV_PATH, newline="", encoding="utf-8-sig") as csvfile:
                data_reader = reader(csvfile)
                next(data_reader, None)
                for row_num, row in enumerate(data_reader, start=2):
                    try:
                        data_list.append({
                            'id': row[0] if row[0].strip() else None,
                            'distractor': row[3],
                            'language': row[1],
                            'core_vocab': row[2],
                        })
        # If an error occurs format an appropriate error message
                    except (ValueError, IndexError) as e:
                        csv_errors.append(
                            f"There was an error reading row {row_num} of the CSV. "
                            f"{e}. Correct the CSV before proceeding."
                        )
        except FileNotFoundError:
            csv_errors.append(f"The file {DISTRACTOR_CSV_PATH} was not found.")
        except (OSError, CSV_Error) as e:
            csv_errors.append(
                f"There was an error reading {DISTRACTOR_CSV_PATH}: {e}. Correct the CSV before proceeding."
            )

        # With critical error reading CSV redirect to show error message
        if csv_errors:
            context = {
                'profile': get_profile(request),
                'test_form': test_form,
                'error_sections': [
                    {'title': 'CSV file', 'messages': csv_errors},
                ],
            }
            return render(request, self.template_name, context)

        # Check that distractor ID is entered correctly for updates - Set up base data to verify
        distractors = Distractor.objects.all()
        distractor_keys = {
            (d.word.strip().lower(), d.language.strip().lower()) for d in distractors
        }
        # Track lists of errors by type
        non_int_rows = []
        wrong_id_rows = []
        id_errors = []
        missing_distractor_rows = []
        non_alpha_rows = []
        too_long_rows = []
        distractor_errors = []
        duplicates = []
        language_error_rows = []
        core_vocab_errors = []
        error_sections = []

        # Loop through CSV data to check each error type starting with ID column checks
        row = 1
        for item in data_list: 
            row += 1
            raw_id = item['id']
            if raw_id is not None:
                try:
                    distractor_id = int(raw_id)
                except ValueError:
                    non_int_rows.append(f"{row} : {raw_id}")
                else:
                    if not distractors.filter(pk=int(distractor_id)).exists():
                        wrong_id_rows.append(f"ID {distractor_id} at row {row}, ")
            # Check that distractors are present and only contain 24 or less alphabetic characters
            distractor = item['distractor']
            if not distractor:
                missing_distractor_rows.append(row)
            elif not ALLOWED_DISTRACTOR.fullmatch(distractor):
                non_alpha_rows.append(f'"{distractor}" at row {row}')
            if len(distractor) > 24:
                too_long_rows.append(f'"{distractor}" at row {row}')
            # Chack that new distractor is unique in its language list
            if not raw_id:
                key = (item['distractor'].strip().lower(), item['language'].strip().lower())
                if key in distractor_keys:
                    duplicates.append({'distractor': distractor, 'row': row})
                distractor_keys.add(key)
            # Verify that language is either English or French
            if item['language'] not in {"English", "French"}:
                language_error_rows.append(str(row))
            # Check that value for core vocabulary identification is either True or False
            if item['core_vocab'].strip().upper() not in {"TRUE", "FALSE"}:
                core_vocab_errors.append(str(row))

        # Format message if IDs are not entered correctly
        if non_int_rows:
            id_errors.append(
                "These rows contain distractor IDs that are not integers: "
                + ", ".join(non_int_rows)
            )
        if wrong_id_rows:
            id_errors.append(
                "Distractor IDs at the following rows don't exist in the database. Delete"
                " if it's a new distractor or correct if its already in the database: "
                + ", ".join(wrong_id_rows)
            )
        if id_errors:
            id_errors.append("Correct all distractor IDs before running the test again.")
            error_sections.append({
                'title': "Distractor ID column",
                'messages': id_errors,
            })

        # Format message if distractors are not enetered correctly
        if missing_distractor_rows:
            distractor_errors.append(
                "The following rows are missing distractors: "
                + ", ".join(str(missing_distractor_rows))
            )
        if non_alpha_rows:
            distractor_errors.append(
                "The following rows include non-alpha characters: "
                + ", ".join(non_alpha_rows)
            )
        if too_long_rows:
            distractor_errors.append(
                "The distractrors in the following rows are longer than the 24 character limit: "
                + ", ".join(too_long_rows)
            )
        if distractor_errors:
            distractor_errors.append("Correct all distractor words before running the test agian.")
            error_sections.append({
                'title': 'Distractor column',
                'messages': distractor_errors,
            })

        # Format message if distractors are not unique
        if duplicates:
            duplicate_messages = [
                "The CSV file includes distractors that are duplicates: "
                + ", ".join(f'"{d["distractor"]}" at row {d["row"]}' for d in duplicates),
                "Make sure there are no duplicates before testing again.",
            ]
            error_sections.append({
                'title': "Duplicate distractors",
                'messages': duplicate_messages,
            })

        # Format message if language of distractor is other than French or English
        if language_error_rows:
            error_sections.append({
                'title': "Language column",
                'messages': [
                    (
                        "Invalid language was entered in some rows. "
                        "Use either French or English, capatialized, to indicate the distractor language. "
                        "Correct this in the CSV before proceeding. Affected rows include: "
                        + ", ".join(language_error_rows) + "."
                    ),
                ],
            })

        # Format message if boolean value is not entered correctly to track core vocabulary distractors
        if core_vocab_errors:
            error_sections.append({
                'title': 'Core vocabulary column',
                'messages': [
                    (
                        "Invalid values were intered in column that identfies core vacabulary. "
                        "Review the following rows to make sure they use TRUE or FALSE to identify "
                        "the distractor as core vocabulary word: "
                        + ", ".join(core_vocab_errors) + "."
                    ),
                ],
            })

        # If there are any error message redirect back to same page to give feedback
        if error_sections:
            context = {
                'profile': get_profile(request),
                'test_form': test_form,
                'error_sections': error_sections,
            }
            return render(request, self.template_name, context)

        # If check finds no errors redirect to distractor update page with delete_missing key/value in session
        request.session[DISTRACTOR_DELETE_MISSING_SESSION_KEY] = (
            test_form.cleaned_data['delete_missing']
        )
        return redirect(reverse_lazy('staff:distractor_import'))


class DistractorCsvImportView(LoginRequiredMixin, StaffRequiredMixin, PermissionRequiredMixin, TemplateView):
    """
    Admin page. GET shows summary of changes that will be made to the database based on
    import_distractor.csv. If the CSV is free of errors, POST updates the Postgres DB.
    """

    permission_required = [
        'frendj.add_distractor',
        'frendj.change_distractor',
    ]
    form_class = CsvSubmitForm
    template_name = 'staff/distractor_import.html'

    # Try to create from CSV file a list of dictionaries to verify SQL data
    def try_to_read_csv(self, file_path):
        data_list = []
        error = False
        try:
            with open(file_path, newline="", encoding="utf-8-sig") as csvfile:
                data_reader = reader(csvfile)
                next(data_reader, None)
                for _, row in enumerate(data_reader, start=2):
                    try:
                        data_list.append({
                            'id': int(row[0].strip()) if row[0].strip() else None,
                            'word': row[3].strip().casefold(),
                            'language': row[1].strip().title(),
                            'core_vocab': (
                                True if row[2].strip().upper() == "TRUE"
                                else False if row[2].strip().upper() == "FALSE"
                                else None
                            ),
                        })
        # If an error occurs return error to redirect back to PhraseCsvTestView
                    except (ValueError, IndexError):
                        error = True
                        break
        except (OSError, CSV_Error):
            error = True

        return data_list, error

    # Loop through CSV data to check each error type starting with ID column checks
    def check_csv_for_errors(self, data_list, distractors, error):
        distractor_by_id = {d.pk: d for d in distractors}
        final_keys = set()
        seen_ids = set()
        row = 1
        for item in data_list: 
            row += 1
            raw_id = item['id']
            if raw_id is not None:
                if raw_id in seen_ids or raw_id not in distractor_by_id:
                    error = True
                    break
                seen_ids.add(raw_id)
            # Check that distractors are present and only contain 24 alphabetic characters
            distractor = item['word']
            if not distractor or len(distractor) > 24 or not ALLOWED_DISTRACTOR.fullmatch(distractor):
                error = True
                break
            # Check the final word/language pair for duplicate CSV rows and updates.
            key = (distractor.strip().lower(), item['language'].strip().lower())
            if key in final_keys:
                error = True
                break
            final_keys.add(key)
            # Verify that language is either English or French
            if item['language'].strip().title() not in {"English", "French"}:
                error = True
                break
            # Check that value for core vocabulary identification is either True or False
            if item['core_vocab'] not in {True, False}:
                error = True
                break

        return error

    # Compare CSV data with database content and build template preview values
    def build_import_preview(self, data_list, distractors, delete_missing):
        distractor_by_id = {d.pk: d for d in distractors}
        changed = []
        distractor_edit_count = 0
        new = []
        csv_ids = set()

        # Count all the distractors in the data list
        for item in data_list:
            # Count new distractors as those without an ID 
            if item['id'] is None:
                new.append((item['word'], item['language']))
            # Track all changes to be made to distractors in the CSV
            else:
                csv_ids.add(item['id'])
                distractor_to_be_edited = False
                distractor = distractor_by_id[item['id']]
                if distractor.language != item['language']:
                    changed.append(f"{distractor} (change language): {distractor.language} -> {item['language']}")
                    distractor_to_be_edited = True
                if distractor.word != item['word']:
                    changed.append(f"{distractor} (change distractor): {distractor.word} -> {item['word']}")
                    distractor_to_be_edited = True
                if distractor.core_vocab != item['core_vocab']:
                    changed.append(f"{distractor} (toggle core vocab); {distractor.core_vocab} -> {item['core_vocab']}")
                    distractor_to_be_edited = True
                if distractor_to_be_edited:
                    distractor_edit_count += 1

        # Count and track the disractors that will be deleted from the database if test form was set to delete them
        distractors_to_be_deleted = []
        if delete_missing:
            for distractor in distractors:
                if distractor.pk not in csv_ids:
                    distractors_to_be_deleted.append(distractor)
        to_be_deleted_count = len(distractors_to_be_deleted)

        return {
            'delete_missing': delete_missing,
            'stored_distractor_count': len(distractors),
            'new': len(new),
            'added_distractors': new,
            'total_edits': len(changed),
            'distractor_edit_count': distractor_edit_count,
            'edited_distractors': changed,
            'to_be_deleted': to_be_deleted_count,
            'distractors_to_be_deleted': distractors_to_be_deleted,
        }

    def get(self, request):
        delete_missing = request.session.get(DISTRACTOR_DELETE_MISSING_SESSION_KEY)
        if delete_missing is None:
            messages.error(
                request,
                "Run the distractor CSV test before proceeding with the update.",
            )
            return redirect(reverse_lazy('staff:distractor_csv_test'))
        
        # Check that distractor IDs are entered correctly for updates - Set up base data to verify
        data_list, error = self.try_to_read_csv(DISTRACTOR_CSV_PATH)
        if error or not data_list:
            return render(request, 'staff/distractor_error_redirect.html')

        distractors = list(Distractor.objects.all())
        if self.check_csv_for_errors(data_list, distractors, False):
            return render(request, 'staff/distractor_error_redirect.html')

        preview = self.build_import_preview(data_list, distractors, delete_missing)
        context = self.get_context_data(preview=preview)

        return render(request, self.template_name, context)

    def get_context_data(self, **kwargs):
        preview = kwargs.pop('preview', {})
        context = super().get_context_data(**kwargs)
        context.update(preview)
        context['profile'] = get_profile(self.request)
        context.setdefault('update_form', self.form_class())
        return context

    def post(self, request):
        delete_missing = request.session.pop(
            DISTRACTOR_DELETE_MISSING_SESSION_KEY,
            None,
        )
        if delete_missing is None:
            messages.error(
                request,
                "Run the distractor CSV test before proceeding with the update.",
            )
            return redirect(reverse_lazy('staff:distractor_csv_test'))

        update_form = self.form_class(request.POST)
        if not update_form.is_valid():
            message = "Your request couldn't complete. Please try again. If error persists, contact the support team."
            context = {
                'profile': get_profile(request),
                'message': message,
            }
            return render(request, self.template_name, context)

        # Populate / update the database. First set up variables to track changes.
        added_descriptors = 0
        edited_languages = 0
        edited_core_vocabs = 0
        edited_words = 0
        missing_ids = []

        # Final check for CSV errors before updating the database
        data_list, error = self.try_to_read_csv(DISTRACTOR_CSV_PATH)
        try:
            with transaction.atomic():
                distractors = Distractor.objects.select_for_update()
                if not error:
                    error = self.check_csv_for_errors(data_list, distractors, error)

                if error or not data_list:
                    return render(request, 'staff/distractor_error_redirect.html')

                # Delete distractors with IDs missing from database before adding and editing if test form was set to delete
                if delete_missing:
                    stored_distractor_ids = list(distractors.values_list('pk', flat=True))
                    csv_distractor_ids = {
                        int(item['id']) for item in data_list if item.get('id') is not None
                    }
                    missing_ids = [
                        id_ for id_ in stored_distractor_ids
                        if id_ not in csv_distractor_ids
                    ]
                    Distractor.objects.filter(id__in=missing_ids).delete()

                # Compare new CSV data to database stored data and update the database
                row = 1
                for item in data_list:
                    row += 1
                    # Update the distractor if it has an ID and its row has changes
                    if id_ := item['id']:
                        distractor = distractors.get(pk=id_)
                        changed = False
                        if distractor.language != item['language']:
                            distractor.language = item['language']
                            edited_languages += 1
                            changed = True
                        if distractor.core_vocab != item['core_vocab']:
                            distractor.core_vocab = item['core_vocab']
                            edited_core_vocabs += 1
                            changed = True
                        if distractor.word != item['word']:
                            distractor.word = item['word']
                            edited_words += 1
                            changed = True
                        if changed:
                            distractor.save()

                    else:
                        Distractor.objects.create(
                            language=item['language'],
                            core_vocab=item['core_vocab'],
                            word=item['word']
                        )
                        added_descriptors += 1

        except IntegrityError as e:
            messages.error(
                request,
                f"The distractor update was not applied because database data conflicts: {e}",
            )
            return redirect(reverse_lazy('staff:distractor_csv_test'))

        # Write a new copy of distractors to CSV after the database transaction.
        temporary_export = None
        try:
            export_data = []
            updated_distractors = Distractor.objects.all()
            for distractor in updated_distractors:
                export_data.append({
                    'id': distractor.pk,
                    'language': distractor.language,
                    'core_vocab': str(distractor.core_vocab).upper(),
                    'word': distractor.word,
                })

            export_dir = Path(settings.BASE_DIR)
            export_dir.mkdir(parents=True, exist_ok=True)
            now = timezone.now().strftime("%Y-%m-%d_%H-%M-%S")
            export_path = export_dir / f"distractor_export_{now}.csv"

            with NamedTemporaryFile(
                mode='w',
                newline='',
                encoding='utf-8-sig',
                dir=export_dir,
                prefix='.distractor_export_',
                suffix='.tmp',
                delete=False,
            ) as export:
                temporary_export = Path(export.name)
                writer = DictWriter(
                    export,
                    fieldnames=["distractor_id", "language", "core_vocab", "word"]
                )
                writer.writeheader()
                for distractor in export_data:
                    writer.writerow({
                        'distractor_id': distractor['id'],
                        'language': distractor['language'],
                        'core_vocab': distractor['core_vocab'],
                        'word': distractor['word']
                    })
                export.flush()
                os.fsync(export.fileno())

            os.replace(temporary_export, export_path)
        except (OSError, CSV_Error) as e:
            if temporary_export is not None:
                try:
                    temporary_export.unlink(missing_ok=True)
                except OSError:
                    pass
            messages.error(
                request,
                f"The database update committed, but the distractor CSV export failed: {e}",
            )
            return redirect(reverse_lazy('frendj:glossary'))

        # Send this message only after both the database update and export complete.
        messages.success(
            request,
            (
                f"Distractors added: {added_descriptors}\n"
                f"Descriptor languages edited: {edited_languages}\n"
                f"Distractor core vocab identification edited: {edited_core_vocabs}\n"
                f"Descriptor words edited: {edited_words}\n"
                f"Distractors deleted: {len(missing_ids)}"
            ),
        )

        return redirect(reverse_lazy('frendj:glossary'))