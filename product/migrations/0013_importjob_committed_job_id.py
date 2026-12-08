from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("product", "0012_importjob_images_and_warnings"),
    ]

    operations = [
        migrations.AddField(
            model_name="importjob",
            name="committed_job_id",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
