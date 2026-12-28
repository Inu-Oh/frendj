from django import forms

from .models import Module, UserPhraseStrength


class ModuleForm(forms.ModelForm):
    class Meta:
        model = Module
        fields = ['name', 'level']
        widgets = {
            'name': forms.TextInput(attrs={'placeholder': 'Module Name'}),
            'level': forms.Select(),
        }


class PhraseStrengthForm(forms.ModelForm):
    class Meta:
        model = UserPhraseStrength
        fields = []


class TestForm(forms.Form):
    answer = forms.CharField(
        required=True,
        max_length=248,
        min_length=1,
        strip=True,
        label='',
        widget=forms.TextInput(
            attrs={
                'autofocus': True,
                'autocomplete': 'off',
                'placeholder': ' ...',
                'style': 'height: 5vh; font-size: x-large;'
        }))