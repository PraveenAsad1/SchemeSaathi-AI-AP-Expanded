# Benchmark-to-applicant mapping

The evaluation imports the copied project's `app.py` and calls its existing
`eligibility_rules` and `/api/eligibility` validation path. It does not modify
the application. Benchmark values present in `applicant_profile` take
precedence; other required attributes are read from `applicants.csv` by
`applicant_id`.

| Benchmark / applicant field | App field / conversion |
|---|---|
| `age` | `age`, numeric years |
| `gender` | `gender`: `female` → `Female`, `male` → `Male` |
| `household_monthly_income` | `annual_income` = monthly income × 12; this is the only available income field in the app |
| Boolean fields (`household_bpl`, `secc_deprived`, `owns_agri_land`, `income_tax_payer`, `owns_motor_vehicle`, `has_lpg_connection`) | Corresponding app select field, `True` → `Yes`, `False` → `No` |
| `land_acres`, `monthly_pension`, `rooms`, `existing_ssy_accounts` | Corresponding numeric app field |
| `area` | `rural` → `Rural`, `urban` → `Urban` |
| `house_type` | `houseless` → `Houseless`, `kutcha` → `Kutcha`, `semi_pucca` → `Semi-pucca`, `pucca` → `Pucca` |
| `occupation` + `govt_employee_class` | App occupation option. Government `regular` → `Government Employee`; `group_d` → `Government Employee (Class IV / Group D)`. Other categories map to the closest explicit app option; `daily_wage`, `homemaker`, `retired` (when no government class is given), and `student` map to `Other`. |
| `owns_agri_land` | `land_holding` select |
| `has_child` + `child_gender` | `has_girl_child` is `Yes` only when the applicant has a female child; otherwise `No` |
| `child_age` | `girl_child_age`; ignored by the app when `has_girl_child` is `No` |

For `needs_more_info` cases, the harness first creates a complete mapping and
then removes app fields corresponding to `gold_missing_fields`. This prevents
the full applicant record from silently filling fields intentionally omitted
from the benchmark query. Multiple benchmark fields that collapse to one app
field (notably `has_child`/`child_gender` → `has_girl_child`, and
`govt_employee_class` → `occupation`) are removed as one app input.
Conditional fields follow the app's own `when` rules: `land_acres` is required
only when land ownership is `Yes`, `rooms` only for `Kutcha`, and girl-child
age only when a girl child is declared.

## Known representation limits

- The app accepts annual income, while the benchmark supplies monthly
  household income. Multiplying by 12 assumes the monthly figure is
  representative for a year; the app has no alternate income-period field.
- App occupation choices do not represent every benchmark occupation or
  distinguish all employment details. The documented `Other` mappings are
  therefore lossy; the evaluation does not infer benefits from them.
- `govt_employee_class` and `occupation` jointly determine the app's single
  occupation select. If either is gold-missing, the composite app field is
  omitted. This may not match the app's validation granularity.
- The app has no `application_date` or policy-version input. Its core rules
  are hardcoded to one rule set (including PM-KISAN/PMAY-G v2 clause IDs), so
  it cannot reproduce historical policy selection.
- The app has no `needs_more_info`/abstain verdict. The API's missing-field
  response is measured as refusal, not as a supported third classification.
- The assistant benchmark only uses IDs actually present in
  `data/state_schemes.json`; core IDs absent from that file are not treated as
  expected hits.
