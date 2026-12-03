"""Streamlit interface for the local-first Agentic AI Nutrition & Food Ordering app."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from io import BytesIO
import os
from pathlib import Path
from typing import Any, TypeVar
from uuid import uuid4
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from PIL import Image, UnidentifiedImageError
import streamlit as st

from backend.agents.food_vision import FORMATS, prepare_image
from backend.config import Settings
from backend.graph.memory import Memory
from backend.graph.ordering_workflow import Approval, OrderRequest
from backend.graph.state import CookingAnswer, FoodConfirmation, MealSelection, Request
from backend.models.fallback import ModelUnavailable
from backend.models.model_registry import KEYS
from backend.schemas.commerce import Cart, MenuItem, Order, Product, RestaurantOption, Selection
from backend.schemas.food import FoodEstimate, Portion, Preparation
from backend.schemas.meal import MealPlan
from backend.schemas.nutrition import Nutrients, NutritionReport
from backend.schemas.recipe import Recipe
from backend.schemas.user import Activity, Preferences, Profile, Targets
from backend.service import Interaction, NutritionService, Principal
from backend.tools.mcp_client import ToolUnavailable
from backend.tools.restaurant_tools import maps_link, menus_for

T = TypeVar("T")

MAX_IMAGE_BYTES = 8_000_000
GOALS: tuple[str, ...] = ("muscle_gain", "fat_loss", "maintenance", "healthy_eating")
ACTIVITIES: tuple[str, ...] = ("auto (from steps)", "sedentary", "light", "moderate", "high")
PREPARATIONS: tuple[Preparation, ...] = ("raw", "cooked", "unknown")
DIET_OPTIONS: tuple[str, ...] = ("vegetarian", "vegan")
ALLERGY_OPTIONS: tuple[str, ...] = ("milk", "peanut", "egg", "soy")
DEMO_DB = Path(".nutrition/streamlit-demo.db")
SECTIONS = ("Profile & goals", "Food log", "Meal planner", "Checkout", "Supervisor")


def format_paise(paise: int | None) -> str:
    """Format integer paise as Indian Rupees."""
    return "Unavailable" if paise is None else f"₹{paise / 100:,.2f}"


def parse_csv_list(raw: str) -> list[str]:
    """Split a comma-separated string into unique, stripped non-empty items."""
    seen: list[str] = []
    for part in raw.split(","):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen


def parse_pantry_text(raw: str) -> dict[str, float]:
    """Parse newline-separated `ingredient: grams` entries into a pantry dict."""
    pantry: dict[str, float] = {}
    for line_no, raw_line in enumerate(raw.splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        sep = ":" if ":" in line else "=" if "=" in line else None
        if sep is None:
            raise ValueError(f"Line {line_no}: use 'ingredient: grams' format (e.g. 'cooked rice: 100')")
        name, value = line.split(sep, 1)
        item_name = name.strip()
        if not item_name:
            raise ValueError(f"Line {line_no}: ingredient name cannot be empty")
        try:
            grams = float(value.strip())
        except ValueError as error:
            raise ValueError(f"Line {line_no}: '{value.strip()}' is not a valid gram amount") from error
        if grams < 0 or grams > 100_000:
            raise ValueError(f"Line {line_no}: grams must be between 0 and 100000")
        pantry[item_name] = grams
    return pantry


def pantry_to_text(pantry: dict[str, float]) -> str:
    """Serialize a pantry dictionary back into editable lines."""
    return "\n".join(f"{name}: {grams:g}" for name, grams in pantry.items())


def validate_uploaded_image(data: bytes) -> tuple[bytes, str]:
    """Validate uploaded image size/format and return (bytes, mime_type)."""
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Upload an image up to 8 MB.")
    mime_by_format = {fmt: mime for mime, fmt in FORMATS.items()}
    try:
        with Image.open(BytesIO(data)) as image:
            fmt = (image.format or "").upper()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError("Could not read this file as a valid JPEG, PNG, or WebP image.") from error
    mime = mime_by_format.get(fmt)
    if mime is None:
        raise ValueError("Unsupported format. Please upload a JPEG, PNG, or WebP image.")
    prepare_image(data, mime)
    return data, mime


def make_sample_image() -> tuple[bytes, str]:
    """Generate a lightweight built-in PNG image for offline/mock testing."""
    buffer = BytesIO()
    Image.new("RGB", (320, 240), "#f3e9ce").save(buffer, format="PNG")
    return buffer.getvalue(), "image/png"


def build_settings(mock_mode: bool, db_path: str) -> Settings:
    return Settings(mock_mode=mock_mode, database=Path(db_path.strip()) if db_path.strip() else DEMO_DB)


def run_service(settings: Settings, action: Callable[[NutritionService], Awaitable[T]]) -> T:
    """Execute an async NutritionService operation cleanly per Streamlit rerun."""

    async def _runner() -> T:
        async with NutritionService.open(settings) as service:
            return await action(service)

    return asyncio.run(_runner())


def fetch_dashboard_snapshot(settings: Settings, principal: Principal, day: date) -> dict[str, Any]:
    """Load saved profile, daily nutrition progress, and food log history."""

    async def _load(service: NutritionService) -> dict[str, Any]:
        profile = service.memory.profile(principal.user_id)
        history = service.memory.nutrition_history(principal.user_id, day.isoformat())
        progress = await service.run_agent(
            principal,
            f"progress-{day.isoformat()}",
            Request(day=day, intent="progress"),
        )
        return {
            "profile": profile,
            "history": history,
            "progress": progress.result,
        }

    return run_service(settings, _load)


def _init_session_state() -> None:
    defaults: dict[str, Any] = {
        "demo_user": f"streamlit-{uuid4().hex}",
        "section": SECTIONS[0],
        "food_thread_id": None,
        "food_interrupt_id": None,
        "food_prompt": None,
        "food_image_bytes": None,
        "food_image_mime": None,
        "food_image_label": None,
        "last_nutrition_report": None,
        "meal_thread_id": None,
        "meal_interrupt_id": None,
        "meal_prompt": None,
        "meal_result": None,
        "meal_error": None,
        "preview_recipe": None,
        "preview_groceries": None,
        "preview_menus": None,
        "preview_maps_link": None,
        "catalog_groceries": [],
        "catalog_restaurants": [],
        "order_thread_id": None,
        "order_request": None,
        "order_interrupt_id": None,
        "order_prompt": None,
        "confirmed_order": None,
        "order_cancelled": False,
        "order_reapproval": False,
        "chat_messages": [],
        "chat_thread_id": None,
        "chat_interrupt_id": None,
        "chat_prompt": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _provider_status() -> list[tuple[str, bool]]:
    load_dotenv()
    enabled = {name.strip() for name in os.getenv("FREE_TIER_PROVIDERS", "").split(",") if name.strip()}
    statuses: list[tuple[str, bool]] = []
    for provider, env_key in KEYS.items():
        has_key = bool(os.getenv(env_key, "").strip())
        statuses.append((provider, has_key and provider in enabled))
    return statuses


def _render_cart_table(cart: Cart, title: str) -> None:
    st.subheader(title)
    rows = [
        {
            "Item": line.name.title(),
            "SKU": line.sku,
            "Qty": line.quantity,
            "Unit Price": format_paise(line.unit_price_paise),
            "Line Total": format_paise(line.unit_price_paise * line.quantity),
        }
        for line in cart.lines
    ]
    st.dataframe(rows, width="stretch", hide_index=True)
    st.metric("Cart Total (Simulated)", format_paise(cart.total_paise))


def _render_nutrition_report(report: NutritionReport) -> None:
    total = report.known_total
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Calories", f"{total.kcal:.0f} kcal")
    c2.metric("Protein", f"{total.protein:.1f} g")
    c3.metric("Carbs", f"{total.carbs:.1f} g")
    c4.metric("Fat", f"{total.fat:.1f} g")
    c5.metric("Fibre", f"{total.fibre:.1f} g")

    rows = []
    for line in report.lines:
        rows.append({
            "Food": line.portion.name.title(),
            "Grams": f"{line.portion.grams:g}",
            "Prep": line.portion.preparation,
            "Calories": f"{line.nutrients.kcal:.0f}" if line.nutrients else "Unresolved",
            "Protein (g)": f"{line.nutrients.protein:.1f}" if line.nutrients else "—",
            "Source": line.match.source if line.match else "Unresolved",
        })
    st.dataframe(rows, width="stretch", hide_index=True)
    if not report.complete:
        st.warning("Some food items could not be matched in the database. Totals reflect matched items only.")


def _render_sidebar() -> tuple[Settings, Principal, date]:
    st.sidebar.header("Demo session")
    live_vision = st.sidebar.toggle("Use live AI", value=False,
                                    help="Uses your configured free-tier providers. Catalogs remain simulated.")
    if live_vision:
        if not any(ready for _, ready in _provider_status()):
            st.sidebar.warning("No free-tier provider is enabled.")
    st.sidebar.caption("Real ordering is disabled.")
    if st.sidebar.button("Start fresh demo", width="stretch"):
        st.session_state.clear()
        st.rerun()

    settings = build_settings(mock_mode=not live_vision, db_path=os.getenv("NUTRITION_DB", str(DEMO_DB)))
    principal = Principal(user_id=st.session_state.demo_user, scopes={"simulate_order"})
    return settings, principal, datetime.now(ZoneInfo("Asia/Kolkata")).date()


def _render_dashboard_tab(settings: Settings, principal: Principal, day: date) -> Profile | None:
    st.header("Daily nutrition")
    try:
        snapshot = fetch_dashboard_snapshot(settings, principal, day)
    except Exception as error:
        st.error(f"Could not load dashboard: {error}")
        return None

    saved_profile: Profile | None = snapshot["profile"]
    progress: dict[str, Any] = snapshot["progress"]
    history: list[NutritionReport] = snapshot["history"]
    consumed = Nutrients.model_validate(progress.get("consumed", Nutrients(kcal=0, protein=0, carbs=0, fat=0, fibre=0)))

    if "targets" in progress:
        targets = Targets.model_validate(progress["targets"])
        st.caption(
            f"Estimated BMR: **{targets.bmr:,.0f} kcal** · TDEE: **{targets.tdee:,.0f} kcal** · "
            f"Activity: **{targets.activity.title()}** · Logs today: **{progress.get('logs', 0)}**"
        )
        cols = st.columns(5)
        metrics = [
            ("Calories", targets.daily.kcal, consumed.kcal, targets.remaining.kcal, "kcal"),
            ("Protein", targets.daily.protein, consumed.protein, targets.remaining.protein, "g"),
            ("Carbs", targets.daily.carbs, consumed.carbs, targets.remaining.carbs, "g"),
            ("Fat", targets.daily.fat, consumed.fat, targets.remaining.fat, "g"),
            ("Fibre", targets.daily.fibre, consumed.fibre, targets.remaining.fibre, "g"),
        ]
        for col, (label, target_val, used_val, rem_val, unit) in zip(cols, metrics, strict=True):
            col.metric(label, f"{used_val:.0f} / {target_val:.0f} {unit}", f"{rem_val:.0f} {unit} left")
            ratio = min(1.0, used_val / target_val) if target_val > 0 else 0.0
            col.progress(ratio)
        if not targets.intake_complete:
            st.warning("Some logged items were unresolved; remaining targets are approximate.")
    elif "guidance" in progress:
        st.warning(progress["guidance"])
    else:
        st.info("Save your profile below to calculate personalized daily BMR, TDEE, and macro targets.")

    with st.expander(f"Logged Meals for {day.isoformat()} ({len(history)})", expanded=bool(history)):
        if not history:
            st.caption("No meals logged for this date yet.")
        for idx, report in enumerate(history, 1):
            st.markdown(f"**Log #{idx}**")
            _render_nutrition_report(report)

    st.divider()
    st.subheader("Profile and fitness goal")
    if saved_profile is None:
        st.caption("The form is prefilled with fictional demo details.")

    default_profile = saved_profile or Profile(
        age=28,
        equation_sex="male",
        weight_kg=75.0,
        height_cm=175.0,
        goal="muscle_gain",
        steps=10000,
        preferences=Preferences(
            diet=["vegetarian"],
            allergies=[],
            favourites=["lentils"],
            pantry={"cooked rice": 100.0},
            budget_paise=23000,
            location="Bengaluru",
        ),
    )
    pref = default_profile.preferences

    with st.form("profile_form"):
        c1, c2, c3, c4 = st.columns(4)
        age = c1.number_input("Age", min_value=1, max_value=120, value=int(default_profile.age))
        sex = c2.selectbox("BMR Sex", options=["male", "female"], index=0 if default_profile.equation_sex == "male" else 1)
        weight_kg = c3.number_input("Weight (kg)", min_value=10.0, max_value=400.0, value=float(default_profile.weight_kg), step=0.5)
        height_cm = c4.number_input("Height (cm)", min_value=60.0, max_value=260.0, value=float(default_profile.height_cm), step=1.0)

        c5, c6, c7, c8 = st.columns(4)
        goal = c5.selectbox("Fitness Goal", options=list(GOALS), index=GOALS.index(default_profile.goal),
                            format_func=lambda value: value.replace("_", " ").title())
        activity_idx = 0 if default_profile.activity is None else ACTIVITIES.index(default_profile.activity)
        activity_choice = c6.selectbox("Activity Level", options=list(ACTIVITIES), index=activity_idx)
        steps = c7.number_input("Daily Steps", min_value=0, max_value=100_000, value=int(default_profile.steps or 0), step=500)
        specialized = c8.checkbox("Specialized Medical Nutrition", value=bool(default_profile.specialized_nutrition))

        c9, c10, c11 = st.columns(3)
        known_diets = [d for d in pref.diet if d in DIET_OPTIONS]
        extra_diets = [d for d in pref.diet if d not in DIET_OPTIONS]
        diet_selected = c9.multiselect("Diet", options=list(DIET_OPTIONS), default=known_diets)
        diet_extra_raw = c9.text_input("Other diet tags (comma-separated)", value=", ".join(extra_diets))

        known_allergies = [a for a in pref.allergies if a in ALLERGY_OPTIONS]
        extra_allergies = [a for a in pref.allergies if a not in ALLERGY_OPTIONS]
        allergy_selected = c10.multiselect("Allergies", options=list(ALLERGY_OPTIONS), default=known_allergies)
        allergy_extra_raw = c10.text_input("Other allergies (comma-separated)", value=", ".join(extra_allergies))

        location = c11.text_input("City / Location", value=pref.location or "Bengaluru")
        budget_rupees = c11.number_input(
            "Max Budget per Cart (₹)",
            min_value=0.0,
            max_value=100_000.0,
            value=float((23000 if pref.budget_paise is None else pref.budget_paise) / 100),
            step=10.0,
        )

        favourites_raw = st.text_input("Favourite Ingredients (comma-separated)", value=", ".join(pref.favourites))
        pantry_raw = st.text_area(
            "Available Pantry Ingredients (`name: grams` per line)",
            value=pantry_to_text(pref.pantry),
            height=100,
        )

        submitted = st.form_submit_button("Save Profile & Calculate Targets", type="primary")

    if submitted:
        try:
            all_diets = list(dict.fromkeys(diet_selected + parse_csv_list(diet_extra_raw)))
            all_allergies = list(dict.fromkeys(allergy_selected + parse_csv_list(allergy_extra_raw)))
            pantry = parse_pantry_text(pantry_raw)
            activity_val: Activity | None = None if activity_choice == "auto (from steps)" else activity_choice  # type: ignore[assignment]
            new_prefs = Preferences(
                diet=all_diets,
                allergies=all_allergies,
                favourites=parse_csv_list(favourites_raw),
                pantry=pantry,
                budget_paise=int(round(budget_rupees * 100)),
                location=location.strip() or "Bengaluru",
            )
            new_profile = Profile(
                age=int(age),
                equation_sex=sex,  # type: ignore[arg-type]
                weight_kg=float(weight_kg),
                height_cm=float(height_cm),
                goal=goal,  # type: ignore[arg-type]
                activity=activity_val,
                steps=int(steps),
                specialized_nutrition=specialized,
                preferences=new_prefs,
            )
            res = run_service(
                settings,
                lambda svc: svc.run_agent(
                    principal,
                    f"goals-{uuid4().hex[:8]}",
                    Request(day=day, intent="goals", profile=new_profile),
                ),
            )
            if res.status == "error":
                st.error(res.error or "Failed to update profile.")
            else:
                st.success("Profile saved and daily targets updated!")
                st.rerun()
        except Exception as error:
            st.error(f"Invalid profile input: {error}")

    return saved_profile


def _render_food_tab(settings: Settings, principal: Principal, day: date) -> None:
    st.header("Food image and nutrition log")
    st.caption(
        "Offline vision returns a sample rice estimate. Review the portion before it is logged."
        if settings.mock_mode else "Upload a food photo and review the estimated portion before logging."
    )

    col_up, col_sample = st.columns([3, 1])
    uploaded = col_up.file_uploader("Upload food photo (JPEG, PNG, WebP up to 8 MB)", type=["jpg", "jpeg", "png", "webp"])
    if settings.mock_mode and col_sample.button("Use Sample Test Image", width="stretch"):
        st.session_state.food_prompt = None
        st.session_state.food_interrupt_id = None
        data, mime = make_sample_image()
        st.session_state.food_image_bytes = data
        st.session_state.food_image_mime = mime
        st.session_state.food_image_label = "Built-in sample PNG"

    if uploaded is not None:
        try:
            data, mime = validate_uploaded_image(uploaded.getvalue())
            if data != st.session_state.food_image_bytes:
                st.session_state.food_prompt = None
                st.session_state.food_interrupt_id = None
                st.session_state.last_nutrition_report = None
            st.session_state.food_image_bytes = data
            st.session_state.food_image_mime = mime
            st.session_state.food_image_label = "Uploaded food photo"
        except ValueError as error:
            st.error(str(error))

    if st.session_state.food_image_bytes:
        img_col, act_col = st.columns([1, 2])
        img_col.image(st.session_state.food_image_bytes, caption=st.session_state.food_image_label, width=260)
        with act_col:
            st.write(f"Format: `{st.session_state.food_image_mime}` · {len(st.session_state.food_image_bytes):,} bytes")
            if st.button("Analyze Food Image", type="primary"):
                try:
                    thread_id = f"food-{uuid4().hex[:8]}"

                    async def _analyze(service: NutritionService) -> Interaction:
                        estimate = await service.analyze_food(
                            st.session_state.food_image_bytes,
                            st.session_state.food_image_mime,
                        )
                        return await service.run_agent(
                            principal,
                            thread_id,
                            Request(day=day, intent="food_log", estimate=estimate),
                        )

                    with st.spinner("Analyzing food and preparing the review…"):
                        interaction = run_service(settings, _analyze)
                    if interaction.status == "waiting" and interaction.prompt:
                        st.session_state.food_thread_id = thread_id
                        st.session_state.food_interrupt_id = interaction.interrupt_id
                        st.session_state.food_prompt = interaction.prompt
                        st.session_state.last_nutrition_report = None
                    elif interaction.status == "error":
                        st.error(interaction.error or "Food analysis failed.")
                except (ValueError, ModelUnavailable) as error:
                    st.error(f"Could not analyze image: {error}")

    if st.session_state.food_prompt and st.session_state.food_interrupt_id:
        st.divider()
        st.subheader("Confirm or Correct Recognized Foods (Human-in-the-Loop)")
        estimate = FoodEstimate.model_validate(st.session_state.food_prompt["estimate"])
        st.info(estimate.uncertainty)

        editable_rows = [
            {
                "name": item.name,
                "grams": float(item.grams),
                "preparation": item.preparation,
                "cooking_method": item.cooking_method,
                "confidence": round(item.confidence, 2),
            }
            for item in estimate.items
        ]
        edited_rows = st.data_editor(
            editable_rows,
            num_rows="dynamic",
            width="stretch",
            column_config={
                "name": st.column_config.TextColumn("Food Name", required=True),
                "grams": st.column_config.NumberColumn("Grams", min_value=1.0, max_value=5000.0, step=10.0, required=True),
                "preparation": st.column_config.SelectboxColumn("Preparation", options=list(PREPARATIONS), required=True),
                "cooking_method": st.column_config.TextColumn("Cooking Method", disabled=True),
                "confidence": st.column_config.NumberColumn("Confidence", disabled=True),
            },
            key=f"food-edit-{st.session_state.food_thread_id}",
        )

        c_ok, c_skip = st.columns(2)
        if c_ok.button("Confirm & Log Food", type="primary", width="stretch"):
            try:
                portions = [
                    Portion(
                        name=str(row["name"]).strip(),
                        grams=float(row["grams"]),
                        preparation=str(row.get("preparation") or "unknown"),  # type: ignore[arg-type]
                    )
                    for row in edited_rows
                    if str(row.get("name", "")).strip()
                ]
                if not portions:
                    st.error("Provide at least one food item to log.")
                else:
                    res = run_service(
                        settings,
                        lambda svc: svc.resume_agent(
                            principal,
                            st.session_state.food_thread_id,
                            st.session_state.food_interrupt_id,
                            FoodConfirmation(confirmed=True, corrections=portions),
                        ),
                    )
                    if res.status == "error":
                        st.error(res.error or "Failed to log food.")
                    else:
                        st.session_state.last_nutrition_report = res.result.get("nutrition")
                        st.session_state.food_interrupt_id = None
                        st.session_state.food_prompt = None
                        st.success("Meal logged to your daily history!")
            except Exception as error:
                st.error(f"Validation error: {error}")

        if c_skip.button("Skip / Cancel Log", width="stretch"):
            run_service(
                settings,
                lambda svc: svc.resume_agent(
                    principal,
                    st.session_state.food_thread_id,
                    st.session_state.food_interrupt_id,
                    FoodConfirmation(confirmed=False),
                ),
            )
            st.session_state.food_interrupt_id = None
            st.session_state.food_prompt = None
            st.info("Food log cancelled.")

    if st.session_state.last_nutrition_report:
        st.subheader("Logged Nutrition Breakdown")
        _render_nutrition_report(NutritionReport.model_validate(st.session_state.last_nutrition_report))

    st.divider()
    st.subheader("Quick Manual Portion Logger")
    with st.form("manual_food_form"):
        mc1, mc2, mc3 = st.columns([2, 1, 1])
        m_name = mc1.text_input("Food name", placeholder="e.g. lentils, rice, paneer, chicken breast")
        m_grams = mc2.number_input("Grams", min_value=1.0, max_value=5000.0, value=150.0, step=10.0)
        m_prep = mc3.selectbox("Preparation", options=list(PREPARATIONS), index=1)
        log_manual = st.form_submit_button("Log Manual Portion")

    if log_manual:
        try:
            portion = Portion(name=m_name.strip(), grams=float(m_grams), preparation=m_prep)
            res = run_service(
                settings,
                lambda svc: svc.run_agent(
                    principal,
                    f"manual-food-{uuid4().hex[:8]}",
                    Request(day=day, intent="food_log", portions=[portion]),
                ),
            )
            if res.status == "error":
                st.error(res.error or "Could not log portion.")
            else:
                st.success(f"Logged {portion.grams:g} g {portion.name}!")
                _render_nutrition_report(NutritionReport.model_validate(res.result["nutrition"]))
        except Exception as error:
            st.error(f"Invalid food input: {error}")


def _render_meal_planner_tab(
    settings: Settings,
    principal: Principal,
    day: date,
    saved_profile: Profile | None,
) -> None:
    st.header("Personalized meal planner")
    preferences = saved_profile.preferences if saved_profile else Preferences()

    include_groceries = st.checkbox("Auto-build Instamart grocery cart for missing recipe ingredients", value=True)
    if st.button("Recommend Next Meal", type="primary"):
        st.session_state.meal_error = None
        thread_id = f"meals-{uuid4().hex[:8]}"
        res = run_service(
            settings,
            lambda svc: svc.run_agent(
                principal,
                thread_id,
                Request(day=day, intent="meals", groceries=include_groceries),
            ),
        )
        st.session_state.meal_thread_id = thread_id
        st.session_state.meal_interrupt_id = res.interrupt_id
        st.session_state.meal_prompt = res.prompt
        st.session_state.meal_result = None
        st.session_state.preview_recipe = None
        st.session_state.preview_groceries = None
        st.session_state.preview_menus = None
        st.session_state.preview_maps_link = None
        _apply_meal_transition(res)

    prompt = st.session_state.meal_prompt
    interrupt_id = st.session_state.meal_interrupt_id
    thread_id = st.session_state.meal_thread_id

    if prompt and interrupt_id and thread_id:
        kind = prompt.get("kind")
        if kind == "can_cook":
            st.subheader(prompt.get("question", "Can you cook this meal?"))
            b1, b2 = st.columns(2)
            if b1.button("🍳 Yes, I can cook", type="primary", width="stretch"):
                res = run_service(
                    settings,
                    lambda svc: svc.resume_agent(principal, thread_id, interrupt_id, CookingAnswer(can_cook=True)),
                )
                _apply_meal_transition(res)
                st.rerun()
            if b2.button("🛵 No, find nearby restaurants", width="stretch"):
                async def _order_branch(service: NutritionService) -> tuple[Interaction, list[MenuItem]]:
                    interaction = await service.resume_agent(
                        principal, thread_id, interrupt_id, CookingAnswer(can_cook=False)
                    )
                    try:
                        menus = await menus_for(service.tools, preferences.location)
                    except (ValueError, ToolUnavailable):
                        menus = []
                    return interaction, menus

                with st.spinner("Searching mock Swiggy Food menus and ranking meals…"):
                    res, menus = run_service(settings, _order_branch)
                st.session_state.preview_menus = [m.model_dump() for m in menus]
                st.session_state.preview_maps_link = maps_link(preferences.location)
                _apply_meal_transition(res)
                st.rerun()

        elif kind == "meal_selection":
            recs = prompt.get("recommendations", {})
            choices: list[str] = prompt.get("choices", [])

            if "meal_plan" in recs:
                plan = MealPlan.model_validate(recs["meal_plan"])
                st.subheader("Ranked Home-Cooked Recipe Options")
                rows = [
                    {
                        "Rank": idx,
                        "Recipe": opt.draft.name,
                        "Calories": f"{opt.per_serving.kcal:.0f} kcal",
                        "Protein": f"{opt.per_serving.protein:.1f} g",
                        "Time": f"{opt.draft.minutes} min",
                        "Missing Items": len(opt.missing),
                        "Est. Cost": format_paise(opt.estimated_cost_paise),
                    }
                    for idx, opt in enumerate(plan.options, 1)
                ]
                st.dataframe(rows, width="stretch", hide_index=True)

                selected_name = st.selectbox("Choose a recipe", options=choices)
                c_prev, c_pick, c_skip = st.columns(3)

                if c_prev.button("Preview Recipe & Missing Groceries", width="stretch"):
                    draft = next(opt.draft for opt in plan.options if opt.draft.name == selected_name)

                    async def _preview_cook(service: NutritionService) -> tuple[Recipe, dict[str, list[Product]]]:
                        recipe = await service.generate_recipe(preferences, draft=draft)
                        offers: dict[str, list[Product]] = {}
                        for item in recipe.missing:
                            q = item.name if item.preparation == "unknown" else f"{item.preparation} {item.name}"
                            offers[item.name] = await service.search_groceries(q)
                        return recipe, offers

                    try:
                        with st.spinner("Reading local Instamart products…"):
                            recipe, offers = run_service(settings, _preview_cook)
                        st.session_state.preview_recipe = recipe.model_dump()
                        st.session_state.preview_groceries = {
                            name: [product.model_dump() for product in products] for name, products in offers.items()
                        }
                    except (ValueError, ToolUnavailable):
                        st.error("Recipe or grocery preview could not be loaded. Try again.")

                if c_pick.button("Confirm Recipe Selection", type="primary", width="stretch"):
                    res = run_service(
                        settings,
                        lambda svc: svc.resume_agent(
                            principal, thread_id, interrupt_id, MealSelection(selection=selected_name)
                        ),
                    )
                    _apply_meal_transition(res)
                    st.rerun()

                if c_skip.button("Skip Selection", width="stretch"):
                    res = run_service(
                        settings,
                        lambda svc: svc.resume_agent(
                            principal, thread_id, interrupt_id, MealSelection(selection=None)
                        ),
                    )
                    _apply_meal_transition(res)
                    st.rerun()

                if (st.session_state.preview_recipe and
                        st.session_state.preview_recipe["draft"]["name"] == selected_name):
                    _render_recipe_preview(
                        Recipe.model_validate(st.session_state.preview_recipe),
                        st.session_state.preview_groceries or {},
                    )

            elif "restaurants" in recs:
                st.subheader(f"Ranked mock restaurant meals · {preferences.location}")
                st.caption(f"Budget {format_paise(preferences.budget_paise)} · eligible meals ranked by nutrition fit")
                if st.session_state.preview_maps_link:
                    st.markdown(f"[Open {preferences.location} restaurants on Google Maps]({st.session_state.preview_maps_link})")
                if st.session_state.preview_menus:
                    with st.expander("Retrieved menus · mock Swiggy Food MCP", expanded=True):
                        menu_rows = [
                            {
                                "Restaurant": m["restaurant"],
                                "Meal": m["name"],
                                "SKU": m["sku"],
                                "Price": format_paise(m["price_paise"]),
                            }
                            for m in st.session_state.preview_menus
                        ]
                        st.dataframe(menu_rows, width="stretch", hide_index=True)

                options = [RestaurantOption.model_validate(item) for item in recs["restaurants"]]
                label_by_sku = {
                    opt.item.sku: f"{opt.item.name} — {opt.item.restaurant} ({format_paise(opt.item.price_paise)})"
                    for opt in options
                }
                rows = [
                    {
                        "Rank": idx,
                        "SKU": opt.item.sku,
                        "Meal": opt.item.name,
                        "Restaurant": opt.item.restaurant,
                        "Calories": f"{opt.nutrition.kcal:.0f} kcal",
                        "Protein": f"{opt.nutrition.protein:.1f} g",
                        "Price": format_paise(opt.item.price_paise),
                    }
                    for idx, opt in enumerate(options, 1)
                ]
                st.dataframe(rows, width="stretch", hide_index=True)

                selected_sku = st.selectbox(
                    "Choose a restaurant meal",
                    options=choices,
                    format_func=lambda sku: label_by_sku.get(sku, sku),
                )
                c_pick, c_skip = st.columns(2)
                if c_pick.button("Select Meal & Prepare Cart", type="primary", width="stretch"):
                    res = run_service(
                        settings,
                        lambda svc: svc.resume_agent(
                            principal, thread_id, interrupt_id, MealSelection(selection=selected_sku)
                        ),
                    )
                    _apply_meal_transition(res)
                    st.rerun()
                if c_skip.button("Skip Selection", width="stretch"):
                    res = run_service(
                        settings,
                        lambda svc: svc.resume_agent(
                            principal, thread_id, interrupt_id, MealSelection(selection=None)
                        ),
                    )
                    _apply_meal_transition(res)
                    st.rerun()

    if st.session_state.meal_error:
        st.error(st.session_state.meal_error)

    if st.session_state.meal_result:
        result = st.session_state.meal_result
        if "selected_meal" in result:
            st.success("Meal selected.")
        elif not result.get("restaurants") and not result.get("meal_plan", {}).get("options"):
            st.info("No meals meet the current nutrition, diet and budget constraints.")
        if "cart" in result:
            cart = Cart.model_validate(result["cart"])
            _render_cart_table(cart, "Prepared Simulated Cart")
            st.button("Continue to simulated checkout", type="primary", on_click=_open_checkout,
                      args=(cart, preferences.budget_paise))


def _apply_meal_transition(interaction: Interaction) -> None:
    st.session_state.meal_error = None
    if interaction.status == "waiting":
        st.session_state.meal_interrupt_id = interaction.interrupt_id
        st.session_state.meal_prompt = interaction.prompt
    else:
        st.session_state.meal_interrupt_id = None
        st.session_state.meal_prompt = None
        if interaction.status == "error":
            st.session_state.meal_error = interaction.error or "Meal workflow error."
        st.session_state.meal_result = interaction.result


def _render_recipe_preview(recipe: Recipe, offers: dict[str, list[dict[str, Any]]]) -> None:
    st.markdown(f"#### {recipe.draft.name} ({recipe.draft.servings} serving · {recipe.draft.minutes} min)")
    ing_rows = [
        {"Ingredient": item.name.title(), "Prep": item.preparation, "Grams": f"{item.grams:g}"}
        for item in recipe.draft.ingredients
    ]
    st.dataframe(ing_rows, width="stretch", hide_index=True)
    for idx, step in enumerate(recipe.draft.instructions, 1):
        st.markdown(f"{idx}. {step}")
    if recipe.missing:
        st.warning(
            "Missing from pantry: " + ", ".join(f"{item.name} ({item.grams:g} g)" for item in recipe.missing)
        )
        offer_rows = []
        for needed, products in offers.items():
            for p in products:
                offer_rows.append({
                    "Needed": needed.title(),
                    "Product": p["name"].title(),
                    "SKU": p["sku"],
                    "Package": f"{p['package_grams']:g} g",
                    "Price": format_paise(p["price_paise"]),
                    "Available": "In stock" if p["available"] else "Sold out",
                })
        if offer_rows:
            st.caption("Mock Instamart products and prices · local FastMCP")
            st.dataframe(offer_rows, width="stretch", hide_index=True)
    else:
        st.success("All ingredients are already available in your pantry!")


def _open_checkout(cart: Cart, budget_paise: int | None) -> None:
    _queue_order(OrderRequest(
        channel=cart.channel,
        selections=[Selection(sku=line.sku, quantity=line.quantity) for line in cart.lines],
        idempotency_key=f"demo-{uuid4().hex[:10]}",
        budget_paise=budget_paise,
    ))
    st.session_state.section = "Checkout"


def _queue_order(request: OrderRequest) -> None:
    st.session_state.order_thread_id = f"order-{uuid4().hex[:8]}"
    st.session_state.order_request = request.model_dump()
    st.session_state.order_interrupt_id = None
    st.session_state.order_prompt = None
    st.session_state.confirmed_order = None
    st.session_state.order_cancelled = False
    st.session_state.order_reapproval = False


def _render_checkout_tab(
    settings: Settings,
    principal: Principal,
    saved_profile: Profile | None,
) -> None:
    st.header("Simulated checkout")
    st.caption("Authorized Swiggy Food and Instamart catalogs would connect here through the existing CommerceTools interface.")
    preferences = saved_profile.preferences if saved_profile else Preferences()

    with st.expander("Search Mock Instamart & Swiggy Catalogs Directly", expanded=False):
        c_g, c_r = st.columns(2)
        with c_g:
            g_query = st.text_input("Grocery search query", value="lentils")
            if st.button("Search Groceries (Instamart MCP)"):
                try:
                    products = run_service(settings, lambda svc: svc.search_groceries(g_query))
                    st.session_state.catalog_groceries = [p.model_dump() for p in products]
                    if not products:
                        st.info("No matching grocery products found.")
                except (ToolUnavailable, ValueError) as error:
                    st.error(f"Grocery search failed: {error}")

            if st.session_state.catalog_groceries:
                products = [Product.model_validate(item) for item in st.session_state.catalog_groceries]
                rows = [
                    {
                        "SKU": p.sku,
                        "Product": p.name.title(),
                        "Package": f"{p.package_grams:g} g",
                        "Price": format_paise(p.price_paise),
                        "Stock": "Yes" if p.available else "No",
                    }
                    for p in products
                ]
                st.dataframe(rows, width="stretch", hide_index=True)
                available_skus = [p.sku for p in products if p.available]
                if available_skus:
                    picked_g_sku = st.selectbox("Grocery SKU", options=available_skus, key="cat_g_sku")
                    if st.button("Load Grocery into Checkout", key="load_g_checkout"):
                        _queue_order(OrderRequest(
                            channel="grocery",
                            selections=[Selection(sku=picked_g_sku, quantity=1)],
                            idempotency_key=f"demo-{uuid4().hex[:10]}",
                            budget_paise=preferences.budget_paise,
                        ))
                        st.rerun()

        with c_r:
            st.write(f"City: **{preferences.location}** · Budget: **{format_paise(preferences.budget_paise)}**")
            if st.button("Search Restaurants (Swiggy Food MCP)"):
                try:
                    options = run_service(settings, lambda svc: svc.search_restaurants(preferences))
                    st.session_state.catalog_restaurants = [o.model_dump() for o in options]
                    if not options:
                        st.info("No restaurant meals match your current diet, allergies, location, and budget.")
                except (ToolUnavailable, ValueError) as error:
                    st.error(f"Restaurant search failed: {error}")

            if st.session_state.catalog_restaurants:
                options = [RestaurantOption.model_validate(item) for item in st.session_state.catalog_restaurants]
                rows = [
                    {
                        "SKU": o.item.sku,
                        "Meal": o.item.name,
                        "Restaurant": o.item.restaurant,
                        "Calories": f"{o.nutrition.kcal:.0f} kcal",
                        "Protein": f"{o.nutrition.protein:.1f} g",
                        "Price": format_paise(o.item.price_paise),
                    }
                    for o in options
                ]
                st.dataframe(rows, width="stretch", hide_index=True)
                available_r_skus = [o.item.sku for o in options if o.item.available]
                if available_r_skus:
                    picked_r_sku = st.selectbox("Restaurant SKU", options=available_r_skus, key="cat_r_sku")
                    if st.button("Load Restaurant Meal into Checkout", key="load_r_checkout"):
                        _queue_order(OrderRequest(
                            channel="restaurant",
                            selections=[Selection(sku=picked_r_sku, quantity=1)],
                            idempotency_key=f"demo-{uuid4().hex[:10]}",
                            budget_paise=preferences.budget_paise,
                        ))
                        st.rerun()

    st.divider()
    st.subheader("Order Approval Workflow (Human-in-the-Loop)")
    if not st.session_state.order_request:
        st.info("No active cart yet. Prepare a cart in **Meal Planner** or load a product from the catalog explorer above.")
        return

    order_req = OrderRequest.model_validate(st.session_state.order_request)
    st.write(
        f"Channel: **{order_req.channel.title()}** · "
        f"Budget Cap: **{format_paise(order_req.budget_paise)}**"
    )

    if (st.session_state.order_interrupt_id is None and st.session_state.confirmed_order is None
            and not st.session_state.order_cancelled):
        if st.button("Preview & Validate Order Cart", type="primary"):
            try:
                res = run_service(
                    settings,
                    lambda svc: svc.preview_order(principal, st.session_state.order_thread_id, order_req),
                )
                if res.status == "waiting" and res.prompt:
                    st.session_state.order_interrupt_id = res.interrupt_id
                    st.session_state.order_prompt = res.prompt
                    st.rerun()
                elif res.status == "error":
                    st.error(res.error or "Order preview failed.")
                elif "order" in res.result:
                    st.session_state.confirmed_order = res.result["order"]
                    st.rerun()
            except (PermissionError, ValueError, ToolUnavailable) as error:
                st.error(f"Cannot preview order: {error}")

    if st.session_state.order_prompt and st.session_state.order_interrupt_id:
        cart = Cart.model_validate(st.session_state.order_prompt["cart"])
        fp = st.session_state.order_prompt["fingerprint"]
        _render_cart_table(cart, "Awaiting Explicit User Approval")
        if st.session_state.order_reapproval:
            st.warning("The cart changed. Review the updated quote before approving again.")

        b1, b2 = st.columns(2)
        if b1.button("✅ Approve & Place Simulated Order", type="primary", width="stretch"):
            try:
                res = run_service(
                    settings,
                    lambda svc: svc.confirm_order(
                        principal,
                        st.session_state.order_thread_id,
                        st.session_state.order_interrupt_id,
                        Approval(approved=True, fingerprint=fp),
                    ),
                )
                if res.status == "waiting":
                    st.session_state.order_reapproval = True
                    st.session_state.order_interrupt_id = res.interrupt_id
                    st.session_state.order_prompt = res.prompt
                    st.rerun()
                elif res.status == "error":
                    st.session_state.order_interrupt_id = None
                    st.session_state.order_prompt = None
                    st.error(res.error or "Order confirmation failed.")
                else:
                    st.session_state.order_interrupt_id = None
                    st.session_state.order_prompt = None
                    st.session_state.confirmed_order = res.result.get("order")
                    st.rerun()
            except (PermissionError, ValueError, ToolUnavailable) as error:
                st.error(f"Order confirmation failed: {error}")

        if b2.button("❌ Decline Order", width="stretch"):
            res = run_service(
                settings,
                lambda svc: svc.confirm_order(
                    principal,
                    st.session_state.order_thread_id,
                    st.session_state.order_interrupt_id,
                    Approval(approved=False, fingerprint=fp),
                ),
            )
            st.session_state.order_interrupt_id = None
            st.session_state.order_prompt = None
            st.session_state.order_cancelled = bool(res.result.get("cancelled", True))
            st.rerun()

    if st.session_state.order_cancelled:
        st.warning("Simulated order was declined. No order was placed.")

    if st.session_state.confirmed_order:
        order = Order.model_validate(st.session_state.confirmed_order)
        st.success(f"Simulated Order Confirmed! ID: `{order.id}` · Status: **{order.status.upper()}**")
        _render_cart_table(order.cart, "Confirmed Simulated Order Receipt")


def _render_chat_tab(settings: Settings, principal: Principal, day: date) -> None:
    st.header("💬 Supervisor Chat")
    st.caption(
        "In Mock Mode, use commands `show progress`, `recommend meals`, `log food`, or `update goals`. "
        "In Live AI Mode, type natural-language requests."
    )

    q_cols = st.columns(3)
    quick_cmd: str | None = None
    if q_cols[0].button("show progress", width="stretch"):
        quick_cmd = "show progress"
    if q_cols[1].button("recommend meals", width="stretch"):
        quick_cmd = "recommend meals"
    if q_cols[2].button("Clear chat", width="stretch"):
        st.session_state.chat_messages = []
        st.session_state.chat_interrupt_id = None
        st.session_state.chat_prompt = None
        st.rerun()

    for msg in st.session_state.chat_messages:
        with st.chat_message(msg["role"]):
            st.write(msg["content"])
            if "payload" in msg:
                st.json(msg["payload"], expanded=False)

    if st.session_state.chat_prompt and st.session_state.chat_interrupt_id:
        prompt = st.session_state.chat_prompt
        kind = prompt.get("kind")
        st.info(f"Workflow paused for `{kind}`")
        if kind == "can_cook":
            c1, c2 = st.columns(2)
            if c1.button("Chat: Yes, I can cook", width="stretch"):
                _resume_chat(settings, principal, CookingAnswer(can_cook=True))
                st.rerun()
            if c2.button("Chat: Order from restaurant", width="stretch"):
                _resume_chat(settings, principal, CookingAnswer(can_cook=False))
                st.rerun()
        elif kind == "meal_selection":
            choices = prompt.get("choices", [])
            pick = st.selectbox("Select offered meal", options=choices, key="chat_meal_pick")
            c1, c2 = st.columns(2)
            if c1.button("Confirm Chat Selection", type="primary"):
                _resume_chat(settings, principal, MealSelection(selection=pick))
                st.rerun()
            if c2.button("Cancel Chat Selection"):
                _resume_chat(settings, principal, MealSelection(selection=None))
                st.rerun()

    user_input = st.chat_input("Ask the nutrition supervisor...") or quick_cmd
    if user_input:
        st.session_state.chat_messages.append({"role": "user", "content": user_input})
        thread_id = f"chat-{uuid4().hex[:8]}"
        st.session_state.chat_thread_id = thread_id
        try:
            res = run_service(
                settings,
                lambda svc: svc.run_agent(
                    principal,
                    thread_id,
                    Request(day=day, message=user_input, groceries=True),
                ),
            )
            _record_chat_interaction(res)
        except Exception as error:
            st.session_state.chat_messages.append({"role": "assistant", "content": f"Error: {error}"})
        st.rerun()


def _resume_chat(settings: Settings, principal: Principal, answer: CookingAnswer | MealSelection) -> None:
    res = run_service(
        settings,
        lambda svc: svc.resume_agent(
            principal,
            st.session_state.chat_thread_id,
            st.session_state.chat_interrupt_id,
            answer,
        ),
    )
    _record_chat_interaction(res)


def _record_chat_interaction(res: Interaction) -> None:
    if res.status == "waiting":
        st.session_state.chat_interrupt_id = res.interrupt_id
        st.session_state.chat_prompt = res.prompt
        st.session_state.chat_messages.append({
            "role": "assistant",
            "content": f"Waiting for input (`{res.prompt.get('kind') if res.prompt else 'input'}`).",
            "payload": res.prompt,
        })
    elif res.status == "error":
        st.session_state.chat_interrupt_id = None
        st.session_state.chat_prompt = None
        st.session_state.chat_messages.append({"role": "assistant", "content": f"Error: {res.error}"})
    else:
        st.session_state.chat_interrupt_id = None
        st.session_state.chat_prompt = None
        st.session_state.chat_messages.append({
            "role": "assistant",
            "content": "Completed request:",
            "payload": res.result,
        })


def main() -> None:
    """Entrypoint for the Streamlit application."""
    st.set_page_config(
        page_title="Agentic AI Nutrition & Food Ordering",
        page_icon="🥗",
        layout="wide",
    )
    _init_session_state()

    st.title("Nutrition Agent")
    st.caption("Swiggy Builders Club demo · synthetic nutrition, local MCP catalogs and simulated transactions")
    settings, principal, day = _render_sidebar()

    section = st.radio("Demo workflow", SECTIONS, key="section", horizontal=True,
                       label_visibility="collapsed")
    if section == "Profile & goals":
        _render_dashboard_tab(settings, principal, day)
    elif section == "Food log":
        _render_food_tab(settings, principal, day)
    elif section in {"Meal planner", "Checkout"}:
        saved_profile = Memory(settings.database).profile(principal.user_id)
        if section == "Meal planner":
            _render_meal_planner_tab(settings, principal, day, saved_profile)
        else:
            _render_checkout_tab(settings, principal, saved_profile)
    elif section == "Supervisor":
        _render_chat_tab(settings, principal, day)


if __name__ == "__main__":
    main()
