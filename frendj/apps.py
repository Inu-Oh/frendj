from django.apps import AppConfig


class FrendjConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'frendj'

    def ready(self):
        from . import signals # noqa: F401
