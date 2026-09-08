"""Tiny keyword intent classifier (stdlib-only, runnable)."""

INTENTS = {
    "billing": {"invoice", "bill", "charge", "refund", "payment"},
    "support": {"help", "broken", "error", "bug", "issue"},
    "greeting": {"hello", "hi", "hey", "morning"},
}


def classify_intent(text: str) -> str:
    words = {w.strip(".,!?").lower() for w in text.split()}
    best, best_score = "unknown", 0
    for intent, keywords in INTENTS.items():
        score = len(words & keywords)
        if score > best_score:
            best, best_score = intent, score
    return best


def confidence(text: str) -> float:
    words = [w.strip(".,!?").lower() for w in text.split() if w.strip(".,!?")]
    if not words:
        return 0.0
    intent = classify_intent(text)
    if intent == "unknown":
        return 0.0
    hits = sum(1 for w in words if w in INTENTS[intent])
    return round(hits / len(words), 2)
