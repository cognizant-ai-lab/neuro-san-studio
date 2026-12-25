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

"""Pure-stdlib loopback HTTP client and privacy scrubber for Claude-Mem."""

import hashlib
import http.client
import ipaddress
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_WORKER_URL = "http://127.0.0.1:37777"
USER_AGENT = "claude-mem-neuro-san-studio/0.1.0"
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024

LOCAL_STDIO_MCP: dict[str, Any] = {
    "command": "npx",
    "args": ["-y", "claude-mem@17.18.1", "mcp"],
    "requirements": "Node ^20.19.0 || >=22.12.0, Bun >=1.2.16",
    "install_command": "npx claude-mem install",
}

HOSTED_STREAMABLE_HTTP_MCP: dict[str, Any] = {
    "url": "https://cmem.ai/api/mcp",
    "transport": "streamable_http",
    "oauth_register_url": "https://cmem.ai/oauth/register",
    "auth": "OAuth 2.1 PKCE + RFC 7591 DCR (no static API key)",
}

_INNERMOST_PRIVATE_RE = re.compile(
    r"<private(?:\s[^<>]*)?>(?:(?!</?private(?:\s[^<>]*)?>).)*?</private(?:\s[^<>]*)?>",
    re.IGNORECASE | re.DOTALL,
)
_RECONSTRUCTED_CLOSE_PRIVATE_RE = re.compile(
    r"(<[^<>]*)(?:</private(?:\s[^<>]*)?>)+",
    re.IGNORECASE,
)
_STRAY_CLOSE_PRIVATE_RE = re.compile(r"</private(?:\s[^<>]*)?>", re.IGNORECASE)
_UNCLOSED_PRIVATE_RE = re.compile(r"<private(?=\s|>|/|$).*", re.IGNORECASE | re.DOTALL)
_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----|[\s\S]*)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(
    r"(?<![A-Za-z0-9])Bearer[ \t]+[A-Za-z0-9._~+/=-]{4,}(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_API_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"sk-[A-Za-z0-9_-]{11,}[A-Za-z0-9]"
    r"|gh[pousr]_[A-Za-z0-9_]{16,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|AIza[A-Za-z0-9_-]{16,}"
    r"|AKIA[0-9A-Z]{12,}"
    r"|xox[bpas]-[A-Za-z0-9-]{10,}"
    r")(?![A-Za-z0-9])"
)
_USER_PROMPT_HEADING_RE = re.compile(r"User\s+Prompt\s+#\d+", re.IGNORECASE)
_OBSERVATION_ID_RE = re.compile(r"(?:#|id[:=]\s*)(\d+)", re.IGNORECASE)
_CONTAINER_KEYS = ("observations", "sessions", "prompts", "results", "items")
_LOOPBACK_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject HTTP 3xx redirects rather than following them automatically."""

    # pylint: disable=too-many-arguments,too-many-positional-arguments
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        """Raise HTTPError immediately when the worker returns any 3xx redirect."""
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            f"Redirects are disabled ({code} {msg})",
            headers,
            fp,
        )


class ClaudeMemClient:
    """
    Opt-in HTTP client for a local Claude-Mem worker (:37777).

    Enforces loopback-only URL validation (unless allow_remote=True), disables
    automatic redirects and environment proxy/.netrc leakage, caps response sizes,
    scrubs <private> tags and credentials before optional saves, and enforces
    fail-closed per-project isolation.
    """

    # pylint: disable=too-many-arguments,too-many-positional-arguments
    def __init__(
        self,
        worker_url: str | None = None,
        project: str | None = None,
        token: str | None = None,
        allow_remote: bool = False,
        allow_save: bool = False,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_response_bytes: int = MAX_RESPONSE_BYTES,
    ) -> None:
        """Initialize client configuration without performing network I/O."""
        raw_url = worker_url if worker_url is not None else DEFAULT_WORKER_URL
        self.worker_url = self.validate_worker_url(raw_url, allow_remote=allow_remote)
        self.default_project = self.validate_project(project) if project is not None else None
        self.token = self.validate_token(token)
        self.allow_remote = bool(allow_remote)
        self.allow_save = bool(allow_save)
        self.timeout_seconds = max(0.1, float(timeout_seconds))
        self.max_response_bytes = max(1024, int(max_response_bytes))

    @staticmethod
    def _reject_control_chars(value: str, field_name: str) -> None:
        """Reject CR, LF, and NUL characters to prevent header or query injection."""
        if "\r" in value or "\n" in value or "\x00" in value:
            raise ValueError(f"Invalid {field_name}: CR, LF, and NUL characters are forbidden.")

    @classmethod
    def validate_worker_url(cls, worker_url: str, allow_remote: bool = False) -> str:
        """Validate worker URL scheme, credentials, and loopback-only host policy."""
        if not isinstance(worker_url, str) or not worker_url.strip():
            raise ValueError("worker_url must be a non-empty URL string.")
        cleaned = worker_url.strip()
        cls._reject_control_chars(cleaned, "worker_url")

        parsed = urllib.parse.urlparse(cleaned)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"}:
            raise ValueError(f"Unsupported worker_url scheme: {scheme or '<empty>'}.")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("worker_url must not embed user:pass credentials.")
        if parsed.query or parsed.fragment:
            raise ValueError("worker_url must not include query parameters or fragments.")

        hostname = (parsed.hostname or "").strip().lower()
        if not hostname:
            raise ValueError("worker_url must include a valid hostname.")

        if not allow_remote and not cls._is_loopback_host(hostname):
            raise ValueError(f"Refusing non-loopback worker_url host '{hostname}' without explicit allow_remote=True.")
        return cleaned.rstrip("/")

    @staticmethod
    def _is_loopback_host(hostname: str) -> bool:
        """Return True only for localhost or verified loopback IP literals."""
        if hostname in _LOOPBACK_HOSTNAMES:
            return True
        try:
            return ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            return False

    @classmethod
    def validate_project(cls, project: str | None) -> str:
        """Fail closed when project is missing, blank, or contains CR/LF."""
        if not isinstance(project, str) or not project.strip():
            raise ValueError("project is required and must be a non-empty string.")
        cls._reject_control_chars(project, "project")
        return project.strip()

    @classmethod
    def validate_token(cls, token: str | None) -> str | None:
        """Validate optional bearer/worker token for control characters."""
        if token is None or token == "":
            return None
        if not isinstance(token, str):
            raise ValueError("token must be a string when provided.")
        cls._reject_control_chars(token, "token")
        return token

    @staticmethod
    def derive_project_name(directory: str | Path) -> str:
        """Derive a collision-resistant <basename>-<sha256_8> project identifier."""
        resolved = Path(directory).resolve()
        digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:8]
        raw_base = resolved.name or "workspace"
        safe_base = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_base).strip("-") or "workspace"
        return f"{safe_base}-{digest}"

    @classmethod
    def scrub_text(cls, text: str) -> str:
        """
        Strip <private> blocks (fixed-point nested + unclosed) and redact credentials.

        Stray closing </private> tags are normalized inside the fixed-point loop
        before matching unclosed <private... prefixes to EOF so reconstructed openers
        cannot leak private content.
        """
        current = text
        while True:
            while True:
                stripped = _INNERMOST_PRIVATE_RE.sub("", current)
                if stripped == current:
                    break
                current = stripped
            reconstructed = _RECONSTRUCTED_CLOSE_PRIVATE_RE.sub(r"\1", current)
            if reconstructed != current:
                current = reconstructed
                continue
            cleaned = _STRAY_CLOSE_PRIVATE_RE.sub("", current)
            if cleaned == current:
                break
            current = cleaned

        current = _UNCLOSED_PRIVATE_RE.sub("", current)
        current = _PEM_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY]", current)
        current = _BEARER_RE.sub("Bearer [REDACTED]", current)
        current = _API_KEY_RE.sub("[REDACTED_SECRET]", current)
        return current

    @classmethod
    def scrub_value(cls, value: Any) -> Any:
        """Recursively scrub strings across dict keys/values and sequence items."""
        if isinstance(value, str):
            return cls.scrub_text(value)
        if isinstance(value, dict):
            return {
                (cls.scrub_text(key) if isinstance(key, str) else key): cls.scrub_value(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [cls.scrub_value(item) for item in value]
        if isinstance(value, tuple):
            return tuple(cls.scrub_value(item) for item in value)
        return value

    @classmethod
    def filter_by_project(cls, payload: Any, project: str) -> Any:
        """Defensively filter returned items whose explicit project differs."""
        if isinstance(payload, list):
            return [item for item in payload if not isinstance(item, dict) or item.get("project") in (None, project)]
        if isinstance(payload, dict):
            filtered = dict(payload)
            for key in _CONTAINER_KEYS:
                container = filtered.get(key)
                if isinstance(container, list):
                    filtered[key] = cls.filter_by_project(container, project)
            return filtered
        return payload

    @staticmethod
    def _collect_ids_from_items(items: Any, ids: list[int], seen: set[int]) -> None:
        """Append unique integer observation IDs from a list of item dicts."""
        if not isinstance(items, list):
            return
        for item in items:
            obs_id = item.get("id") if isinstance(item, dict) else None
            if isinstance(obs_id, int) and not isinstance(obs_id, bool) and obs_id not in seen:
                seen.add(obs_id)
                ids.append(obs_id)

    @staticmethod
    def _extract_text_from_payload(payload: dict[str, Any]) -> str:
        """Collect and join text from string fields and MCP list content blocks."""
        parts: list[str] = []
        for field in ("text", "markdown", "content"):
            value = payload.get(field)
            if isinstance(value, str) and value:
                parts.append(value)
            elif isinstance(value, list):
                for block in value:
                    if isinstance(block, str) and block:
                        parts.append(block)
                    elif isinstance(block, dict):
                        block_type = block.get("type")
                        block_text = block.get("text")
                        if block_type in (None, "text") and isinstance(block_text, str) and block_text:
                            parts.append(block_text)
        return "\n".join(parts)

    @classmethod
    def extract_observation_ids(cls, payload: Any) -> list[int]:
        """Extract numeric observation IDs while ignoring 'User Prompt #<n>' headings."""
        ids: list[int] = []
        seen: set[int] = set()
        if not isinstance(payload, dict) or payload.get("isError") is True:
            return ids

        for key in _CONTAINER_KEYS:
            cls._collect_ids_from_items(payload.get(key), ids, seen)

        text_blob = cls._extract_text_from_payload(payload)
        if text_blob:
            cleaned_text = _USER_PROMPT_HEADING_RE.sub("", text_blob)
            for match in _OBSERVATION_ID_RE.finditer(cleaned_text):
                obs_id = int(match.group(1))
                if obs_id not in seen:
                    seen.add(obs_id)
                    ids.append(obs_id)
        return ids

    @staticmethod
    def _build_opener() -> urllib.request.OpenerDirector:
        """Build an opener with empty ProxyHandler and strict redirect refusal."""
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
        )

    def _resolve_project(self, project: str | None) -> str:
        """Resolve and validate the required project scope."""
        candidate = project if project is not None else self.default_project
        return self.validate_project(candidate)

    def _build_headers(self, include_auth: bool, has_body: bool) -> dict[str, str]:
        """Build safe request headers with zero browser headers and optional auth."""
        headers: dict[str, str] = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }
        if has_body:
            headers["Content-Type"] = "application/json"
        if include_auth and self.token:
            headers["X-Claude-Mem-Token"] = self.token
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _read_bounded(self, response: Any) -> bytes:
        """Read response body up to max_response_bytes, detecting truncation or overflow."""
        buf = bytearray()
        chunk_size = min(65536, self.max_response_bytes + 1)
        while True:
            remaining = (self.max_response_bytes + 1) - len(buf)
            chunk = response.read(min(chunk_size, remaining))
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > self.max_response_bytes:
                raise ValueError(f"Worker response exceeded {self.max_response_bytes} bytes limit.")
        expected_remaining = getattr(response, "length", None)
        if isinstance(expected_remaining, int) and expected_remaining > 0:
            raise http.client.IncompleteRead(bytes(buf), expected_remaining)
        return bytes(buf)

    @staticmethod
    def _decode_json_bytes(raw: bytes, status_code: int, path: str) -> dict[str, Any]:
        """Decode bounded UTF-8 JSON bytes into a structured worker response."""
        try:
            decoded = raw.decode("utf-8")
            parsed = json.loads(decoded) if decoded.strip() else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.warning("Claude-Mem invalid JSON on %s: %s", path, exc)
            return {
                "ok": False,
                "offline": False,
                "status_code": status_code,
                "error": f"Invalid JSON response: {exc}",
            }
        return {
            "ok": True,
            "offline": False,
            "status_code": status_code,
            "data": parsed,
        }

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        include_auth: bool = True,
    ) -> dict[str, Any]:
        """Execute a bounded loopback HTTP request and degrade gracefully offline."""
        body_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            f"{self.worker_url}{path}",
            data=body_bytes,
            headers=self._build_headers(include_auth=include_auth, has_body=body_bytes is not None),
            method=method,
        )

        try:
            with self._build_opener().open(request, timeout=self.timeout_seconds) as response:
                status_code = getattr(response, "status", 200)
                raw = self._read_bounded(response)
        except urllib.error.HTTPError as exc:
            logger.warning("Claude-Mem HTTP %s on %s: %s", exc.code, path, exc.reason)
            return {
                "ok": False,
                "offline": 300 <= exc.code < 400,
                "status_code": exc.code,
                "error": f"HTTP {exc.code}: {exc.reason}",
            }
        except (
            urllib.error.URLError,
            http.client.IncompleteRead,
            http.client.HTTPException,
            TimeoutError,
            OSError,
        ) as exc:
            logger.warning("Claude-Mem worker unavailable on %s: %s", path, exc)
            return {"ok": False, "offline": True, "error": str(exc)}
        except ValueError as exc:
            logger.warning("Claude-Mem oversized response on %s: %s", path, exc)
            return {"ok": False, "offline": False, "error": str(exc)}

        return self._decode_json_bytes(raw, status_code, path)

    def health(self) -> dict[str, Any]:
        """Check worker health via GET /api/health without sending any auth headers."""
        result = self._request_json("GET", "/api/health", include_auth=False)
        if not result.get("ok"):
            return result
        return {
            "ok": True,
            "offline": False,
            "status_code": result.get("status_code"),
            "health": result.get("data"),
        }

    def search(
        self,
        query: str = "",
        project: str | None = None,
        obs_type: str | None = None,
        result_type: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Query GET /api/search?format=json with fail-closed project isolation."""
        resolved_project = self._resolve_project(project)
        params: dict[str, str] = {
            "format": "json",
            "project": resolved_project,
        }
        if query:
            params["query"] = query
        if obs_type:
            params["obs_type"] = obs_type
        if result_type:
            params["type"] = result_type
        if limit is not None:
            params["limit"] = str(int(limit))

        encoded = urllib.parse.urlencode(params)
        result = self._request_json("GET", f"/api/search?{encoded}", include_auth=True)
        if not result.get("ok"):
            result["results"] = []
            return result

        filtered = self.filter_by_project(result.get("data"), resolved_project)
        return {
            "ok": True,
            "offline": False,
            "project": resolved_project,
            "data": filtered,
        }

    def semantic_context(
        self,
        query: str,
        project: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """
        Query POST /api/context/semantic only when len(query.strip()) >= 3.

        Shorter non-empty queries fall back cleanly to GET /api/search?format=json;
        blank queries return an empty result without hitting /api/context/semantic.
        """
        resolved_project = self._resolve_project(project)
        stripped = query.strip() if isinstance(query, str) else ""
        if len(stripped) < 3:
            if not stripped:
                return {
                    "ok": True,
                    "offline": False,
                    "project": resolved_project,
                    "fallback": "empty_query",
                    "data": {"observations": []},
                }
            fallback = self.search(query=stripped, project=resolved_project, limit=limit)
            fallback["fallback"] = "search"
            return fallback

        payload: dict[str, Any] = {
            "query": stripped,
            "project": resolved_project,
        }
        if limit is not None:
            payload["limit"] = int(limit)

        result = self._request_json("POST", "/api/context/semantic", payload=payload, include_auth=True)
        if not result.get("ok"):
            result["results"] = []
            return result

        filtered = self.filter_by_project(result.get("data"), resolved_project)
        return {
            "ok": True,
            "offline": False,
            "project": resolved_project,
            "data": filtered,
        }

    def timeline(
        self,
        project: str | None = None,
        anchor: int | str | None = None,
        query: str | None = None,
        depth_before: int | None = None,
        depth_after: int | None = None,
    ) -> dict[str, Any]:
        """Query GET /api/timeline enforcing anchor XOR query and isError handling."""
        resolved_project = self._resolve_project(project)
        has_anchor = anchor is not None and str(anchor).strip() != ""
        has_query = isinstance(query, str) and query.strip() != ""
        if has_anchor == has_query:
            raise ValueError("timeline requires exactly one of 'anchor' or 'query' (mutually exclusive).")

        params: dict[str, str] = {"project": resolved_project}
        if has_anchor:
            params["anchor"] = str(anchor).strip()
        if has_query and query is not None:
            params["query"] = query.strip()
        if depth_before is not None:
            params["depth_before"] = str(int(depth_before))
        if depth_after is not None:
            params["depth_after"] = str(int(depth_after))

        encoded = urllib.parse.urlencode(params)
        result = self._request_json("GET", f"/api/timeline?{encoded}", include_auth=True)
        if not result.get("ok"):
            result["ids"] = []
            return result

        data = result.get("data")
        if isinstance(data, dict) and data.get("isError") is True:
            return {
                "ok": False,
                "offline": False,
                "project": resolved_project,
                "error": data.get("error") or "Worker returned isError=true for timeline.",
                "ids": [],
                "data": {"observations": []},
            }

        filtered = self.filter_by_project(data, resolved_project)
        return {
            "ok": True,
            "offline": False,
            "project": resolved_project,
            "ids": self.extract_observation_ids(filtered),
            "data": filtered,
        }

    def get_observations(
        self,
        ids: list[int | str],
        project: str | None = None,
    ) -> dict[str, Any]:
        """Fetch full observations via POST /api/observations/batch with countAccess=false."""
        resolved_project = self._resolve_project(project)
        if not isinstance(ids, list) or not ids:
            return {
                "ok": True,
                "offline": False,
                "project": resolved_project,
                "observations": [],
            }

        payload = {
            "ids": ids,
            "countAccess": False,
            "project": resolved_project,
        }
        result = self._request_json("POST", "/api/observations/batch", payload=payload, include_auth=True)
        if not result.get("ok"):
            result["observations"] = []
            return result

        data = result.get("data")
        if isinstance(data, list):
            observations = self.filter_by_project(data, resolved_project)
        elif isinstance(data, dict):
            raw_obs = data.get("observations")
            observations = self.filter_by_project(raw_obs, resolved_project) if isinstance(raw_obs, list) else []
        else:
            observations = []

        return {
            "ok": True,
            "offline": False,
            "project": resolved_project,
            "observations": observations,
        }

    def save_memory(
        self,
        text: str,
        project: str | None = None,
        title: str | None = None,
        obs_type: str | None = None,
        metadata: dict[str, Any] | None = None,
        allow_save: bool | None = None,
    ) -> dict[str, Any]:
        """Save redacted memory via opt-in POST /api/memory/save."""
        resolved_project = self._resolve_project(project)
        save_enabled = self.allow_save if allow_save is None else bool(allow_save)
        if not save_enabled:
            return {
                "ok": False,
                "saved": False,
                "project": resolved_project,
                "error": "Memory writes are opt-in only; set allow_save=True to enable POST /api/memory/save.",
            }

        if not isinstance(text, str):
            raise ValueError("text must be a string.")

        scrubbed_text = self.scrub_text(text)
        if not scrubbed_text.strip():
            return {
                "ok": True,
                "saved": False,
                "skipped": True,
                "reason": "empty_after_redaction",
                "project": resolved_project,
            }

        payload: dict[str, Any] = {
            "text": scrubbed_text,
            "project": resolved_project,
        }
        if isinstance(title, str) and title.strip():
            scrubbed_title = self.scrub_text(title)
            if scrubbed_title.strip():
                payload["title"] = scrubbed_title
        if isinstance(obs_type, str) and obs_type.strip():
            payload["type"] = obs_type.strip()
        if isinstance(metadata, dict):
            payload["metadata"] = self.scrub_value(metadata)

        result = self._request_json("POST", "/api/memory/save", payload=payload, include_auth=True)
        if not result.get("ok"):
            result["saved"] = False
            return result

        data = result.get("data")
        if isinstance(data, dict) and (data.get("success") is False or data.get("saved") is False):
            return {
                "ok": False,
                "saved": False,
                "offline": False,
                "project": resolved_project,
                "error": data.get("error") or data.get("message") or "Worker refused memory save.",
                "data": data,
            }

        return {
            "ok": True,
            "saved": True,
            "offline": False,
            "project": resolved_project,
            "data": data,
        }
