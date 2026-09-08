"""Cart total calculator (contains an off-by-one bug for the repair loop)."""


def total(prices):
    s = 0
    for p in prices:
        s += p
    return s + 1
