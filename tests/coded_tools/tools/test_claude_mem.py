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

"""Hermetic loopback HTTP mock tests for the Claude-Mem CodedTool."""

import asyncio
import json
import logging
import os
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import TestCase
from unittest.mock import patch

from coded_tools.tools.claude_mem.claude_mem_client import USER_AGENT
from coded_tools.tools.claude_mem.claude_mem_client import ClaudeMemClient
from coded_tools.tools.claude_mem.claude_mem_memory import ClaudeMemMemory


class _MockWorkerState:
    """Thread-safe request recorder and canned response store for mock HTTP tests."""

    def __init__(self) -> None:
        """Initialize recorded requests and configurable route behaviors."""
        self.lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []
        self.routes: dict[str, list[dict[str, Any]]] = {}

    def push_response(self, path_prefix: str, spec: dict[str, Any]) -> None:
        """Queue a response specification for a given request path prefix."""
        with self.lock:
            bucket = self.routes.get(path_prefix)
            if bucket is None:
                bucket = []
                self.routes[path_prefix] = bucket
            bucket.append(spec)

    def pop_response(self, path: str) -> dict[str, Any]:
        """Return the next queued response for path, or a default 200 JSON payload."""
        base_path = path.split("?", 1)[0]
        with self.lock:
            bucket = self.routes.get(base_path)
            if bucket:
                return bucket.pop(0)
        return {"status": 200, "body": {"ok": True}}

    def record(self, entry: dict[str, Any]) -> None:
        """Append a captured request record."""
        with self.lock:
            self.requests.append(entry)


class _MockWorkerHandler(BaseHTTPRequestHandler):
    """Loopback HTTP request handler driven by _MockWorkerState."""

    protocol_version = "HTTP/1.1"
    state: _MockWorkerState

    def _handle(self, method: str) -> None:
        """Capture headers/body and write the configured response."""
        length = int(self.headers.get("Content-Length") or "0")
        raw_body = self.rfile.read(length) if length > 0 else b""
        parsed_body: Any = None
        if raw_body:
            parsed_body = json.loads(raw_body.decode("utf-8"))

        headers_lower = {k.lower(): v for k, v in self.headers.items()}
        self.state.record(
            {
                "method": method,
                "path": self.path,
                "headers": headers_lower,
                "body": parsed_body,
            }
        )

        spec = self.state.pop_response(self.path)
        if spec.get("truncate"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b'{"partial":')
            self.wfile.flush()
            self.connection.close()
            return

        status = int(spec.get("status", 200))
        self.send_response(status)
        for header_name, header_value in (spec.get("headers") or {}).items():
            self.send_header(header_name, header_value)

        raw_bytes = spec.get("raw_bytes")
        if raw_bytes is None:
            payload = spec.get("body", {})
            raw_bytes = json.dumps(payload).encode("utf-8")
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw_bytes)))
        self.end_headers()
        self.wfile.write(raw_bytes)

    def do_GET(self) -> None:  # pylint: disable=invalid-name
        """Handle GET requests."""
        self._handle("GET")

    def do_POST(self) -> None:  # pylint: disable=invalid-name
        """Handle POST requests."""
        self._handle("POST")

    def log_message(self, format: str, *args: Any) -> None:
        """Silence HTTP server stderr output during unit tests."""
        del format, args


class TestClaudeMemMemory(TestCase):
    """Comprehensive tests for ClaudeMemClient and ClaudeMemMemory."""

    server: ThreadingHTTPServer
    thread: threading.Thread
    state: _MockWorkerState
    worker_url: str

    def setUp(self) -> None:
        """Start an isolated 127.0.0.1:0 loopback mock worker."""
        self.state = _MockWorkerState()
        state_ref = self.state

        class _BoundHandler(_MockWorkerHandler):
            """Request handler bound to this test case's mock state."""

            state = state_ref

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _BoundHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.worker_url = f"http://{host}:{port}"

    def tearDown(self) -> None:
        """Shutdown and close the loopback mock worker."""
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)

    def test_health_omits_auth_headers_and_sends_user_agent(self) -> None:
        """GET /api/health must never emit auth or browser headers."""
        self.state.push_response("/api/health", {"status": 200, "body": {"status": "ok"}})
        tool = ClaudeMemMemory(worker_url=self.worker_url)
        result = asyncio.run(
            tool.async_invoke(
                {"action": "health"},
                {"claude_mem_token": "secret-token-value"},
            )
        )
        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("health"), {"status": "ok"})
        self.assertEqual(len(self.state.requests), 1)
        headers = self.state.requests[0].get("headers", {})
        self.assertEqual(headers.get("user-agent"), USER_AGENT)
        self.assertNotIn("x-claude-mem-token", headers)
        self.assertNotIn("authorization", headers)
        self.assertNotIn("origin", headers)
        self.assertNotIn("referer", headers)
        for header_name in headers:
            self.assertFalse(header_name.startswith("sec-fetch-"))

    def test_search_sends_params_auth_and_filters_project(self) -> None:
        """Search maps obs_type/type/project, sends auth headers, and filters mismatched projects."""
        self.state.push_response(
            "/api/search",
            {
                "status": 200,
                "body": {
                    "observations": [
                        {"id": 1, "project": "proj-a", "title": "Match"},
                        {"id": 2, "project": "proj-other", "title": "Leak"},
                        {"id": 3, "title": "Unscoped"},
                    ]
                },
            },
        )
        tool = ClaudeMemMemory(worker_url=self.worker_url)
        result = asyncio.run(
            tool.async_invoke(
                {
                    "action": "search",
                    "query": "caching",
                    "project": "proj-a",
                    "obs_type": "decision",
                    "result_type": "observations",
                    "limit": 5,
                },
                {"claude_mem_token": "tok-abc"},
            )
        )
        self.assertTrue(result.get("ok"))
        observations = result.get("data", {}).get("observations", [])
        self.assertEqual([item.get("id") for item in observations], [1, 3])
        req = self.state.requests[0]
        self.assertIn("format=json", req.get("path", ""))
        self.assertIn("obs_type=decision", req.get("path", ""))
        self.assertIn("type=observations", req.get("path", ""))
        self.assertIn("project=proj-a", req.get("path", ""))
        self.assertEqual(req.get("headers", {}).get("x-claude-mem-token"), "tok-abc")
        self.assertEqual(req.get("headers", {}).get("authorization"), "Bearer tok-abc")

    def test_semantic_context_threshold_and_fallback(self) -> None:
        """Semantic endpoint runs only when len(query.strip()) >= 3."""
        self.state.push_response("/api/search", {"status": 200, "body": {"observations": [{"id": 9}]}})
        self.state.push_response(
            "/api/context/semantic",
            {"status": 200, "body": {"observations": [{"id": 12, "project": "proj-a"}]}},
        )
        tool = ClaudeMemMemory(worker_url=self.worker_url)

        blank_res = asyncio.run(
            tool.async_invoke({"action": "semantic_context", "query": "  ", "project": "proj-a"}, {})
        )
        self.assertTrue(blank_res.get("ok"))
        self.assertEqual(blank_res.get("fallback"), "empty_query")
        self.assertEqual(len(self.state.requests), 0)

        short_res = asyncio.run(
            tool.async_invoke({"action": "semantic_context", "query": "ab", "project": "proj-a"}, {})
        )
        self.assertTrue(short_res.get("ok"))
        self.assertEqual(short_res.get("fallback"), "search")
        self.assertTrue(self.state.requests[0].get("path", "").startswith("/api/search?"))

        sem_res = asyncio.run(
            tool.async_invoke({"action": "semantic_context", "query": "abc", "project": "proj-a"}, {})
        )
        self.assertTrue(sem_res.get("ok"))
        self.assertEqual(self.state.requests[1].get("path"), "/api/context/semantic")
        self.assertEqual(self.state.requests[1].get("body"), {"query": "abc", "project": "proj-a"})

    def test_timeline_xor_is_error_and_user_prompt_headings(self) -> None:
        """Timeline enforces anchor XOR query, handles isError=true, and ignores User Prompt # headings."""
        tool = ClaudeMemMemory(worker_url=self.worker_url)
        both_res = asyncio.run(
            tool.async_invoke({"action": "timeline", "project": "proj-a", "anchor": 5, "query": "x"}, {})
        )
        self.assertFalse(both_res.get("ok"))
        neither_res = asyncio.run(tool.async_invoke({"action": "timeline", "project": "proj-a"}, {}))
        self.assertFalse(neither_res.get("ok"))
        self.assertEqual(len(self.state.requests), 0)

        self.state.push_response(
            "/api/timeline",
            {"status": 200, "body": {"isError": True, "error": "Anchor #999 not found"}},
        )
        err_res = asyncio.run(tool.async_invoke({"action": "timeline", "project": "proj-a", "anchor": 999}, {}))
        self.assertFalse(err_res.get("ok"))
        self.assertEqual(err_res.get("ids"), [])

        self.state.push_response(
            "/api/timeline",
            {
                "status": 200,
                "body": {"text": "## User Prompt #42\n- Observation #77\n- Observation #88\n"},
            },
        )
        ok_res = asyncio.run(tool.async_invoke({"action": "timeline", "project": "proj-a", "query": "fix"}, {}))
        self.assertTrue(ok_res.get("ok"))
        self.assertEqual(ok_res.get("ids"), [77, 88])

    def test_timeline_mcp_list_content_blocks(self) -> None:
        """Timeline extracts observation IDs from MCP list content blocks while respecting headings and isError."""
        client = ClaudeMemClient(worker_url=self.worker_url, project="proj-a")

        self.state.push_response(
            "/api/timeline",
            {
                "status": 200,
                "body": {"content": [{"type": "text", "text": "User Prompt #7\n| #101 | ok |"}]},
            },
        )
        mcp_res = client.timeline(anchor=101)
        self.assertTrue(mcp_res.get("ok"))
        self.assertEqual(mcp_res.get("ids"), [101])

        self.state.push_response(
            "/api/timeline",
            {
                "status": 200,
                "body": {
                    "content": [
                        {"type": "text", "text": "User Prompt #7\n| #101 | ok |"},
                        {"type": "image", "text": "#999"},
                        {"type": "text", "text": "Next id=102"},
                    ]
                },
            },
        )
        multi_res = client.timeline(query="ok")
        self.assertTrue(multi_res.get("ok"))
        self.assertEqual(multi_res.get("ids"), [101, 102])

        self.state.push_response(
            "/api/timeline",
            {
                "status": 200,
                "body": {
                    "isError": True,
                    "content": [{"type": "text", "text": "Anchor #101 not found"}],
                },
            },
        )
        err_res = client.timeline(anchor=101)
        self.assertFalse(err_res.get("ok"))
        self.assertEqual(err_res.get("ids"), [])

    def test_get_observations_batch_shapes_and_count_access_false(self) -> None:
        """Batch endpoint always sends countAccess=false and supports list and dict responses."""
        self.state.push_response(
            "/api/observations/batch",
            {"status": 200, "body": [{"id": 1, "project": "proj-a"}, {"id": 2, "project": "other"}]},
        )
        self.state.push_response(
            "/api/observations/batch",
            {"status": 200, "body": {"observations": [{"id": 3, "project": "proj-a"}]}},
        )
        tool = ClaudeMemMemory(worker_url=self.worker_url)

        list_res = asyncio.run(
            tool.async_invoke({"action": "get_observations", "project": "proj-a", "ids": [1, 2]}, {})
        )
        self.assertTrue(list_res.get("ok"))
        self.assertEqual([item.get("id") for item in list_res.get("observations", [])], [1])
        self.assertIs(self.state.requests[0].get("body", {}).get("countAccess"), False)

        dict_res = asyncio.run(tool.async_invoke({"action": "get_observations", "project": "proj-a", "ids": [3]}, {}))
        self.assertTrue(dict_res.get("ok"))
        self.assertEqual([item.get("id") for item in dict_res.get("observations", [])], [3])
        self.assertIs(self.state.requests[1].get("body", {}).get("countAccess"), False)

    def test_progressive_disclosure_recall_action(self) -> None:
        """Recall runs search -> timeline -> get_observations with countAccess=false."""
        self.state.push_response(
            "/api/search",
            {"status": 200, "body": {"observations": [{"id": 10, "project": "proj-a"}]}},
        )
        self.state.push_response(
            "/api/timeline",
            {"status": 200, "body": {"observations": [{"id": 11, "project": "proj-a"}]}},
        )
        self.state.push_response(
            "/api/observations/batch",
            {
                "status": 200,
                "body": {"observations": [{"id": 10, "project": "proj-a"}, {"id": 11, "project": "proj-a"}]},
            },
        )
        tool = ClaudeMemMemory(worker_url=self.worker_url)
        res = asyncio.run(
            tool.async_invoke(
                {"action": "recall", "project": "proj-a", "query": "auth", "include_timeline": True},
                {},
            )
        )
        self.assertTrue(res.get("ok"))
        self.assertEqual([item.get("id") for item in res.get("observations", [])], [10, 11])
        self.assertEqual(self.state.requests[2].get("body", {}).get("ids"), [10, 11])
        self.assertIs(self.state.requests[2].get("body", {}).get("countAccess"), False)

    def test_save_opt_in_and_worker_refusal_handling(self) -> None:
        """Save is disabled by default, obeys sly_data policy, and checks success/saved=false."""
        tool = ClaudeMemMemory(worker_url=self.worker_url)
        disabled_res = asyncio.run(tool.async_invoke({"action": "save", "project": "proj-a", "text": "note"}, {}))
        self.assertFalse(disabled_res.get("ok"))
        self.assertFalse(disabled_res.get("saved"))
        self.assertEqual(len(self.state.requests), 0)

        sly_denied = asyncio.run(
            tool.async_invoke(
                {"action": "save", "project": "proj-a", "text": "note", "allow_save": True},
                {"claude_mem_allow_save": False},
            )
        )
        self.assertFalse(sly_denied.get("ok"))
        self.assertEqual(len(self.state.requests), 0)

        self.state.push_response("/api/memory/save", {"status": 200, "body": {"success": False, "error": "full"}})
        refused_res = asyncio.run(
            tool.async_invoke({"action": "save", "project": "proj-a", "text": "note", "allow_save": True}, {})
        )
        self.assertFalse(refused_res.get("ok"))
        self.assertFalse(refused_res.get("saved"))

        self.state.push_response("/api/memory/save", {"status": 200, "body": {"saved": False}})
        saved_false_res = asyncio.run(
            tool.async_invoke({"action": "save", "project": "proj-a", "text": "note", "allow_save": True}, {})
        )
        self.assertFalse(saved_false_res.get("ok"))
        self.assertFalse(saved_false_res.get("saved"))

        self.state.push_response("/api/memory/save", {"status": 200, "body": {"success": True, "id": 5}})
        ok_res = asyncio.run(
            tool.async_invoke({"action": "save", "project": "proj-a", "text": "note", "allow_save": True}, {})
        )
        self.assertTrue(ok_res.get("ok"))
        self.assertTrue(ok_res.get("saved"))

    def test_privacy_scrubbing_and_empty_skip_and_linear_time(self) -> None:
        """Nested/reconstructed/unclosed <private>, secrets, recursive metadata, and linear runtime."""
        self.state.push_response("/api/memory/save", {"status": 200, "body": {"success": True}})
        tool = ClaudeMemMemory(worker_url=self.worker_url)

        empty_res = asyncio.run(
            tool.async_invoke(
                {
                    "action": "save",
                    "project": "proj-a",
                    "text": "<private>a<private>b</private>c</private>   ",
                    "allow_save": True,
                },
                {},
            )
        )
        self.assertTrue(empty_res.get("ok"))
        self.assertTrue(empty_res.get("skipped"))
        self.assertEqual(len(self.state.requests), 0)

        secret_text = (
            "Keep <private>hidden1</private> "
            "<pri</private>vate>hidden2</private> "
            "bearer tok: bearer my-secret-token-123 "
            "md _sk-1234567890abcdef_ "
            "gh ghp_1234567890abcdef1234 "
            "pat github_pat_1234567890abcdef123456 "
            "goog AIzaSyD1234567890abcdef12345 "
            "aws AKIAIOSFODNN7EXAMPLE "
            "slack xoxb-1234567890-abcdef "
            "-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY----- "
            '<private attr="1">TAIL_SECRET'
        )
        save_res = asyncio.run(
            tool.async_invoke(
                {
                    "action": "save",
                    "project": "proj-a",
                    "title": "Title sk-abcdefghijklmnop",
                    "text": secret_text,
                    "metadata": {
                        "key_ghp_1234567890abcdef1234": ["nested Bearer token_abcd_1234", "<private>x"],
                    },
                    "allow_save": True,
                },
                {},
            )
        )
        self.assertTrue(save_res.get("saved"))
        sent = self.state.requests[0].get("body", {})
        sent_text = sent.get("text", "")
        for leaked in (
            "hidden1",
            "hidden2",
            "TAIL_SECRET",
            "my-secret-token-123",
            "sk-1234567890abcdef",
            "ghp_1234567890abcdef1234",
            "github_pat_1234567890abcdef123456",
            "AIzaSyD1234567890abcdef12345",
            "AKIAIOSFODNN7EXAMPLE",
            "xoxb-1234567890-abcdef",
            "MIIE...",
        ):
            self.assertNotIn(leaked, sent_text)
        self.assertIn("_[REDACTED_SECRET]_", sent_text)
        self.assertEqual(sent.get("title"), "Title [REDACTED_SECRET]")
        sent_meta = sent.get("metadata", {})
        self.assertIn("key_[REDACTED_SECRET]", sent_meta)
        self.assertEqual(sent_meta.get("key_[REDACTED_SECRET]"), ["nested Bearer [REDACTED]", ""])

        malformed = ("<private " * 20000) + ("</private>" * 20000) + ("sk-" + "_" * 40000)
        start = time.monotonic()
        scrubbed = ClaudeMemClient.scrub_text(malformed)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 0.5)
        self.assertNotIn("</private>", scrubbed)

    def test_loopback_validation_crlf_and_project_derivation(self) -> None:
        """Loopback enforcement, untrusted args allow_remote block, CR/LF checks, and path-hash."""
        tool = ClaudeMemMemory()
        remote_url = "https://" + "remote.invalid:37777"
        res_remote = asyncio.run(
            tool.async_invoke(
                {"action": "health", "worker_url": remote_url, "allow_remote": True},
                {},
            )
        )
        self.assertFalse(res_remote.get("ok"))
        self.assertIn("non-loopback", res_remote.get("error", ""))

        self.assertEqual(ClaudeMemClient.validate_worker_url(remote_url, allow_remote=True), remote_url)
        ipv6_loopback = "http://" + "[::1]:37777/"
        self.assertEqual(ClaudeMemClient.validate_worker_url(ipv6_loopback), "http://" + "[::1]:37777")
        self.assertEqual(ClaudeMemClient.validate_worker_url("http://localhost:37777"), "http://localhost:37777")

        for bad_url in (
            "ftp://127.0.0.1:37777",
            "http://" + "user:pass@127.0.0.1:37777",
            "http://127.0.0.1:37777?x=1",
            "http://" + "0.0.0.0:37777",
        ):
            with self.assertRaises(ValueError):
                ClaudeMemClient.validate_worker_url(bad_url)

        with self.assertRaises(ValueError):
            ClaudeMemClient.validate_project("")
        with self.assertRaises(ValueError):
            ClaudeMemClient.validate_project("proj\r\nX-Injected: 1")
        with self.assertRaises(ValueError):
            ClaudeMemClient.validate_token("tok\nX-Injected: 1")

        with tempfile.TemporaryDirectory() as tmpdir:
            dir_a = Path(tmpdir) / "a" / "app"
            dir_b = Path(tmpdir) / "b" / "app"
            dir_a.mkdir(parents=True)
            dir_b.mkdir(parents=True)
            name_a = ClaudeMemClient.derive_project_name(dir_a)
            name_b = ClaudeMemClient.derive_project_name(dir_b)
            self.assertTrue(name_a.startswith("app-"))
            self.assertTrue(name_b.startswith("app-"))
            self.assertNotEqual(name_a, name_b)

    def test_redirect_proxy_oversized_incomplete_offline_and_presets(self) -> None:
        """Redirects, proxies, oversized reads, IncompleteRead, closed port, and MCP presets."""
        self.state.push_response(
            "/api/search",
            {"status": 302, "headers": {"Location": "http://localhost:9999/steal"}, "body": {}},
        )
        with patch.dict(
            os.environ,
            {"HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1"},
        ):
            client = ClaudeMemClient(worker_url=self.worker_url, project="proj-a", max_response_bytes=1024)
            redir_res = client.search(query="test")
            self.assertFalse(redir_res.get("ok"))
            self.assertEqual(redir_res.get("status_code"), 302)
            self.assertEqual(len(self.state.requests), 1)

            self.state.push_response("/api/search", {"status": 200, "raw_bytes": b"x" * 2048})
            oversized_res = client.search(query="test")
            self.assertFalse(oversized_res.get("ok"))
            self.assertIn("exceeded", oversized_res.get("error", ""))

            self.state.push_response("/api/search", {"truncate": True})
            trunc_res = client.search(query="test")
            self.assertFalse(trunc_res.get("ok"))
            self.assertTrue(trunc_res.get("offline"))

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            closed_port = sock.getsockname()[1]

        offline_tool = ClaudeMemMemory(worker_url=f"http://127.0.0.1:{closed_port}")
        offline_res = asyncio.run(offline_tool.async_invoke({"action": "health"}, {}))
        self.assertFalse(offline_res.get("ok"))
        self.assertTrue(offline_res.get("offline"))

        presets_res = asyncio.run(offline_tool.async_invoke({"action": "mcp_presets"}, {}))
        self.assertTrue(presets_res.get("ok"))
        self.assertIn("claude-mem@17.18.1", " ".join(presets_res.get("local_stdio", {}).get("args", [])))
        self.assertEqual(presets_res.get("hosted_streamable_http", {}).get("url"), "https://cmem.ai/api/mcp")

    def test_netrc_ignored_invalid_json_503_and_sly_data_not_logged(self) -> None:
        """Ignore .netrc, handle invalid JSON and HTTP 503, and never log sly_data secrets."""
        with tempfile.TemporaryDirectory() as tmpdir:
            netrc_path = Path(tmpdir) / ".netrc"
            netrc_path.write_text("machine 127.0.0.1 login leaked password supersecret\n", encoding="utf-8")
            self.state.push_response("/api/search", {"status": 200, "raw_bytes": b"{broken-json"})
            self.state.push_response("/api/search", {"status": 503, "body": {"error": "down"}})
            self.state.push_response("/api/search", {"status": 200, "body": {"observations": []}})

            tool = ClaudeMemMemory(worker_url=self.worker_url)
            with (
                patch.dict(os.environ, {"NETRC": str(netrc_path)}),
                self.assertLogs("coded_tools.tools.claude_mem", level=logging.DEBUG) as log_ctx,
            ):
                bad_json_res = asyncio.run(
                    tool.async_invoke(
                        {"action": "search", "project": "proj-a", "query": "q"},
                        {"claude_mem_token": "sly-secret-do-not-log"},
                    )
                )
                self.assertFalse(bad_json_res.get("ok"))
                self.assertIn("Invalid JSON", bad_json_res.get("error", ""))

                err_503_res = asyncio.run(
                    tool.async_invoke({"action": "search", "project": "proj-a", "query": "q"}, {})
                )
                self.assertFalse(err_503_res.get("ok"))
                self.assertEqual(err_503_res.get("status_code"), 503)

                unsupported_res = asyncio.run(tool.async_invoke({"action": "unknown_op"}, {}))
                self.assertFalse(unsupported_res.get("ok"))
                self.assertIn("Unsupported action", unsupported_res.get("error", ""))

                ok_res = asyncio.run(
                    tool.async_invoke(
                        {"action": "search", "project": "proj-a", "query": "q"},
                        {"claude_mem_token": "sly-secret-do-not-log"},
                    )
                )
                self.assertTrue(ok_res.get("ok"))

            joined_logs = "\n".join(log_ctx.output)
            self.assertNotIn("sly-secret-do-not-log", joined_logs)
            for req in self.state.requests:
                auth_header = req.get("headers", {}).get("authorization", "")
                self.assertNotIn("Basic", auth_header)
                self.assertNotIn("supersecret", auth_header)
