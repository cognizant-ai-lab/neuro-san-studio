"""Offline regression tests for the T05 boundary, using only fictional records."""

from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock

from apps.ing.ingest.redact import PiiRedactor
from apps.ing.ingest.redaction_error import RedactionError
from apps.ing.ingest.redaction_policy import RedactionPolicy


class TestPiiRedactor(TestCase):
    """Exercise the same two-pass public API used by the ingestion caller."""

    def test_late_discovery_and_whole_names(self) -> None:
        """Resolve late identities, overlaps, case variants and complete-token boundaries."""
        records = [
            {"description": "ANA MORA and Ana Mora Diaz met Jo O’Neil. Ana Morales stayed."},
            {"caller_id": "Ana Mora", "additional_assignee_list": ["Ana Mora Diaz", "Jo O'Neil"]},
        ]
        engine = PiiRedactor.discover(iter(records))
        result = engine.redact_record(records[0])
        self.assertEqual(result.fields.get("description"), "[NAME] and [NAME] met [NAME]. Ana Morales stayed.")
        self.assertIn("ANA MORA", records[0].get("description", ""))

    def test_inventory_email_precedence_and_preservation(self) -> None:
        """Preserve header spellings, technical metadata and nulls while replacing all ownership addresses."""
        fields = ("Owner", "Owner Email Address", "Requested By", "Requested_For")
        record = dict.fromkeys(fields, "fictional.owner+demo@example.test")
        technical = {"Machine name": "demo-host-12", "IP address": "192.0.2.10", "PN UUID": None}
        record.update(technical)
        engine = PiiRedactor.discover([record])
        self.assertEqual(engine.redact_record(record).fields, dict.fromkeys(fields, "[EMAIL]") | technical)

    def test_signatures_with_blank_lines_possessives_and_multiple_authors(self) -> None:
        """Catch names learned from split signatures and punctuated author lists in later prose."""
        record = {
            "work_notes": "Resolved by:\nJo O'Neil and Rae Keane after retry.\nRegards,\n\nBea Silva",
            "description": "Bea Silva’s note confirms Jo O’Neil's job and Rae Keane's check.",
        }
        cleaned = PiiRedactor.discover([record]).redact_record(record).fields
        self.assertEqual(cleaned.get("work_notes"), "Resolved by:\n[NAME] and [NAME] after retry.\n")
        self.assertEqual(cleaned.get("description"), "[NAME]’s note confirms [NAME]'s job and [NAME]'s check.")

    def test_resolution_action_retains_evidence(self) -> None:
        """A technical resolution can use the words 'resolved by' without naming its author."""
        record = {"u_solution": "Resolved by restarting the service."}
        self.assertEqual(PiiRedactor.discover([record]).redact_record(record).fields, record)

    def test_quoted_thread_signature_and_disclaimer(self) -> None:
        """Keep the quoted note and subsequent reply while removing only the bounded quoted footer."""
        record = {"comments": "> Fixed route.\n> Regards,\n> Rae Keane\n> This email is confidential.\nReply saved."}
        self.assertEqual(
            PiiRedactor.discover([record]).redact_record(record).fields.get("comments"), "> Fixed route.\nReply saved."
        )

    def test_mixed_fields_employee_and_phones(self) -> None:
        """Exercise approved employee grammar, identity pairs, phone extensions and numeric lookalikes."""
        policy = replace(RedactionPolicy(), employee_pattern=r"FXE-\d{5}")
        technical = "INC90000001 DEMO-REF-002 DEMO-ACC-003 Demo batch 1574 2030-06-12 10:30:00"
        source = {
            "employee_id": "FXE-12345",
            "caller_id": "Jo Keane <jo@example.test>",
            "work_notes": f"Jo Keane / FXE-12345 / +44 20 7946 0958 / (202) 555-0199 ext. 31 / {technical}",
            "phone": "020 7946 0958",
            "description": "Mobile: 2025550119",
        }
        engine = PiiRedactor.discover([source], policy)
        cleaned = engine.redact_record(source).fields
        self.assertEqual(cleaned.get("work_notes"), f"[NAME] / [ID] / [PHONE] / [PHONE] / {technical}")
        self.assertEqual(cleaned.get("caller_id"), "[NAME] <[EMAIL]>")
        self.assertEqual(cleaned.get("employee_id"), "[ID]")
        self.assertEqual(cleaned.get("phone"), "[PHONE]")
        self.assertEqual(cleaned.get("description"), "Mobile: [PHONE]")
        self.assertEqual(engine.redact_record(cleaned).fields, cleaned)

    def test_signature_discovery_and_note_boundaries(self) -> None:
        """Discover names before footer removal and preserve the operational text on either side."""
        records = [
            {"overview": "Rae Molina briefed Bo Mercer and Lee Keane."},
            {"comments": "Restart complete.\r\nRegards,\r\nRae Molina\r\nTel: 2025550111\r\nUpdate: INC90000001"},
            {"work_notes": "Replayed job.\nThanks, Bo Mercer\n\nResolved by Lee Keane after retry."},
            {"description": "Checked. Thanks for the update.\nThis email is confidential.\nResolution: done"},
        ]
        engine = PiiRedactor.discover(records)
        results = [engine.redact_record(r).fields for r in records]
        self.assertEqual(results[0].get("overview"), "[NAME] briefed [NAME] and [NAME].")
        self.assertEqual(results[1].get("comments"), "Restart complete.\r\nUpdate: INC90000001")
        self.assertEqual(results[2].get("work_notes"), "Replayed job.\n\nResolved by [NAME] after retry.")
        self.assertEqual(results[3].get("description"), "Checked. Thanks for the update.\nResolution: done")

    def test_nested_metadata_and_nulls(self) -> None:
        """Walk registered nested fields and list items without sharing mutable source containers."""
        policy = replace(RedactionPolicy(), value_fields=RedactionPolicy().value_fields | {"metadata"})
        source = {
            "metadata": {"caller_id": "Demo Requester 123", "description": ["Demo Requester 123", "", None]},
            "priority": 2,
            "active": False,
        }
        engine = PiiRedactor.discover([source], policy)
        self.assertEqual(
            engine.redact_record(source).fields,
            {
                "metadata": {"caller_id": "[NAME]", "description": ["[NAME]", "", None]},
                "priority": 2,
                "active": False,
            },
        )

    def test_account_policy_is_explicit(self) -> None:
        """Hold unresolved personal account aliases in structured and narrative fields."""
        source = {"sys_created_by": "demo.requester123", "description": "Owner demo.requester123"}
        engine = PiiRedactor.discover([source])
        for record in (source, {"description": source.get("description")}):
            with self.assertRaises(RedactionError):
                engine.redact_record(record)
        engine = PiiRedactor.discover([source], replace(RedactionPolicy(), account_placeholder="[ID]"))
        self.assertEqual(engine.redact_record(source).fields, {"sys_created_by": "[ID]", "description": "Owner [ID]"})

    def test_unclassified_records_fail_before_delivery(self) -> None:
        """Reject unsafe records without leaking source keys or values into exceptions or sink calls."""
        sink = Mock()
        engine = PiiRedactor.discover([{"description": "OK"}])
        for record in (
            {"someone@example.test": "value"},
            {"description": {"unknown": "x"}},
            {"employee_id": "123456"},
            {"caller_id": "A Newperson"},
            {"description": "Employee ID: unapproved"},
            {"description": "owner@internal"},
            {"description": "Phone: unreadable"},
            {"u_sensitive_data_encrypted": "opaque"},
            {"description": b"unsupported"},
            {"Owner Email Address": "a@example.test", "owner_email_address": "b@example.test"},
            {"comments": "Regards,\nSupport Team"},
        ):
            with self.subTest(fields=len(record)), self.assertRaisesRegex(RedactionError, r"^[a-z_]+$"):
                sink(engine.redact_record(record))
        sink.assert_not_called()

    def test_mixed_operational_values(self) -> None:
        """Keep the analyst suffix inside the name while preserving application, financial and trade data."""
        technical = "DEMO-ACC-003, INC90000001, Synthetic Instrument Services, EUR 3456789.12"
        record = {"assigned_to": "Demo Analyst 051", "work_notes": f"Demo Analyst 051 reviewed {technical}"}
        engine = PiiRedactor.discover([record])
        self.assertEqual(engine.redact_record(record).fields.get("work_notes"), f"[NAME] reviewed {technical}")

    def test_discovery_must_succeed(self) -> None:
        """Reject an incomplete index, ambiguous signatures, or an invalid trusted policy."""
        with self.assertRaisesRegex(RedactionError, "discovery_incomplete"):
            PiiRedactor(RedactionPolicy()).redact_record({"description": "hello"})
        with self.assertRaisesRegex(RedactionError, "ambiguous_footer_boundary"):
            PiiRedactor.discover([{"comments": "Thanks, Jo Keane\nunclear continuation"}])
        with self.assertRaisesRegex(RedactionError, "invalid_employee_pattern"):
            PiiRedactor.discover([], replace(RedactionPolicy(), employee_pattern="("))
