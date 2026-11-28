from django.core.management.base import BaseCommand

from orders.services import expire_reservations


class Command(BaseCommand):
    help = "Expire stock reservations whose hold window has passed."

    def handle(self, *args, **options):
        count = expire_reservations()
        self.stdout.write(
            self.style.SUCCESS(f"Expired {count} stock reservation(s).")
        )
