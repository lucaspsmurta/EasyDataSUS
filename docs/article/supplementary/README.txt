HEALTHINF paper 71 - camera-ready evidence consolidation
Updated locally on 23 November 2026. No new experiment was run.

Files

experiment_inventory.json
  Identifies the nine original operational runs and the selected historical
  and structured reference-based runs, preserving recorded metadata and hashes.
  Partial checkpoints are excluded. Development versions must not be pooled
  as repetitions of a frozen system.

coverage_structured_v2.json
  Retrospective case-level mapping of all 68 structured specifications to
  datasets, relationships, reference SQL, scope, output and analytical classes.
  Categories overlap. Counts retain duplicate tasks; four pairs have identical
  reference SQL. The mapping is descriptive, not a prespecified coverage target,
  statistical sample-size justification or independent evaluation.

review_structured_v2_r3.json
  Read-only consolidation of the author's completed worksheet, with cell
  locations, justifications, recorded review dates, source hashes and counts.
  The original workbook was not edited. Automatic scores were not reclassified.
  Dates are transcribed from the worksheet, not inferred from file modification.

structured_v2_r3_records.json
  Full execution and reference packages, copied without changing the original
  execution-time review flags or analytical results. The reference identifier
  stored in a run need not be the byte-level SHA-256 of the serialized file;
  both recorded identifiers and current source-file hashes are preserved.

Revised author review and traceability

The worksheet now includes the previously omitted conditions for Q42, Q65,
Q66 and Q68, and the complete Q68 reference SQL. The question fields are
reorganized in prose rather than verbatim copies; both versions remain in
review_structured_v2_r3.json for inspection. Recorded author confirmations,
observations and review dates (15 and 23 November 2026) are preserved.
Q65's corrected observation confirms successful execution. Missing generated
SQL for Q66-Q68 corresponds to technical failures, not incomplete references.

Final global judgments: 55 correct, 5 main-information-correct with differences,
5 incorrect and 3 technical failures. Strict manual accuracy is 55/68 (80.88%).
Textual fidelity: 58 satisfied, 3 partial, 4 not satisfied, 3 not applicable.
Automatic result correspondence remains 62/68; no execution was rerun and no
automatic score was reclassified. This remains author-led, not independent review.

Publication and provenance

This package accompanies HEALTHINF 2027 paper 71 and contains the reference
queries, aggregate expected and returned results, author judgments and coverage
mapping supporting the manuscript. Cite an immutable Git commit URL to this
directory. The manuscript's older repository revision identifies historical
experiments only, not this package or the code used during structured inference.

Source paths in the JSON files identify the original project files. The full
structured execution and reference packages are embedded in
structured_v2_r3_records.json. Worksheet judgments, review dates, observations
and source cells are transcribed in review_structured_v2_r3.json; the original
Excel worksheet is not included. Automatic execution-time flags are preserved
and do not certify independent review. The package contains aggregate outputs,
not individual patient records. Earlier runs are indexed with their hashes;
they are not pooled with the structured evaluation.

Scope retained as future work

Independent questions, independent reviewers and professional-user evaluation;
controlled LLM/rules/hybrid ablation; frozen-version repeated comparisons of
the original models under the same reference-based protocol.
