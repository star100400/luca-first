"""가격 산정 모듈."""
from calc import add, apply_discount


def total(items, discount_rate=0.0):
    subtotal = 0
    for price in items:
        subtotal = add(subtotal, price)
    return apply_discount(subtotal, discount_rate)
