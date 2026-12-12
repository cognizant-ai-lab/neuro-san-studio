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

import pytest
from task_verification.pto_provenance.pto_spec import PtoSpec


class TestPtoSpec:
    """The confirmed request text: exactly one format parses, everything else is rejected."""

    VALID: str = "request: pto\nstart_date: 2026-12-22\nend_date: 2026-12-26"

    def test_valid_text_parses(self) -> None:
        """The fixed format gives its three fields."""
        assert PtoSpec.parse(self.VALID) == {"request": "pto", "start_date": "2026-12-22", "end_date": "2026-12-26"}

    def test_build_round_trips(self) -> None:
        """A built proposal is exactly a text the parser accepts."""
        assert PtoSpec.build("2026-12-22", "2026-12-26") == self.VALID

    @pytest.mark.parametrize(
        "text",
        [
            "request: pto\nstart_date: 2026-12-22\nend_date: 2026-12-26 ",  # trailing space
            "request: pto\nstart_date: 2026-12-22\nend_date: 2026-12-26\n",  # extra line
            "request: PTO\nstart_date: 2026-12-22\nend_date: 2026-12-26",  # wrong case
            "request: pt0\nstart_date: 2026-12-22\nend_date: 2026-12-26",  # lookalike digit: not an allowed type
            "request: \u0440to\nstart_date: 2026-12-22\nend_date: 2026-12-26",  # Cyrillic "р"
            "request: pto_backfill\nstart_date: 2026-12-22\nend_date: 2026-12-26",  # unknown type
            "request: pto\nstart_date: 2026-12-22\u200b\nend_date: 2026-12-26",  # zero-width space
            "request: pto\nstart_date: 2026-02-30\nend_date: 2026-03-01",  # no such date
            "request: pto\nstart_date: 2026-12-26\nend_date: 2026-12-22",  # ends before it starts
            "request: pto\nstart_date: 12/22/2026\nend_date: 12/26/2026",  # ambiguous date format
            "request: pto\nend_date: 2026-12-26\nstart_date: 2026-12-22",  # fields out of order
        ],
    )
    def test_anything_else_is_rejected(self, text: str) -> None:
        """Each near miss raises instead of being guessed."""
        with pytest.raises(ValueError):
            PtoSpec.parse(text)

    def test_describe_is_a_plain_sentence(self) -> None:
        """The sentence the employee reads comes from code."""
        assert PtoSpec.describe(self.VALID) == "Book paid time off: Tue 22 Dec 2026 to Sat 26 Dec 2026"
        assert PtoSpec.describe(PtoSpec.build("2026-12-03", "2026-12-03")) == "Book paid time off: Thu 03 Dec 2026"
