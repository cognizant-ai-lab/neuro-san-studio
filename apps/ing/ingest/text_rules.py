"""Bounded recognition rules for normalized incident text."""

import re
from collections.abc import Iterator

from apps.ing.ingest.redaction_error import RedactionError


class TextRules:
    """Recognize supported identity forms and edit explicitly delimited footer lines."""

    EMAIL = re.compile(r"(?<![\w.+-])[\w.!#$%&'*+/=?^_~{|}-]+@(?:[\w-]+\.)+[\w-]+", re.UNICODE)
    ACCOUNT = re.compile(r"(?<![\w.-])demo\.(?:analyst|requester)\d{3}(?![\w-])", re.I)
    DEMO_NAME = re.compile(r"\bDemo[ \t]+(?:Analyst|Requester)[ \t]+\d{3}\b", re.I)
    NAME_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
    FULL_NAME = re.compile(rf"{NAME_WORD}(?:[ \t]+{NAME_WORD}){{1,4}}")
    NON_PERSON = frozenset("support team desk service services operations batch group incident instrument".split())
    PHONE_BODY = (
        r"(?:\+[1-9]\d{7,14}|"
        r"\+[1-9]\d{0,2}[ -](?:\(\d{1,4}\)|\d{1,4})(?:[ -]\d{2,5}){1,3}|"
        r"(?:\(\d{3}\)[ -]?|\d{3}[- ])\d{3}[- ]\d{4}|\d{3}\.\d{3}\.\d{4}|0\d{2,4}[ -]\d{3,4}[ -]\d{3,4})"
    )
    EXT = r"(?:[ \t]*(?:ext\.?|extension|x)[ \t]*\d{1,6})?"
    PHONE = re.compile(rf"(?<![\w.+-]){PHONE_BODY}{EXT}(?![\w-])", re.I)
    PHONE_LABEL = r"(?:phone|telephone|tel|mobile|cell|fax)"
    LABELED_PHONE = re.compile(rf"\b({PHONE_LABEL}[ \t]*[:=][ \t]*)(\+?[\d(][\d() .-]{{5,}}\d{EXT})", re.I)
    UNRESOLVED_CONTACT = re.compile(rf"\b{PHONE_LABEL}[ \t]*[:=][ \t]*(?!\[PHONE\])(?=\S)", re.I)
    EMPLOYEE_LABEL = re.compile(r"\b(?:employee|staff)[ _-]*(?:id|number)\s*[:=#]\s*(?!\s|\[ID\])\S", re.I)
    SIGNOFF_LABEL = r"(?:(?:kind|best|warm)[ \t]+regards|regards|thanks|thank you)"
    SIGNOFF = re.compile(rf"^[ \t]*{SIGNOFF_LABEL}[ \t]*[,!]?[ \t]*$", re.I)
    INLINE_SIGNOFF = re.compile(rf"^[ \t]*{SIGNOFF_LABEL},[ \t]*(.+)$", re.I)
    ATTRIBUTION = re.compile(r"\bresolved[ \t]+by[ \t]*:?[ \t]+", re.I)
    ATTRIBUTION_LINE = re.compile(r"resolved\s+by\s*:?", re.I)
    ATTRIBUTION_END = re.compile(r"[,;:.!?]|\s+(?:after|before|at|on|who|using|with|for|and|by)\b", re.I)
    ACTION = re.compile(r"^(?:restarting|replaying|replacing|rolling back|rebooting|updating|rerunning)\b", re.I)
    QUOTE_PREFIX = re.compile(r"^[ \t]*(?:>[ \t]*)*")
    FOOTER_DETAIL = re.compile(r"^(?:email|e-mail|phone|tel|mobile|fax|title|department|office)\s*:", re.I)
    DISCLAIMER = re.compile(
        r"(?:confidentiality (?:notice|disclaimer):?[ \t]*)?"
        r"(?:(?:this (?:e-?mail|message)(?: and (?:any|its) attachments)? (?:is|may be) confidential"
        r"(?: and (?:is )?intended (?:only |solely )?for the (?:named |intended )?recipient)?[.!]?)|"
        r"(?:if you (?:are not the intended recipient|received this (?:e-?mail|message) in error),? "
        r"(?:please )?(?:notify the sender and )?delete (?:it|this (?:e-?mail|message))[.!]?))",
        re.I,
    )
    DISCLAIMER_CUE = re.compile(
        r"^\s*(?:confidentiality (?:notice|disclaimer)|this (?:e-?mail|message).*confidential|"
        r"if you (?:are not the intended recipient|received this .* in error))",
        re.I,
    )
    NOTE_BOUNDARY = re.compile(r"^(?:(?:work notes?|comments?|resolution|update|from|sent):|\d{4}-\d\d-\d\d\b)", re.I)

    @classmethod
    def is_name(cls, value: str) -> bool:
        """Accept bounded multiword personal names and the confirmed synthetic display-name form."""
        return bool(
            cls.DEMO_NAME.fullmatch(value)
            or (cls.FULL_NAME.fullmatch(value) and cls.NON_PERSON.isdisjoint(value.casefold().split()))
        )

    @classmethod
    def _signature_name(cls, value: str) -> bool:
        """Require stronger name evidence in prose than in a designated identity field."""
        return bool(
            cls.DEMO_NAME.fullmatch(value)
            or (
                cls.is_name(value)
                and all(
                    word[0].isupper() or word in {"de", "del", "der", "van", "von", "da", "di"}
                    for word in value.split()
                )
            )
        )

    @classmethod
    def _authors(cls, tail: str) -> Iterator[str]:
        """Recognize explicit attribution, including a list of people before a resolution detail."""
        if cls.ACTION.match(tail):
            return
        while tail:
            stop = cls.ATTRIBUTION_END.search(tail)
            name = tail[: stop.start()].strip() if stop else tail.strip()
            if name != "[NAME]":
                if not cls._signature_name(name):
                    raise RedactionError("ambiguous_resolution_attribution")
                yield name
            if not stop or stop.group().strip().casefold() not in {",", "and"}:
                return
            tail = tail[stop.end() :].strip()
            if not tail:
                return
            if tail[0].islower():
                if stop.group().strip().casefold() == "and" and cls.FULL_NAME.fullmatch(tail.rstrip(".!?")):
                    raise RedactionError("ambiguous_resolution_attribution")
                return

    @classmethod
    def _line_content(cls, line: str) -> tuple[int, str]:
        """Read a quoted email line without changing the original surviving text."""
        prefix = cls.QUOTE_PREFIX.match(line)
        return prefix.group().count(">"), line[prefix.end() :].strip()

    @classmethod
    def is_phone(cls, value: str) -> bool:
        """Validate a whole labeled or structured contact number, excluding its extension."""
        parts = re.fullmatch(rf"(\+?[\d(][\d .()-]*\d){cls.EXT}", value, re.I)
        return bool(parts and 7 <= sum(c.isdigit() for c in parts.group(1)) <= 15)

    @classmethod
    def labeled_phone(cls, match: re.Match[str]) -> str:
        """Preserve the contact label and reject an ambiguous digit sequence."""
        if not cls.is_phone(match.group(2)):
            raise RedactionError("unresolved_phone")
        return match.group(1) + "[PHONE]"

    @classmethod
    def _signoff(cls, stripped: str, lines: list[str], pos: int, depth: int) -> tuple[str | None, int]:
        """Read a sign-off and its optional name without crossing a quoted message boundary."""
        inline = cls.INLINE_SIGNOFF.fullmatch(stripped)
        if not inline and not cls.SIGNOFF.fullmatch(stripped):
            return None, pos
        name = inline.group(1).strip() if inline else ""
        if not name:
            while pos < len(lines) and cls._line_content(lines[pos]) == (depth, ""):
                pos += 1
            if pos < len(lines):
                next_depth, candidate = cls._line_content(lines[pos])
                if depth == next_depth and not cls.NOTE_BOUNDARY.match(candidate):
                    name = candidate
                    pos += 1
        if name and name != "[NAME]" and not cls._signature_name(name):
            raise RedactionError("ambiguous_signature")
        return ("" if name == "[NAME]" else name), pos

    @classmethod
    def _attributions(cls, stripped: str, next_line: str, depth: int) -> Iterator[str]:
        """Extract authors from same-line and next-line resolution statements."""
        if cls.ATTRIBUTION_LINE.fullmatch(stripped):
            next_depth, candidate = cls._line_content(next_line)
            if depth != next_depth or not candidate:
                raise RedactionError("ambiguous_resolution_attribution")
            yield from cls._authors(candidate)
        else:
            for attribution in cls.ATTRIBUTION.finditer(stripped):
                yield from cls._authors(stripped[attribution.end() :].strip())

    @classmethod
    def rewrite_lines(cls, text: str) -> Iterator[tuple[str, str]]:
        """Yield surviving text and discovered names, preserving operational line boundaries."""
        lines = text.splitlines(keepends=True)
        pos = 0
        in_footer = False
        previous_depth = 0
        while pos < len(lines):
            line = lines[pos]
            pos += 1
            depth, stripped = cls._line_content(line)
            if depth != previous_depth or not stripped or cls.NOTE_BOUNDARY.match(stripped):
                in_footer = False
            previous_depth = depth
            if cls.DISCLAIMER.fullmatch(stripped) or stripped.casefold() in {"confidentiality notice:", "disclaimer:"}:
                in_footer = True
                continue
            if cls.DISCLAIMER_CUE.match(stripped):
                raise RedactionError("unrecognized_disclaimer")
            name, pos = cls._signoff(stripped, lines, pos, depth)
            if name is not None:
                yield "", name
                in_footer = True
                continue
            if in_footer:
                if cls.EMAIL.fullmatch(stripped) or cls.is_phone(stripped) or cls.FOOTER_DETAIL.match(stripped):
                    continue
                raise RedactionError("ambiguous_footer_boundary")
            for author in cls._attributions(stripped, lines[pos] if pos < len(lines) else "", depth):
                yield "", author
            yield line, ""
