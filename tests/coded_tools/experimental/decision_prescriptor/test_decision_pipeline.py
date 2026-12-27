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

import json
import os
import tempfile
from unittest import TestCase

from coded_tools.experimental.decision_prescriptor.evolve_prescriptors import EvolvePrescriptors
from coded_tools.experimental.decision_prescriptor.fit_surrogate import FitSurrogate
from coded_tools.experimental.decision_prescriptor.load_decision_problem import LoadDecisionProblem
from coded_tools.experimental.decision_prescriptor.render_pareto_report import RenderParetoReport


class TestDecisionPipeline(TestCase):
    """
    End-to-end tests of the four CodedTools, exercised through sly_data as the
    agent network in registries/experimental/decision_prescriptor.hocon drives them.
    """

    def setUp(self):
        """Run each test from a scratch working directory, where the report tool may write."""
        self.original_directory = os.getcwd()
        self.scratch = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        os.chdir(self.scratch.name)

    def tearDown(self):
        """Return to the original working directory and remove the scratch one."""
        os.chdir(self.original_directory)
        self.scratch.cleanup()

    def test_full_pipeline_writes_a_report(self):
        """Load, fit, evolve and render, in the order the front man runs them."""
        sly_data = {}

        loaded = LoadDecisionProblem().invoke({}, sly_data)
        self.assertIn("Loaded 400 records", loaded)

        fitted = FitSurrogate().invoke({}, sly_data)
        self.assertIn("R²", fitted)

        evolved = json.loads(EvolvePrescriptors().invoke({"generations": 8}, sly_data))
        self.assertGreater(evolved.get("strategies_found"), 0)
        self.assertIn("margin_pct", evolved.get("achievable_range"))

        message = RenderParetoReport().invoke({"output_path": "reports/report.html"}, sly_data)
        self.assertIn("Wrote the trade-off report", message)
        with open(os.path.join("reports", "report.html"), encoding="utf-8") as handle:
            self.assertIn("<svg", handle.read())

    def test_stages_refuse_to_run_out_of_order(self):
        """
        Each stage depends on the last, so a skipped stage must be reported
        rather than producing an empty or misleading result.
        """
        self.assertTrue(FitSurrogate().invoke({}, {}).startswith("Error:"))
        self.assertTrue(EvolvePrescriptors().invoke({}, {}).startswith("Error:"))
        self.assertTrue(RenderParetoReport().invoke({}, {}).startswith("Error:"))

        sly_data = {}
        LoadDecisionProblem().invoke({}, sly_data)
        self.assertTrue(EvolvePrescriptors().invoke({}, sly_data).startswith("Error:"))

    def test_user_supplied_rows_are_loaded(self):
        """Rows passed by the user replace the built-in example."""
        rows = [{"a": float(i), "b": float(i % 3), "c": float(2 * i)} for i in range(10)]
        message = LoadDecisionProblem().invoke(
            {
                "rows": rows,
                "context_fields": ["a"],
                "action_fields": ["b"],
                "outcome_fields": ["c"],
                "maximize": [True],
            },
            {},
        )
        self.assertIn("Loaded 10 records", message)
        self.assertIn("c (maximize)", message)

    def test_explicit_empty_rows_do_not_load_the_example(self):
        """Only omitting rows should trigger synthetic data."""
        state = {}
        self.assertTrue(LoadDecisionProblem().invoke({"rows": []}, state).startswith("Error:"))
        self.assertEqual(state, {})

    def test_non_finite_records_are_rejected(self):
        """Invalid measurements must never reach the model."""
        for value in ("NaN", float("inf"), "-inf"):
            with self.subTest(value=value):
                args = {
                    "rows": [{"x": 1, "a": 2, "y": value}],
                    "context_fields": ["x"],
                    "action_fields": ["a"],
                    "outcome_fields": ["y"],
                    "maximize": [True],
                }
                self.assertRegex(LoadDecisionProblem().invoke(args, {}), "Error:.*row 0.*finite")

    def test_opposing_objectives_have_no_dominated_markers(self):
        """Identical measurements with opposite goals make every strategy non-dominated."""
        state = {}
        args = {
            "rows": [{"x": 1, "a": i, "cost": i, "benefit": i} for i in range(5)],
            "context_fields": ["x"],
            "action_fields": ["a"],
            "outcome_fields": ["cost", "benefit"],
            "maximize": [False, True],
        }
        LoadDecisionProblem().invoke(args, state)
        FitSurrogate().invoke({}, state)
        EvolvePrescriptors().invoke({"generations": 1, "population_size": 32}, state)
        RenderParetoReport().invoke({"output_path": "tradeoffs.html"}, state)
        with open("tradeoffs.html", encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("<svg", report)
        self.assertNotIn('class="dominated"', report)

    def test_mismatched_maximize_length_is_rejected(self):
        """One direction per outcome, or the objectives get silently mis-signed."""
        message = LoadDecisionProblem().invoke(
            {
                "rows": [{"a": 1.0, "b": 2.0, "c": 3.0}],
                "context_fields": ["a"],
                "action_fields": ["b"],
                "outcome_fields": ["c"],
                "maximize": [True, False],
            },
            {},
        )
        self.assertTrue(message.startswith("Error:"))

    def test_bad_alpha_is_rejected(self):
        """A non-numeric alpha should be named, not raise out of the tool."""
        sly_data = {}
        LoadDecisionProblem().invoke({}, sly_data)
        for alpha in ("wide", "NaN", float("inf")):
            with self.subTest(alpha=alpha):
                self.assertTrue(FitSurrogate().invoke({"alpha": alpha}, sly_data).startswith("Error:"))

    def test_oversized_search_is_rejected(self):
        """A search past the caps would hold the server for an unbounded time."""
        sly_data = {}
        LoadDecisionProblem().invoke({}, sly_data)
        FitSurrogate().invoke({}, sly_data)
        self.assertTrue(EvolvePrescriptors().invoke({"generations": 100000}, sly_data).startswith("Error:"))

    def test_report_outside_the_working_directory_is_refused(self):
        """The path comes from an LLM, so it must not be able to write anywhere on disk."""
        sly_data = {}
        LoadDecisionProblem().invoke({}, sly_data)
        FitSurrogate().invoke({}, sly_data)
        EvolvePrescriptors().invoke({"generations": 2}, sly_data)

        outside = os.path.join(os.path.dirname(os.getcwd()), "escaped.html")
        self.assertTrue(RenderParetoReport().invoke({"output_path": outside}, sly_data).startswith("Error:"))
        self.assertTrue(RenderParetoReport().invoke({"output_path": "report.txt"}, sly_data).startswith("Error:"))
        self.assertFalse(os.path.exists(outside))

    def test_reload_invalidates_model_and_report(self):
        """A new problem requires a new fit and search."""
        state = {}
        LoadDecisionProblem().invoke({}, state)
        FitSurrogate().invoke({}, state)
        options = {"population_size": 4, "generations": 1}
        self.assertFalse(EvolvePrescriptors().invoke(options, state).startswith("Error:"))
        LoadDecisionProblem().invoke({}, state)
        self.assertTrue(EvolvePrescriptors().invoke(options, state).startswith("Error:"))
        self.assertTrue(RenderParetoReport().invoke({}, state).startswith("Error:"))

    def test_refit_invalidates_report(self):
        """Strategies scored by the previous model must be recomputed."""
        state = {}
        LoadDecisionProblem().invoke({}, state)
        FitSurrogate().invoke({}, state)
        result = EvolvePrescriptors().invoke({"population_size": 4, "generations": 1}, state)
        self.assertFalse(result.startswith("Error:"))
        FitSurrogate().invoke({"alpha": 0.1}, state)
        self.assertTrue(RenderParetoReport().invoke({}, state).startswith("Error:"))

    def test_negative_seed_returns_tool_error(self):
        """Reject invalid seeds before the random generator is initialized."""
        state = {}
        LoadDecisionProblem().invoke({}, state)
        FitSurrogate().invoke({}, state)
        self.assertRegex(EvolvePrescriptors().invoke({"seed": -1}, state), "^Error:.*seed")
