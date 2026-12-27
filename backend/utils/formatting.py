"""String cleaners and standardizers for cross-platform prop matching."""


def normalize_odds_string(raw: str) -> str:
    """Normalize unicode minus signs and strip leading plus signs."""
    return raw.replace("\u2212", "-").replace("+", "")
