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

"""
Implementation of the `neuro-san-studio check-llm-keys` command.

Three-tier validation for LLM API keys and other critical environment variables:

- Tier 1: Placeholder detection (always runs)
- Tier 2: Format validation (always runs)
- Tier 3: Live validation via API calls (optional)
"""

import os
import re
from dataclasses import dataclass
from enum import Enum
from typing import Callable
from typing import Optional

# Optional dependencies for live validation (Tier 3)
try:
    from anthropic import Anthropic
    from anthropic import AuthenticationError as AnthropicAuthError
    from anthropic import BadRequestError as AnthropicBadRequestError
    from anthropic import RateLimitError as AnthropicRateLimitError

    HAS_ANTHROPIC = True
except ImportError:
    HAS_ANTHROPIC = False

try:
    from google import genai

    HAS_GOOGLE = True
except ImportError:
    HAS_GOOGLE = False

try:
    from openai import AuthenticationError as OpenAIAuthError
    from openai import OpenAI
    from openai import RateLimitError as OpenAIRateLimitError

    HAS_OPENAI = True
except ImportError:
    HAS_OPENAI = False


class KeyLength(Enum):
    """Length requirements for API keys."""

    MINIMUM = 20
    AWS_ACCESS_KEY_ID = 20
    AWS_SECRET_ACCESS_KEY = 40


class ValidationStatus(Enum):
    """Status of environment variable validation."""

    VALID = "valid"
    NOT_SET = "not_set"
    PLACEHOLDER = "placeholder"
    INVALID_FORMAT = "invalid_format"
    INVALID_KEY = "invalid_key"
    RATE_LIMITED = "rate_limited"
    NO_CREDITS = "no_credits"
    NETWORK_ERROR = "network_error"
    UNKNOWN_ERROR = "unknown_error"


@dataclass
class ValidationResult:
    """Result of validating an environment variable."""

    var_name: str
    status: ValidationStatus
    message: str
    masked_value: Optional[str] = None


class EnvValidator:
    """Validates environment variables for LLM API keys and other critical settings."""

    PLACEHOLDER_PATTERNS = [
        "YOUR_",
        "REPLACE",
        "INSERT",
        "TODO",
        "CHANGEME",
        "CHANGE_ME",
        "ENTER_",
        "PUT_",
        "ADD_",
        "<",
        ">",
        "xxx",
        "...",
    ]

    KEY_FORMAT_VALIDATORS: dict[str, Callable[[str], tuple[bool, str]]] = {
        "OPENAI_API_KEY": lambda v: (
            (v.startswith("sk-") and len(v) >= KeyLength.MINIMUM.value),
            f"OpenAI keys should start with 'sk-' and be at least {KeyLength.MINIMUM.value} characters",
        ),
        "ANTHROPIC_API_KEY": lambda v: (
            (v.startswith("sk-ant-") and len(v) >= KeyLength.MINIMUM.value),
            f"Anthropic keys should start with 'sk-ant-' and be at least {KeyLength.MINIMUM.value} characters",
        ),
        "GOOGLE_API_KEY": lambda v: (
            re.fullmatch(rf"[A-Za-z0-9_-]{{{KeyLength.MINIMUM.value},}}", v) is not None,
            f"Google API keys should contain at least {KeyLength.MINIMUM.value} "
            "ASCII letters, digits, hyphens, or underscores",
        ),
        "AWS_ACCESS_KEY_ID": lambda v: (
            (v.startswith(("AKIA", "ASIA")) and len(v) == KeyLength.AWS_ACCESS_KEY_ID.value),
            "AWS Access Key IDs should start with 'AKIA' or 'ASIA' "
            f"and be exactly {KeyLength.AWS_ACCESS_KEY_ID.value} characters",
        ),
        "AWS_SECRET_ACCESS_KEY": lambda v: (
            (len(v) == KeyLength.AWS_SECRET_ACCESS_KEY.value),
            f"AWS Secret Access Keys should be exactly {KeyLength.AWS_SECRET_ACCESS_KEY.value} characters",
        ),
        "AZURE_OPENAI_API_KEY": lambda v: (
            (len(v) >= KeyLength.MINIMUM.value),
            f"Azure OpenAI keys should be at least {KeyLength.MINIMUM.value} characters",
        ),
        "BRAVE_API_KEY": lambda v: (
            (len(v) >= KeyLength.MINIMUM.value),
            f"Brave API keys should be at least {KeyLength.MINIMUM.value} characters",
        ),
        # Length only, not an "fc-" prefix check: a self-hosted Firecrawl instance issues keys
        # that do not carry the hosted service's prefix.
        "FIRECRAWL_API_KEY": lambda v: (
            (len(v) >= KeyLength.MINIMUM.value),
            f"Firecrawl API keys should be at least {KeyLength.MINIMUM.value} characters",
        ),
        "FXMACRODATA_API_KEY": lambda v: (
            (len(v) >= KeyLength.MINIMUM.value),
            f"FXMacroData API keys should be at least {KeyLength.MINIMUM.value} characters",
        ),
        "SERPAPI_API_KEY": lambda v: (
            (len(v) >= KeyLength.MINIMUM.value),
            f"SerpApi API keys should be at least {KeyLength.MINIMUM.value} characters",
        ),
        "SERPLY_API_KEY": lambda v: (
            (len(v) >= KeyLength.MINIMUM.value),
            f"Serply API keys should be at least {KeyLength.MINIMUM.value} characters",
        ),
    }

    LLM_API_KEYS = [
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_ENDPOINT",
    ]

    def __init__(self):
        """Initialize the environment validator."""
        self.results: list[ValidationResult] = []

    @staticmethod
    def mask_value(value: str) -> str:
        """Mask a sensitive value, showing only first 4 and last 4 characters."""
        if not value:
            return "***"
        if len(value) <= 12:
            return "***"
        return f"{value[:4]}...{value[-4:]}"

    def is_placeholder(self, value: str) -> bool:
        """Check if a value appears to be a placeholder."""
        if not value:
            return True
        value_upper = value.upper()
        return any(pattern in value_upper for pattern in self.PLACEHOLDER_PATTERNS)

    def validate_tier1(self, var_name: str) -> ValidationResult:
        """Tier 1: Check if variable is set and not a placeholder."""
        value = os.getenv(var_name)

        if not value:
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.NOT_SET,
                message="Configure in .env file",
                masked_value=None,
            )

        if self.is_placeholder(value):
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.PLACEHOLDER,
                message="Appears to be a placeholder value",
                masked_value=self.mask_value(value),
            )

        return ValidationResult(
            var_name=var_name,
            status=ValidationStatus.VALID,
            message="Set",
            masked_value=self.mask_value(value),
        )

    def validate_tier2(self, var_name: str) -> ValidationResult:
        """Tier 2: Validate the format of the value."""
        tier1_result = self.validate_tier1(var_name)
        if tier1_result.status != ValidationStatus.VALID:
            return tier1_result

        value = os.getenv(var_name, "")

        if var_name in self.KEY_FORMAT_VALIDATORS:
            is_valid, error_msg = self.KEY_FORMAT_VALIDATORS[var_name](value)
            if not is_valid:
                return ValidationResult(
                    var_name=var_name,
                    status=ValidationStatus.INVALID_FORMAT,
                    message=error_msg,
                    masked_value=self.mask_value(value),
                )

        return ValidationResult(
            var_name=var_name,
            status=ValidationStatus.VALID,
            message="Format valid",
            masked_value=self.mask_value(value),
        )

    def validate_tier3_openai(self, var_name: str) -> ValidationResult:
        """Validate OpenAI API key with a live API call."""
        tier2_result = self.validate_tier2(var_name)
        if tier2_result.status != ValidationStatus.VALID:
            return tier2_result

        value = os.getenv(var_name, "")

        if not HAS_OPENAI:
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.UNKNOWN_ERROR,
                message="openai package not installed - skipping live validation",
                masked_value=self.mask_value(value),
            )

        try:
            client = OpenAI(api_key=value)
            client.models.list()
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.VALID,
                message="API key verified",
                masked_value=self.mask_value(value),
            )
        except OpenAIAuthError:
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.INVALID_KEY,
                message="Authentication failed - invalid API key",
                masked_value=self.mask_value(value),
            )
        except OpenAIRateLimitError:
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.RATE_LIMITED,
                message="Rate limited - key may be valid but quota exceeded",
                masked_value=self.mask_value(value),
            )
        except Exception as e:  # pylint: disable=broad-exception-caught
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.NETWORK_ERROR,
                message=f"Connection error: {type(e).__name__}",
                masked_value=self.mask_value(value),
            )

    def validate_tier3_anthropic(self, var_name: str) -> ValidationResult:
        """Validate Anthropic API key with a live API call."""
        tier2_result = self.validate_tier2(var_name)
        if tier2_result.status != ValidationStatus.VALID:
            return tier2_result

        value = os.getenv(var_name, "")

        if not HAS_ANTHROPIC:
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.UNKNOWN_ERROR,
                message="anthropic package not installed - skipping live validation",
                masked_value=self.mask_value(value),
            )

        try:
            client = Anthropic(api_key=value)
            client.messages.count_tokens(
                model="claude-sonnet-4-6",
                messages=[{"role": "user", "content": "test"}],
            )
        except AnthropicBadRequestError:
            # 400 means the key authenticated but the request was malformed — key is valid.
            pass
        except AnthropicAuthError:
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.INVALID_KEY,
                message="Authentication failed - invalid API key",
                masked_value=self.mask_value(value),
            )
        except AnthropicRateLimitError:
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.RATE_LIMITED,
                message="Rate limited - key may be valid but quota exceeded",
                masked_value=self.mask_value(value),
            )
        except Exception as e:  # pylint: disable=broad-exception-caught
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.NETWORK_ERROR,
                message=f"Connection error: {type(e).__name__}",
                masked_value=self.mask_value(value),
            )

        return ValidationResult(
            var_name=var_name,
            status=ValidationStatus.VALID,
            message="API key verified",
            masked_value=self.mask_value(value),
        )

    def validate_tier3_google(self, var_name: str) -> ValidationResult:
        """Validate Google API key with a live API call."""
        tier2_result = self.validate_tier2(var_name)
        if tier2_result.status != ValidationStatus.VALID:
            return tier2_result

        value = os.getenv(var_name, "")

        if not HAS_GOOGLE:
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.UNKNOWN_ERROR,
                message="google-genai package not installed - skipping live validation",
                masked_value=self.mask_value(value),
            )

        try:
            client = genai.Client(api_key=value)
            list(client.models.list())
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.VALID,
                message="API key verified",
                masked_value=self.mask_value(value),
            )
        except Exception as e:  # pylint: disable=broad-exception-caught
            error_msg = str(e).lower()
            if "api key" in error_msg or "invalid" in error_msg or "401" in error_msg:
                return ValidationResult(
                    var_name=var_name,
                    status=ValidationStatus.INVALID_KEY,
                    message="Authentication failed - invalid API key",
                    masked_value=self.mask_value(value),
                )
            return ValidationResult(
                var_name=var_name,
                status=ValidationStatus.NETWORK_ERROR,
                message=f"Connection error: {type(e).__name__}",
                masked_value=self.mask_value(value),
            )

    def validate_tier3(self, var_name: str) -> ValidationResult:
        """Tier 3: Validate with a live API call."""
        if var_name == "OPENAI_API_KEY":
            return self.validate_tier3_openai(var_name)
        if var_name == "ANTHROPIC_API_KEY":
            return self.validate_tier3_anthropic(var_name)
        if var_name == "GOOGLE_API_KEY":
            return self.validate_tier3_google(var_name)
        return self.validate_tier2(var_name)

    def validate_all(self, tier: int = 2) -> list[ValidationResult]:
        """Validate all known LLM API keys."""
        self.results = []

        for var_name in self.LLM_API_KEYS:
            if tier >= 3:
                result = self.validate_tier3(var_name)
            elif tier >= 2:
                result = self.validate_tier2(var_name)
            else:
                result = self.validate_tier1(var_name)
            self.results.append(result)

        return self.results

    def print_results(self, results: Optional[list[ValidationResult]] = None) -> None:
        """Print validation results in a formatted table."""
        if results is None:
            results = self.results

        if not results:
            print("No validation results to display.")
            return

        print("\n" + "=" * 70)
        print("Environment Variable Validation Results")
        print("=" * 70)

        valid_results = [r for r in results if r.status == ValidationStatus.VALID]
        warning_results = [r for r in results if r.status in (ValidationStatus.NOT_SET, ValidationStatus.PLACEHOLDER)]
        error_results = [
            r
            for r in results
            if r.status
            not in (
                ValidationStatus.VALID,
                ValidationStatus.NOT_SET,
                ValidationStatus.PLACEHOLDER,
            )
        ]

        if valid_results:
            print("\n[VALID]")
            for r in valid_results:
                print(f"  {r.var_name}: {r.masked_value} - {r.message}")

        if warning_results:
            print("\n[WARNING]")
            for r in warning_results:
                status_icon = "!" if r.status == ValidationStatus.PLACEHOLDER else "-"
                masked = r.masked_value or "not set"
                print(f"  {status_icon} {r.var_name}: {masked} - {r.message}")

        if error_results:
            print("\n[ERROR]")
            for r in error_results:
                print(f"  X {r.var_name}: {r.masked_value} - {r.message}")

        print("\n" + "=" * 70)

        total = len(results)
        valid_count = len(valid_results)
        warning_count = len(warning_results)
        error_count = len(error_results)

        print(f"Summary: {valid_count}/{total} valid, {warning_count} warnings, {error_count} errors")
        print("=" * 70 + "\n")

    def has_errors(self, results: Optional[list[ValidationResult]] = None) -> bool:
        """Check if any results have error status."""
        if results is None:
            results = self.results
        error_statuses = {
            ValidationStatus.INVALID_FORMAT,
            ValidationStatus.INVALID_KEY,
            ValidationStatus.RATE_LIMITED,
            ValidationStatus.NO_CREDITS,
        }
        return any(r.status in error_statuses for r in results)

    def has_warnings(self, results: Optional[list[ValidationResult]] = None) -> bool:
        """Check if any results have warning status."""
        if results is None:
            results = self.results
        warning_statuses = {ValidationStatus.NOT_SET, ValidationStatus.PLACEHOLDER}
        return any(r.status in warning_statuses for r in results)


class CheckLlmKeysCommand:  # pylint: disable=too-few-public-methods
    """Run LLM API key validation and exit with 0 (warnings only) or 1 (real errors)."""

    def __init__(self, tier: int = 3):
        """Initialize the command.

        Args:
            tier: Validation tier level (1=placeholder, 2=format, 3=live API calls). Defaults to 3.
        """
        self.tier = tier

    def run(self) -> int:
        """Run validation and return the appropriate exit code."""
        validator = EnvValidator()
        results = validator.validate_all(tier=self.tier)
        validator.print_results(results)
        return 1 if validator.has_errors(results) else 0
