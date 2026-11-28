"""Return the shipping fee in cents for a non-negative subtotal."""


def shipping_fee(subtotal_cents):
    if subtotal_cents > 5000:
        return 0
    return 599
