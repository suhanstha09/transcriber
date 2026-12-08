from collections import defaultdict
from rapidfuzz import fuzz

INCIDENT_RULES = {
    "ROAD_ACCIDENT": {
        "label": "Road Accident / Traffic",
        "dispatch": "Traffic Police (103) / Ambulance (102)",
        "priority": "HIGH",
        "keywords": {
            "दुर्घटना": 4, "एक्सिडेन्ट": 4, "ठोक्कियो": 3, "घाइते": 3,
            "गाडी": 1, "बाइक": 1, "ट्रक": 1, "बस": 1, "जाम": 2,
            "टक्कर": 3, "एक्सीडेंट": 4, "accident": 4
        },
    },
    "ASSAULT_VIOLENCE": {
        "label": "Assault / Fight / Threat",
        "dispatch": "Police QRT (100)",
        "priority": "CRITICAL",
        "keywords": {
            "कुटपिट": 4, "झगडा": 3, "धम्की": 3, "हतियार": 5, "चक्कु": 5,
            "गोली": 5, "रगत": 3, "आक्रमण": 4, "मारपीट": 4, "हमला": 4, "fight": 3
        },
    },
    "THEFT_ROBBERY": {
        "label": "Theft / Robbery / Burglary",
        "dispatch": "Police Patrol (100)",
        "priority": "MEDIUM",
        "keywords": {
            "चोरी": 4, "लुटपाट": 5, "डकैती": 5, "पकेटमार": 3, "हरायो": 2,
            "ताला": 2, "लूट": 4, "theft": 4
        },
    },
    "WOMEN_CHILD_MISSING": {
        "label": "Women / Child / Missing / Kidnapping",
        "dispatch": "Women Cell (1145) / Missing Child (104) / Child Helpline (1098)",
        "priority": "CRITICAL",
        "keywords": {
            "अपहरण": 5, "घरेलु हिंसा": 4, "हराएको": 3, "बच्चा": 2, "बालबालिका": 3,
            "महिला": 2, "बेपत्ता": 4, "गुमशुदा": 4, "kidnap": 5
        },
    },
    "FIRE_DISASTER": {
        "label": "Fire / Landslide / Flood",
        "dispatch": "Fire Brigade (101) / Disaster (1234)",
        "priority": "CRITICAL",
        "keywords": {
            "आगलागी": 5, "आगो": 4, "पहिरो": 5, "बाढी": 5, "भूकम्प": 5,
            "डुब्यो": 4, "दमकल": 4, "आग": 4, "बाढ़": 5, "fire": 4
        },
    },
    "MEDICAL_AMBULANCE": {
        "label": "Medical Emergency",
        "dispatch": "Ambulance (102)",
        "priority": "HIGH",
        "keywords": {
            "एम्बुलेन्स": 4, "बेहोस": 4, "बिरामी": 3, "हस्पिटल": 2,
            "अस्पताल": 2, "बेहोश": 4, "ambulance": 4
        },
    },
    "PUBLIC_NUISANCE_NARCOTICS": {
        "label": "Narcotics / Public Disturbance",
        "dispatch": "Local Beat (100)",
        "priority": "LOW",
        "keywords": {
            "लागुऔषध": 4, "गाँजा": 4, "ब्राउन सुगर": 5, "रक्सी": 2,
            "हल्ला": 2, "मादक पदार्थ": 3, "नशा": 3
        },
    },
}


class CallIncidentTracker:
    def __init__(self):
        self.scores = defaultdict(float)

    def reset(self):
        self.scores.clear()

    def update(self, text: str) -> dict:
        clean = (text or "").lower()
        words = clean.split()
        for code, rule in INCIDENT_RULES.items():
            for kw, weight in rule["keywords"].items():
                if kw in clean:
                    self.scores[code] += weight
                else:
                    for w in words:
                        if len(w) >= 4 and fuzz.ratio(w, kw) >= 84:
                            self.scores[code] += weight * 0.85
                            break

        if not self.scores:
            return {
                "code": "GENERAL_INQUIRY",
                "label": "General Inquiry / Unclassified",
                "dispatch": "Police Control (100)",
                "priority": "NORMAL",
                "confidence": 0.0,
            }

        best_code, best_score = max(self.scores.items(), key=lambda x: x[1])
        total_score = sum(self.scores.values())
        rule = INCIDENT_RULES[best_code]
        return {
            "code": best_code,
            "label": rule["label"],
            "dispatch": rule["dispatch"],
            "priority": rule["priority"],
            "confidence": round(min(best_score / max(total_score, 1.0), 0.99), 2),
        }
