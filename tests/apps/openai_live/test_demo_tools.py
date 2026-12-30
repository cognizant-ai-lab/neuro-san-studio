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

from datetime import UTC
from datetime import datetime
from datetime import timedelta
from unittest import TestCase

from apps.openai_live.demo_tools import DemoTools


class TestDemoTools(TestCase):
    """Verify the local clock and fictional order data."""

    def test_time_in_tokyo(self) -> None:
        """The timestamp represents the current instant with Tokyo's offset."""
        before = datetime.now(UTC).replace(microsecond=0)
        result = DemoTools.execute("get_current_time", '{"timezone":"Asia/Tokyo"}')
        after = datetime.now(UTC)
        timestamp = datetime.fromisoformat(result.get("local_time", ""))
        self.assertEqual(result.get("timezone"), "Asia/Tokyo")
        self.assertEqual(timestamp.utcoffset(), timedelta(hours=9))
        self.assertLessEqual(before, timestamp)
        self.assertLessEqual(timestamp, after)

    def test_lookup_order(self) -> None:
        """Known and unknown IDs return distinct statuses."""
        for order_id, expected in (("demo-123", "shipped"), ("DEMO-456", "processing"), ("DEMO-999", "not_found")):
            with self.subTest(order_id=order_id):
                result = DemoTools.execute("get_demo_order_status", f'{{"order_id":"{order_id}"}}')
                self.assertEqual(result, {"order_id": order_id.upper(), "status": expected})

    def test_invalid_calls(self) -> None:
        """Recover cleanly from invalid tool names and malformed arguments."""
        for name, arguments in (
            ("unknown", '{"timezone":"UTC"}'),
            ("get_current_time", "{}"),
            ("get_current_time", '{"timezone":7}'),
            ("get_current_time", '{"timezone":"Unknown/Zone"}'),
            ("get_demo_order_status", '{"order_id":" "}'),
            ("get_demo_order_status", "{"),
        ):
            with self.subTest(name=name, arguments=arguments):
                self.assertIn("error", DemoTools.execute(name, arguments))
