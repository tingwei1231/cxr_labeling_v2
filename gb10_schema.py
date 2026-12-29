"""P1.24.20 paired synthetic GB10 response formats."""
import json
from pathlib import Path
from tempfile import mkdtemp

from fixtures import synthetic_package
from gb10_check import fetch
from gb10_clause_id import by_id, PROMPT
from gb10_context import ABS, NEG, POS
from gb10_headers import fixtures, heading_offsets
from gb10_smoke import MODEL

ARMS = ("object", "schema")


def cases():
    for group, text, name, label, phrase in fixtures():
        yield group, text, [name], {name: (label, phrase)}
    for a, b in (("alpha", "beta"), ("beta", "alpha")):
        for first, label in ((f"Observation at 09:15 shows no {a}", NEG),
                             (f"{a.title()} is present", POS)):
            for second, other in ((f"No {b} is seen", NEG), (f"{b.title()} is present", POS),
                                  ("Comparison image available", ABS)):
                text = f"Final assessment: {first}. {second}."
                yield "multi", text, [b, a], {a: (label, first), b: (other, None if other == ABS else second)}


def response_schema(targets):
    labels = synthetic_package(targets[0])["findings"][targets[0]]["labels"]
    fields = dict(finding_id=dict(type="string", enum=targets),
                  label=dict(type="string", enum=labels),
                  clause_id=dict(type=["integer", "null"]))
    item = dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
    findings = dict(type="array", items=item, minItems=len(targets), maxItems=len(targets))
    schema = dict(type="object", properties=dict(findings=findings),
                  required=["findings"], additionalProperties=False)
    return dict(type="json_schema", json_schema=dict(name="findings", strict=True, schema=schema))


CONDITIONAL_ARMS = ("schema", "conditional")


def conditional_schema(targets, text):
    fmt = response_schema(targets)
    array = fmt["json_schema"]["schema"]["properties"]["findings"]
    item = array["items"]
    fields = item["properties"]
    labels = [label for label in fields["label"]["enum"] if label != ABS]
    ids = list(range(1, len(heading_offsets(text)) + 1))

    def branch(allowed, evidence):
        props = dict(fields, label=dict(type="string", enum=allowed), clause_id=evidence)
        return dict(item, properties=props)

    branches = [branch([ABS], dict(type="null"))]
    if ids:
        branches.append(branch(labels, dict(type="integer", enum=ids)))
    array["items"] = dict(anyOf=branches)
    return fmt


def run(conditional=False):
    arms = CONDITIONAL_ARMS if conditional else ARMS
    fetch("127.0.0.1", 8000, "/health")
    if MODEL not in [m["id"] for m in json.loads(fetch("127.0.0.1", 8000, "/v1/models"))["data"]]:
        raise ValueError("MODEL_NAME_MISMATCH")
    generation = dict(temperature=0, max_tokens=256, chat_template_kwargs={"enable_thinking": False})
    root = Path(mkdtemp(prefix="gb10-conditional-" if conditional else "gb10-schema-", dir="work"))
    print(root, flush=True)
    settings = dict(model=MODEL, prompt=PROMPT, generation=generation,
                    schemas=[response_schema(t) for _, _, t, _ in cases()])
    if conditional:
        settings["conditional"] = [conditional_schema(t, text) for _, text, t, _ in cases()]
    (root / "settings.json").write_text(json.dumps(settings, indent=2))
    with (root / "predictions.jsonl").open("x") as out:
        for i, (group, text, targets, _) in enumerate(cases()):
            for arm in (arms if i % 2 == 0 else reversed(arms)):
                if arm == "object":
                    fmt = {"type": "json_object"}
                else:
                    fmt = settings["schemas" if arm == "schema" else "conditional"][i]
                result = by_id(dict(generation=generation), text, targets, heading_offsets, response_format=fmt)
                print(json.dumps(dict(index=i, group=group, arm=arm, **result)), file=out, flush=True)
                if result["attempts"][-1].get("error") == "HTTPError":
                    raise RuntimeError("HTTPError")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--conditional", action="store_true")
    run(parser.parse_args().conditional)
