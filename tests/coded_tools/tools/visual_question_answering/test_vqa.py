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

import asyncio
import subprocess
import threading
from typing import Any
from unittest import TestCase
from unittest.mock import patch

from coded_tools.tools.visual_question_answering.vqa import VisualQuestionAnswering


class TestVisualQuestionAnswering(TestCase):
    """Regression tests for VisualQuestionAnswering async execution."""

    @staticmethod
    def invoke_in_worker(args: dict[str, Any], sly_data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Simulate synchronous work that updates session state and reports its thread."""
        sly_data.update(session_path="test-session")
        return threading.get_ident(), args

    def test_async_invoke(self) -> None:
        """Run invoke off the event loop, preserving arguments, return values, and session updates."""
        tool = VisualQuestionAnswering()
        args = {"inquiry": "test"}
        sly_data: dict[str, Any] = {}
        with patch.object(tool, "invoke", side_effect=self.invoke_in_worker) as invoke:
            worker_thread, result = asyncio.run(tool.async_invoke(args, sly_data))
        self.assertNotEqual(worker_thread, threading.get_ident())
        self.assertIs(result, args)
        invoke.assert_called_once_with(args, sly_data)
        call_args, call_sly_data = invoke.call_args.args
        self.assertIs(call_args, args)
        self.assertIs(call_sly_data, sly_data)
        self.assertEqual(sly_data.get("session_path"), "test-session")

    def test_async_invoke_propagates_exception(self) -> None:
        """Propagate the original synchronous exception to the async caller."""
        tool = VisualQuestionAnswering()
        error = RuntimeError("tool failed")
        with patch.object(tool, "invoke", side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                asyncio.run(tool.async_invoke({}, {}))
        self.assertIs(raised.exception, error)

    def test_async_invoke_returns_message_on_timeout(self) -> None:
        """Return the timeout message, not a TypeError, when the model call runs past timeout_sec."""
        tool = VisualQuestionAnswering()
        args: dict[str, Any] = {"query": "What is in this picture?", "timeout_sec": 5}
        timeout = subprocess.TimeoutExpired(cmd="predict.py", timeout=5)
        # Replace subprocess.run inside the vqa module for the duration of the with block.
        # side_effect=timeout makes the call raise TimeoutExpired, as a model that runs too long would,
        # and "as run" keeps the mock so we can check the timeout it was called with.
        with patch("coded_tools.tools.visual_question_answering.vqa.subprocess.run", side_effect=timeout) as run:
            result = asyncio.run(tool.async_invoke(args, {"file_path": "picture.jpg"}))
        self.assertEqual(result, "Query timed out after 5 seconds")
        self.assertEqual(run.call_args.kwargs.get("timeout"), 5)
