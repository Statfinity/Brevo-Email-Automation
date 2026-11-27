"""Cloud Functions entry points.

Cloud Functions Gen2 loads this `main.py` at the source root and runs the
function named in `--entry-point` at deploy time.

Two entry points are exposed from the same code:

  * `handle_request`        -> main CF, scheduled daily (reminders 4 PM PT,
                               quotes 9 AM PT).
  * `handle_retry_request`  -> retry CF, scheduled hourly; re-attempts
                               FAILED rows until `MAX_RETRIES` is reached.

Both call the same underlying flow; the separation is only operational
(different schedulers, different logs in Cloud Logging).
"""

from brevo_sender.main import handle_request, handle_retry_request  # noqa: F401
