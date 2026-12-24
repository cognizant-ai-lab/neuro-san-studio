# T05 · PII redaction for normalized ingestion records

T05 runs locally between normalization and chunking. Its only downstream payload is
`PiiRedactor.redact_record(record).fields`, returned after validation. Use this payload for both text and metadata.
Appending source metadata to a validated record can reintroduce PII. The module performs no file I/O or network I/O.

## Calling the stage

The following example uses fictional normalized data. With a loader, open two iterators over the same immutable
snapshot. A one-shot generator consumed by discovery must be reopened for the second pass.

```python
from apps.ing.ingest.redact import PiiRedactor

snapshot = [
    {"number": "INC90000001", "work_notes": "Demo Analyst 051 restarted DEMO-ACC-003."},
    {"assigned_to": "Demo Analyst 051", "caller_id": None},
]
engine = PiiRedactor.discover(iter(snapshot))
for record in snapshot:
    validated = engine.redact_record(record)
    # Pass validated.fields to the next local stage.
```

This is the T05 API. T04 still needs to supply the normalized schema, an immutable replayable snapshot, and a safe
reference for reporting failures. Scope the engine to one snapshot and discard it afterward. It retains discovered
identities in process memory. Keep raw records, the engine, and raw exception context out of logs and telemetry.

## Accepted inputs and field policy

Use mappings with registered string keys, JSON scalars, and lists. Nested mappings are supported under registered
value fields. Field matching ignores case and normalizes whitespace to underscores. Outgoing keys retain their
source spelling. Unknown or colliding field names and unsupported types cause rejection. T04 should normalize null
sentinels to `None`, person lists to lists, and email threads to text with intact line boundaries.

| Source value | Treatment |
| --- | --- |
| Display names in person fields | Learn the full name and replace occurrences with `[NAME]`. |
| Ownership and requestor emails | Use `[EMAIL]`. A display name with an address becomes `[NAME] <[EMAIL]>`. |
| Supported phone numbers | Use `[PHONE]` for recognized phone formats and labeled contact numbers. |
| Employee identifier | Require an approved employee pattern. Replace matching whole tokens with `[ID]`. |
| Synthetic personal audit username | Hold by default. Set the approved account placeholder explicitly to release it. |
| Opaque sensitive fields | Preserve nulls and blank strings. Hold a record containing a populated opaque field. |
| Unknown source schema or malformed data | Hold the input at the normalization or redaction boundary. |

The default policy covers the sampled ServiceNow columns and the two Sophis ownership inventories. Additional
Sophis schemas require explicit field classification. T04 owns delimiter handling, workbook decoding, header and
control rows, and continuation lines. Field names containing “ID” or “name” do not establish personal identity.
Hostnames, IP addresses, UUIDs, financial values, trade IDs, application names, and support groups fall outside
the four requested PII categories. Confirm any additional treatment with the project security owner.

Use `dataclasses.replace(RedactionPolicy(), ...)` to supply deployment-approved field sets, an account placeholder,
or a trusted employee regex. Field set entries use normalized spelling. The employee regex must identify a complete,
distinctive employee token in free text. A broad numeric pattern can match trade or incident data. Never derive a
regex from a row, a user's text, or an unreviewed configuration. The repository supplies no default employee grammar.

## Signatures, residual checks, and failures

Discovery reads names after sign-offs and resolution attributions before redaction removes the signature.
Supported footer shapes include inline or next-line names and adjacent labeled contact lines. A blank line or an
explicit note header bounds a footer. Recognized confidentiality boilerplate is removed. Ambiguous footer boundaries
and unrecognized disclaimer variants require review to avoid discarding operational detail.

After substitution, text is checked for indexed names, recognizable synthetic identities, supported phones and IDs,
and unresolved contact cues. Structured identity fields must resolve to the supported markers or be empty.
Dictionary and pattern checks have limited coverage for unknown names, unlabeled local numbers, aliases, and unusual
formats. Expand rules using approved examples and keep preservation tests alongside detection tests.

A `RedactionError` contains a fixed reason code. If discovery fails, hold the snapshot because the index may be
incomplete. If a record fails during replay, hold that record and continue only according to the ingestion caller's
rejection policy. Never fall back to the raw input. Record the reason code and a separately approved source reference.
Emit aggregate counters for input, accepted, and rejected records. Reconcile those counts before release.

## Local verification and acceptance

Run the focused suite from the repository root with the project development environment active.

```powershell
python -m pytest tests/apps/ing/ingest/test_redact.py --verbose
```

The same cases also run with the standard library alone.

```powershell
python -m unittest discover --start-directory tests/apps/ing/ingest --pattern test_redact.py --verbose
```

For acceptance, record the input version, policy version, eligible population, and random seed. Sample 200 distinct
eligible redacted records uniformly without replacement. A seeded reservoir sample permits a streaming pass.
Exclude blank and control rows. Report rejected records separately. A human reviewer inspects every outgoing field
locally for residual names, emails, phones, and employee IDs, and verifies that useful technical content survives.
Record counts, disposition, and sign-off without copying personal values into tickets. A leak fails the review.
Correct it, add a regression case, and repeat the review. The supplied 20 incident examples support a smoke check only.
