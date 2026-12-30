# Copyright © 2026 Cognizant Technology Solutions Corp, www.cognizant.com.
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

import json
from datetime import datetime
from zoneinfo import ZoneInfo
from zoneinfo import ZoneInfoNotFoundError

from apps.openai_live.neuro_san_network import NeuroSanNetwork

ASK_NEURO_SAN = "ask_neuro_san"
DEMO_ORDERS = {
    "DEMO-123": "shipped",
    "DEMO-456": "processing",
}


class DemoTools:
    """Define the backend tool schemas and execute local lookups."""

    @staticmethod
    def definitions(networks: tuple[NeuroSanNetwork, ...]) -> list[dict[str, object]]:
        """Return the function schemas in the format used by Responses delegation."""
        tools: list[dict[str, object]] = [
            {
                "type": "function",
                "name": "get_current_time",
                "description": "Look up the current local time for a city or an IANA time zone.",
                "strict": True,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "timezone": {"type": "string", "description": "An IANA time zone, such as Asia/Tokyo."}
                    },
                    "required": ["timezone"],
                    "additionalProperties": False,
                },
            },
            {
                "type": "function",
                "name": "get_demo_order_status",
                "description": "Look up the status of a fictional demo order by its ID.",
                "strict": True,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "order_id": {"type": "string", "description": "The demo order ID, such as DEMO-123."}
                    },
                    "required": ["order_id"],
                    "additionalProperties": False,
                },
            },
        ]
        if not networks:
            return tools

        network_help = " ".join(
            f"Use {network.name} ({network.label}) for {network.request_type}." for network in networks
        )
        tools.append(
            {
                "type": "function",
                "name": ASK_NEURO_SAN,
                "description": "Send the caller's request to a supported Neuro-SAN network.",
                "strict": True,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "network": {
                            "type": "string",
                            "enum": [network.name for network in networks],
                            "description": network_help,
                        },
                        "query": {"type": "string", "description": "The complete request for the selected network."},
                    },
                    "required": ["network", "query"],
                    "additionalProperties": False,
                },
            }
        )
        return tools

    @classmethod
    def execute(cls, name: str, arguments_json: str) -> dict[str, str]:
        """Dispatch a completed function call and return facts or a recoverable error."""
        try:
            arguments = json.loads(arguments_json)
        except json.JSONDecodeError:
            return {"error": "The tool arguments were not valid JSON."}
        if not isinstance(arguments, dict) or len(arguments) != 1:
            return {"error": "The tool requires exactly one named argument."}

        match name:
            case "get_current_time":
                return cls._get_current_time(arguments.get("timezone"))
            case "get_demo_order_status":
                return cls._get_demo_order_status(arguments.get("order_id"))
            case _:
                return {"error": "That demo tool is unavailable."}

    @staticmethod
    def _get_current_time(timezone: object) -> dict[str, str]:
        """Read the current time from the local system clock using an IANA zone."""
        if not isinstance(timezone, str) or not timezone.strip() or len(timezone) > 128:
            return {"error": "An IANA time zone is required."}
        timezone = timezone.strip()
        try:
            zone = ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return {"error": "That time zone is unknown. Use an IANA name such as Asia/Tokyo."}
        return {"timezone": timezone, "local_time": datetime.now(zone).isoformat(timespec="seconds")}

    @staticmethod
    def _get_demo_order_status(order_id: object) -> dict[str, str]:
        """Return the status for a known fixture ID."""
        if not isinstance(order_id, str) or not order_id.strip() or len(order_id) > 64:
            return {"error": "A demo order ID is required."}
        order_id = order_id.strip().upper()
        status = DEMO_ORDERS.get(order_id)
        if status is None:
            return {"order_id": order_id, "status": "not_found"}
        return {"order_id": order_id, "status": status}
