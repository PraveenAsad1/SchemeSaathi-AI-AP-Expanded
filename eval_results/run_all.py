#!/usr/bin/env python3
"""Reproduce the SchemeSaathi benchmark and assistant evaluation."""

from __future__ import annotations

import contextlib
import csv
import inspect
import io
import json
import os
import platform
import random
import statistics
import sys
import time
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVAL_DIR / "results"
SEED = 20261213
random.seed(SEED)
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import app as scheme_app  # noqa: E402


LANGUAGE_NAMES = {
    "en": "English",
    "te": "Telugu",
    "hi": "Hindi",
    "tenglish": "Tenglish",
}
LANGUAGE_ORDER = ("en", "te", "hi", "tenglish")
BINARY_LABELS = ("eligible", "ineligible")
BENCHMARK_MISSING_TO_APP = {
    "age": "age",
    "gender": "gender",
    "household_monthly_income": "annual_income",
    "household_bpl": "household_bpl",
    "secc_deprived": "secc_deprived",
    "owns_agri_land": "land_holding",
    "land_acres": "land_acres",
    "govt_employee_class": "occupation",
    "occupation": "occupation",
    "monthly_pension": "monthly_pension",
    "income_tax_payer": "income_tax_payer",
    "owns_motor_vehicle": "owns_motor_vehicle",
    "area": "area",
    "house_type": "house_type",
    "rooms": "rooms",
    "has_lpg_connection": "has_lpg_connection",
    "has_child": "has_girl_child",
    "child_gender": "has_girl_child",
    "child_age": "girl_child_age",
    "existing_ssy_accounts": "existing_ssy_accounts",
}


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def is_missing(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def source_value(case: dict, applicant: dict, field: str):
    profile = case.get("applicant_profile") or {}
    value = profile.get(field)
    if not is_missing(value):
        return value
    return applicant.get(field)


def boolean_value(value, field: str) -> bool:
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in {"true", "1", "yes", "y"}:
        return True
    if normalized in {"false", "0", "no", "n"}:
        return False
    raise ValueError(f"Unmapped boolean field: {field}")


def yes_no(value, field: str) -> str:
    return "Yes" if boolean_value(value, field) else "No"


def number_value(value, field: str, default=None) -> float:
    if is_missing(value):
        if default is not None:
            return float(default)
        raise ValueError(f"Missing numeric field: {field}")
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid numeric field: {field}") from error


def app_occupation(case: dict, applicant: dict) -> str:
    occupation = str(source_value(case, applicant, "occupation") or "").strip().lower()
    government_class = str(applicant.get("govt_employee_class") or "").strip().lower()

    if government_class == "regular":
        return "Government Employee"
    if government_class == "group_d":
        return "Government Employee (Class IV / Group D)"

    options = {
        "farmer": "Farmer",
        "agricultural_labourer": "Agricultural Labourer",
        "self_employed": "Self Employed",
        "private_job": "Private Employee",
        "professional": (
            "Professional (Doctor / Engineer / Lawyer / CA / Architect)"
        ),
        "govt_employee": "Government Employee",
        "street_vendor": "Street Vendor",
        "artisan": "Artisan / Craftsperson (traditional trade)",
        "unemployed": "Unemployed",
    }
    return options.get(occupation, "Other")


def map_case_to_app(case: dict, applicant: dict) -> dict:
    """Translate a full benchmark applicant to the app's selected form fields."""
    get = lambda key: source_value(case, applicant, key)
    raw_area = str(get("area") or "").strip().lower()
    area = {"rural": "Rural", "urban": "Urban"}.get(raw_area)
    if area is None:
        raise ValueError("Unmapped area field")

    raw_house = str(applicant.get("house_type") or "").strip().lower()
    house_type = {
        "houseless": "Houseless",
        "kutcha": "Kutcha",
        "semi_pucca": "Semi-pucca",
        "pucca": "Pucca",
    }.get(raw_house)
    if house_type is None:
        raise ValueError("Unmapped house_type field")

    gender = str(get("gender") or "").strip().lower()
    app_gender = {"female": "Female", "male": "Male"}.get(gender, "Other")
    has_child = boolean_value(applicant.get("has_child"), "has_child")
    child_gender = str(applicant.get("child_gender") or "").strip().lower()
    has_girl_child = has_child and child_gender == "female"

    monthly_income = number_value(
        get("household_monthly_income"), "household_monthly_income"
    )
    land_owned = boolean_value(applicant.get("owns_agri_land"), "owns_agri_land")
    land_acres = number_value(
        applicant.get("land_acres"),
        "land_acres",
        default=0 if not land_owned else None,
    )
    rooms = number_value(
        applicant.get("rooms"),
        "rooms",
        default=0 if house_type != "Kutcha" else None,
    )
    child_age = number_value(
        applicant.get("child_age"),
        "child_age",
        default=0 if not has_girl_child else None,
    )

    values = {
        "age": number_value(get("age"), "age"),
        "gender": app_gender,
        "annual_income": monthly_income * 12,
        "occupation": app_occupation(case, applicant),
        "land_holding": yes_no(applicant.get("owns_agri_land"), "owns_agri_land"),
        "land_acres": land_acres,
        "income_tax_payer": yes_no(
            get("income_tax_payer"), "income_tax_payer"
        ),
        "monthly_pension": number_value(
            applicant.get("monthly_pension"), "monthly_pension"
        ),
        "owns_motor_vehicle": yes_no(
            applicant.get("owns_motor_vehicle"), "owns_motor_vehicle"
        ),
        "household_bpl": yes_no(get("household_bpl"), "household_bpl"),
        "secc_deprived": yes_no(
            applicant.get("secc_deprived"), "secc_deprived"
        ),
        "area": area,
        "house_type": house_type,
        "rooms": rooms,
        "has_lpg_connection": yes_no(
            applicant.get("has_lpg_connection"), "has_lpg_connection"
        ),
        "has_girl_child": "Yes" if has_girl_child else "No",
        "girl_child_age": child_age,
        "existing_ssy_accounts": number_value(
            get("existing_ssy_accounts"), "existing_ssy_accounts"
        ),
    }
    required = scheme_app.SCHEME_FIELD_LIST[case["scheme_id"]]
    return {field: values[field] for field in required}


def metrics_for(gold: list[str], predicted: list[str]) -> dict:
    if len(gold) != len(predicted):
        raise ValueError("Gold and predicted arrays have different lengths")
    count = len(gold)
    confusion = {
        actual: {
            guess: sum(g == actual and p == guess for g, p in zip(gold, predicted))
            for guess in BINARY_LABELS
        }
        for actual in BINARY_LABELS
    }
    class_metrics = {}
    for label in BINARY_LABELS:
        tp = confusion[label][label]
        fp = sum(confusion[other][label] for other in BINARY_LABELS if other != label)
        fn = sum(confusion[label][other] for other in BINARY_LABELS if other != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        class_metrics[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": sum(confusion[label].values()),
        }
    return {
        "n": count,
        "accuracy": (
            sum(g == p for g, p in zip(gold, predicted)) / count if count else None
        ),
        "macro_f1": (
            statistics.mean(class_metrics[label]["f1"] for label in BINARY_LABELS)
            if count
            else None
        ),
        "classes": class_metrics,
        "confusion_matrix": {
            "labels": list(BINARY_LABELS),
            "matrix": [
                [confusion[actual][guess] for guess in BINARY_LABELS]
                for actual in BINARY_LABELS
            ],
        },
    }


def linear_percentile(values: list[float], percentile: float):
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile / 100
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def latency_summary(milliseconds: list[float], elapsed_seconds=None) -> dict:
    total = sum(milliseconds)
    return {
        "n": len(milliseconds),
        "mean_ms": statistics.mean(milliseconds) if milliseconds else None,
        "p50_ms": linear_percentile(milliseconds, 50),
        "p95_ms": linear_percentile(milliseconds, 95),
        "p99_ms": linear_percentile(milliseconds, 99),
        "requests_per_second": (
            len(milliseconds) / elapsed_seconds
            if elapsed_seconds and elapsed_seconds > 0
            else None
        ),
        "percentile_method": "linear interpolation at (n - 1) * p",
    }


def clause_metrics(cases: list[dict], predictions: dict[str, dict]) -> dict:
    selected = [case for case in cases if case["gold_label"] == "ineligible"]

    def summarize(rows: list[dict]) -> dict:
        tp = fp = fn = exact = 0
        jaccards = []
        for case in rows:
            gold = set(case.get("gold_clause_ids") or [])
            predicted = set(predictions[case["case_id"]]["failed_clause_ids"])
            tp += len(gold & predicted)
            fp += len(predicted - gold)
            fn += len(gold - predicted)
            exact += gold == predicted
            union = gold | predicted
            jaccards.append(len(gold & predicted) / len(union) if union else 1.0)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        return {
            "n": len(rows),
            "exact_match_rate": exact / len(rows) if rows else None,
            "clause_precision": precision,
            "clause_recall": recall,
            "clause_f1": f1,
            "mean_jaccard": statistics.mean(jaccards) if jaccards else None,
            "micro_counts": {"tp": tp, "fp": fp, "fn": fn},
        }

    return {
        "overall": summarize(selected),
        "by_gold_policy_version": {
            str(version): summarize(
                [case for case in selected if str(case["gold_policy_version"]) == version]
            )
            for version in sorted(
                {str(case["gold_policy_version"]) for case in selected}
            )
        },
    }


def missing_case_test(client, cases, mapped_values) -> dict:
    rows = []
    mismatch_by_scheme = Counter()
    expected_not_returned = Counter()
    unexpected_returned = Counter()
    for case in cases:
        if case["gold_label"] != "needs_more_info":
            continue
        payload = dict(mapped_values[case["case_id"]])
        payload["scheme_id"] = case["scheme_id"]
        missing_app_fields = set()
        unmapped = []
        for field in case.get("gold_missing_fields") or []:
            app_field = BENCHMARK_MISSING_TO_APP.get(field)
            if app_field is None:
                unmapped.append(field)
            else:
                missing_app_fields.add(app_field)
        for field in missing_app_fields:
            payload.pop(field, None)

        response = client.post("/api/eligibility", json=payload)
        body = response.get_json(silent=True) or {}
        error = str(body.get("error", ""))
        refuses = response.status_code == 400 and error.startswith("Please fill in: ")
        actual_names = (
            {name.strip() for name in error.split(":", 1)[1].split(";")}
            if refuses
            else set()
        )
        expected_names = {
            scheme_app.ELIGIBILITY_FIELDS[field]["label"]
            for field in missing_app_fields
            if field in scheme_app.ELIGIBILITY_FIELDS
            and field in scheme_app.SCHEME_FIELD_LIST[case["scheme_id"]]
        }
        names_match = not unmapped and actual_names == expected_names
        if not names_match:
            mismatch_by_scheme[case["scheme_id"]] += 1
            expected_not_returned.update(expected_names - actual_names)
            unexpected_returned.update(actual_names - expected_names)
        rows.append(
            {
                "case_id": case["case_id"],
                "refuses": refuses,
                "names_match": names_match,
                "correct": refuses and names_match,
                "gold_missing_fields": len(case.get("gold_missing_fields") or []),
                "expected_app_fields": len(expected_names),
                "unmapped_gold_fields": len(unmapped),
            }
        )
    total = len(rows)
    return {
        "n": total,
        "refusal_count": sum(row["refuses"] for row in rows),
        "refusal_rate": sum(row["refuses"] for row in rows) / total if total else None,
        "correct_field_names_count": sum(row["names_match"] for row in rows),
        "correct_refusal_and_names_count": sum(row["correct"] for row in rows),
        "correct_refusal_and_names_rate": (
            sum(row["correct"] for row in rows) / total if total else None
        ),
        "unmapped_gold_field_count": sum(
            row["unmapped_gold_fields"] for row in rows
        ),
        "naming_mismatches_by_scheme": dict(sorted(mismatch_by_scheme.items())),
        "expected_labels_not_returned": dict(sorted(expected_not_returned.items())),
        "unexpected_labels_returned": dict(sorted(unexpected_returned.items())),
    }


def script_match(language: str, text: str):
    if language == "tenglish":
        return None
    letters = [char for char in text if unicodedata.category(char).startswith("L")]
    if not letters:
        return False
    if language == "te":
        return any("\u0c00" <= char <= "\u0c7f" for char in letters)
    if language == "hi":
        return any("\u0900" <= char <= "\u097f" for char in letters)
    latin = sum(char.isascii() and char.isalpha() for char in letters)
    return latin / len(letters) >= 0.6


def assistant_run(client, questions, mode_label: str, api_key_configured: bool) -> dict:
    latencies = []
    records = []
    statuses = Counter()
    response_modes = Counter()
    ai_errors = 0
    for index, question in enumerate(questions):
        started = time.perf_counter()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
            io.StringIO()
        ):
            response = client.post(
                "/api/assistant",
                json={"question": question["question"], "category": "general"},
            )
        elapsed = (time.perf_counter() - started) * 1000
        latencies.append(elapsed)
        statuses[str(response.status_code)] += 1
        body = response.get_json(silent=True) or {}
        answer = str(body.get("answer", ""))
        response_mode = "ai" if body.get("mode") == "ai" else "fallback"
        response_modes[response_mode] += 1
        if api_key_configured and (
            response.status_code != 200 or response_mode != "ai"
        ):
            ai_errors += 1
        cards = {
            str(card.get("id", "")).casefold()
            for card in body.get("schemes", [])
            if isinstance(card, dict)
        }
        expected = {
            str(scheme_id).casefold()
            for scheme_id in question["expected_scheme_ids"]
        }
        records.append(
            {
                "id": question["id"],
                "language": question["language"],
                "mode": response_mode,
                "status_code": response.status_code,
                "hit_at_5": bool(cards & expected),
                "language_match": script_match(question["language"], answer),
                "answer_length": len(answer),
            }
        )
        if index + 1 < len(questions):
            time.sleep(1.0)

    language_metrics = {}
    for language in LANGUAGE_ORDER:
        group = [row for row in records if row["language"] == language]
        checked = [row for row in group if row["language_match"] is not None]
        language_metrics[language] = {
            "n": len(group),
            "hit_at_5_rate": (
                sum(row["hit_at_5"] for row in group) / len(group) if group else None
            ),
            "language_match_rate": (
                sum(row["language_match"] for row in checked) / len(checked)
                if checked
                else None
            ),
            "language_check_n": len(checked),
        }
    return {
        "run_label": mode_label,
        "api_key_configured": api_key_configured,
        "ai_attempted": api_key_configured,
        "n": len(records),
        "latency": latency_summary(latencies),
        "response_mode_counts": dict(response_modes),
        "status_counts": dict(statuses),
        "ai_error_count": ai_errors if api_key_configured else None,
        "ai_error_rate": ai_errors / len(records) if api_key_configured and records else None,
        "hit_at_5_rate": (
            sum(row["hit_at_5"] for row in records) / len(records) if records else None
        ),
        "language_metrics": language_metrics,
        "responses": records,
    }


def assistant_evaluation(client, questions, key_configured: bool) -> dict:
    results = {}
    if key_configured:
        results["with_configured_key"] = assistant_run(
            client, questions, "with_configured_key", True
        )

    names = (
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
    )
    prior = {name: os.environ.get(name) for name in names}
    try:
        for name in names:
            os.environ.pop(name, None)
        results["fallback_no_key"] = assistant_run(
            client, questions, "fallback_no_key", False
        )
    finally:
        for name, value in prior.items():
            if value is not None:
                os.environ[name] = value
    return {
        "api_key_configured": key_configured,
        "question_count": len(questions),
        "runs": results,
        "language_order": list(LANGUAGE_ORDER),
        "language_names": LANGUAGE_NAMES,
        "language_check": {
            "English": "at least 60% of Unicode letters are ASCII Latin",
            "Telugu": "at least one Telugu-range letter (U+0C00–U+0C7F)",
            "Hindi": "at least one Devanagari-range letter (U+0900–U+097F)",
            "Tenglish": "recorded only; language match is not scored",
        },
    }


def corpus_statistics(cases, clauses, state_schemes) -> dict:
    state_counts = Counter(str(item.get("state", "unknown")) for item in state_schemes)
    category_counts = Counter(
        str(item.get("category", "unknown")) for item in state_schemes
    )
    state_category_counts = Counter(
        (
            str(item.get("state", "unknown")),
            str(item.get("category", "unknown")),
        )
        for item in state_schemes
    )
    tag_counts = Counter(
        tag for case in cases for tag in (case.get("tags") or [])
    )
    clause_counts = Counter(
        (
            str(clause["scheme_id"]),
            str(clause["version"]),
            str(clause["clause_type"]),
        )
        for clause in clauses
    )

    catalog_ids = {
        str(scheme.get("id", scheme.get("scheme_id", "")))
        for scheme in scheme_app.scheme_list()
    }
    clause_backed = catalog_ids & set(scheme_app.CORE_SCHEMES)
    field_rule_ids = set(scheme_app.SCHEME_FIELD_LIST) & catalog_ids
    indicative = field_rule_ids - clause_backed
    no_rules = catalog_ids - field_rule_ids
    return {
        "scheme_catalog_count_in_state_schemes_json": len(state_schemes),
        "scheme_counts_by_state": dict(sorted(state_counts.items())),
        "scheme_counts_by_category": dict(sorted(category_counts.items())),
        "scheme_counts_by_state_and_category": [
            {"state": state, "category": category, "count": count}
            for (state, category), count in sorted(state_category_counts.items())
        ],
        "policy_clause_count": len(clauses),
        "clause_counts_by_scheme_version_type": [
            {
                "scheme_id": scheme,
                "version": version,
                "clause_type": clause_type,
                "count": count,
            }
            for (scheme, version, clause_type), count in sorted(clause_counts.items())
        ],
        "case_count": len(cases),
        "case_counts_by_label": dict(
            sorted(Counter(case["gold_label"] for case in cases).items())
        ),
        "case_counts_by_tag": dict(sorted(tag_counts.items())),
        "app_catalog_rule_coverage": {
            "catalogue_scheme_count": len(catalog_ids),
            "clause_backed_scheme_count": len(clause_backed),
            "indicative_rule_scheme_count": len(indicative),
            "catalogue_schemes_without_form_rules": len(no_rules),
            "clause_backed_scheme_ids": sorted(clause_backed),
            "indicative_rule_scheme_ids": sorted(indicative),
            "no_rule_scheme_ids": sorted(no_rules),
        },
    }


def write_env_file(key_configured: bool) -> None:
    package_names = (
        "Flask",
        "matplotlib",
        "numpy",
        "pypdf",
        "reportlab",
    )
    lines = [
        f"generated_utc={datetime.now(timezone.utc).isoformat()}",
        f"python={platform.python_version()}",
        f"platform={platform.platform()}",
        f"random_seed={SEED}",
        f"assistant_api_key_configured={str(key_configured).lower()}",
    ]
    for name in package_names:
        try:
            version = metadata.version(name)
        except metadata.PackageNotFoundError:
            version = "not-installed"
        lines.append(f"{name}={version}")
    (RESULTS_DIR / "env.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def format_metric(value, digits=6):
    return "n/a" if value is None else f"{value:.{digits}f}"


def write_metrics_markdown(metrics: dict) -> None:
    overall = metrics["eligibility"]["overall"]
    lines = [
        "# SchemeSaathi evaluation results",
        "",
        f"Generated: `{metrics['generated_utc']}`. Evaluation seed: `{SEED}`.",
        "",
        "## Eligibility classification",
        "",
        "| Scope | n | Accuracy | Eligible P/R/F1 | Ineligible P/R/F1 | Macro-F1 |",
        "|---|---:|---:|---:|---:|---:|",
        (
            "| Overall | {n} | {acc} | {ep}/{er}/{ef} | {ip}/{ir}/{if1} | {mf} |"
        ).format(
            n=overall["n"],
            acc=format_metric(overall["accuracy"]),
            ep=format_metric(overall["classes"]["eligible"]["precision"]),
            er=format_metric(overall["classes"]["eligible"]["recall"]),
            ef=format_metric(overall["classes"]["eligible"]["f1"]),
            ip=format_metric(overall["classes"]["ineligible"]["precision"]),
            ir=format_metric(overall["classes"]["ineligible"]["recall"]),
            if1=format_metric(overall["classes"]["ineligible"]["f1"]),
            mf=format_metric(overall["macro_f1"]),
        ),
        "",
        "Confusion matrix (rows = gold, columns = predicted; order: eligible, ineligible):",
        "",
        "```text",
        json.dumps(overall["confusion_matrix"], ensure_ascii=False),
        "```",
        "",
        "### Per scheme",
        "",
        "| Scheme | n | Accuracy | Eligible P/R/F1 | Ineligible P/R/F1 | Macro-F1 | Confusion matrix |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for scheme, result in metrics["eligibility"]["by_scheme"].items():
        eligible = result["classes"]["eligible"]
        ineligible = result["classes"]["ineligible"]
        lines.append(
            f"| {scheme} | {result['n']} | {format_metric(result['accuracy'])} "
            f"| {format_metric(eligible['precision'])}/{format_metric(eligible['recall'])}/{format_metric(eligible['f1'])} "
            f"| {format_metric(ineligible['precision'])}/{format_metric(ineligible['recall'])}/{format_metric(ineligible['f1'])} "
            f"| {format_metric(result['macro_f1'])} "
            f"| `{json.dumps(result['confusion_matrix']['matrix'])}` |"
        )
    lines.extend(
        [
            "",
            "### Per gold policy version (binary cases)",
            "",
            "| Version | n | Accuracy | Eligible P/R/F1 | Ineligible P/R/F1 | Macro-F1 |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for version, result in metrics["eligibility"]["by_gold_policy_version"].items():
        eligible = result["classes"]["eligible"]
        ineligible = result["classes"]["ineligible"]
        lines.append(
            f"| {version} | {result['n']} | {format_metric(result['accuracy'])} "
            f"| {format_metric(eligible['precision'])}/{format_metric(eligible['recall'])}/{format_metric(eligible['f1'])} "
            f"| {format_metric(ineligible['precision'])}/{format_metric(ineligible['recall'])}/{format_metric(ineligible['f1'])} "
            f"| {format_metric(result['macro_f1'])} |"
        )
    lines.extend(
        [
            "",
            "### Per tag (binary cases only)",
            "",
            "| Tag | Binary n | Accuracy | Eligible P/R/F1 | Ineligible P/R/F1 | Macro-F1 |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for tag, result in metrics["eligibility"]["by_tag"].items():
        eligible = result["classes"]["eligible"]
        ineligible = result["classes"]["ineligible"]
        lines.append(
            f"| {tag} | {result['n']} | {format_metric(result['accuracy'])} "
            f"| {format_metric(eligible['precision'])}/{format_metric(eligible['recall'])}/{format_metric(eligible['f1'])} "
            f"| {format_metric(ineligible['precision'])}/{format_metric(ineligible['recall'])}/{format_metric(ineligible['f1'])} "
            f"| {format_metric(result['macro_f1'])} |"
        )

    clauses = metrics["clause_attribution"]
    lines.extend(
        [
            "",
            "## Clause attribution (gold-ineligible cases)",
            "",
            "| Gold policy version | n | Exact match | Precision | Recall | F1 | Mean Jaccard |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for version, result in [("all", clauses["overall"])] + list(
        clauses["by_gold_policy_version"].items()
    ):
        lines.append(
            f"| {version} | {result['n']} | {format_metric(result['exact_match_rate'])} "
            f"| {format_metric(result['clause_precision'])} "
            f"| {format_metric(result['clause_recall'])} "
            f"| {format_metric(result['clause_f1'])} "
            f"| {format_metric(result['mean_jaccard'])} |"
        )

    temporal = metrics["temporal"]
    lines.extend(
        [
            "",
            "## Temporal-sensitive cases",
            "",
            f"Scored binary cases: **{temporal['n']}**; accuracy: "
            f"**{format_metric(temporal['accuracy'])}**. The rule function accepts "
            f"no `application_date` and does not select policy versions "
            f"(`selects_version_by_application_date={temporal['selects_version_by_application_date']}`).",
            "",
            "| Gold policy version | n | Accuracy |",
            "|---|---:|---:|",
        ]
    )
    for version, result in temporal["by_gold_policy_version"].items():
        lines.append(
            f"| {version} | {result['n']} | {format_metric(result['accuracy'])} |"
        )

    abstention = metrics["needs_more_info"]
    lines.extend(
        [
            "",
            "## Missing-information refusal",
            "",
            f"Cases: **{abstention['n']}**; HTTP 400 refusal rate: "
            f"**{format_metric(abstention['refusal_rate'])}**; exact expected "
            f"missing-field naming plus refusal: "
            f"**{format_metric(abstention['correct_refusal_and_names_rate'])}** "
            f"({abstention['correct_refusal_and_names_count']}/{abstention['n']}).",
            "",
            "The application has no abstain verdict; this tests only the API's "
            "required-field validation response.",
            "",
            "Field-name mismatch counts by scheme: "
            f"`{json.dumps(abstention['naming_mismatches_by_scheme'], sort_keys=True)}`. "
            "Labels expected but not returned: "
            f"`{json.dumps(abstention['expected_labels_not_returned'], sort_keys=True, ensure_ascii=False)}`. "
            "These differences can occur when the app skips a conditional field "
            "because its parent field was also omitted.",
            "",
            "## Latency",
            "",
            "| Path | n | Mean ms | P50 ms | P95 ms | P99 ms | Requests/s |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for name in ("eligibility_rules", "api_eligibility_test_client"):
        result = metrics["latency"][name]
        lines.append(
            f"| {name} | {result['n']} | {format_metric(result['mean_ms'])} "
            f"| {format_metric(result['p50_ms'])} | {format_metric(result['p95_ms'])} "
            f"| {format_metric(result['p99_ms'])} "
            f"| {format_metric(result['requests_per_second'])} |"
        )

    assistant = metrics["assistant"]
    lines.extend(
        [
            "",
            "## Assistant",
            "",
            f"Questions: **{assistant['question_count']}**; key configured: "
            f"`{str(assistant['api_key_configured']).lower()}`. "
            + (
                "The configured-key run is compared with an explicit no-key fallback run."
                if assistant["api_key_configured"]
                else "No API key was configured; only the no-key fallback run was executed."
            ),
            "",
            "| Run | n | Response modes | P50 ms | P95 ms | Hit@5 | AI error rate |",
            "|---|---:|---|---:|---:|---:|---:|",
        ]
    )
    for run_name, result in assistant["runs"].items():
        lines.append(
            f"| {run_name} | {result['n']} | "
            f"{json.dumps(result['response_mode_counts'], sort_keys=True)} "
            f"| {format_metric(result['latency']['p50_ms'])} "
            f"| {format_metric(result['latency']['p95_ms'])} "
            f"| {format_metric(result['hit_at_5_rate'])} "
            f"| {format_metric(result['ai_error_rate'])} |"
        )
    lines.extend(
        [
            "",
            "### Assistant by language",
            "",
            "| Run | Language | n | Hit@5 | Language check pass rate |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for run_name, result in assistant["runs"].items():
        for language in LANGUAGE_ORDER:
            language_result = result["language_metrics"][language]
            lines.append(
                f"| {run_name} | {LANGUAGE_NAMES[language]} | {language_result['n']} "
                f"| {format_metric(language_result['hit_at_5_rate'])} "
                f"| {format_metric(language_result['language_match_rate'])} |"
            )

    corpus = metrics["corpus"]
    lines.extend(
        [
            "",
            "## Catalogue and corpus",
            "",
            f"- Schemes in `state_schemes.json`: {corpus['scheme_catalog_count_in_state_schemes_json']}.",
            f"- Policy clauses: {corpus['policy_clause_count']}.",
            f"- Label counts: `{json.dumps(corpus['case_counts_by_label'], sort_keys=True)}`.",
            f"- Tag counts: `{json.dumps(corpus['case_counts_by_tag'], sort_keys=True)}`.",
            "- App rule coverage: "
            f"`{json.dumps(corpus['app_catalog_rule_coverage'], sort_keys=True)}`.",
            "",
            "### Scheme counts by state and category",
            "",
            "| State | Category | Count |",
            "|---|---|---:|",
        ]
    )
    for row in corpus["scheme_counts_by_state_and_category"]:
        lines.append(
            f"| {row['state']} | {row['category']} | {row['count']} |"
        )
    lines.extend(
        [
            "",
            "### Clause counts by scheme, version, and type",
            "",
            "| Scheme | Version | Clause type | Count |",
            "|---|---:|---|---:|",
        ]
    )
    for row in corpus["clause_counts_by_scheme_version_type"]:
        lines.append(
            f"| {row['scheme_id']} | {row['version']} | {row['clause_type']} | {row['count']} |"
        )
    lines.extend(
        [
            "",
            "## Caveats",
            "",
            "- Core classification is an exact evaluation of the app's simplified hardcoded rules, not an official eligibility decision.",
            "- Benchmark labels and rule clauses may share policy definitions; even a perfect score would not establish independent external validity.",
            "- Per-tag and per-scheme class metrics use both fixed labels; a class absent from a stratum has zero precision/recall/F1, so interpret those metrics with the support counts.",
            "- PM-KISAN and PMAY-G have v2 hardcoded app clause IDs. Gold v1 cases can mismatch on both policy logic and attribution; version-stratified results above are retained.",
            "- The app does not select a ruleset by `application_date`; temporal-sensitive v1-period errors are expected where the policy changed.",
            "- Income is converted from monthly to annual by multiplying by 12; occupation and girl-child fields require lossy mappings documented in `MAPPING.md`.",
            "- Missing-information fields are deliberately omitted from the API payload. A benchmark field that does not map exactly to an app field cannot count as a correct exact-name response.",
            (
                "- Configured-key assistant run: "
                f"{assistant['runs']['with_configured_key']['response_mode_counts'].get('fallback', 0)}"
                f"/{assistant['runs']['with_configured_key']['n']} responses fell back; "
                f"AI error rate={format_metric(assistant['runs']['with_configured_key']['ai_error_rate'])}."
                if assistant["api_key_configured"]
                else "- No AI key was configured; AI-mode evaluation was not run."
            ),
            "- Assistant language matching is a Unicode/script heuristic, not human language evaluation. Tenglish language correctness is recorded but not scored.",
            "- Assistant hit@5 checks only whether any expected `state_schemes.json` ID appears in returned cards; it does not assess answer factuality.",
            "- Latencies are local single-process test-client measurements on this machine; they are not production or network latency estimates.",
        ]
    )
    (RESULTS_DIR / "metrics.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_charts(metrics: dict) -> None:
    plt.rcParams.update(
        {
            "font.size": 9,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
        }
    )
    eligibility = metrics["eligibility"]
    matrix = eligibility["overall"]["confusion_matrix"]["matrix"]
    fig, axis = plt.subplots(figsize=(5.4, 4.4))
    image = axis.imshow(matrix, cmap="Blues")
    axis.set_xticks(range(2), ["Eligible", "Ineligible"])
    axis.set_yticks(range(2), ["Eligible", "Ineligible"])
    axis.set_xlabel("Predicted")
    axis.set_ylabel("Gold")
    for row in range(2):
        for col in range(2):
            axis.text(
                col,
                row,
                str(matrix[row][col]),
                ha="center",
                va="center",
                color="white" if matrix[row][col] > max(map(max, matrix)) / 2 else "black",
                fontweight="bold",
            )
    fig.colorbar(image, ax=axis, label="Cases")
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "confusion_matrix.png", dpi=300)
    plt.close(fig)

    schemes = list(eligibility["by_scheme"])
    values = [eligibility["by_scheme"][scheme]["accuracy"] for scheme in schemes]
    fig, axis = plt.subplots(figsize=(8, 4.8))
    bars = axis.bar(schemes, values, color="#3b82a0")
    axis.set_ylabel("Accuracy")
    axis.set_ylim(0, 1)
    axis.tick_params(axis="x", rotation=28)
    for bar, value in zip(bars, values):
        axis.text(bar.get_x() + bar.get_width() / 2, value + 0.015, f"{value:.3f}", ha="center", fontsize=8)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "per_scheme_accuracy.png", dpi=300)
    plt.close(fig)

    tags = [
        tag
        for tag, result in eligibility["by_tag"].items()
        if result["accuracy"] is not None
    ]
    tag_values = [eligibility["by_tag"][tag]["accuracy"] for tag in tags]
    fig, axis = plt.subplots(figsize=(8.5, 4.8))
    bars = axis.bar(tags, tag_values, color="#65a30d")
    axis.set_ylabel("Accuracy")
    axis.set_ylim(0, 1)
    axis.tick_params(axis="x", rotation=28)
    for bar, tag in zip(bars, tags):
        count = eligibility["by_tag"][tag]["n"]
        axis.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 0.015,
            f"n={count}",
            ha="center",
            fontsize=8,
        )
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "per_tag_accuracy.png", dpi=300)
    plt.close(fig)

    latency_names = ["eligibility_rules", "api_eligibility_test_client"]
    percentiles = ("p50_ms", "p95_ms", "p99_ms")
    x_positions = list(range(len(latency_names)))
    width = 0.22
    fig, axis = plt.subplots(figsize=(7, 4.5))
    for offset, percentile in enumerate(percentiles):
        vals = [metrics["latency"][name][percentile] for name in latency_names]
        axis.bar(
            [x + (offset - 1) * width for x in x_positions],
            vals,
            width,
            label=percentile.upper(),
        )
    axis.set_xticks(x_positions, latency_names)
    axis.set_ylabel("Latency (ms)")
    axis.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "latency_bars.png", dpi=300)
    plt.close(fig)

    assistant = metrics["assistant"]
    run_names = list(assistant["runs"])
    fig, axis = plt.subplots(figsize=(7, 4.5))
    width = 0.8 / max(len(run_names), 1)
    for index, run_name in enumerate(run_names):
        values = [
            assistant["runs"][run_name]["language_metrics"][language]["hit_at_5_rate"]
            for language in LANGUAGE_ORDER
        ]
        x = [
            item - 0.4 + width / 2 + index * width
            for item in range(len(LANGUAGE_ORDER))
        ]
        axis.bar(x, values, width, label=run_name)
    axis.set_xticks(range(len(LANGUAGE_ORDER)), [LANGUAGE_NAMES[x] for x in LANGUAGE_ORDER])
    axis.set_ylabel("Hit@5 rate")
    axis.set_ylim(0, 1)
    if run_names:
        axis.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "assistant_hit_by_language.png", dpi=300)
    plt.close(fig)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    cases = read_jsonl(ROOT / "data" / "eligibility_cases.jsonl")
    clauses = read_jsonl(ROOT / "data" / "policy_clauses.jsonl")
    state_schemes = json.loads(
        (ROOT / "data" / "state_schemes.json").read_text(encoding="utf-8")
    )
    with (ROOT / "data" / "applicants.csv").open(
        newline="", encoding="utf-8"
    ) as file:
        applicants = {
            row["applicant_id"]: row for row in csv.DictReader(file)
        }
    questions = json.loads(
        (EVAL_DIR / "assistant_questions.json").read_text(encoding="utf-8")
    )
    valid_assistant_ids = {
        str(scheme.get("id", scheme.get("scheme_id", "")))
        for scheme in state_schemes
    }
    if len(questions) != 30 or Counter(q["language"] for q in questions) != {
        "en": 10,
        "te": 7,
        "hi": 7,
        "tenglish": 6,
    }:
        raise ValueError("Assistant question set does not match the requested counts")
    invalid_ids = sorted(
        {
            scheme_id
            for question in questions
            for scheme_id in question["expected_scheme_ids"]
            if scheme_id not in valid_assistant_ids
        }
    )
    if invalid_ids:
        raise ValueError(f"Assistant question set has unknown scheme IDs: {invalid_ids}")

    mapped_values = {}
    rule_predictions = {}
    gold_binary = []
    pred_binary = []
    binary_cases = []
    for case in cases:
        applicant = applicants[case["applicant_id"]]
        values = map_case_to_app(case, applicant)
        mapped_values[case["case_id"]] = values
        rules = scheme_app.eligibility_rules(case["scheme_id"], values)
        failed = sorted({rule["clause"] for rule in rules if not rule["ok"] and rule["clause"]})
        predicted = "eligible" if rules and all(rule["ok"] for rule in rules) else "ineligible"
        rule_predictions[case["case_id"]] = {
            "predicted": predicted,
            "failed_clause_ids": failed,
        }
        if case["gold_label"] in BINARY_LABELS:
            binary_cases.append(case)
            gold_binary.append(case["gold_label"])
            pred_binary.append(predicted)

    overall = metrics_for(gold_binary, pred_binary)
    per_scheme = {}
    for scheme_id in scheme_app.CORE_SCHEMES:
        rows = [case for case in binary_cases if case["scheme_id"] == scheme_id]
        per_scheme[scheme_id] = metrics_for(
            [case["gold_label"] for case in rows],
            [rule_predictions[case["case_id"]]["predicted"] for case in rows],
        )
    per_policy_version = {}
    for version in sorted({str(case["gold_policy_version"]) for case in binary_cases}):
        rows = [
            case
            for case in binary_cases
            if str(case["gold_policy_version"]) == version
        ]
        per_policy_version[version] = metrics_for(
            [case["gold_label"] for case in rows],
            [rule_predictions[case["case_id"]]["predicted"] for case in rows],
        )

    tag_set = sorted({tag for case in cases for tag in (case.get("tags") or [])})
    per_tag = {}
    for tag in tag_set:
        rows = [case for case in binary_cases if tag in (case.get("tags") or [])]
        per_tag[tag] = metrics_for(
            [case["gold_label"] for case in rows],
            [rule_predictions[case["case_id"]]["predicted"] for case in rows],
        )

    confusion_errors = []
    for case in binary_cases:
        predicted = rule_predictions[case["case_id"]]["predicted"]
        if predicted == case["gold_label"]:
            continue
        failed = rule_predictions[case["case_id"]]["failed_clause_ids"]
        gold_clauses = sorted(set(case.get("gold_clause_ids") or []))
        if predicted == "eligible":
            reason = (
                "App rules passed; gold ineligibility cites "
                + (", ".join(gold_clauses) or "no clause ID")
            )
        else:
            reason = (
                "App failed "
                + (", ".join(failed) or "an unlabelled rule")
                + "; gold cites "
                + (", ".join(gold_clauses) or "no clause ID")
            )
        confusion_errors.append(
            {
                "case_id": case["case_id"],
                "scheme": case["scheme_id"],
                "gold": case["gold_label"],
                "pred": predicted,
                "reason": reason,
            }
        )
    confusion_errors.sort(key=lambda row: row["case_id"])
    errors_path = RESULTS_DIR / "errors.csv"
    with errors_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file, fieldnames=("case_id", "scheme", "gold", "pred", "reason")
        )
        writer.writeheader()
        writer.writerows(confusion_errors[:15])

    temporal_cases = [
        case
        for case in binary_cases
        if "temporal_sensitive" in (case.get("tags") or [])
    ]
    temporal_by_version = {}
    for version in sorted({str(case["gold_policy_version"]) for case in temporal_cases}):
        rows = [
            case
            for case in temporal_cases
            if str(case["gold_policy_version"]) == version
        ]
        temporal_by_version[version] = {
            "n": len(rows),
            "accuracy": sum(
                rule_predictions[case["case_id"]]["predicted"] == case["gold_label"]
                for case in rows
            )
            / len(rows)
            if rows
            else None,
        }
    rule_source = (
        inspect.getsource(scheme_app.eligibility_rules)
        + inspect.getsource(scheme_app.core_rules)
    )
    selects_by_date = "application_date" in rule_source
    temporal = {
        "n": len(temporal_cases),
        "accuracy": sum(
            rule_predictions[case["case_id"]]["predicted"] == case["gold_label"]
            for case in temporal_cases
        )
        / len(temporal_cases)
        if temporal_cases
        else None,
        "by_gold_policy_version": temporal_by_version,
        "selects_version_by_application_date": selects_by_date,
    }

    # Warm up the Python rules, then time every mapped case.
    warmup_values = [
        mapped_values[cases[index % len(cases)]["case_id"]]
        for index in range(len(cases))
    ]
    for index in range(50):
        case = cases[index % len(cases)]
        scheme_app.eligibility_rules(case["scheme_id"], warmup_values[index % len(warmup_values)])
    rule_times = []
    rule_batch_start = time.perf_counter()
    for case in cases:
        start = time.perf_counter()
        scheme_app.eligibility_rules(
            case["scheme_id"], mapped_values[case["case_id"]]
        )
        rule_times.append((time.perf_counter() - start) * 1000)
    rule_elapsed = time.perf_counter() - rule_batch_start

    scheme_app.app.testing = True
    client = scheme_app.app.test_client()
    with scheme_app.get_db() as connection:
        user = connection.execute(
            "SELECT id FROM users WHERE status = 'approved' ORDER BY id LIMIT 1"
        ).fetchone()
    if not user:
        raise RuntimeError("The copied database has no approved user for test-client auth")
    with client.session_transaction() as session:
        session["role"] = "user"
        session["user_id"] = user["id"]
        session["eligible_ids"] = []

    api_times = []
    api_statuses = Counter()
    api_start = time.perf_counter()
    for case in cases:
        payload = dict(mapped_values[case["case_id"]])
        payload["scheme_id"] = case["scheme_id"]
        started = time.perf_counter()
        response = client.post("/api/eligibility", json=payload)
        api_times.append((time.perf_counter() - started) * 1000)
        api_statuses[str(response.status_code)] += 1
    api_elapsed = time.perf_counter() - api_start

    missing_results = missing_case_test(client, cases, mapped_values)
    key_configured = scheme_app.ai_client.ai_enabled()
    assistant_results = assistant_evaluation(client, questions, key_configured)

    metrics = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "random_seed": SEED,
        "eligibility": {
            "scored_labels": list(BINARY_LABELS),
            "overall": overall,
            "by_scheme": per_scheme,
            "by_gold_policy_version": per_policy_version,
            "by_tag": per_tag,
            "misclassified_case_count": len(confusion_errors),
            "errors_csv_rows": min(15, len(confusion_errors)),
        },
        "clause_attribution": clause_metrics(cases, rule_predictions),
        "temporal": temporal,
        "needs_more_info": missing_results,
        "latency": {
            "eligibility_rules": latency_summary(rule_times, rule_elapsed),
            "api_eligibility_test_client": {
                **latency_summary(api_times, api_elapsed),
                "status_counts": dict(api_statuses),
            },
            "warmup_rule_calls": 50,
            "timed_rule_cases": len(rule_times),
            "timed_api_cases": len(api_times),
        },
        "assistant": assistant_results,
        "corpus": corpus_statistics(cases, clauses, state_schemes),
        "method": {
            "rule_prediction": "eligible iff rules are non-empty and all have ok=true",
            "binary_accuracy_excludes_needs_more_info": True,
            "assistant_expected_ids_source": "data/state_schemes.json",
            "assistant_calls_per_run": len(questions),
            "assistant_delay_between_calls_seconds": 1.0,
            "errors_csv_order": "case_id ascending; first 15 misclassifications",
        },
    }
    (RESULTS_DIR / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    write_env_file(key_configured)
    write_metrics_markdown(metrics)
    write_charts(metrics)
    print(
        "Evaluation complete:",
        f"{overall['n']} binary cases,",
        f"accuracy={overall['accuracy']:.6f},",
        f"{len(confusion_errors)} misclassifications,",
        f"{metrics['needs_more_info']['correct_refusal_and_names_count']}/"
        f"{metrics['needs_more_info']['n']} missing-field cases exact.",
    )
    print(f"Results: {RESULTS_DIR}")


def render_existing() -> None:
    metrics_path = RESULTS_DIR / "metrics.json"
    if not metrics_path.exists():
        raise FileNotFoundError(f"Missing prior metrics file: {metrics_path}")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    write_metrics_markdown(metrics)
    write_charts(metrics)
    print(f"Rendered report and charts from: {metrics_path}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--render-existing"]:
        render_existing()
    else:
        main()
