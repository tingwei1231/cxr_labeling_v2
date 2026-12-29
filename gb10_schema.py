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


def run():
    fetch("127.0.0.1", 8000, "/health")
    if MODEL not in [m["id"] for m in json.loads(fetch("127.0.0.1", 8000, "/v1/models"))["data"]]:
        raise ValueError("MODEL_NAME_MISMATCH")
    generation = dict(temperature=0, max_tokens=256, chat_template_kwargs={"enable_thinking": False})
    root = Path(mkdtemp(prefix="gb10-schema-", dir="work"))
    print(root, flush=True)
    settings = dict(model=MODEL, prompt=PROMPT, generation=generation,
                    schemas=[response_schema(t) for _, _, t, _ in cases()])
    (root / "settings.json").write_text(json.dumps(settings, indent=2))
    with (root / "predictions.jsonl").open("x") as out:
        for i, (group, text, targets, _) in enumerate(cases()):
            for arm in (ARMS if i % 2 == 0 else reversed(ARMS)):
                fmt = response_schema(targets) if arm == "schema" else {"type": "json_object"}
                result = by_id(dict(generation=generation), text, targets, heading_offsets, response_format=fmt)
                print(json.dumps(dict(index=i, group=group, arm=arm, **result)), file=out, flush=True)
                if result["attempts"][-1].get("error") == "HTTPError":
                    raise RuntimeError("HTTPError")


if __name__ == "__main__":
    run()
