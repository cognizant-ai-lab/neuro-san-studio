"""Output envelope for a successfully validated record."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, repr=False)
class RedactedRecord:
    """Own a fresh payload ready for the next local ingestion stage."""

    fields: dict[str, object]
