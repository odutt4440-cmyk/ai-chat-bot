"""
utils/logging.py — Logging setup with sensitive-data redaction.
"""
import logging
import re


class SensitiveFilter(logging.Filter):
    PATTERNS = re.compile(
        r"(StringSession|session_string|otp|password|auth_key|session_enc)",
        re.IGNORECASE,
    )

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.PATTERNS.sub("[REDACTED]", str(record.msg))
        return True


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    for h in logging.getLogger().handlers:
        h.addFilter(SensitiveFilter())
