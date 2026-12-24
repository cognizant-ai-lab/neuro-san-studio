"""Snapshot-local lookup of complete identity terms."""

import re

from apps.ing.ingest.redaction_error import RedactionError


class IdentityIndex:
    """Index token sequences by first token and length for longest-match replacement."""

    TOKEN = re.compile(r"[^\W_]+")
    SPACE = re.compile(r"[ \t]+")

    def __init__(self) -> None:
        """Start an empty index for a single discovery run."""
        self._terms: dict[str, dict[int, dict[str, str]]] = {}

    @classmethod
    def _key(cls, term: str) -> str:
        """Allow case and typographic apostrophe variants in a known term."""
        return cls.SPACE.sub(" ", term.casefold().replace("’", "'"))

    def add(self, term: str, marker: str) -> None:
        """Register a confirmed spelling, rejecting conflicting identity classes."""
        parts = self.TOKEN.findall(term)
        if not parts:
            raise RedactionError("unsupported_identity_shape")
        by_length = self._terms.setdefault(parts[0].casefold(), {})
        bucket = by_length.setdefault(len(parts), {})
        if bucket.setdefault(self._key(term), marker) != marker:
            raise RedactionError("conflicting_identity_classes")

    def replace(self, text: str) -> str:
        """Replace registered whole terms without crossing punctuation or note boundaries."""
        if not self._terms:
            return text
        tokens = list(self.TOKEN.finditer(text))
        output: list[str] = []
        end = 0
        pos = 0
        while pos < len(tokens):
            first = tokens[pos]
            choices = self._terms.get(first.group().casefold(), {})
            for size in sorted(choices, reverse=True):
                after = pos + size
                if after > len(tokens):
                    continue
                last = tokens[after - 1]
                marker = choices.get(size, {}).get(self._key(text[first.start() : last.end()]))
                if marker is None:
                    continue
                output.extend((text[end : first.start()], marker))
                end = last.end()
                pos = after
                break
            else:
                pos += 1
        return "".join((*output, text[end:])) if output else text
