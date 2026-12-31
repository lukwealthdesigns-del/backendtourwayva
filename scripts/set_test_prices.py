"""
Create the naira test plans here AND their matching recurring plans in your Paystack account.

    python scripts/set_test_prices.py                      # shows what it would do, changes nothing
    PAYSTACK_SECRET_KEY=sk_test_... python scripts/set_test_prices.py --apply
    ... --apply --retire premium                           # also stop selling the old plan(s)

Safe to run again: existing plans are kept. Existing subscribers are never moved or re-priced.
Use a test key first. NGN must be in PAYSTACK_SUPPORTED_CURRENCIES.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings  # noqa: E402
from app.core.constants import BillingInterval, FeatureFlag  # noqa: E402

ALL = [f.value for f in FeatureFlag]
PLUS = [f for f in ALL if f != FeatureFlag.PREMIUM_AI.value]
FREE = ["DISCOVER", "PLANNER", "WEATHER", "MOMENTS", "COLLABORATION"]

# slug, name, naira, interval, features
PLANS = [
    ("plus-monthly", "Plus (monthly)", 2_500, BillingInterval.MONTHLY, PLUS),
    ("plus-yearly", "Plus (yearly)", 25_000, BillingInterval.YEARLY, PLUS),
    ("pro-monthly", "Pro (monthly)", 7_500, BillingInterval.MONTHLY, ALL),
    ("pro-yearly", "Pro (yearly)", 75_000, BillingInterval.YEARLY, ALL),
]
PAYSTACK_INTERVAL = {BillingInterval.MONTHLY: "monthly", BillingInterval.YEARLY: "annually"}


async def paystack_plan(client: httpx.AsyncClient, name: str, naira: int, interval: BillingInterval) -> str:
    """The code of a matching Paystack plan, creating it if there is none."""
    wanted = {"name": f"TourWayva {name}", "amount": naira * 100, "interval": PAYSTACK_INTERVAL[interval], "currency": "NGN"}
    page = 1
    while True:
        response = await client.get("/plan", params={"perPage": 100, "page": page})
        response.raise_for_status()
        rows = response.json().get("data", [])
        for row in rows:
            if all(row.get(k) == v for k, v in wanted.items()) and not row.get("is_deleted"):
                return row["plan_code"]
        if len(rows) < 100:
            break
        page += 1
    response = await client.post("/plan", json=wanted)
    response.raise_for_status()
    return response.json()["data"]["plan_code"]


async def main(apply: bool, retire: list[str]) -> None:
    for slug, name, naira, interval, _ in PLANS:
        print(f"{slug:14} NGN {naira:>7,} / {interval.value}")
    print(f"Free plan features: {', '.join(FREE)}")
    if retire:
        print(f"Will stop selling: {', '.join(retire)}")
    if not apply:
        print("\nNothing changed. Add --apply to do it.")
        return
    if not settings.PAYSTACK_SECRET_KEY:
        sys.exit("Set PAYSTACK_SECRET_KEY first.")

    from app.db.models.monetization import Plan
    from app.db.session import AsyncSessionLocal, engine
    from app.repositories.monetization_repository import MonetizationRepository

    async with httpx.AsyncClient(base_url=settings.PAYSTACK_BASE_URL.rstrip("/"), timeout=30,
                                 headers={"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"}) as client:
        async with AsyncSessionLocal() as db:
            repo = MonetizationRepository(db)
            for slug, name, naira, interval, features in PLANS:
                plan = await repo.get_plan_by_slug(slug)
                if plan is not None and (plan.price_amount != naira or plan.price_currency != "NGN"):
                    print(f"! {slug} already exists with another price; left alone")
                    continue
                code = await paystack_plan(client, name, naira, interval)
                if plan is None:
                    await repo.create_plan(Plan(name=name, slug=slug, price_amount=naira, price_currency="NGN",
                                                billing_interval=interval, included_feature_flags=features,
                                                paystack_plan_code=code, is_active=True))
                else:
                    plan.paystack_plan_code, plan.is_active = code, True
                await db.commit()      # one at a time, so a failure part way keeps what worked
                print(f"ok {slug} -> {code}")
            free = await repo.get_plan_by_slug("free")
            if free is not None:
                free.included_feature_flags = sorted(set(free.included_feature_flags) | set(FREE))
            for slug in retire:
                old = await repo.get_plan_by_slug(slug)
                if old is not None and slug != "free":
                    old.is_active = False
                    print(f"retired {slug}")
            await db.commit()
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--retire", nargs="*", default=[])
    args = parser.parse_args()
    asyncio.run(main(args.apply, args.retire))
