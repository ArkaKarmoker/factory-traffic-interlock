"""Idempotent seed command initializing Junction A on container boot."""

from django.core.management.base import BaseCommand

from interlock.services import InterlockApplicationService


class Command(BaseCommand):
    help = "Idempotently creates Junction A if not already present."

    def handle(self, *args, **options) -> None:
        InterlockApplicationService.seed_default_junctions()
        self.stdout.write(self.style.SUCCESS("Verified default factory junctions (junction-a)."))
