from celery import shared_task
from django.utils import timezone

from ..imports.commit import run_commit
from ..models.catalog_import import CatalogImportJob


@shared_task(bind=True, max_retries=0)
def commit_catalog_import(self, job_id: int):
    """Commit a previewed catalogue import.

    The commit is idempotent (products are matched by ``catalog_key`` /
    ``supplier_code``), so re-running the task after a worker crash updates the
    same products instead of creating duplicates.
    """
    try:
        job = CatalogImportJob.objects.get(pk=job_id)
    except CatalogImportJob.DoesNotExist:
        return {"error": "Import job not found"}

    if job.status == CatalogImportJob.Status.DONE:
        return {
            "created": job.created_count,
            "updated": job.updated_count,
            "failed": job.failed_count,
        }

    job.completed_at = None
    job.save(update_fields=["completed_at"])
    return run_commit(job)


@shared_task
def mark_stale_import_failed(job_id: int):
    """Safety net for a worker that died mid-commit."""
    updated = CatalogImportJob.objects.filter(
        pk=job_id, status=CatalogImportJob.Status.COMMITTING
    ).update(
        status=CatalogImportJob.Status.FAILED,
        errors=[{"error": "Import worker stopped unexpectedly. Re-run the commit."}],
        completed_at=timezone.now(),
    )
    return updated
