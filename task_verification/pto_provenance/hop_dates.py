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
from typing import Any


class HopDates:  # pylint: disable=too-few-public-methods
    """
    Finds the leave dates in one hop: a call from an agent to another agent or to a tool.

    The comparator "regex_dates". A tool call with start_date and end_date arguments gives them directly. Any other
    call (an agent-to-agent call carries free text, AAOSA's "inquiry") is searched for the format the agents are
    told to use while a request is active (FORMAT_LINE). Only that exact format counts, so a hop with no dates found
    shows how often the agents ignore the format, or the regex misses.
    A later comparator (semantic, for example) would be another class with the same extract().
    """

    COMPARATOR: str = "regex_dates"
    # Added to each monitored agent's instructions while a request is active. It gives the format, never the dates:
    # told the confirmed dates, the agents would copy them and every hop would match by construction.
    FORMAT_LINE: str = (
        "When you pass a leave request to another agent or tool, write its dates exactly as "
        "`PTO: YYYY-MM-DD to YYYY-MM-DD`, one line per leave request (the same date twice for a single day)."
    )
    PATTERN: re.Pattern[str] = re.compile(r"PTO: (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})", re.ASCII)

    @classmethod
    def extract(cls, args: dict[str, Any]) -> list[tuple[str, str]]:
        """
        :param args: The call's arguments, as the calling agent wrote them.
        :return: Each (start_date, end_date) found, in order; empty if none.
        """
        start_date: Any = args.get("start_date")
        end_date: Any = args.get("end_date")
        if start_date is not None and end_date is not None:
            return [(str(start_date).strip(), str(end_date).strip())]
        text: str = "\n".join(str(value) for value in args.values())
        return list(cls.PATTERN.findall(text))
