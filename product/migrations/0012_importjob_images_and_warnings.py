from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("product", "0011_relatedproduct"),
    ]

    operations = [
        migrations.AddField(
            model_name="importjob",
            name="image_zip",
            field=models.FileField(
                blank=True,
                null=True,
                upload_to="import_job_images/%Y/%m/",
            ),
        ),
        migrations.AddField(
            model_name="importjob",
            name="images_total",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="importjob",
            name="images_matched",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="importjob",
            name="images_attached",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="importjob",
            name="unmatched_images",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="importjob",
            name="warnings",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
