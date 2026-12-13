# SchemeSaathi evaluation results

Generated: `2026-12-13T08:19:28.933267+00:00`. Evaluation seed: `20261213`.

## Eligibility classification

| Scope | n | Accuracy | Eligible P/R/F1 | Ineligible P/R/F1 | Macro-F1 |
|---|---:|---:|---:|---:|---:|
| Overall | 810 | 0.965432 | 0.977011/0.944444/0.960452 | 0.956710/0.982222/0.969298 | 0.964875 |

Confusion matrix (rows = gold, columns = predicted; order: eligible, ineligible):

```text
{"labels": ["eligible", "ineligible"], "matrix": [[340, 20], [8, 442]]}
```

### Per scheme

| Scheme | n | Accuracy | Eligible P/R/F1 | Ineligible P/R/F1 | Macro-F1 | Confusion matrix |
|---|---:|---:|---:|---:|---:|---|
| PMKISAN | 135 | 0.866667 | 1.000000/0.700000/0.823529 | 0.806452/1.000000/0.892857 | 0.858193 | `[[42, 18], [0, 75]]` |
| PMJAY | 135 | 1.000000 | 1.000000/1.000000/1.000000 | 1.000000/1.000000/1.000000 | 1.000000 | `[[60, 0], [0, 75]]` |
| NSAP_IGNOAPS | 135 | 1.000000 | 1.000000/1.000000/1.000000 | 1.000000/1.000000/1.000000 | 1.000000 | `[[60, 0], [0, 75]]` |
| PMAYG | 135 | 0.925926 | 0.878788/0.966667/0.920635 | 0.971014/0.893333/0.930556 | 0.925595 | `[[58, 2], [8, 67]]` |
| PMUY | 135 | 1.000000 | 1.000000/1.000000/1.000000 | 1.000000/1.000000/1.000000 | 1.000000 | `[[60, 0], [0, 75]]` |
| SSY | 135 | 1.000000 | 1.000000/1.000000/1.000000 | 1.000000/1.000000/1.000000 | 1.000000 | `[[60, 0], [0, 75]]` |

### Per gold policy version (binary cases)

| Version | n | Accuracy | Eligible P/R/F1 | Ineligible P/R/F1 | Macro-F1 |
|---|---:|---:|---:|---:|---:|
| 1 | 669 | 0.961136 | 0.971930/0.938983/0.955172 | 0.953125/0.978610/0.965699 | 0.960436 |
| 2 | 141 | 0.985816 | 1.000000/0.969231/0.984375 | 0.974359/1.000000/0.987013 | 0.985694 |

### Per tag (binary cases only)

| Tag | Binary n | Accuracy | Eligible P/R/F1 | Ineligible P/R/F1 | Macro-F1 |
|---|---:|---:|---:|---:|---:|
| boundary | 65 | 0.800000 | 0.783784/0.852941/0.816901 | 0.821429/0.741935/0.779661 | 0.798281 |
| clear_eligible | 360 | 0.944444 | 1.000000/0.944444/0.971429 | 0.000000/0.000000/0.000000 | 0.485714 |
| exclusion_hit | 173 | 0.953757 | 0.000000/0.000000/0.000000 | 1.000000/0.953757/0.976331 | 0.488166 |
| missing_information | 0 | n/a | 0.000000/0.000000/0.000000 | 0.000000/0.000000/0.000000 | n/a |
| multiple_violations | 214 | 1.000000 | 0.000000/0.000000/0.000000 | 1.000000/1.000000/1.000000 | 0.500000 |
| single_violation | 207 | 1.000000 | 0.000000/0.000000/0.000000 | 1.000000/1.000000/1.000000 | 0.500000 |
| temporal_sensitive | 59 | 0.525424 | 0.680000/0.459459/0.548387 | 0.411765/0.636364/0.500000 | 0.524194 |

## Clause attribution (gold-ineligible cases)

| Gold policy version | n | Exact match | Precision | Recall | F1 | Mean Jaccard |
|---|---:|---:|---:|---:|---:|---:|
| all | 450 | 0.708889 | 0.784011 | 0.761580 | 0.772633 | 0.717778 |
| 1 | 374 | 0.649733 | 0.739865 | 0.714519 | 0.726971 | 0.660428 |
| 2 | 76 | 1.000000 | 1.000000 | 1.000000 | 1.000000 | 1.000000 |

## Temporal-sensitive cases

Scored binary cases: **59**; accuracy: **0.525424**. The rule function accepts no `application_date` and does not select policy versions (`selects_version_by_application_date=False`).

| Gold policy version | n | Accuracy |
|---|---:|---:|
| 1 | 30 | 0.133333 |
| 2 | 29 | 0.931034 |

## Missing-information refusal

Cases: **144**; HTTP 400 refusal rate: **1.000000**; exact expected missing-field naming plus refusal: **0.875000** (126/144).

The application has no abstain verdict; this tests only the API's required-field validation response.

Field-name mismatch counts by scheme: `{"PMAYG": 1, "PMKISAN": 1, "SSY": 16}`. Labels expected but not returned: `{"Age of the girl child (years)": 16, "Land owned (acres)": 1, "Number of rooms in the house": 1}`. These differences can occur when the app skips a conditional field because its parent field was also omitted.

## Latency

| Path | n | Mean ms | P50 ms | P95 ms | P99 ms | Requests/s |
|---|---:|---:|---:|---:|---:|---:|
| eligibility_rules | 954 | 0.001414 | 0.001183 | 0.002195 | 0.003052 | 607206.664669 |
| api_eligibility_test_client | 954 | 6.373402 | 5.234344 | 13.069131 | 17.583189 | 156.720232 |

## Assistant

Questions: **30**; key configured: `true`. The configured-key run is compared with an explicit no-key fallback run.

| Run | n | Response modes | P50 ms | P95 ms | Hit@5 | AI error rate |
|---|---:|---|---:|---:|---:|---:|
| with_configured_key | 30 | {"fallback": 30} | 285.818110 | 404.391931 | 0.533333 | 1.000000 |
| fallback_no_key | 30 | {"fallback": 30} | 8.835593 | 10.065799 | 0.533333 | n/a |

### Assistant by language

| Run | Language | n | Hit@5 | Language check pass rate |
|---|---|---:|---:|---:|
| with_configured_key | English | 10 | 1.000000 | 1.000000 |
| with_configured_key | Telugu | 7 | 0.000000 | 0.000000 |
| with_configured_key | Hindi | 7 | 0.000000 | 0.000000 |
| with_configured_key | Tenglish | 6 | 1.000000 | n/a |
| fallback_no_key | English | 10 | 1.000000 | 1.000000 |
| fallback_no_key | Telugu | 7 | 0.000000 | 0.000000 |
| fallback_no_key | Hindi | 7 | 0.000000 | 0.000000 |
| fallback_no_key | Tenglish | 6 | 1.000000 | n/a |

## Catalogue and corpus

- Schemes in `state_schemes.json`: 24.
- Policy clauses: 66.
- Label counts: `{"eligible": 360, "ineligible": 450, "needs_more_info": 144}`.
- Tag counts: `{"boundary": 72, "clear_eligible": 360, "exclusion_hit": 173, "missing_information": 144, "multiple_violations": 214, "single_violation": 207, "temporal_sensitive": 66}`.
- App rule coverage: `{"catalogue_scheme_count": 28, "catalogue_schemes_without_form_rules": 0, "clause_backed_scheme_count": 6, "clause_backed_scheme_ids": ["NSAP_IGNOAPS", "PMAYG", "PMJAY", "PMKISAN", "PMUY", "SSY"], "indicative_rule_scheme_count": 22, "indicative_rule_scheme_ids": ["AP_ANNADATA_SUKHIBHAVA", "AP_DEEPAM_2", "AP_DOKKA_SEETHAMMA", "AP_EPSS", "AP_FARMER_REGISTRY", "AP_FISHERIES_WELFARE", "AP_NTR_BHAROSA", "AP_NTR_VAIDYA_SEVA", "AP_STREE_SHAKTI", "AP_TALLIKI_VANDANAM", "AP_ZERO_POVERTY_P4", "CENTRAL_APY", "CENTRAL_CSSS_COLLEGE", "CENTRAL_KCC", "CENTRAL_PMFBY", "CENTRAL_PMJJBY", "CENTRAL_PMMVY", "CENTRAL_PMMY", "CENTRAL_PMSBY", "CENTRAL_PM_SVANIDHI", "CENTRAL_PM_VIDYALAXMI", "CENTRAL_PM_VISHWAKARMA"], "no_rule_scheme_ids": []}`.

### Scheme counts by state and category

| State | Category | Count |
|---|---|---:|
| Andhra Pradesh | Agriculture & Rural Development | 1 |
| Andhra Pradesh | Agriculture & Rural Development / Business & Entrepreneurship | 1 |
| Andhra Pradesh | Agriculture & Rural Development / Digital Services | 1 |
| Andhra Pradesh | Education | 1 |
| Andhra Pradesh | Education & Learning | 1 |
| Andhra Pradesh | Education & Learning / Social Welfare | 1 |
| Andhra Pradesh | Health & Wellness | 1 |
| Andhra Pradesh | Social Welfare & Empowerment | 1 |
| Andhra Pradesh | Social Welfare & Empowerment / Skills & Employment | 1 |
| Andhra Pradesh | Women & Family / Transport | 1 |
| Andhra Pradesh | Women & Family / Utility & Sanitation | 1 |
| Central Government | Education | 2 |
| Central Government | Farmers | 2 |
| Central Government | Household | 6 |
| Central Government | Women | 1 |
| Telangana | Health & Wellness / Social Welfare | 1 |
| Telangana | Women & Family / Transport / Utility | 1 |

### Clause counts by scheme, version, and type

| Scheme | Version | Clause type | Count |
|---|---:|---|---:|
| NSAP_IGNOAPS | 1 | benefit | 2 |
| NSAP_IGNOAPS | 1 | documents | 1 |
| NSAP_IGNOAPS | 1 | eligibility_criterion | 2 |
| NSAP_IGNOAPS | 1 | procedure | 1 |
| PMAYG | 1 | benefit | 1 |
| PMAYG | 1 | definition | 1 |
| PMAYG | 1 | documents | 1 |
| PMAYG | 1 | eligibility_criterion | 2 |
| PMAYG | 1 | exclusion_criterion | 4 |
| PMAYG | 1 | procedure | 1 |
| PMAYG | 2 | benefit | 1 |
| PMAYG | 2 | definition | 1 |
| PMAYG | 2 | documents | 1 |
| PMAYG | 2 | eligibility_criterion | 2 |
| PMAYG | 2 | exclusion_criterion | 4 |
| PMAYG | 2 | procedure | 1 |
| PMJAY | 1 | benefit | 2 |
| PMJAY | 1 | definition | 1 |
| PMJAY | 1 | eligibility_criterion | 1 |
| PMJAY | 1 | exclusion_criterion | 3 |
| PMJAY | 1 | procedure | 1 |
| PMKISAN | 1 | benefit | 1 |
| PMKISAN | 1 | definition | 1 |
| PMKISAN | 1 | documents | 1 |
| PMKISAN | 1 | eligibility_criterion | 1 |
| PMKISAN | 1 | exclusion_criterion | 4 |
| PMKISAN | 1 | procedure | 1 |
| PMKISAN | 2 | benefit | 1 |
| PMKISAN | 2 | definition | 1 |
| PMKISAN | 2 | documents | 1 |
| PMKISAN | 2 | eligibility_criterion | 1 |
| PMKISAN | 2 | exclusion_criterion | 5 |
| PMKISAN | 2 | procedure | 1 |
| PMUY | 1 | benefit | 2 |
| PMUY | 1 | documents | 1 |
| PMUY | 1 | eligibility_criterion | 2 |
| PMUY | 1 | exclusion_criterion | 1 |
| SSY | 1 | benefit | 2 |
| SSY | 1 | documents | 1 |
| SSY | 1 | eligibility_criterion | 3 |
| SSY | 1 | exclusion_criterion | 1 |

## Caveats

- Core classification is an exact evaluation of the app's simplified hardcoded rules, not an official eligibility decision.
- Benchmark labels and rule clauses may share policy definitions; even a perfect score would not establish independent external validity.
- Per-tag and per-scheme class metrics use both fixed labels; a class absent from a stratum has zero precision/recall/F1, so interpret those metrics with the support counts.
- PM-KISAN and PMAY-G have v2 hardcoded app clause IDs. Gold v1 cases can mismatch on both policy logic and attribution; version-stratified results above are retained.
- The app does not select a ruleset by `application_date`; temporal-sensitive v1-period errors are expected where the policy changed.
- Income is converted from monthly to annual by multiplying by 12; occupation and girl-child fields require lossy mappings documented in `MAPPING.md`.
- Missing-information fields are deliberately omitted from the API payload. A benchmark field that does not map exactly to an app field cannot count as a correct exact-name response.
- Configured-key assistant run: 30/30 responses fell back; AI error rate=1.000000.
- Assistant language matching is a Unicode/script heuristic, not human language evaluation. Tenglish language correctness is recorded but not scored.
- Assistant hit@5 checks only whether any expected `state_schemes.json` ID appears in returned cards; it does not assess answer factuality.
- Latencies are local single-process test-client measurements on this machine; they are not production or network latency estimates.
