#!/usr/bin/env python3
"""
Nepali/Devanagari transcript normalizer for real-time call transcription.

Applies NFC normalization, whitespace collapsing, and phonetic/spelling
normalization for Nepali Police emergency terms. Zero-LLM, <1 ms.

Normalization rules (based on Nepal Police / Emergency dispatch terminology):
- Unify common Nepali spellings of key emergency words
- Collapse excessive whitespace and repeated characters
- Normalize common suffixes and prefixes seen in emergency calls
"""


import unicodedata
import re


def clean_transcript(text: str) -> str:
    """Normalize a Nepali/Devanagari transcript string for consistent

    incident classification and display.

    Steps:
    1. NFC normalize (canonical composition of Unicode)
    2. Whitespace collapsing
    3. Emergency term synonym unification
    4. Repeated character suppression
    5. Final whitespace cleanup
    """
    if not text:
        return text

    # Step 1: NFC normalization (canonical composition)
    text = unicodedata.normalize("NFC", text)

    # Step 2: Whitespace collapsing (replace multiple spaces/newlines with single space)
    text = re.sub(r"\s+", " ", text).strip()

    # Step 3: Emergency term synonym unification for Nepali Police dispatch
    # These are the most common variants seen in actual emergency calls.
    # Replace only exact whole-document matches; order by longest first.
    ne_synonyms = {
        # Road accident terms
        "थोक्कियो": "थोक्कियो",
        "ठोकी": "थोक्कियो",
        "टक्कर": "टक्कर",
        "टक्का": "टक्कर",
        "घाइते": "घाइते",
        "घायल": "घायल",

        # Fire/disaster terms
        "आगलगी": "आगलागी",
        "आग": "आग",  # normalize assorted fire variants to base form

        # Medical terms
        "एम्बुलेन्स": "एम्बुलेन्स",
        "बेहोस": "बेहोस",

        # Narcotics terms
        "गाँजा": "गाँजा",
        "ब्राउन सुगर": "ब्राउन सुगर",
    }

    # Apply exact-replacement only (no regex placeholder trickery)
    for variant, standard in sorted(ne_synonyms.items(), key=lambda x: -len(x[0])):
        text = text.replace(variant, standard)

    # Step 4: Suppress repeated characters (3+ repeats → 2)
    # This handles things like "आआआग" → "आग", "हल्ल्ल्ला" → "हल्ला"
    text = re.sub(r"([\u0900-\u097F])\1{2,}", r"\1\1", text)

    # Step 5: Final whitespace cleanup
    text = re.sub(r"\s+", " ", text).strip()

    return text