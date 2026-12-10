"""Package validation and original-text evidence."""
import hashlib
import json
import re

LABELS = frozenset(("POSITIVE", "NEGATIVE", "UNCERTAIN", "NOT_MENTIONED"))
SECTIONS = ("findings", "impression", "history", "comparison", "unknown")
HEADERS = re.compile(r"(?im)^[ \t]*(findings|impression|history|comparison)\s*:[ \t]*")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sections(report):
    start, section = 0, "unknown"
    for header in HEADERS.finditer(report):
        if header.start() > start:
            yield section, start, header.start()
        section, start = header[1].lower(), header.end()
    if start < len(report):
        yield section, start, len(report)


def validate_package(package):
    for key in ("department", "version"):
        if not isinstance(package.get(key), str) or not package[key].strip():
            raise ValueError(f"{key}: required")
    if package.get("purpose") not in ("synthetic", "clinical"):
        raise ValueError("purpose: expected synthetic or clinical")
    findings = package["findings"]
    if not isinstance(findings, dict) or not findings:
        raise ValueError("findings: expected nonempty mapping")
    for name, config in findings.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("findings: invalid ID")
        labels = config["labels"]
        if not isinstance(labels, list) or not labels or not set(labels) <= LABELS:
            raise ValueError(f"{name}.labels: invalid label set")
        if config.get("absence", "unresolved") not in ("unresolved", "not_mentioned"):
            raise ValueError(f"{name}.absence: invalid policy")
        if config.get("absence") == "not_mentioned" and "NOT_MENTIONED" not in labels:
            raise ValueError(f"{name}.absence: requires NOT_MENTIONED")
        mention = config.get("mention_pattern")
        if config.get("absence") == "not_mentioned" and not mention:
            raise ValueError(f"{name}.mention_pattern: required by absence policy")
        if mention:
            re.compile(mention, re.IGNORECASE)
        for label, pattern in config.get("model_evidence_patterns", {}).items():
            if label not in labels or label == "NOT_MENTIONED" or not pattern:
                raise ValueError(f"{name}.model_evidence_patterns: invalid policy")
            re.compile(pattern, re.IGNORECASE)
    for finding, policy in package.get("derived", {}).items():
        if finding in findings or not finding or not isinstance(finding, str):
            raise ValueError("derived: duplicate or invalid finding ID")
        inputs = policy["inputs"]
        if not isinstance(inputs, list) or not inputs or not set(inputs) <= findings.keys():
            raise ValueError(f"{finding}.inputs: expected base finding IDs")
        if policy["assertion"] not in ("any_positive", "all_absent"):
            raise ValueError(f"{finding}.assertion: invalid derived policy")
    seen = set()
    for index, rule in enumerate(package["rules"], 1):
        try:
            if not isinstance(rule["id"], str) or not rule["id"] or rule["id"] in seen:
                raise ValueError("id must be unique")
            if rule["label"] not in findings[rule["finding"]]["labels"]:
                raise ValueError("label outside schema")
            if rule["label"] == "NOT_MENTIONED":
                raise ValueError("absence must use the finding policy")
            names = rule["sections"]
            if not isinstance(names, list) or not names or not set(names) <= set(SECTIONS):
                raise ValueError("invalid sections")
            if type(rule.get("priority", 0)) is not int:
                raise ValueError("priority must be an integer")
            if not isinstance(rule.get("exceptions", []), list):
                raise ValueError("exceptions must be a list")
            for pattern in [rule["pattern"], *rule.get("exceptions", [])]:
                if not isinstance(pattern, str) or not pattern:
                    raise ValueError("pattern must be a nonempty string")
                re.compile(pattern, re.IGNORECASE)
            seen.add(rule["id"])
        except (KeyError, TypeError, ValueError, re.error) as exc:
            raise ValueError(f"rules row {index}: {exc}") from exc
    return package


def compose(base, *overlays):
    """Later layers can replace finding definitions and append uniquely identified rules."""
    combined = json.loads(canonical(base))
    for layer in overlays:
        combined.update({key: value for key, value in layer.items() if key not in ("findings", "rules")})
        combined["findings"].update(layer.get("findings", {}))
        combined["rules"].extend(layer.get("rules", []))
    return validate_package(combined)


def result(label=None, reason="NO_RELIABLE_RULE", source="RULE", evidence=(), rule_ids=(), review=False):
    return dict(label=label, decision_status=("RESOLVED" if label else
                "NEEDS_REVIEW" if review else "UNRESOLVED"), reason_code=reason,
                source=source, evidence=list(evidence), rule_ids=list(rule_ids),
                review_status="PENDING" if label is None else "NOT_REQUIRED")


def classify_rules(report, package):
    ranges = list(sections(report))
    matches = {key: [] for key in package["findings"]}
    for rule in package["rules"]:
        for section, start, end in ranges:
            if section not in rule["sections"]:
                continue
            for sentence in re.finditer(r"[^.!?\n]+(?:[.!?]+|$)?", report[start:end]):
                span = sentence[0]
                if any(re.search(p, span, re.IGNORECASE) for p in rule.get("exceptions", [])):
                    continue
                for hit in re.finditer(rule["pattern"], span, re.IGNORECASE):
                    if hit.start() == hit.end():
                        continue
                    offset = start + sentence.start()
                    evidence = dict(start=offset + hit.start(), end=offset + hit.end(),
                                    section=section, source=rule["id"])
                    matches[rule["finding"]].append((rule.get("priority", 0), rule["label"], evidence))
    decisions = {}
    for finding, config in package["findings"].items():
        hits = matches[finding]
        if not hits:
            # Absence policies are applied only when their explicit mention pattern also misses.
            mention = config.get("mention_pattern")
            if config.get("absence") == "not_mentioned" and mention and not re.search(mention, report, re.I):
                decisions[finding] = result("NOT_MENTIONED", "PACKAGE_ABSENCE_POLICY")
            else:
                decisions[finding] = result()
            continue
        priority = max(hit[0] for hit in hits)
        winning = [hit for hit in hits if hit[0] == priority]
        labels = {hit[1] for hit in winning}
        evidence = [hit[2] for hit in winning]
        ids = sorted({span["source"] for span in evidence})
        decisions[finding] = (result(labels.pop(), "RULE_MATCH", evidence=evidence, rule_ids=ids)
                              if len(labels) == 1 else result(reason="RULE_CONFLICT",
                              evidence=evidence, rule_ids=ids, review=True))
    return decisions


def derive(policy, decisions):
    labels = [decisions[finding]["label"] for finding in policy["inputs"]]
    if "POSITIVE" in labels and policy.get("positive_precedence", False):
        label = "POSITIVE" if policy["assertion"] == "any_positive" else "NEGATIVE"
    elif any(label in (None, "UNCERTAIN") for label in labels):
        return result(reason="UPSTREAM_NOT_RESOLVED", source="DERIVED")
    elif policy["assertion"] == "any_positive":
        label = "POSITIVE" if "POSITIVE" in labels else "NEGATIVE"
    else:
        label = "NEGATIVE" if "POSITIVE" in labels else "POSITIVE"
    return result(label, "VERSIONED_DERIVATION", source="DERIVED")
