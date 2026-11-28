"""The plans Ringent offers, with prices in paise, GST included.

Prices come from cost: about Rs 2.75 a minute (models 2.30 measured, phone line 0.45), 18% GST taken out of the
price, about 2.5% payment fee, and a floor of 30% contribution margin (not a fully loaded gross margin) on every plan and every top-up tier
(api/tests/test_billing_pricing.py checks this). Re-check the cost figures before changing a price. The wallet
always has the cheapest minutes: no plan's included minute costs less than the largest top-up pack, so a plan
buys limits, integrations and a fixed bill. Minutes beyond a plan are taken from the wallet at the normal rate.

Nothing creates these automatically: ``scripts/seed_plans.py`` writes them, and Platform -> Plans can edit them.
"""

from __future__ import annotations

PLANS = [
    {
        "code": "starter",
        "name": "Starter",
        "description": "One phone agent, 350 minutes a month, the CRM for your own team.",
        "price_minor": 199_900,
        "trial_days": 7,
        "sort_order": 10,
        "limits": {
            "included_minutes": 350,
            "agents": 1,
            "team_members": 3,
            "storage_mb": 100,
            "integrations": [],
        },
        "features": [
            "350 call minutes a month",
            "1 phone agent",
            "3 team members",
            "Business CRM",
            "100 MB of documents",
        ],
    },
    {
        "code": "growth",
        "name": "Growth",
        "description": "Three agents, 1,000 minutes a month, Zoho sync.",
        "price_minor": 499_900,
        "trial_days": 0,
        "sort_order": 20,
        "limits": {
            "included_minutes": 1000,
            "agents": 3,
            "team_members": 8,
            "storage_mb": 500,
            "integrations": ["zoho"],
        },
        "features": [
            "1,000 call minutes a month",
            "3 phone agents",
            "8 team members",
            "Business CRM and Zoho sync",
            "500 MB of documents",
        ],
    },
    {
        "code": "business",
        "name": "Business",
        "description": "Ten agents, 3,000 minutes a month, every integration.",
        "price_minor": 1_499_900,
        "trial_days": 0,
        "sort_order": 30,
        "limits": {
            "included_minutes": 3000,
            "agents": 10,
            "team_members": 25,
            "storage_mb": 2048,
        },
        "features": [
            "3,000 call minutes a month",
            "10 phone agents",
            "25 team members",
            "All integrations",
            "2 GB of documents",
        ],
    },
]
