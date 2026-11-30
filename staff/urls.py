from django.urls import path
from . import views

app_name = 'staff'
urlpatterns = [
     # Main page for content admins to navigate adding and editing content
     path('', views.StaffMenuView.as_view(), name='manage_content'),

     # Add new modules, phrases, translations and distractors
     path('add_module', views.CreateModuleView.as_view(), name='add_module'),
     path('module/<int:pk>/add_phrase', views.CreatePhraseView.as_view(), name='add_phrase'),
     path('phrase/<int:pk>/add_translation',
          views.CreateTranslationView.as_view(), name='add_translation'),
     path('add_distractor', views.CreateDistractorView.as_view(), name='add_distractor'),

     # Edit modules, phrases and translations
     path('edit_module/<int:pk>', views.UpdateModuleView.as_view(), name='edit_module'),
     path('edit_phrase/<int:pk>', views.UpdatePhraseView.as_view(), name='edit_phrase'),
     path('edit_translation/<int:pk>', views.UpdateTranslationView.as_view(),name='edit_translation'),
     path('edit_distractor/<int:pk>', views.UpdateDistractorView.as_view(), name='edit_distractor'),

     # Mass add / update modules, phrases and translations from CSV to DB
     path('phrase_csv_test', views.PhraseCsvTestView.as_view(), name='phrase_csv_test'),
     path('phrase_import', views.PhraseCsvImportView.as_view(), name='phrase_import'),

     # Mass add / update distractors from CSV to DB
     path('distractor_csv_test', views.DistractorCsvTestView.as_view(), name='distractor_csv_test'),
     path('distractor_import', views.DistractorCsvImportView.as_view(), name='distractor_import'),
]