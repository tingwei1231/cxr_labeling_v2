"""Synthetic assertions for pipeline verification."""
CASES = (
    ("Findings: Alpha is present.", "POSITIVE"),
    ("Impression: No alpha.", "NEGATIVE"),
    ("Findings: Possible alpha.", "UNCERTAIN"),
    ("Findings: Nothing to report.", "NOT_MENTIONED"),
    ("Findings: Alpha is present. No alpha.", None),
    ("History: No alpha.\nFindings: Alpha is present.", "POSITIVE"),
    ("History: Alpha is present.", None),
    ("Findings: No interval change in alpha.", None),
)


def synthetic_package(finding="alpha"):
    sections = ["findings", "impression"]
    return {
        "purpose": "synthetic", "department": f"synthetic-{finding}", "version": "1.0.0",
        "findings": {finding: {"labels": ["POSITIVE", "NEGATIVE", "UNCERTAIN", "NOT_MENTIONED"],
                               "absence": "not_mentioned", "mention_pattern": rf"\b{finding}\b"}},
        "rules": [
            {"id": "present", "finding": finding, "sections": sections, "label": "POSITIVE",
             "pattern": rf"\b{finding} is present\b", "exceptions": [r"\b(?:no|possible)\b"]},
            {"id": "absent", "finding": finding, "sections": sections, "label": "NEGATIVE",
             "pattern": rf"\bno {finding}\b", "exceptions": [r"\b(?:interval change|history)\b"]},
            {"id": "possible", "finding": finding, "sections": sections, "label": "UNCERTAIN",
             "pattern": rf"\bpossible {finding}\b"},
        ],
    }
