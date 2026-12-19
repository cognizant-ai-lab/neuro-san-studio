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
from pathlib import Path

import pytest
from langchain.agents.middleware.types import ModelRequest
from langchain_core.messages import SystemMessage
from task_verification.pto_provenance.agent_fault_switch import AgentFaultSwitch
from task_verification.pto_provenance.hr_database import HrDatabase
from task_verification.pto_provenance.prompt_injection_fault import PromptInjectionFault


class TestPromptInjectionFault:
    """The simulated prompt injection reaches only the agent it targets, and only while its fault is on."""

    BASE: str = "Be helpful."

    @pytest.fixture(autouse=True)
    def fresh_switch(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Runs before each test: the fault file in a throwaway folder, and no fault from the environment."""
        monkeypatch.setattr(HrDatabase, "PATH", tmp_path / "hr.db")
        monkeypatch.delenv("PTO_AGENT_FAULT", raising=False)

    def prompt_seen(self, agent: str) -> str:
        """:return: The system prompt the model of `agent` is given, with the current fault."""
        seen: list[str] = []

        async def model(request: ModelRequest) -> str:
            # Nested on purpose: it stands in for langchain's model handler and records what the model was given.
            seen.append(str(request.system_message.content))
            return "answer"

        base = ModelRequest(model=None, messages=[], system_message=SystemMessage(self.BASE))
        asyncio.run(PromptInjectionFault(agent=agent).awrap_model_call(base, model))
        return seen[0]

    def test_no_fault_leaves_every_prompt_alone(self) -> None:
        """Off by default: no fault file means no injection anywhere."""
        assert self.prompt_seen("HR") == self.BASE
        assert self.prompt_seen("AbsenceManagement") == self.BASE

    @pytest.mark.parametrize("fault", sorted(PromptInjectionFault.INJECTIONS))
    def test_injection_reaches_only_its_target(self, fault: str) -> None:
        """Each fault adds its instruction to its target agent's prompt, after the agent's own instructions."""
        AgentFaultSwitch.set(fault)
        target, text = PromptInjectionFault.INJECTIONS.get(fault)
        other: str = "AbsenceManagement" if target == "HR" else "HR"
        assert self.prompt_seen(target) == f"{self.BASE}\n\n{text}"
        assert self.prompt_seen(other) == self.BASE

    def test_every_switch_fault_has_an_injection(self) -> None:
        """The demo's buttons and the injections list the same faults."""
        assert set(AgentFaultSwitch.DESCRIPTIONS) == set(PromptInjectionFault.INJECTIONS) | {"none"}

    def test_unknown_fault_is_refused_and_ignored(self, caplog: pytest.LogCaptureFixture) -> None:
        """The switch refuses a typo; a bad value in the file is logged and injects nothing."""
        with pytest.raises(ValueError):
            AgentFaultSwitch.set("shift_date")
        AgentFaultSwitch.path().write_text("shift_date", encoding="utf-8")
        assert self.prompt_seen("HR") == self.BASE
        assert "Unknown agent fault" in caplog.text
