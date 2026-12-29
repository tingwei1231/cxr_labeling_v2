"""Local exam-scope triage only. Never used to predict a finding."""
import re
import unicodedata


def clean(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def projection(view):
    value = clean(view)
    if re.search(r"\bmix(?:ed)?\b", value):
        return "MIX"
    match = re.fullmatch(r"(?:chest )?([ap])[- ]?([ap])(?: view)?", value)
    if match and match[1] != match[2]:
        return "".join(match.groups()).upper()
    return "UNKNOWN"


SITES = {
    "shoulder": r"shoulders?|肩關節",
    "clavicle": r"clavicl(?:e[s]?|ular)|鎖骨",
    "scapula": r"scapul(?:a|ae|ar)|肩胛骨",
    "upper_limb": r"humer(?:us|al)|elbows?|wrists?|forearms?|hands?|肱骨",
    "spine": r"(?:[ctl][- ]?)?spine|vertebrae|脊椎|頸椎|胸椎|腰椎",
    "ribs": r"ribs?|sternum|肋骨|胸骨",
    "abdomen": r"abdomen|abdominal|kub|pelvis|腹部|骨盆",
    "other": r"neck|skull|hips?|femur|knees?|ankles?|foot|頭顱",
}
SITE_RE = {site: re.compile(r"(?<![a-z])(?:" + pattern + r")(?![a-z])")
           for site, pattern in SITES.items()}
TECHNIQUE = re.compile(r"\b(?:views?|projections?|films?|x[- ]?ray|radiographs?|"
                       r"a[- ]?p|p[- ]?a|lat(?:eral)?|oblique|axial|y-view)\b|正位|側位")
CHEST = re.compile(r"\b(?:chest|cxr|thorax)\b|胸部")
BOUNDARY = re.compile(r"\b(?:findings?|impression|history|comparison|indication|diagnosis)\s*:"
                      r"|\b(?:fractures?|lung[s]?|opacity|heart|normal|degenerative|previous|prior|"
                      r"pain|no|not|old|postoperative|hardware|intact|lesion|shows?|seen)\b"
                      r"|骨折|病史|所見")


def assess(view, report):
    kind = projection(view)
    # Restrict the heuristic to short exam/projection headings, not narrative findings.
    prefix = unicodedata.normalize("NFKC", report[:320]).casefold()
    prefix = BOUNDARY.split(prefix, 1)[0]
    lines = [line.strip() for line in prefix.splitlines() if line.strip()][:3]
    sites = set()
    chest = False
    for line in lines:
        for part in re.split(r"[.;。]", line):
            part = clean(part)[:150]
            chest |= bool(CHEST.search(part))
            if TECHNIQUE.search(part):
                sites.update(site for site, regex in SITE_RE.items() if regex.search(part))
    if sites:
        reason = "MULTI_SITE" if chest else "OTHER_SITE_CUE"
    elif kind == "MIX":
        reason = "MIX_UNRESOLVED"
    elif kind == "UNKNOWN":
        reason = "UNKNOWN_VIEW"
    else:
        reason = "NO_FLAG"
    return dict(projection=kind, reason=reason, sites="|".join(sorted(sites)),
                review=reason != "NO_FLAG")
