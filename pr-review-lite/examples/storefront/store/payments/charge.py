MINIMUM_CENTS = 500


def charge_status(total_cents: int) -> str:
    """Classify a local demo order. No payment provider is connected."""
    if total_cents < MINIMUM_CENTS:
        return "below_minimum"
    return "accepted"
