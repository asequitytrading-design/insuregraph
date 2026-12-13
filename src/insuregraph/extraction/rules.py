"""Extractor B: rules and a term list (Milestone 11, the transparent baseline).

Deterministic and explainable, so it is the floor the LLM extractor (step 3) has to beat.

**Concepts** come only from the closed vocabulary. Each concept's terms are its name split into
words (``proposed:PreExistingCondition`` → "pre existing condition") plus the hand-written
synonyms below, which were written from the concept names alone, never from the gold links.
Matching is on normalised text (lower case, hyphens and punctuation as spaces), on whole
words, with an optional plural ("activity" / "activities").

**Relations**, for a concept named in the clause **title** (what the clause is about):
1. ``EXCLUDES`` in an exclusions section ("What we do not cover") or with exclusion wording
   ("we do not pay", "not covered");
2. ``DEFINES`` in a definitions section or when the clause says "means" / "is defined as";
3. ``MENTIONS`` otherwise.
A concept found only in the **body** is ``MENTIONS``.

**Products**: a single-product document applies to its product (catalog). In a shared document,
the products the clause names (full name, then a product-family word such as "critical
illness"); if it names none, every product of the document.

Rules never guess outside the vocabulary, so they produce no review items.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from insuregraph.extraction.clauses import ClauseRecord
from insuregraph.extraction.model import ConceptLink, Extraction, ProductLink

# Written from the concept names only (learner-approved, 2026-12-12).
SYNONYMS: dict[str, tuple[str, ...]] = {
    "Beneficiary": ("beneficiaries",),
    "Insured": ("insured person", "the insured", "life insured"),
    "Policyholder": ("policy holder",),
    "DisabilityDefinition": ("definition of disability", "disability definitions"),
    "proposed:BenefitSchedule": ("schedule of benefits", "benefit table"),
    "proposed:Bonus": ("bonuses",),
    "proposed:ClaimStatus": ("claim statuses", "status of a claim"),
    "proposed:CongenitalCondition": ("congenital",),
    "proposed:CoveredCondition": ("covered conditions", "conditions covered"),
    "proposed:EarlyStageCancer": ("early stage cancers", "carcinoma in situ"),
    "proposed:EntryAge": ("age at entry", "entry ages"),
    "proposed:HazardousActivity": ("hazardous activities",),
    "proposed:LumpSumBenefit": ("lump sum",),
    "proposed:MentalHealthCondition": ("mental health", "mental illness"),
    "proposed:PartialDisability": ("partially disabled",),
    "proposed:PreExistingCondition": ("pre existing",),
    "proposed:ReasonablySuitedOccupation": ("reasonably suited",),
    "proposed:RecurringDisability": ("recurrence of disability", "recurring"),
    "proposed:RehabilitationBenefit": ("rehabilitation",),
    "proposed:Revival": ("revive", "revived", "reinstate", "reinstatement"),
    "proposed:SelfInjury": ("self inflicted", "intentional self injury"),
    "proposed:SubstanceMisuse": ("misuse of alcohol", "alcohol and drug misuse", "drug misuse"),
    "proposed:SurrenderValue": ("surrender",),
    "proposed:TerminalIllnessBenefit": ("terminal illness", "terminally ill"),
    "proposed:TotalDisability": ("totally disabled",),
    "proposed:WarRisk": ("war", "terrorism"),
}
# Product-family words, used in shared documents only when no full product name appears.
PRODUCT_FAMILIES: dict[str, str] = {
    "critical illness": "critical illness",
    "disability": "disability",
    "death": "life",
    "life cover": "life",
}

EXCLUSIONS_SECTION = re.compile(r"\b(do not cover|exclusions?)\b")
EXCLUSION_WORDING = re.compile(
    r"\b(we do not pay|we do not cover|not covered|is excluded|are excluded)\b"
)
DEFINITIONS_SECTION = re.compile(r"\bdefinitions?\b")
DEFINITION_WORDING = re.compile(r"\b(means|is defined as)\b")


def normalise(text: str) -> str:
    """Lower case; hyphens, apostrophes and punctuation become spaces; single spaces."""
    text = text.lower().replace("’", "'")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _split_name(concept: str) -> str:
    name = concept.removeprefix("proposed:")
    return normalise(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name))


def concept_terms(vocabulary: Iterable[str]) -> dict[str, tuple[str, ...]]:
    return {c: tuple(dict.fromkeys((_split_name(c), *map(normalise, SYNONYMS.get(c, ())))))
            for c in sorted(vocabulary)}  # fmt: skip


def _pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])" + re.escape(term) + r"(?:s|es)?(?![a-z0-9])")


def find_terms(text: str, terms: Mapping[str, tuple[str, ...]]) -> set[str]:
    """The concepts whose terms appear in the text."""
    norm = normalise(text)
    return {c for c, ts in terms.items() if any(_pattern(t).search(norm) for t in ts)}


def _relation(record: ClauseRecord) -> str:
    section, body = normalise(record.section_title), record.body.lower()
    if EXCLUSIONS_SECTION.search(section) or EXCLUSION_WORDING.search(body):
        return "EXCLUDES"
    if DEFINITIONS_SECTION.search(section) or DEFINITION_WORDING.search(body):
        return "DEFINES"
    return "MENTIONS"


def _products(record: ClauseRecord, names: Mapping[str, str]) -> set[str]:
    if len(record.products) == 1:
        return set(record.products)
    text = normalise(f"{record.title} {record.body}")
    named = {
        p for p in record.products if p in names and _pattern(normalise(names[p])).search(text)
    }
    if named:
        return named
    families = {fam for word, fam in PRODUCT_FAMILIES.items() if _pattern(word).search(text)}
    by_family = {
        p for p in record.products if any(f in normalise(names.get(p, "")) for f in families)
    }
    return by_family or set(record.products)


def extract_rules(
    records: Iterable[ClauseRecord], vocabulary: Iterable[str], product_names: Mapping[str, str]
) -> Extraction:
    terms = concept_terms(vocabulary)
    result = Extraction()
    for record in records:
        titled = find_terms(record.title, terms)
        relation = _relation(record)
        for concept in titled:
            result.concepts.add(ConceptLink(record.key, concept, relation))
        for concept in find_terms(record.body, terms) - titled:
            result.concepts.add(ConceptLink(record.key, concept, "MENTIONS"))
        result.products |= {ProductLink(record.key, p) for p in _products(record, product_names)}
    return result
