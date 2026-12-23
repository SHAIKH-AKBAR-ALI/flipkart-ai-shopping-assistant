import re


def route_intent(message: str) -> str:
    query = message.casefold()
    if re.search(
        r"\b(?:place (?:an? |my )?order|order (?:this|the|a) (?:\w+ )*phone|"
        r"(?:buy|purchase|book) (?:this|it)(?=[.!?]|$)|"
        r"(?:order|booking) status|(?:track|cancel|confirm) (?:\w+ )*(?:order|booking))\b",
        query,
    ) or re.match(r"^(?:(?:please|i want to) )?(?:buy|purchase|book)\b", query) or re.search(
        r"\b(?:order karo|book karo|kharidna hai)\b", query,
    ):
        return "booking"
    if re.search(r"\b(?:compare|comparison|versus|vs|specs|specifications|difference)\b", query):
        return "technical"
    return "sales"
