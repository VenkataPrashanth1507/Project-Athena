"""Fail-closed audit of written market-data permissions for Athena training.

The manifest is an operator-maintained record of signed agreements and written
permissions. Code validates its scope and dates; it cannot interpret contracts
or independently determine legal rights.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

RIGHTS_PATH = Path("data/rights/data_use_authorisations.json")
REQUIRED_DATA_PRODUCTS = {
    "NSE_CM_EOD_BHAVCOPY",
    "NSE_CM_CORPORATE_ACTIONS",
    "AMFI_SMALL_MID_CAP_CLASSIFICATION",
}
TRAINING_PERMISSIONS = (
    "internal_storage",
    "ml_training",
    "model_validation",
)


def audit_data_rights(
    root: Path,
    expected_start: str,
    expected_end: str,
) -> dict[str, Any]:
    """Validate explicit written authorisations for every input source/product.

    Each product must be covered by an agreement record that has been reviewed
    by the operator, identifies its written permission reference, covers the
    complete date window and explicitly permits storage, ML training and model
    validation. Paper-trading simulation is recorded separately.
    """
    path = Path(root) / RIGHTS_PATH
    base = {
        "manifest_path": str(RIGHTS_PATH),
        "expected_coverage": {"from_date": expected_start, "to_date": expected_end},
        "required_data_products": sorted(REQUIRED_DATA_PRODUCTS),
        "training_use_verified": False,
        "paper_trading_simulation_allowed": False,
        "evidence_reference": "",
        "covered_data_products": [],
        "errors": [],
        "legal_review_note": (
            "This is a fail-closed checklist of operator attestations. It does not "
            "interpret or independently verify the underlying signed agreements."
        ),
    }
    if not path.is_file():
        return {
            **base,
            "status": "missing",
            "errors": ["No written data-use authorisation manifest is present."],
        }

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            **base,
            "status": "invalid",
            "errors": [f"Authorisation manifest cannot be read: {type(exc).__name__}"],
        }

    errors: list[str] = []
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        return {
            **base,
            "status": "invalid",
            "errors": ["Authorisation manifest schema_version must equal 1."],
        }

    records = payload.get("authorisations")
    if not isinstance(records, list) or not records:
        return {
            **base,
            "status": "invalid",
            "errors": ["Authorisations must be a non-empty list of source-specific agreements."],
        }

    try:
        expected_start_date = date.fromisoformat(expected_start)
        expected_end_date = date.fromisoformat(expected_end)
        if expected_start_date > expected_end_date:
            raise ValueError("coverage start is after coverage end")
    except ValueError:
        return {
            **base,
            "status": "invalid",
            "errors": ["Expected coverage dates are invalid."],
        }

    product_records: dict[str, list[dict[str, Any]]] = {}
    references: list[str] = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            errors.append(f"Authorisation record {index} is not an object.")
            continue
        source = str(record.get("source") or "").strip()
        reference = str(record.get("agreement_reference") or "").strip()
        if not source:
            errors.append(f"Authorisation record {index} has no source.")
        if not reference:
            errors.append(f"Authorisation record {index} has no written agreement reference.")
        else:
            references.append(f"{source}:{reference}")

        if record.get("manual_legal_review_confirmed") is not True:
            errors.append(
                f"Authorisation record {index} has not been marked as manually reviewed."
            )

        try:
            start = date.fromisoformat(str(record.get("coverage_start") or ""))
            end = date.fromisoformat(str(record.get("coverage_end") or ""))
            if start > end:
                raise ValueError("start date is after end date")
            if start > expected_start_date or end < expected_end_date:
                errors.append(
                    f"Authorisation record {index} does not cover the complete "
                    f"{expected_start} to {expected_end} panel window."
                )
        except ValueError:
            errors.append(f"Authorisation record {index} has invalid coverage dates.")
            start, end = None, None

        products = record.get("data_products")
        if not isinstance(products, list):
            errors.append(f"Authorisation record {index} data_products must be a list.")
            products = []
        permissions = record.get("permissions")
        if not isinstance(permissions, dict):
            errors.append(f"Authorisation record {index} permissions must be an object.")
            permissions = {}
        for product in products:
            product_name = str(product).strip()
            if product_name:
                product_records.setdefault(product_name, []).append({
                    "record": record,
                    "permissions": permissions,
                    "coverage_valid": (
                        start is not None and end is not None
                        and start <= expected_start_date and end >= expected_end_date
                    ),
                    "reviewed": record.get("manual_legal_review_confirmed") is True,
                    "reference_present": bool(reference),
                })

    covered_products = []
    product_agreement_references: dict[str, list[str]] = {}
    training_products_ok = True
    simulation_products_ok = True
    for product in sorted(REQUIRED_DATA_PRODUCTS):
        candidates = product_records.get(product, [])
        valid_training_record = next((
            item for item in candidates
            if item["coverage_valid"] and item["reviewed"] and item["reference_present"]
            and all(item["permissions"].get(permission) is True for permission in TRAINING_PERMISSIONS)
        ), None)
        if valid_training_record is None:
            training_products_ok = False
            errors.append(
                f"No reviewed, date-complete written authorisation explicitly permits "
                f"storage, ML training and validation for {product}."
            )
        else:
            covered_products.append(product)
            product_agreement_references[product] = sorted({
                str(item["record"].get("agreement_reference") or "").strip()
                for item in candidates
                if item["coverage_valid"] and item["reviewed"] and item["reference_present"]
                and all(item["permissions"].get(permission) is True for permission in TRAINING_PERMISSIONS)
            } - {""})

        valid_simulation_record = next((
            item for item in candidates
            if item["coverage_valid"] and item["reviewed"] and item["reference_present"]
            and all(item["permissions"].get(permission) is True for permission in TRAINING_PERMISSIONS)
            and item["permissions"].get("paper_trading_simulation") is True
        ), None)
        if valid_simulation_record is None:
            simulation_products_ok = False

    training_verified = training_products_ok and not errors
    simulation_allowed = training_verified and simulation_products_ok
    return {
        **base,
        "status": (
            "verified_for_training_and_simulation" if simulation_allowed
            else "verified_for_training_only" if training_verified
            else "blocked_incomplete_or_unverified"
        ),
        "training_use_verified": bool(training_verified),
        "paper_trading_simulation_allowed": bool(simulation_allowed),
        "evidence_reference": "; ".join(sorted(set(references))) if training_verified else "",
        "covered_data_products": covered_products,
        "product_agreement_references": product_agreement_references if training_verified else {},
        "errors": errors,
    }
