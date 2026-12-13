# Policy-Aware RAG: Government Scheme Eligibility Dataset (synthetic, v1)

Synthetic benchmark for a RAG system that verifies scheme eligibility against policy text.
Rules are **simplified from six real Indian schemes** (PM-KISAN, PM-JAY, NSAP-IGNOAPS, PMAY-G, PM Ujjwala, Sukanya Samriddhi).
Applicants are fully synthetic. Labels come from a rule engine, so they are exact with respect to the clause text.

> Caveat: clause text is a simplified paraphrase, not official wording. Clauses marked
> `is_synthetic_amendment: true` (PMKISAN-v2, PMAYG-v2) are invented to test temporal reasoning.
> Before publishing results, replace/augment the corpus with the official guideline PDFs
> (ministry sites, myScheme.gov.in) and re-verify thresholds.

## Files
| File | Rows | Description |
|---|---|---|
| `policy_clauses.jsonl` | 66 | Retrieval corpus: eligibility/exclusion clauses plus distractor clauses (documents, procedure, definition, benefit). Each has `scheme_id`, `version`, `effective_from/to`, `supersedes`, `structured_fields`. |
| `eligibility_cases.jsonl` | 954 | Queries with gold labels. 159 per scheme. |
| `applicants.csv` | 954 | Full ground-truth applicant records (one per case, join on `applicant_id`). |

## Case schema (`eligibility_cases.jsonl`)
- `query`: natural-language question + application date + applicant description (this is the RAG input)
- `applicant_profile`: structured fields that appear in the query text
- `gold_label`: `eligible` | `ineligible` | `needs_more_info`
- `gold_policy_version`: version in force on `application_date`
- `gold_clause_ids`: clauses that justify the verdict (failed clauses if ineligible, all satisfied clauses if eligible, unresolved clauses if needs_more_info)
- `gold_missing_fields`: fields to ask the user for (needs_more_info only)
- `gold_benefit`: expected benefit text (eligible only)
- `label_if_other_version`: label under the other policy version (temporal cases)
- `tags`: `clear_eligible`, `single_violation`, `multiple_violations`, `exclusion_hit`, `missing_information`, `boundary`, `temporal_sensitive`

## Label distribution
eligible 360 / ineligible 450 / needs_more_info 144. 66 `temporal_sensitive` cases, 72 `boundary` cases.

## Suggested metrics
1. Verdict accuracy / macro-F1 over the 3 labels
2. Clause retrieval: Recall@k and MRR against `gold_clause_ids`
3. Temporal correctness: retrieves the clause version valid on `application_date` (check `temporal_sensitive`)
4. Citation faithfulness: cited clauses subset of retrieved and consistent with verdict
5. Abstention quality: asks for the fields in `gold_missing_fields` rather than guessing
