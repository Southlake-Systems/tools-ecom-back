from celery import shared_task
from django.utils import timezone

from ..models.import_job import ImportJob
from ..excel.import_engine import ImportFileError, parse_file, run_import
from ..excel.import_images import attach_images_to_job


@shared_task(bind=True, max_retries=2)
def run_import_job(self, job_id: int):
    try:
        job = ImportJob.objects.get(pk=job_id)
    except ImportJob.DoesNotExist:
        return

    job.status = ImportJob.Status.PROCESSING
    job.started_at = timezone.now()
    job.save(update_fields=["status", "started_at"])

    try:
        with job.file.open("rb") as fh:
            df = parse_file(fh, job.original_name)

        job.total_rows = len(df)
        job.save(update_fields=["total_rows"])

        summary = run_import(df, job=job, dry_run=job.dry_run)

        job.created_count = summary["created"]
        job.updated_count = summary["updated"]
        job.failed_count = summary["failed"]
        job.results = summary["results"]
        job.errors = summary["errors"]
        job.rows_processed = len(df)

        warnings: list[str] = []

        if summary.get("new_brands"):
            verb = "will be created" if job.dry_run else "created"
            warnings.append(
                f"New brands {verb}: "
                + ", ".join(summary["new_brands"])
                + ". Check the spelling if that was not intended."
            )

        # Photos are attached only when real products exist.  A preview just
        # tells staff that the ZIP is ready for the confirm step.
        if job.image_zip:
            if job.dry_run:
                warnings.append(
                    "Photos are attached when you confirm this preview."
                )
            else:
                try:
                    stats = attach_images_to_job(job)
                    if stats["images_total"] and not stats["images_matched"]:
                        warnings.append(
                            "No photos matched any product. Name each file after "
                            "the SKU, supplier code or product name."
                        )
                except Exception as exc:
                    warnings.append(f"Products were imported, but photos failed: {exc}")

        job.status = ImportJob.Status.DONE
        job.warnings = warnings
        job.completed_at = timezone.now()
        job.save()

    except ImportFileError as exc:
        # A malformed file will fail identically on every retry.
        job.status = ImportJob.Status.FAILED
        job.errors = [{"error": str(exc)}]
        job.warnings = []
        job.completed_at = timezone.now()
        job.save(update_fields=["status", "errors", "warnings", "completed_at"])
        return

    except Exception as exc:
        job.status = ImportJob.Status.FAILED
        job.errors = [{"error": str(exc)}]
        job.completed_at = timezone.now()
        job.save(update_fields=["status", "errors", "completed_at"])
        raise self.retry(exc=exc, countdown=30)
