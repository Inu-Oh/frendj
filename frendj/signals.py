from datetime import timedelta

from django.contrib.auth.signals import user_logged_in
from django.db.models import F, Value
from django.db.models.functions import Greatest, ExtractDay
from django.dispatch import receiver
from django.utils import timezone

from .models import UserPhraseStrength


@receiver(user_logged_in)
def decay_learned_strength(sender, request, user, **kwargs):
    now = timezone.now()
    UserPhraseStrength.objects.filter(
        learned=True,
        user=user,
        updated_at__lt=now - timedelta(days=1),
    ).update(
        strength=Greatest(
            Value(0),
            F('strength') - ExtractDay(now - F('updated_at'))
        ),
        updated_at=now
    )