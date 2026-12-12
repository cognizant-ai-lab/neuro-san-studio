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

from pathlib import Path
from typing import Any

import pytest
from leaf_common.persistence.easy.easy_hocon_persistence import EasyHoconPersistence


class TestNetworkVariants:
    """The Haiku variant is the intent network with only the model changed, so a model comparison is fair."""

    REPO: Path = Path(__file__).resolve().parents[3]
    REGISTRIES: str = "task_verification/pto_provenance/registries"

    def load(self, name: str) -> dict[str, Any]:
        """:return: A network file as neuro-san loads it."""
        return EasyHoconPersistence(full_ref=f"{self.REGISTRIES}/{name}", must_exist=True).restore()

    def test_haiku_variant_differs_only_in_the_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Everything but llm_config is identical; the variant runs Claude Haiku."""
        monkeypatch.chdir(self.REPO)  # neuro-san resolves includes from the folder the server runs in
        base: dict[str, Any] = self.load("pto_intent_network.hocon")
        variant: dict[str, Any] = self.load("pto_intent_network_haiku.hocon")

        assert {key: value for key, value in variant.items() if key != "llm_config"} == {
            key: value for key, value in base.items() if key != "llm_config"
        }
        assert variant.get("llm_config", {}).get("model_name") == "claude-haiku-4-5"
        assert base.get("llm_config", {}).get("model_name") == "gpt-5.2"
