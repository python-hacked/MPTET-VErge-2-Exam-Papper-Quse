from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('quiz', '0005_userprofile_admin_role'),
    ]

    operations = [
        migrations.AddField(
            model_name='questionpaper',
            name='exam_name',
            field=models.CharField(blank=True, default='', max_length=120),
        ),
        migrations.AddField(
            model_name='questionpaper',
            name='is_predicted',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='questionpaper',
            name='prediction_note',
            field=models.TextField(blank=True, default=''),
        ),
    ]
