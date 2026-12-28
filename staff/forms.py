from django import forms

from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Field

from frendj.models import Distractor, Module, Phrase, Translation


class DistractorForm(forms.ModelForm):
    class Meta:
        model = Distractor
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super(DistractorForm, self).__init__(*args, **kwargs)
        self.fields['word'].label = "Word "
        self.fields['language'].label = "Language "
        self.fields['core_vocab'].label = "Is this a core vocabulary word? If yes, check the box."


class ModuleForm(forms.ModelForm):
    class Meta:
        model = Module
        fields = ['name', 'level']
    
    def __init__(self, *args, **kwargs):
        super(ModuleForm, self).__init__(*args, **kwargs)
        self.fields['name'].label = "Module name "
        self.fields['level'].label = "Difficulty level "


class CreatePhraseForm(forms.ModelForm):
    class Meta:
        model = Phrase
        fields = ['phrase', 'language']
        widgets = {
            'phrase': forms.Textarea(attrs={'cols': 80, 'rows': 3}),
        }
    
    def __init__(self, *args, **kwargs):
        super(CreatePhraseForm, self).__init__(*args, **kwargs)
        self.fields['phrase'].label = "Phrase "
        self.fields['language'].label = "Language of phrase "


class CreateTranslationForm(forms.ModelForm):
    class Meta:
        model = Translation
        fields = ['translation']
        widgets = {
            'translation': forms.Textarea(attrs={'cols': 80, 'rows': 3}),
        }
    
    def __init__(self, *args, **kwargs):
        super(CreateTranslationForm, self).__init__(*args, **kwargs)
        self.fields['translation'].label = "Translation "


class UpdatePhraseForm(forms.ModelForm):
    class Meta:
        model = Phrase
        fields = ['phrase', 'module', 'language']
    
    def __init__(self, *args, **kwargs):
        super(UpdatePhraseForm, self).__init__(*args, **kwargs)
        self.fields['phrase'].label = "Phrase "
        self.fields['module'].label = "Option to move to another module "
        self.fields['language'].label = "Language of phrase "


class UpdateTranslationForm(forms.ModelForm):
    class Meta:
        model = Translation
        fields = ['translation', 'phrase']

    def __init__(self, *args, **kwargs):
        super(UpdateTranslationForm, self).__init__(*args, **kwargs)
        self.fields['translation'].label = "Translation "
        self.fields['phrase'].label = "Option to reassign translation to another phrase "


class CsvSubmitForm(forms.Form):
    widgets = {'any_field': forms.HiddenInput(),}


class PhraseTestForm(forms.Form):
    delete_missing = forms.BooleanField(
        required=False,
        label=(
            "Delete phrases whose IDs are not listed in the import CSV and "
            "modules not referenced by any CSV row"
        ),
        widget=forms.CheckboxInput(attrs={"class": "larger-checkbox"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.form_method = "post"


class DistractorTestForm(forms.Form):
    delete_missing = forms.BooleanField(
        required=False,
        label="Delete distractors whose IDs are not listed in the import CSV",
        widget=forms.CheckboxInput(attrs={"class": "larger-checkbox"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.form_method = "post"