"""Two-pass, local PII redaction for normalized T04 records."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from collections.abc import Mapping

from apps.ing.ingest.identity_index import IdentityIndex
from apps.ing.ingest.redacted_record import RedactedRecord
from apps.ing.ingest.redaction_error import RedactionError
from apps.ing.ingest.redaction_policy import RedactionPolicy
from apps.ing.ingest.text_rules import TextRules


class PiiRedactor:
    """Discover snapshot-local names, then transform and validate each replayed record."""

    MARKERS = frozenset({"[EMAIL]", "[PHONE]", "[ID]", "[NAME]"})
    LINE_CUE = re.compile(
        r"regards|thanks|thank you|resolved\s+by|disclaimer|confidential|intended recipient|in error", re.I
    )

    def __init__(self, policy: RedactionPolicy) -> None:
        """Prepare matchers. Discovery must complete before records can be released."""
        self._policy = policy
        self._index = IdentityIndex()
        self._ready = False
        if policy.account_placeholder not in {None, "[NAME]", "[ID]"}:
            raise RedactionError("invalid_account_policy")
        self._kinds: dict[str, str] = {}
        for kind in ("person", "email", "phone", "employee", "account", "empty_only", "value"):
            for field in getattr(policy, f"{kind}_fields"):
                if field in self._kinds or field != self._field_name(field):
                    raise RedactionError("invalid_field_policy")
                self._kinds[field] = kind
        self._employee: re.Pattern[str] | None = None
        try:
            if policy.employee_pattern:
                self._employee = re.compile(rf"(?<![\w-])(?:{policy.employee_pattern})(?![\w-])", re.I)
        except re.error:
            raise RedactionError("invalid_employee_pattern") from None
        if self._employee and self._employee.search(""):
            raise RedactionError("empty_employee_pattern")

    @staticmethod
    def _field_name(key: str) -> str:
        """Match source header aliases without changing the emitted header."""
        return "_".join(key.strip().casefold().split())

    @classmethod
    def discover(cls, records: Iterable[Mapping[str, object]], policy: RedactionPolicy | None = None) -> PiiRedactor:
        """Build an index from the complete snapshot. A failed run cannot release any records."""
        redactor = cls(policy or RedactionPolicy())
        for record in records:
            redactor._record(record, 0)
        redactor._ready = True
        return redactor

    def redact_record(self, record: Mapping[str, object]) -> RedactedRecord:
        """Return a fresh validated record or raise a payload-free RedactionError."""
        if not self._ready:
            raise RedactionError("discovery_incomplete")
        return RedactedRecord(self._record(record, 0))

    def _record(self, record: Mapping[str, object], depth: int) -> dict[str, object]:
        """Require registered field names, including at nested metadata boundaries."""
        if not isinstance(record, Mapping) or not record:
            raise RedactionError("expected_record")
        output: dict[str, object] = {}
        seen: set[str] = set()
        for key, value in record.items():
            if not isinstance(key, str):
                raise RedactionError("invalid_field_name")
            name = self._field_name(key)
            kind = self._kinds.get(name)
            if kind is None or name in seen:
                raise RedactionError("unclassified_or_duplicate_field")
            seen.add(name)
            output[key] = self._value(value, kind, depth)
        return output

    def _value(self, value: object, kind: str, depth: int) -> object:
        """Traverse JSON-compatible normalized values without mutating the input."""
        if depth > 24:
            raise RedactionError("unsupported_nesting")
        if value is None or (isinstance(value, str) and not value.strip()):
            return value
        if kind == "empty_only":
            raise RedactionError("opaque_field_requires_review")
        if isinstance(value, list):
            return [self._value(item, kind, depth + 1) for item in value]
        if isinstance(value, Mapping) and kind == "value":
            return self._record(value, depth + 1)
        if isinstance(value, str):
            return self._text(value) if kind == "value" else self._identity_cell(value, kind)
        if kind == "value" and isinstance(value, (int, float, bool)):
            if isinstance(value, float) and not math.isfinite(value):
                raise RedactionError("nonfinite_number")
            return value
        raise RedactionError("unsupported_field_type")

    def _identity_cell(self, value: str, kind: str) -> str:
        """Classify whole identities, including display-address pairs, before learning terms."""
        stripped = value.strip()
        if stripped in self.MARKERS or (kind == "person" and stripped == "[NAME] <[EMAIL]>"):
            return stripped
        if TextRules.EMAIL.fullmatch(stripped):
            return "[EMAIL]"
        if kind == "person":
            return self._display_identity(stripped)
        if kind == "phone" and TextRules.is_phone(stripped):
            return "[PHONE]"
        if self._employee and self._employee.fullmatch(stripped) and kind in {"account", "employee"}:
            return "[ID]"
        if kind == "account" and TextRules.ACCOUNT.fullmatch(stripped):
            if self._ready and not self._policy.account_placeholder:
                raise RedactionError("account_policy_required")
            return self._policy.account_placeholder or ""
        raise RedactionError("unresolved_identity_field")

    def _display_identity(self, value: str) -> str:
        """Handle a display name with an optional angle-bracket email address."""
        pair = re.fullmatch(r"([^<>]+?)\s*<([^<>]+)>", value)
        if pair and TextRules.EMAIL.fullmatch(pair.group(2)):
            return self._person(pair.group(1).strip()) + " <[EMAIL]>"
        return self._person(value)

    def _person(self, value: str) -> str:
        """Remember a confirmed name and require it to occur in the discovery snapshot."""
        if self._employee and self._employee.fullmatch(value):
            return "[ID]"
        if not TextRules.is_name(value):
            raise RedactionError("unresolved_person")
        if not self._ready:
            self._index.add(value, "[NAME]")
        elif self._index.replace(value) != "[NAME]":
            raise RedactionError("identity_missing_from_snapshot")
        return "[NAME]"

    def _text(self, value: str) -> str:
        """Discover attribution names before stripping signatures or transforming surviving text."""
        if self.LINE_CUE.search(value):
            pieces: list[str] = []
            for line, name in TextRules.rewrite_lines(value):
                if name:
                    self._person(name)
                pieces.append(line)
            value = "".join(pieces)
        if not self._ready:
            return ""
        if "@" in value:
            value = TextRules.EMAIL.sub("[EMAIL]", value)
        if self._employee:
            value = self._employee.sub("[ID]", value)
        if self._policy.account_placeholder:
            value = TextRules.ACCOUNT.sub(self._policy.account_placeholder, value)
        value = TextRules.LABELED_PHONE.sub(TextRules.labeled_phone, value)
        value = TextRules.PHONE.sub("[PHONE]", value)
        value = self._index.replace(value)
        self._validate_text(value)
        return value

    def _validate_text(self, value: str) -> None:
        """Fail closed on remaining recognized identities and unresolved explicit PII cues."""
        contact_patterns = (
            TextRules.ACCOUNT,
            TextRules.DEMO_NAME,
            TextRules.PHONE,
            TextRules.UNRESOLVED_CONTACT,
            TextRules.EMPLOYEE_LABEL,
        )
        if (
            "@" in value
            or any(pattern.search(value) for pattern in contact_patterns)
            or (self._employee and self._employee.search(value))
            or self._index.replace(value) != value
        ):
            raise RedactionError("residual_identity_or_contact")
