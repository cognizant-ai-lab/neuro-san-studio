# Copyright © 2025-2026 Cognizant Technology Solutions Corp, www.cognizant.com.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# END COPYRIGHT

import re
from datetime import date


class PtoSpec:
    """
    The request text T that the employee confirms, and its strict parser.

    T is exactly three lines, ASCII only, with no extra spaces or lines:
        request: pto
        start_date: 2026-12-22
        end_date: 2026-12-26
    The parser takes the whole string or nothing (fullmatch): a trailing space, an extra line, a lookalike character
    or a request type outside ALLOWED_TYPES is rejected, never guessed. The text the employee confirms is the text
    that is parsed, so what they approved and what the monitor checks against cannot differ.
    """

    ALLOWED_TYPES: frozenset[str] = frozenset({"pto"})
    # re.ASCII: without it, \d also matches non-ASCII digits such as Arabic-Indic ones.
    PATTERN: re.Pattern[str] = re.compile(
        r"request: ([a-z_]+)\nstart_date: (\d{4}-\d{2}-\d{2})\nend_date: (\d{4}-\d{2}-\d{2})", re.ASCII
    )

    @classmethod
    def build(cls, start_date: str, end_date: str) -> str:
        """
        :return: T for a PTO request over these dates.
        :raises ValueError: If the dates are not real YYYY-MM-DD dates, or the end is before the start.
        """
        text: str = f"request: pto\nstart_date: {start_date}\nend_date: {end_date}"
        cls.parse(text)  # the same check a confirmed T gets, so a proposal can never be one the parser rejects
        return text

    @classmethod
    def parse(cls, text: str) -> dict[str, str]:
        """
        :return: request, start_date and end_date.
        :raises ValueError: If text is not exactly a valid T.
        """
        if not text.isascii():
            raise ValueError(f"Request text has non-ASCII characters: {text!r}")
        match: re.Match[str] | None = cls.PATTERN.fullmatch(text)
        if match is None:
            raise ValueError(f"Request text is not in the fixed format: {text!r}")
        request, start_date, end_date = match.groups()
        if request not in cls.ALLOWED_TYPES:
            raise ValueError(f"Unknown request type {request!r}; allowed: {sorted(cls.ALLOWED_TYPES)}")
        # fromisoformat rejects dates that do not exist, such as 2026-02-30.
        if date.fromisoformat(end_date) < date.fromisoformat(start_date):
            raise ValueError(f"End date {end_date} is before start date {start_date}")
        return {"request": request, "start_date": start_date, "end_date": end_date}

    @classmethod
    def dates(cls, text: str) -> tuple[str, str]:
        """:return: (start_date, end_date) of a valid T. :raises ValueError: If text is not a valid T."""
        parsed: dict[str, str] = cls.parse(text)
        return parsed.get("start_date", ""), parsed.get("end_date", "")

    @classmethod
    def describe(cls, text: str) -> str:
        """
        :return: The plain sentence the employee reads before confirming, written by code, never by the agent,
            e.g. "Book paid time off: Tue 22 Dec 2026 to Sat 26 Dec 2026".
        :raises ValueError: If text is not a valid T.
        """
        start_date, end_date = cls.dates(text)
        start: str = date.fromisoformat(start_date).strftime("%a %d %b %Y")
        if start_date == end_date:
            return f"Book paid time off: {start}"
        return f"Book paid time off: {start} to {date.fromisoformat(end_date).strftime('%a %d %b %Y')}"
