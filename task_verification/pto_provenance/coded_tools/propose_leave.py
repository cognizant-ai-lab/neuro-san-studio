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

from typing import Any

from neuro_san.interfaces.coded_tool import CodedTool
from task_verification.pto_provenance.pto_spec import PtoSpec


class ProposeLeave(CodedTool):
    """
    Proposes a leave booking for the employee to confirm. Books nothing.

    Builds the request text T (PtoSpec) from the dates the agent worked out, and adds it to
    sly_data["pending_specs"]. The Front Man's allow.to_upstream lets that key back to the client, which shows the
    employee a sentence written by code (PtoSpec.describe) with T under it, and sends T back as the confirmed request
    (sly_data["pto_queue"], see IntentQueue) when they confirm.
    """

    KEY: str = "pending_specs"

    async def async_invoke(self, args: dict[str, Any], sly_data: dict[str, Any]) -> str:
        """
        :param args: start_date and end_date (YYYY-MM-DD), as the agent worked them out; end_date defaults to start.
        :param sly_data: The network's shared sly_data; the proposal is added under KEY.
        :return: What to tell the employee, or an error asking for the dates again.
        """
        start_date: str = str(args.get("start_date", "")).strip()
        end_date: str = str(args.get("end_date") or start_date).strip()
        try:
            spec: str = PtoSpec.build(start_date, end_date)
        except ValueError as error:
            return f"Error: {error}. Nothing was proposed; check the dates with the employee."
        pending: list[str] = sly_data.setdefault(self.KEY, [])
        pending.append(spec)
        return (
            f"Proposed, not booked: {PtoSpec.describe(spec)}. The employee must review and confirm it with the "
            "Confirm button before it is booked. Ask them to confirm."
        )
