from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import Count, Exists, ExpressionWrapper, F, IntegerField, OuterRef, Q, Sum, Value
from django.db.models.functions import Cast, NullIf, Round
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.urls import reverse_lazy
from django.views.generic import TemplateView, View, ListView

from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher
import html
from random import randint, shuffle
from unidecode import unidecode
import re
import unicodedata

from .models import Distractor, Module, Phrase, Translation, UserPhraseStrength
from accounts.models import Profile
from .forms import TestForm

# Evaluation
PENALTY_BY_LENGTH = {2: 0.33, 3: 0.26, 4: 0.19, 5: 0.07}

# Scoring
PASS_SCORE = 90
MAX_ERRORS = 100

# XP rewards
PLUS_2_XP = 2
PLUS_5_XP = 5
PLUS_9_XP = 9

# Quiz settings
QUIZ_LENGTH = 12

# Phrase counters and resets
RESET_TEST_COUNT = 1
RESET_SCORE = 0

# Unassessed defaults
UNASSESSED_ACCURACY = False
UNASSESSED_SCORE = -1.0


def clear_session_data(request, *previous_question_data) -> None:
    for data_key in previous_question_data:
        request.session.pop(data_key, None)


def end_module(request, module: str, module_strength: int) -> HttpResponseRedirect:
    msg = f'<h5 class="pb-3">Congrats!</h5><p><b>{module}'
    msg += f'</b> module complete</p><p class="fs-4">Grade: {module_strength}%</p>'
    request.session['module_complete_msg'] = msg
    return redirect(reverse_lazy('frendj:home'))


def end_quiz(request, quiz_name: str, correct_count: int) -> HttpResponseRedirect:
    request.session.pop('test_count', None)
    msg = f'<h5 class="pb-3">{quiz_name} quiz done!</h5><p>You got '
    msg += f'{correct_count} out of {QUIZ_LENGTH}.</p><p class="fs-4">Grade: '
    msg += f'{round( (correct_count / QUIZ_LENGTH) * 100 )}%'
    request.session['quiz_complete_msg'] = msg
    return redirect(reverse_lazy('frendj:home'))


# TODO - testing different ways to evaluate user answer, this is the old function
# def eval_answer(raw_answer: str, correct_translation: str) -> float:
#     """Returns an order-sensitive score based on character level similarity"""
#     def normalize(text: str) -> str:
#         text = unidecode(html.unescape(text)).casefold()
#         return "".join(char for char in text if char.isalnum())

#     answer = normalize(raw_answer)
#     reference = normalize(correct_translation)
#     matcher = SequenceMatcher(None, a=answer, b=reference)
#     score = matcher.ratio() * 100

#     return score


#def eval_answer(raw_answer: str, correct_translation: str) -> float:
#    """Returns an order-insensitive token F1 score from 0.0 to 100.0."""
#    def tokens(text: str) -> list[str]:
#        text = unidecode(html.unescape(text or "")).casefold()
#        return [word for word in re.findall(r"\w+", text) if word.isalnum()]
#
#    answer, correct = tokens(raw_answer), tokens(correct_translation)
#    if not answer or not correct:
#        return 100.0 if answer == correct else 0.0
#
#    overlap = sum((Counter(answer) & Counter(correct)).values())
#    if overlap == 0:
#        return 0.0
#    precision = overlap / len(answer)
#    recall = overlap / len(correct)
#    return round(2 * precision * recall / (precision + recall) * 100, 2)


def eval_answer(
        raw_answer: str,
        correct_translation: str,
        threshold: float = 0.8
    ) -> float:
    """
    Returns a score between 0.0 and 100.0 based on aligned word pairs. Misspelled
    short words receive a larger credit penalty than misspelled long words.
    """
    def tokens(text: str) -> list[str]:
        text = unidecode(html.unescape(text or "")).casefold()
        return [word for word in re.findall(r"\w+", text) if word.isalnum()]

    def bigrams(words: list[str]) -> list[tuple[str, ...]]:
        return list(zip(words, words[1:]))

    def raw_similarity(a: str, b: str) -> float:
        return SequenceMatcher(None, a, b).ratio()

    def word_credit(answer_word: str, ref_word: str) -> float:
        if answer_word == ref_word:
            return 1.0
        penalty = PENALTY_BY_LENGTH.get(len(ref_word), 0.0)
        return raw_similarity(answer_word, ref_word) * (1 - penalty)

    def item_scores(a: tuple[str, ...], b: tuple[str, ...]) -> tuple[float, float]:
        # Returns (raw similarity used for the threshold, penalized credit).
        raw = sum(raw_similarity(x, y) for x, y in zip(a, b)) / len(a)
        credit = sum(word_credit(x, y) for x, y in zip(a, b)) / len(a)
        return raw, credit

    def count_matches(
            ans_items: list[tuple[str, ...]],
            ref_items: list[tuple[str, ...]],
        ) -> float:
        previous_row = [0.0] * (len(ref_items) + 1)
        for item in ans_items:
            current_row = [0.0]
            for index, ref in enumerate(ref_items, start=1):
                raw, credit = item_scores(item, ref)
                matched = (
                    previous_row[index - 1] + credit
                    if raw >= threshold
                    else 0.0
                )
                current_row.append(
                    max(previous_row[index], current_row[index - 1], matched)
                )
            previous_row = current_row
        return previous_row[-1]

    ans_words = tokens(raw_answer)
    ref_words = tokens(correct_translation)

    if not ans_words and not ref_words:
        return 100.0
    if not ans_words or not ref_words:
        return 0.0

    if len(ans_words) < 2 or len(ref_words) < 2:
        ans_items = [(word,) for word in ans_words]
        ref_items = [(word,) for word in ref_words]
    else:
        ans_items = bigrams(ans_words)
        ref_items = bigrams(ref_words)

    matched_similarity = count_matches(ans_items, ref_items)
    if matched_similarity == 0:
        return 0.0

    precision = matched_similarity / len(ans_items)
    recall = matched_similarity / len(ref_items)
    score = 2 * precision * recall / (precision + recall) * 100
    print("Input:", raw_answer, "Correct:", correct_translation, "Score:", score)
    return score


def feedback(
        raw_answer: str, 
        correct_translation: str
    ) -> str:
    """
    Generates HTML style tags to provide better feedback on translation accuracy.
    Used for learn, practice and review exercise view classes.
    """
    # Append answer text, highlighting punctuation errors.
    def append_segment(start: int, end: int) -> None:
        segment_start = start
        for index in range(start, end):
            if index in punctuation_errors:
                if segment_start < index:
                    parts.append(display_answer[segment_start:index])
                parts.append(
                    format_html(
                        '<span class="text-danger">{}</span>',
                        display_answer[index],
                    )
                )
                segment_start = index + 1
        if segment_start < end:
            parts.append(display_answer[segment_start:end])

    # Highlight misspelled and missing words
    display_answer = html.unescape(raw_answer)
    reference_text = html.unescape(correct_translation)
    answer_matches = list(re.finditer(r"\w+", display_answer))
    answer = [match.group().casefold() for match in answer_matches]
    reference = [
        match.group().casefold()
        for match in re.finditer(r"\w+", reference_text)
    ]

    # Mark punctuation and symbol differences in the user's answer.
    punctuation_errors = set()
    punctuation_matcher = SequenceMatcher(
        None, display_answer, reference_text, autojunk=False
    )
    for tag, i1, i2, _, _ in punctuation_matcher.get_opcodes():
        if tag in {"replace", "delete"}:
            punctuation_errors.update(
                index
                for index in range(i1, i2)
                if unicodedata.category(display_answer[index]).startswith(("P", "S"))
            )

    # Build edit-distance costs for aligning answer and reference words.
    distances = [
        [0] * (len(reference) + 1)
        for _ in range(len(answer) + 1)
    ]
    for i in range(len(answer) + 1):
        distances[i][0] = i
    for j in range(len(reference) + 1):
        distances[0][j] = j
    for i, word in enumerate(answer, start=1):
        for j, expected in enumerate(reference, start=1):
            distances[i][j] = min(
                distances[i - 1][j] + 1,
                distances[i][j - 1] + 1,
                distances[i - 1][j - 1] + (word != expected),
            )

    # Trace the cheapest alignment, marking wrong and missing words.
    misspelled = set()
    has_missing_words = False
    i, j = len(answer), len(reference)
    while i or j:
        if (
            i and j and answer[i - 1] == reference[j - 1]
            and distances[i][j] == distances[i - 1][j - 1]
        ):
            i -= 1
            j -= 1
        elif (
            i and j
            and distances[i][j] == distances[i - 1][j - 1] + 1
        ):
            misspelled.add(i - 1)
            i -= 1
            j -= 1
        elif i and distances[i][j] == distances[i - 1][j] + 1:
            misspelled.add(i - 1)
            i -= 1
        else:
            has_missing_words = True
            j -= 1

    if has_missing_words:
        return format_html('<span class="text-danger">{}</span>', display_answer)

    parts = []

    # Render the answer, highlighting misspelled words and punctuation errors.
    position = 0
    for index, match in enumerate(answer_matches):
        append_segment(position, match.start())
        word = display_answer[match.start():match.end()]
        if index in misspelled:
            parts.append(
                format_html('<span class="text-danger">{}</span>', word)
            )
        else:
            parts.append(word)
        position = match.end()
    append_segment(position, len(display_answer))
    html_str = format_html_join("", "{}", ((part,) for part in parts))
    return format_html('<span class="text-success">{}</span>', html_str)


def get_distractors(language: str) -> list[str]:
    core_count = randint(0, 2)
    non_core_count = randint(1, 3)

    core_words = list(
        Distractor.objects
        .filter(language=language, core_vocab=True)
        .order_by('?')
        .values_list('word', flat=True)[:core_count]
    )
    non_core_words = list(
        Distractor.objects
        .filter(language=language, core_vocab=False)
        .order_by('?')
        .values_list('word', flat=True)[:non_core_count]
    )

    return core_words + non_core_words


def get_profile(request) -> Profile:
    return get_object_or_404(Profile, user=request.user)


def match_answer(
    form: TestForm,
    translations: Iterable[Translation],
) -> tuple[float, str, str]:
    # Set up all data needed to evaluate the user answer
    raw_answer = form.cleaned_data['answer'].strip()
    translations = list(translations)
    best_translation = (
        translations[0].translation
        if translations
        else ""
    )
    best_score = UNASSESSED_SCORE

    # Evaluate the user's answer against all translations and generate feedback
    for translation in translations:
        current_score = eval_answer(raw_answer, translation.translation)
        if current_score > best_score:
            best_score = current_score
            best_translation = translation.translation
    
    feedback_html = feedback(raw_answer, best_translation)

    return best_score, feedback_html, best_translation


class Home(LoginRequiredMixin, TemplateView):
    """Displays the app home page menu with exercises for users and nav bar"""

    template_name = 'frendj/home.html'

    # Test count for Practice, Review and Accent quizzes is set here. It is incremented and deleted
    # in respective quiz Views. This circumvents Django bug that fails to delete session data.
    def get(self, request, *args, **kwargs):
        request.quiz_complete_msg = request.session.pop('quiz_complete_msg', "")
        request.module_complete_msg = request.session.pop('module_complete_msg', "")

        # Delete session data from exercises if it exists
        session_data_keys = [
            'phrase_id',
            'xp_reward',
            'response_accuracy',
            'user_phrase_strength_id',
            'feedback_html',
            'matched_translation',
            'testing_view',
            'module_strength',
        ]
        clear_session_data(request, *session_data_keys)
        # Reset test score and count
        request.session.update({
            'test_count': RESET_TEST_COUNT,
            'correct_count': RESET_SCORE
        })
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        quiz_complete_msg = getattr(self.request, 'quiz_complete_msg', "")
        module_complete_msg = getattr(self.request, 'module_complete_msg', "")
        # Get phrase counts and progress data. Set dummy 
        phrase_counts = UserPhraseStrength.objects.aggregate(
            unlearned=Count('pk', filter=Q(learned=False, user=self.request.user)),
            learned=Count('pk', filter=Q(learned=True, user=self.request.user)),
        )
        total = phrase_counts['learned'] + phrase_counts['unlearned']
        progress = round( (phrase_counts['learned'] * 100) / total ) if total > 0 else 0
        context.update({
            'profile': get_profile(self.request),
            'unlearned_phrase_count': phrase_counts['unlearned'],
            'learned_phrase_count': phrase_counts['learned'],
            'progress': progress,
            'quiz_complete_msg': quiz_complete_msg,
            'module_complete_msg': module_complete_msg,
            'testing_view': None,
        })
        return context


class GlossaryView(LoginRequiredMixin, ListView):
    """
    Searches and list all phrases in the database along with their translations.
    Displays summary of user progress
    """

    model = Phrase
    template_name = 'frendj/glossary.html'

    def get_queryset(self):
        queryset = (
            super().get_queryset()
            .select_related('module')
            .prefetch_related('phrase_translations')
            .order_by('phrase')
        )
        self.search = self.request.GET.get("search", False)
        if self.search:
            queryset = queryset.filter(
                Q(phrase__icontains=self.search)
                | Q(phrase_translations__translation__icontains=self.search)
            ).distinct()
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user_strengths = list(
            UserPhraseStrength.objects.filter(user=self.request.user)
        )
        strength_by_phrase_id = {us.phrase_id: us for us in user_strengths}
        learned_phrase_count = sum(1 for us in user_strengths if us.learned)

        # Get progress data on all phrases
        phrase_count = Phrase.objects.count()
        progress = round( (learned_phrase_count * 100) / phrase_count ) if phrase_count else 0   

        # Make a searchable dictionary of phrases with their related strengths and translations
        phrase_data = []
        for phrase in self.object_list:
            user_strength = strength_by_phrase_id.get(phrase.id)
            phrase_data.append({
                "phrase": phrase.phrase,
                "id": phrase.id,
                "language": phrase.language,
                "module": phrase.module,
                "module_id": phrase.module_id,
                "translations": [
                    translation.translation
                    for translation in phrase.phrase_translations.all()
                ],
                "learned": user_strength.learned if user_strength else False,
                "strength": user_strength.strength if user_strength else 0,
            })

        strength_total = sum(us.strength for us in user_strengths if us.learned)
        strength_data = {
            'learned': learned_phrase_count,
            'total': strength_total,
            'average': round(strength_total / learned_phrase_count) if learned_phrase_count > 0 else None,
        }

        context.update({
            'phrase_data': phrase_data,
            'profile': get_profile(self.request),
            'progress': progress,
            'search': self.search,
            'phrase_count': phrase_count,
            'strength_data': strength_data,
            'testing_view': None,
        })
        return context
    

class ModulesView(LoginRequiredMixin, ListView):
    """Displays all available and completed modules as button links to learning exercises"""

    model = Module
    template_name = 'frendj/modules.html'
    context_object_name = "modules"

    def get_queryset(self):
        queryset = super().get_queryset()
        self.search = self.request.GET.get("search", "").strip()
        unlearned_phrases = UserPhraseStrength.objects.filter(
            user=self.request.user,
            learned=False,
            phrase__module_id=OuterRef("pk"),
        )

        queryset = queryset.annotate(
            phrase_count=Count("phrases_in_module", distinct=True),
            learned_phrase_count=Count(
                "phrases_in_module__userphrasestrength",
                filter=Q(
                    phrases_in_module__userphrasestrength__user=self.request.user,
                    phrases_in_module__userphrasestrength__learned=True,
                ),
                distinct=True,
            ),
            progress=Cast(
                Round(
                    F("learned_phrase_count") * Value(100.0)
                    / NullIf(F("phrase_count"), Value(0))
                ),
                output_field=IntegerField(),
            ),
            total_strength=Sum(
                "phrases_in_module__userphrasestrength__strength",
                filter=Q(
                    phrases_in_module__userphrasestrength__user=self.request.user,
                    phrases_in_module__userphrasestrength__learned=True,
                ),
            ),
            strength=ExpressionWrapper(
                Round(
                    F("total_strength")
                    / NullIf(F("learned_phrase_count"), Value(0)),
                ),
                output_field=IntegerField(),
            ),
            has_unlearned_phrase=Exists(unlearned_phrases),
        ).order_by("name")

        if self.search:
            queryset = queryset.filter(
                Q(name__icontains=self.search)
                | Q(phrases_in_module__phrase__icontains=self.search)
            ).distinct()
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = get_profile(self.request)
        user_phrase_data = UserPhraseStrength.objects.filter(user=self.request.user)
        phrase_counts = user_phrase_data.aggregate(
            unlearned=Count("pk", filter=Q(learned=False)),
            learned=Count("pk", filter=Q(learned=True)),
        )
        total = phrase_counts["unlearned"] + phrase_counts["learned"]
        progress = round((phrase_counts["learned"] * 100) / total) if total else 0

        context.update({
            "profile": profile,
            "learned_phrase_count": phrase_counts["learned"],
            "progress": progress,
            "testing_view": None,
            "search": self.search,
        })
        return context


class LearnView(LoginRequiredMixin, View):
    """
    Test form. Prompts user to translate phrases from a learning module. Chooses
    random phrase one at a time. (Does not test accent and punctuation.)
    """

    form_class = TestForm
    template_name = 'frendj/learn.html'
    prev_card_sess_keys = [
        'user_phrase_strength_id',
        'phrase_id',
        'response_accuracy',
        'feedback_html',
        'xp_reward',
        'matched_translation'
    ]

    def get(self, request, pk):
        # Clear session data for previously tested phrase if present and get context
        clear_session_data(request, *self.prev_card_sess_keys)
        context = self.get_context_data(request, pk)

        # Show page or if no unlearned phrase is found, redirect to home page with completion message
        if context.get('user_phrase_strength') is None:
            return end_module(request, context['module'].name, context['module_strength'])
        return render(request, self.template_name, context)

    def get_context_data(self, request, pk, *, user_phrase_strength=None, form=None):
        module = get_object_or_404(Module, pk=pk)
        user_strength_data = UserPhraseStrength.objects.filter(
            user=request.user,
            phrase__module_id=pk,
        )
        counts = user_strength_data.aggregate(
            unlearned=Count('pk', filter=Q(learned=False)),
            learned_count=Count('pk', filter=Q(learned=True)),
            total=Count('pk'),
            total_module_strength=Sum('strength', filter=Q(learned=True)),
        )
        total_module_strength = counts['total_module_strength'] or 0
        avg_module_strength = (
            round(total_module_strength / counts['learned_count'])
            if counts['learned_count']
            else 0
        )
        module_progress = (
            round(counts['learned_count'] / counts['total'] * 100)
            if counts['total']
            else 0
        )
        context = {
            'profile': get_profile(request),
            'form': form or self.form_class(),
            'module': module,
            'phrase_count': counts['total'],
            'learned_count': counts['learned_count'],
            'unlearned_count': counts['unlearned'],
            'module_progress': module_progress,
            'module_strength': avg_module_strength,
        }

        # Select random unlearned phrase for testing. Save to session for access in POST
        if user_phrase_strength is None and counts['unlearned'] > 0:
            testable = user_strength_data.filter(
                learned=False,
                phrase__phrase_translations__isnull=False,
            ).distinct()
            user_phrase_strength = testable.order_by('?').first()

        if user_phrase_strength is not None:
            request.session.update({
                'user_phrase_strength_id': user_phrase_strength.id,
                'module_strength': avg_module_strength,
            })
            context.update({
                'user_phrase_strength': user_phrase_strength,
                'phrase': user_phrase_strength.phrase,
            })

        return context

    def post(self, request, pk):
        ups_id = request.session.get('user_phrase_strength_id')
        if ups_id is None:
            return redirect(reverse_lazy('frendj:learn', kwargs={'pk': pk}))

        form = self.form_class(request.POST)
        if not form.is_valid():
            user_phrase_strength = get_object_or_404(
                UserPhraseStrength,
                pk=ups_id,
                user=request.user,
                phrase__module_id=pk,
                learned=False,
            )
            context = self.get_context_data(
                request,
                pk,
                user_phrase_strength=user_phrase_strength,
                form=form,
            )
            return render(request, self.template_name, context)

        with transaction.atomic():
            user_phrase_strength = get_object_or_404(
                UserPhraseStrength.objects.select_for_update(),
                pk=ups_id,
                user=request.user,
                phrase__module_id=pk,
                learned=False,
            )
            translations = user_phrase_strength.phrase.phrase_translations.all()
            best_score, feedback_html, matched_translation = match_answer(form, translations)
            passed = best_score >= PASS_SCORE
            user_phrase_strength.record_score(best_score)
            if passed:
                Profile.objects.filter(user=request.user).update(xp=F('xp') + PLUS_5_XP)
            user_phrase_strength.learned = True
            user_phrase_strength.last_tested_at = timezone.now()
            user_phrase_strength.save()

        # Store session data for feedback view
        request.session.update({
            'phrase_id': user_phrase_strength.phrase.id,
            'response_accuracy': passed,
            'testing_view': 'frendj:learn',
            'feedback_html': feedback_html,
            'xp_reward': PLUS_5_XP if passed else None,
            'matched_translation': matched_translation,
        })
        return redirect(reverse_lazy('frendj:feedback'))


class BlockLearnView(LoginRequiredMixin, View):
    """
    Test form. Prompts user to reorder scattered set of blocks to form
    valid translation of phrase.
    """

    form_class = TestForm
    template_name = 'frendj/blocklearn.html'
    prev_card_sess_keys = [
        'user_phrase_strength_id',
        'phrase_id',
        'response_accuracy',
        'feedback_html',
        'xp_reward',
        'matched_translation'
    ]

    def get(self, request, pk):
        # Clear session data for previously tested phrase if present and get context
        clear_session_data(request, *self.prev_card_sess_keys)
        context = self.get_context_data(request, pk)

        # Show page or if no unlearned phrase is found, redirect to home page with completion message
        if context.get('user_phrase_strength') is None:
            return end_module(request, context['module'].name, context['module_strength'])
        return render(request, self.template_name, context)

    def get_context_data(self, request, pk, *, user_phrase_strength=None, form=None):
        module = get_object_or_404(Module, pk=pk)
        user_strength_data = UserPhraseStrength.objects.filter(
            user=request.user,
            phrase__module_id=pk,
        )
        counts = user_strength_data.aggregate(
            unlearned=Count('pk', filter=Q(learned=False)),
            learned_count=Count('pk', filter=Q(learned=True)),
            total=Count('pk'),
            total_module_strength=Sum('strength', filter=Q(learned=True)),
        )
        total_module_strength = counts['total_module_strength'] or 0
        avg_module_strength = (
            round(total_module_strength / counts['learned_count'])
            if counts['learned_count']
            else 0
        )
        module_progress = (
            round(counts['learned_count'] / counts['total'] * 100)
            if counts['total']
            else 0
        )
        context = {
            'profile': get_profile(request),
            'form': form or self.form_class(),
            'module': module,
            'phrase_count': counts['total'],
            'learned_count': counts['learned_count'],
            'unlearned_count': counts['unlearned'],
            'module_progress': module_progress,
            'module_strength': avg_module_strength,
        }

        # Select random unlearned phrase for testing. Save to session for access in POST
        if user_phrase_strength is None and counts['unlearned'] > 0:
            testable = user_strength_data.filter(
                learned=False,
                phrase__phrase_translations__isnull=False,
            ).distinct()
            user_phrase_strength = testable.order_by('?').first()

        if user_phrase_strength is not None:
            request.session.update({
                'user_phrase_strength_id': user_phrase_strength.id,
                'module_strength': avg_module_strength,
            })
            # Get translation words and distractors to shuffle in word bank.
            translation = user_phrase_strength.phrase.phrase_translations.first()
            translation_words = re.findall(r"\b[\w']+\b", translation.translation)
            distractors = get_distractors(translation.language)
            word_bank = translation_words + distractors
            shuffle(word_bank)
            context.update({
                'user_phrase_strength': user_phrase_strength,
                'word_bank': word_bank,
                'phrase': user_phrase_strength.phrase,
            })

        return context

    def post(self, request, pk):
        ups_id = request.session.get('user_phrase_strength_id')
        if ups_id is None:
            return redirect(reverse_lazy('frendj:blocks', kwargs={'pk': pk}))
        
        form = self.form_class(request.POST)
        if not form.is_valid():
            user_phrase_strength = get_object_or_404(
                UserPhraseStrength,
                pk=ups_id,
                user=request.user,
                phrase__module_id=pk,
                learned=False,
            )
            context = self.get_context_data(
                request,
                pk,
                user_phrase_strength=user_phrase_strength,
                form=form,
            )
            return render(request, self.template_name, context)

        with transaction.atomic():
            user_phrase_strength = get_object_or_404(
                UserPhraseStrength.objects.select_for_update(),
                pk=ups_id,
                user=request.user,
                phrase__module_id=pk,
                learned=False,
            )
            translations = user_phrase_strength.phrase.phrase_translations.all()
            best_score, feedback_html, matched_translation = match_answer(form, translations)
            passed = best_score >= PASS_SCORE
            user_phrase_strength.record_score(best_score)
            if passed:
                Profile.objects.filter(user=request.user).update(xp=F('xp') + PLUS_2_XP)
            user_phrase_strength.learned = True
            user_phrase_strength.last_tested_at = timezone.now()
            user_phrase_strength.save()
        
        # Store data in session for feedback view
        request.session.update({
            'phrase_id': user_phrase_strength.phrase.id,
            'response_accuracy': passed,
            'testing_view': 'frendj:blocks',
            'feedback_html': feedback_html,
            'xp_reward': PLUS_2_XP if passed else None,
            'matched_translation': matched_translation,
        })
        return redirect(reverse_lazy('frendj:feedback'))


class PracticeView(LoginRequiredMixin, TemplateView):
    """
    Test form. Prompts user to translate phrases one at a time. Selects user's
    weakest phrase each time. (Does not test accent and punctuation.)
    """

    form_class = TestForm
    template_name = 'frendj/practice.html'
    testing_view = 'frendj:practice'
    prev_card_sess_keys = [
        'phrase_id', 'response_accuracy', 'feedback_html', 'xp_reward', 'matched_translation'
    ]

    def get_next_phrase_strength(self, *, for_update=False):
        translated_phrases = Translation.objects.filter(
            phrase_id=OuterRef('phrase_id'),
        )
        strengths = UserPhraseStrength.objects.filter(
            user=self.request.user,
            learned=True,
        ).filter(Exists(translated_phrases))
        if for_update:
            strengths = strengths.select_for_update()
        return (
            strengths.select_related('phrase')
            .order_by('strength', 'pk')
            .first()
        )

    def get(self, request, *args, **kwargs):
        # Clear session data for previously tested phrase if present
        clear_session_data(request, *self.prev_card_sess_keys)

        # Store testing view in session for feedback view and initiate quiz counts
        if request.session.get('testing_view') !=  self.testing_view:
            request.session['testing_view'] = self.testing_view
        test_count = request.session.setdefault('test_count', RESET_TEST_COUNT)
        correct_count = request.session.setdefault('correct_count', RESET_SCORE)

        # End exercise after test count reaches set quiz length or there's no learned phrase
        if test_count > QUIZ_LENGTH:
            return end_quiz(request, self.__class__.__name__[:-4], correct_count)

        if self.get_next_phrase_strength() is None:
            return redirect(reverse_lazy('frendj:home'))

        return super().get(request, *args, **kwargs)

    def get_context_data(self, user_phrase_strength=None, **kwargs):
        context = super().get_context_data(**kwargs)
        test_count = self.request.session.get('test_count', RESET_TEST_COUNT)
        if user_phrase_strength is None:
            user_phrase_strength = self.get_next_phrase_strength()

        if 'form' not in context:
            context['form'] = self.form_class()

        context.update({
            'profile': get_profile(self.request),
            'phrase': user_phrase_strength.phrase,
            'testing_view': self.testing_view,
            'test_count': f"Card {test_count} of {QUIZ_LENGTH}",
            'progress': round( ( (test_count - 1) / QUIZ_LENGTH) * 100 ),
        })

        return context

    def post(self, request, *args, **kwargs):
        if request.session.get('testing_view') !=  self.testing_view:
            request.session['testing_view'] = self.testing_view
        request.session.setdefault('test_count', RESET_TEST_COUNT)
        request.session.setdefault('correct_count', RESET_SCORE)

        form = self.form_class(request.POST)
        if not form.is_valid():
            user_phrase_strength = self.get_next_phrase_strength()
            if user_phrase_strength is None:
                return redirect(reverse_lazy('frendj:home'))
            return self.render_to_response(
                self.get_context_data(
                    form=form,
                    user_phrase_strength=user_phrase_strength,
                )
            )

        with transaction.atomic():
            user_phrase_strength = self.get_next_phrase_strength(for_update=True)
            if user_phrase_strength is None:
                return redirect(reverse_lazy('frendj:home'))
            translations = user_phrase_strength.phrase.phrase_translations.all()
            best_score, feedback_html, matched_translation = match_answer(form, translations)
            passed = best_score >= PASS_SCORE
            user_phrase_strength.record_score(best_score)
            if passed:
                Profile.objects.filter(user=request.user).update(xp=F('xp') + PLUS_5_XP)
                request.session['correct_count'] = request.session.get('correct_count', 0) + 1
            user_phrase_strength.last_tested_at = timezone.now()
            user_phrase_strength.save()
        
        # Store data in session for feedback view and increment test count
        request.session.update({
            'phrase_id': user_phrase_strength.phrase.id,
            'response_accuracy': passed,
            'feedback_html': feedback_html,
            'xp_reward': PLUS_5_XP if passed else None,
            'test_count': request.session.get('test_count', RESET_TEST_COUNT) + 1,
            'matched_translation': matched_translation,
        })
        return redirect(reverse_lazy('frendj:feedback'))


class ReviewView(LoginRequiredMixin, TemplateView):
    """
    Test form. Prompts user to translate phrases one at a time. Selects phrase not 
    seen by user in longest time. (Does not test accent and punctuation.)
    """

    form_class = TestForm
    template_name = 'frendj/review.html'
    testing_view = 'frendj:review'
    prev_card_sess_keys = [
        'phrase_id', 'response_accuracy', 'feedback_html', 'xp_reward', 'matched_translation'
    ]

    def get_next_phrase_strength(self, *, for_update=False):
        translated_phrases = Translation.objects.filter(
            phrase_id=OuterRef('phrase_id'),
        )
        strengths = UserPhraseStrength.objects.filter(
            user=self.request.user,
            learned=True,
            last_tested_at__isnull=False,
        ).filter(Exists(translated_phrases))
        if for_update:
            strengths = strengths.select_for_update()
        return (
            strengths.select_related('phrase')
            .order_by('last_tested_at', 'pk')
            .first()
        )

    def get(self, request, *args, **kwargs):
        # Clear session data for previously tested phrase if present
        clear_session_data(request, *self.prev_card_sess_keys)

        # Store testing view in session for feedback view and initiate quiz counts
        if request.session.get('testing_view') !=  self.testing_view:
            request.session['testing_view'] = self.testing_view
        test_count = request.session.setdefault('test_count', RESET_TEST_COUNT)
        correct_count = request.session.setdefault('correct_count', RESET_SCORE)

        # End exerice after test count reaches set quiz length or there's no learned phrase
        if test_count > QUIZ_LENGTH:
            return end_quiz(request, self.__class__.__name__[:-4], correct_count)

        # Select question or redirect if not abailable. Add context.
        if self.get_next_phrase_strength() is None:
            return redirect(reverse_lazy('frendj:home'))

        return super().get(request, *args, **kwargs)

    def get_context_data(self, user_phrase_strength=None, **kwargs):
        context = super().get_context_data(**kwargs)
        test_count = self.request.session.get('test_count', RESET_TEST_COUNT)
        if user_phrase_strength is None:
            user_phrase_strength = self.get_next_phrase_strength()

        if 'form' not in context:
            context['form'] = self.form_class()

        context.update({
            'profile': get_profile(self.request),
            'phrase': user_phrase_strength.phrase,
            'testing_view': self.testing_view,
            'test_count': f"Card {test_count} of {QUIZ_LENGTH}",
            'progress': round( ( (test_count - 1) / QUIZ_LENGTH) * 100 ),
        })
        return context

    def post(self, request, *args, **kwargs):
        if request.session.get('testing_view') !=  self.testing_view:
            request.session['testing_view'] = self.testing_view
        request.session.setdefault('test_count', RESET_TEST_COUNT)
        request.session.setdefault('correct_count', RESET_SCORE)

        form = self.form_class(request.POST)
        if not form.is_valid():
            user_phrase_strength = self.get_next_phrase_strength()
            if user_phrase_strength is None:
                return redirect(reverse_lazy('frendj:home'))
            return self.render_to_response(
                self.get_context_data(
                    form=form,
                    user_phrase_strength=user_phrase_strength,
                )
            )

        with transaction.atomic():
            user_phrase_strength = self.get_next_phrase_strength(for_update=True)
            if user_phrase_strength is None:
                return redirect(reverse_lazy('frendj:home'))
            translations = user_phrase_strength.phrase.phrase_translations.all()
            best_score, feedback_html, matched_translation = match_answer(form, translations)
            passed = best_score >= PASS_SCORE
            user_phrase_strength.record_score(best_score)
            if passed:
                Profile.objects.filter(user=request.user).update(xp=F('xp') + PLUS_5_XP)
                request.session['correct_count'] = request.session.get('correct_count', 0) + 1
            user_phrase_strength.last_tested_at = timezone.now()
            user_phrase_strength.save()

        # Store data in session for feedback view and increment test count
        request.session.update({
            'phrase_id': user_phrase_strength.phrase.id,
            'response_accuracy': passed,
            'feedback_html': feedback_html,
            'xp_reward': PLUS_5_XP if passed else None,
            'test_count': request.session.get('test_count', RESET_TEST_COUNT) + 1,
            'matched_translation': matched_translation,
        })
        return redirect(reverse_lazy('frendj:feedback'))


class AccentView(LoginRequiredMixin, TemplateView):
    """
    Rigorous test form. Prompts user to translate phrases one at a time. Selects
    phrase randomly. Tests accent and punctuation.
    """

    form_class = TestForm
    template_name = 'frendj/accent.html'
    testing_view = 'frendj:accent'
    prev_card_sess_keys = [
        'user_phrase_strength_id',
        'phrase_id', 
        'response_accuracy',
        'feedback_html',
        'xp_reward',
        'matched_translation'
    ]

    def get_next_phrase_strength(self, *, for_update=False):
        if not hasattr(self, '_user_phrase_strength'):
            phrase_id = self.request.session.get('user_phrase_strength_id')

            qs = (
                UserPhraseStrength.objects
                    .filter(
                        user=self.request.user,
                        learned=True,
                    )
                    .select_related('phrase')
                    .filter(
                        Exists(
                            Translation.objects.filter(
                                phrase_id=OuterRef('phrase_id'),
                            )
                        )
                    )
            )
            if for_update:
                qs = qs.select_for_update()

            if phrase_id is not None:
                # POST (or context rendering after an invalid POST)
                # retrieve the exact row selected by GET.
                self._user_phrase_strength = qs.filter(pk=phrase_id).first()
            else:
                # New card: choose once, then persist its ID for POST.
                self._user_phrase_strength = qs.order_by('?').first()
                if self._user_phrase_strength is not None:
                    self.request.session['user_phrase_strength_id'] = (
                        self._user_phrase_strength.pk
                    )
        return self._user_phrase_strength

    def get(self, request, *args, **kwargs):
        # Clear session data for previously tested phrase if present
        clear_session_data(request, *self.prev_card_sess_keys)

        # Store testing view in session for feedback view and initiate quiz counts
        if request.session.get('testing_view') !=  self.testing_view:
            request.session['testing_view'] = self.testing_view
        test_count = request.session.setdefault('test_count', RESET_TEST_COUNT)
        correct_count = request.session.setdefault('correct_count', RESET_SCORE)

        # Select and save phrase data to context and session for access in POST
        self.get_next_phrase_strength()

        # End exercise after test count reaches the quiz length or there's no learned phrase
        if test_count > QUIZ_LENGTH:
            return end_quiz(request, self.__class__.__name__[:-4], correct_count)

        # Select question or redirect if not available. Add context.
        if self.get_next_phrase_strength() is None:
            return redirect(reverse_lazy('frendj:home'))

        return super().get(request, *args, **kwargs)

    def get_context_data(self, user_phrase_strength=None, **kwargs):
        context = super().get_context_data(**kwargs)
        test_count = self.request.session.get('test_count', RESET_TEST_COUNT)
        if user_phrase_strength is None:
            user_phrase_strength = self.get_next_phrase_strength()

        if 'form' not in context:
            context['form'] = self.form_class()
        
        context.update({
            'profile': get_profile(self.request),
            'user_phrase_strength': user_phrase_strength,
            'phrase': user_phrase_strength.phrase,
            'testing_view': self.testing_view,
            'test_count': f"Card {test_count} of {QUIZ_LENGTH}",
            'progress': round( ( (test_count - 1) / QUIZ_LENGTH) * 100 ),
        })
        return context
    
    def post(self, request):
        if request.session.get('testing_view') !=  self.testing_view:
            request.session['testing_view'] = self.testing_view
        request.session.setdefault('test_count', RESET_TEST_COUNT)
        request.session.setdefault('correct_count', RESET_SCORE)

        form = self.form_class(request.POST)
        if not form.is_valid():
            user_phrase_strength = self.get_next_phrase_strength()
            if user_phrase_strength is None:
                return redirect(reverse_lazy('frendj:home'))
            return self.render_to_response(
                self.get_context_data(
                    form=form,
                    user_phrase_strength=user_phrase_strength,
                )
            )

        raw_answer = form.cleaned_data['answer'].strip()
        normalized_answer = unicodedata.normalize(
            'NFC',
            html.unescape(raw_answer),
        ).casefold()

        # Record the attempt. Add points if the exact-answer test passes.
        with transaction.atomic():
            user_phrase_strength = self.get_next_phrase_strength(for_update=True)
            if user_phrase_strength is None:
                return redirect(reverse_lazy('frendj:home'))
            translations = list(user_phrase_strength.phrase.phrase_translations.all())

            matched_translation = None
            best_score = UNASSESSED_SCORE
            passed = UNASSESSED_ACCURACY

            for translation in translations:
                test_translation = translation.translation
                score = eval_answer(raw_answer, test_translation)
                normalized_translation = unicodedata.normalize(
                    'NFC',
                    html.unescape(test_translation),
                ).casefold()
                if normalized_answer == normalized_translation:
                    passed = True
                    matched_translation = translation.translation
                if score > best_score:
                    best_score = score
                    if matched_translation is None:
                        matched_translation = test_translation

            if passed:
                request.session['correct_count'] += 1
            elif matched_translation is None:
                matched_translation = translations[0].translation

            feedback_html = feedback(raw_answer, matched_translation)
            user_phrase_strength.record_score(best_score)
            if passed:
                Profile.objects.filter(user=request.user).update(xp=F('xp') + PLUS_9_XP)
            user_phrase_strength.last_tested_at = timezone.now()
            user_phrase_strength.save()

        # Store data in session for feedback view and increment test count
        test_count = request.session['test_count'] + 1
        request.session.update({
            'phrase_id': user_phrase_strength.phrase.id,
            'raw_answer': raw_answer,
            'response_accuracy': passed,
            'feedback_html': feedback_html,
            'xp_reward': PLUS_9_XP if passed else None,
            'test_count': test_count,
            'matched_translation': matched_translation,
        })

        # Redirect to feedback if post succeeds
        return redirect(reverse_lazy('frendj:feedback'))


class FeedbackView(LoginRequiredMixin, TemplateView):
    """Displays feedback on user translation accuracy and points earned."""
    
    template_name = 'frendj/feedback.html'
    module_views = {'frendj:learn', 'frendj:blocks'}
    quiz_views = {'frendj:practice', 'frendj:review', 'frendj:accent'}
    supported_views = module_views | quiz_views

    def get(self, request, *args, **kwargs):
        testing_view = request.session.get('testing_view')
        phrase_id = request.session.get('phrase_id')

        if (
            testing_view not in self.supported_views
            or phrase_id is None
            or (
                testing_view in self.quiz_views
                and 'test_count' not in request.session
            )
        ):
            return redirect(reverse_lazy('frendj:home'))

        return super().get(request, *args, **kwargs)

    def _add_module_quiz_context(self, request, module_id):
        stats = (
            Phrase.objects
                .filter(module_id=module_id)
                .aggregate(
                    module_phrase_count=Count('pk', distinct=True),
                    learned_count=Count(
                        'userphrasestrength__pk',
                        filter=Q(
                            userphrasestrength__user=request.user,
                            userphrasestrength__learned=True,
                        ),
                        distinct=True
                    ),
            )
        )
        
        phrases = stats['module_phrase_count']
        learned_count = stats['learned_count']

        return {
            'phrases': phrases,
            'learned_count': learned_count,
            'unlearned_count': phrases - learned_count,
            'progress': round( (learned_count / phrases) * 100 ) if phrases > 0 else 0,
            'test_count': None,
        }

    def _add_count_quiz_context(self, request):
        test_count = request.session.get('test_count', RESET_TEST_COUNT)
        try:
            test_count = int(test_count)
        except (TypeError, ValueError):
            test_count = RESET_TEST_COUNT

        completed_cards = min(max(0, test_count - 1), QUIZ_LENGTH)
        progress = round((completed_cards / QUIZ_LENGTH) * 100)
        return {
            'phrases': None,
            'learned_count': None,
            'unlearned_count': None,
            'progress': progress,
            'test_count': f"Card {completed_cards} of {QUIZ_LENGTH}",
        }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        testing_view = self.request.session.get('testing_view')
        phrase = get_object_or_404(
            Phrase,
            pk=self.request.session.get('phrase_id'),
        )
        translations = list(phrase.phrase_translations.all())
        matched_translation = self.request.session.get('matched_translation')
        if not matched_translation and translations:
            matched_translation = translations[0].translation

        # Module progress for LearnView only; quiz progress for all the others
        if testing_view in self.module_views:
            data = self._add_module_quiz_context(self.request, phrase.module_id)
        else:
            data = self._add_count_quiz_context(self.request)

        context.update({
            'testing_view': testing_view,
            'profile': get_profile(self.request),
            'phrase': phrase,
            'module': phrase.module,
            'raw_answer': self.request.session.get('raw_answer'),
            'response_accuracy': self.request.session.get('response_accuracy'),
            'feedback_html': self.request.session.get('feedback_html'),
            'xp_reward': self.request.session.get('xp_reward'),
            'translations': translations,
            'matched_translation': matched_translation,
            'test_count': data['test_count'],
            'learned_count': data['learned_count'],
            'unlearned_count': data['unlearned_count'],
            'progress': data['progress'],
            'phrase_count': data['phrases'],
            'module_strength': self.request.session.get('module_strength', None),
        })

        return context