"""결제 모듈."""
import pricing


def checkout(items, discount_rate=0.0):
    amount = pricing.total(items, discount_rate)
    return {"amount": amount, "count": len(items)}
