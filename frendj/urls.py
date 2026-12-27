from django.urls import path
from . import views

app_name = 'frendj'
urlpatterns = [
    # Home page
    path('', views.Home.as_view(), name='home'),

    # Dictionary view
    path('glossary', views.GlossaryView.as_view(), name='glossary'),

    # Modules view
    path('modules', views.ModulesView.as_view(), name='modules'),

    # Learn new phrases
    path('learn/<int:pk>', views.LearnView.as_view(), name='learn'),

    # Learn phrases joining word tiles (drag and drop)
    path('tiles/<int:pk>', views.TileLearnView.as_view(), name='tiles'),

    # Practice weakest phrases
    path('practice',views.PracticeView.as_view(), name='practice'),

    # Practice weakest phrases with tiles (drag and drop)
    path('tilepractice', views.TilePracticeView.as_view(), name='tilepractice'),

    # Review phrases not seen for the longest time
    path('review', views.ReviewView.as_view(), name='review'),

    # Review phrases not seen for the longest time with tiles (drag and drop)
    path('tilereview', views.TileReviewView.as_view(), name='tilereview'),

    # Practice correct accent translations
    path('accent', views.AccentView.as_view(), name='accent'),

    # Feedback page for practice, review and accent practice views
    path('feedback', views.FeedbackView.as_view(), name='feedback'),
]