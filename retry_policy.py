import re

from yml_placeholders import is_marker_validation_error


RECOVERABLE_FILE_ATTEMPTS = 3
RECOVERABLE_FILE_RETRY_BASE_DELAY = 15
RECOVERABLE_FILE_RETRY_MAX_DELAY = 60
OLLAMA_TRANSIENT_RETRY_BASE_DELAY = 5
OLLAMA_TRANSIENT_RETRY_MAX_DELAY = 30
OLLAMA_VALIDATION_RETRY_DELAY = 2

TRANSIENT_OLLAMA_PATTERNS = (
    "urlopen error",
    "connection refused",
    "connection reset",
    "connection aborted",
    "timed out",
    "timeout",
    "remote end closed connection",
    "forcibly closed",
    "broken pipe",
    "incomplete read",
    "temporarily unavailable",
    "internal server error",
    "server error",
    "service unavailable",
    "bad gateway",
    "gateway timeout",
    "http error 500",
    "http error 502",
    "http error 503",
    "http error 504",
    "llama runner process has terminated",
    "runner process has terminated",
    "process has terminated",
    "process exited",
    "exit status",
    "no such host",
    "actively refused",
    "winerror 10053",
    "winerror 10054",
    "winerror 10061",
)

NON_ITEM_SYSTEMIC_PATTERNS = (
    "http error",
    "model not found",
    "not found",
)


def retry_error_fingerprint(error):
    return re.sub(r"\s+", " ", str(error)).strip().lower()


class RetryFailureTracker:
    def __init__(self):
        self._counts = {}

    def count(self, error):
        return self._counts.get(retry_error_fingerprint(error), 0)

    def record(self, error):
        fingerprint = retry_error_fingerprint(error)
        self._counts[fingerprint] = self._counts.get(fingerprint, 0) + 1
        return self._counts[fingerprint]


def is_transient_ollama_failure(error):
    message = str(error).lower()
    return any(pattern in message for pattern in TRANSIENT_OLLAMA_PATTERNS)


def is_systemic_ollama_failure(error):
    message = str(error).lower()
    return is_transient_ollama_failure(error) or any(
        pattern in message for pattern in NON_ITEM_SYSTEMIC_PATTERNS
    )


def ollama_attempt_retry_delay(error, attempt):
    if is_transient_ollama_failure(error):
        return min(
            OLLAMA_TRANSIENT_RETRY_BASE_DELAY * attempt,
            OLLAMA_TRANSIENT_RETRY_MAX_DELAY,
        )
    return OLLAMA_VALIDATION_RETRY_DELAY


def recoverable_file_retry_delay(attempt):
    return min(
        RECOVERABLE_FILE_RETRY_BASE_DELAY * attempt,
        RECOVERABLE_FILE_RETRY_MAX_DELAY,
    )


def can_retry_file_after_error(error, file_attempt, recoverable_attempts=RECOVERABLE_FILE_ATTEMPTS):
    return is_transient_ollama_failure(error) and file_attempt < recoverable_attempts


def should_skip_file_after_recovery(error, file_attempt, recoverable_attempts=RECOVERABLE_FILE_ATTEMPTS):
    return is_transient_ollama_failure(error) and file_attempt >= recoverable_attempts


def should_split_batch_after_repeated_marker_error(error, batch_size, attempt, retries, repeated_count):
    return (
        is_marker_validation_error(error)
        and batch_size > 1
        and attempt < retries
        and repeated_count >= 2
    )
