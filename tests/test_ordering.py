import asyncio

import pytest

from backend.config import Settings
from backend.graph.ordering_workflow import Approval, OrderRequest
from backend.schemas.commerce import Selection
from backend.service import NutritionService, Principal


def test_order_reapproval_and_idempotency(tmp_path, commerce):
    async def run():
        user = Principal(user_id="buyer", scopes={"simulate_order"})
        request = OrderRequest(channel="grocery", selections=[Selection(sku="rice-500", quantity=1)],
                               idempotency_key="unique-cart")
        async with NutritionService.open(Settings(database=tmp_path / "app.db"), tools=commerce) as app:
            with pytest.raises(PermissionError):
                await app.preview_order(Principal(user_id="buyer"), "order", request)
            first = await app.preview_order(user, "order", request)
            assert first.prompt["cart"]["total_paise"] == 4500
            commerce.price_delta = 100
            second = await app.confirm_order(user, "order", first.interrupt_id,
                                             Approval(approved=True, fingerprint=first.prompt["fingerprint"]))
            assert second.status == "waiting"
            assert second.prompt["cart"]["total_paise"] == 4600
            with pytest.raises(ValueError):
                await app.confirm_order(user, "order", first.interrupt_id,
                                        Approval(approved=True, fingerprint=first.prompt["fingerprint"]))
            final = await app.confirm_order(user, "order", second.interrupt_id,
                                             Approval(approved=True, fingerprint=second.prompt["fingerprint"]))
            assert final.result["order"]["status"] == "confirmed"
            assert final.result["order"]["simulated"]
            replay = await app.preview_order(user, "new-thread", request)
            assert replay.result["order"]["id"] == final.result["order"]["id"]
    asyncio.run(run())


def test_unavailable_at_approval(tmp_path, commerce):
    async def run():
        user = Principal(user_id="buyer", scopes={"simulate_order"})
        request = OrderRequest(channel="grocery", selections=[Selection(sku="rice-500", quantity=1)],
                               idempotency_key="unavailable-test")
        async with NutritionService.open(Settings(database=tmp_path / "app.db"), tools=commerce) as app:
            preview = await app.preview_order(user, "order", request)
            commerce.available = False
            result = await app.confirm_order(user, "order", preview.interrupt_id,
                                             Approval(approved=True, fingerprint=preview.prompt["fingerprint"]))
            assert result.status == "error"
            assert app.memory.prior_order(user.user_id, request.idempotency_key) is None
    asyncio.run(run())


def test_order_rejects_saved_allergy(tmp_path, commerce):
    from datetime import date

    from backend.graph.state import Request
    from backend.schemas.user import Preferences, Profile

    async def run():
        user = Principal(user_id="buyer", scopes={"simulate_order"})
        request = OrderRequest(channel="restaurant", selections=[Selection(sku="demo-paneer", quantity=1)],
                               idempotency_key="allergy-test")
        async with NutritionService.open(Settings(database=tmp_path / "app.db"), tools=commerce) as app:
            await app.run_agent(user, "profile", Request(
                day=date(2026, 12, 3), intent="goals",
                profile=Profile(age=40, equation_sex="female", weight_kg=65, height_cm=163,
                                preferences=Preferences(allergies=["milk"])),
            ))
            preview = await app.preview_order(user, "order", request)
            assert preview.status == "error"
            assert "dietary restrictions" in preview.error

    asyncio.run(run())
