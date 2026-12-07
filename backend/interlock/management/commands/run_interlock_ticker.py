"""Durable, non-blocking 200ms background deadline ticker & crash-recovery daemon.

Replaces blocking `sleep()` inside HTTP handlers and avoids distributed Celery countdown races.
Evaluates YELLOW (5s), ALL_RED (2s), PLC ACK timeouts, delayed ACKs, and manual override expiry
under PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED`.
"""

from __future__ import annotations

import logging
import signal
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from interlock.services import InterlockApplicationService

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Runs the non-blocking 200ms interlock deadline ticker and startup crash recovery."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--interval-ms",
            type=int,
            default=200,
            help="Tick interval in milliseconds (default: 200ms).",
        )
        parser.add_argument(
            "--once",
            action="store_true",
            help="Run crash recovery and a single tick pass, then exit (for testing).",
        )

    def handle(self, *args, **options) -> None:
        interval_sec = max(0.05, options["interval_ms"] / 1000.0)
        run_once = options["once"]
        running = True

        def _handle_stop(signum, frame):
            nonlocal running
            self.stdout.write("Shutting down interlock ticker gracefully...")
            running = False

        signal.signal(signal.SIGINT, _handle_stop)
        signal.signal(signal.SIGTERM, _handle_stop)

        InterlockApplicationService.seed_default_junctions()
        recovered = InterlockApplicationService.recover_after_crash()
        self.stdout.write(
            self.style.SUCCESS(
                f"Interlock ticker online (interval={options['interval_ms']}ms, "
                f"mid-transition crash recoveries={recovered})."
            )
        )

        if run_once:
            InterlockApplicationService.tick_all_junctions()
            return

        while running:
            started = time.monotonic()
            try:
                close_old_connections()
                InterlockApplicationService.tick_all_junctions()
            except Exception as exc:  # pragma: no cover - keep worker alive on transient DB hiccup
                logger.exception("Ticker iteration error: %s", exc)
                close_old_connections()

            elapsed = time.monotonic() - started
            sleep_for = max(0.02, interval_sec - elapsed)
            time.sleep(sleep_for)
