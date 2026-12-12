from django.db import migrations, models


def seed_scores(apps, schema_editor):
    UserPhraseStrength = apps.get_model("frendj", "UserPhraseStrength")
    database = schema_editor.connection.alias
    trackers = UserPhraseStrength.objects.using(database).only("pk", "strength")

    for tracker in trackers.iterator():
        tracker.scores = [tracker.strength]
        tracker.save(using=database, update_fields=["scores"])


class Migration(migrations.Migration):

    dependencies = [
        ("frendj", "0006_alter_translation_phrase"),
    ]

    operations = [
        migrations.AddField(
            model_name="userphrasestrength",
            name="scores",
            field=models.JSONField(default=list),
        ),
        migrations.RunPython(seed_scores, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="userphrasestrength",
            name="correct",
        ),
    ]
