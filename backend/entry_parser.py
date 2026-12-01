import re
from datetime import date, timedelta

NUM = {
    "ek": 1, "one": 1, "do": 2, "two": 2, "rendu": 2, "teen": 3, "three": 3,
    "moodu": 3, "char": 4, "four": 4, "nalugu": 4, "paanch": 5, "panch": 5,
    "five": 5, "aidu": 5, "das": 10, "ten": 10, "padi": 10, "bees": 20,
    "twenty": 20, "pachaas": 50, "fifty": 50, "yabhai": 50,
    "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "दस": 10, "बीस": 20,
    "पचास": 50, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "పది": 10,
    "ఇరవై": 20, "యాభై": 50,
}
MUL = {
    "sau": 100, "hundred": 100, "vandalu": 100, "vanda": 100, "hazaar": 1000,
    "hazar": 1000, "thousand": 1000, "veyyi": 1000, "सौ": 100, "हज़ार": 1000,
    "हजार": 1000, "వందలు": 100, "వంద": 100, "వేలు": 1000, "వెయ్యి": 1000,
}
ALIASES = {
    "రమేష్": "Ramesh", "రమేశ్": "Ramesh", "సురేష్": "Suresh",
    "లక్ష్మి": "Lakshmi", "రాకేష్": "Rakesh", "అనిత": "Anita",
    "रमेश": "Ramesh", "सुरेश": "Suresh", "लक्ष्मी": "Lakshmi",
    "राकेश": "Rakesh", "अनीता": "Anita", "अनिता": "Anita",
}
STOP = set((
    "ne ki ko ka ke se garu ni ku udhaar udhar liya diya diye wapas jama "
    "rupaye rupees rupee rs kal dega repu istaadu ayindi appu credit paid "
    "received payment reminder bhejo aaj kitna baaki hai balance entha how "
    "much owes owe hisaab cleared clear his her their the a an took taken "
    "gave has have of to and for pay repaid returned settled full all whole "
    "bought borrowed on "
    "ने का की को के से उधार लिया दिया दिये दिए रुपये रुपए कल देगा वापस कितना बाकी है सब पूरा "
    "గారు కి ను అప్పు రూపాయలు రూపాయి రేపు ఇస్తాడు ఎంత బాకీ ఉంది ఇచ్చాడు ఇచ్చారు తిరిగి తీసుకున్నాడు"
).split())
REPAID_WORDS = [
    "diye", "diya", "wapas", "jama", "paid", "pay", "return", "received",
    "repaid", "clear", "settle", "gave", "deposit", "payment",
    "दिए", "दिये", "दिया", "वापस", "जमा", "चुका", "भुगतान",
    "ఇచ్చ", "చెల్లి", "తిరిగి", "జమ",
]


def parse_amount(text: str) -> int:
    """Find the rupee amount: digits ('200') or words ('do sau')."""
    t = text.lower()
    m = re.search(r"\d+", t)
    if m:
        return int(m.group())
    current = total = 0
    found = False
    for word in t.split():
        if word in NUM:
            current = NUM[word]
            found = True
        elif word in MUL:
            total += (current or 1) * MUL[word]
            current = 0
            found = True
    return total + current if found else 0


def parse_name(text: str, known_names: list) -> str:
    """Find the customer name: alias, known customer, or first unknown word."""
    for alias, english in ALIASES.items():
        if alias in text:
            return english
    low = text.lower()
    for n in known_names:
        if n.lower() in low:
            return n
    cleaned = re.sub(r"[,.?!]", " ", re.sub(r"\d+", " ", text))
    words = [
        w for w in cleaned.split()
        if w.lower() not in STOP and w.lower() not in NUM and w.lower() not in MUL
    ]
    return words[0][0].upper() + words[0][1:] if words else ""


def parse_entry(text: str, known_names: list, today: date = None) -> dict:
    """Turn a spoken or typed sentence into a structured ledger entry."""
    today = today or date.today()
    t = text.lower().strip()
    entry_type = "repaid" if any(k in t for k in REPAID_WORDS) else "credit"
    due = None
    if entry_type == "credit":
        if re.search(r"\b(kal|tomorrow|repu)\b|कल|రేపు", t):
            due = (today + timedelta(days=1)).isoformat()
        elif re.search(r"parso|day after|परसों", t):
            due = (today + timedelta(days=2)).isoformat()
    return {
        "name": parse_name(text, known_names),
        "amount": parse_amount(t),
        "type": entry_type,
        "due": due,
    }
