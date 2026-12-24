"""Safe rejection details for ingestion callers."""


class RedactionError(ValueError):
    """Reject a record or discovery run using only a fixed reason code."""
