# SPDX-License-Identifier: GPL-2.0-or-later
"""Disposal of short-lived executable controls after the child has exited."""
import time


def clean_controls(tmp):
    # On Windows the image can still be locked after the child exits.
    # Retry only this test's directory cleanup, never compilation or execution.
    for delay in (0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6):
        try:
            tmp.cleanup()
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 145):
                raise
            time.sleep(delay)
    tmp.cleanup()
