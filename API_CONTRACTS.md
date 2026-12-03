# Python service contracts

Use `async with NutritionService.open(settings) as app` at application lifespan. `Settings()` selects mock mode. `open()` without an explicit settings object loads the current environment. All prices and budgets are integer paise. Dates are chosen by the caller in the user's time zone. Pydantic schemas reject unexpected fields and raise `ValidationError` for invalid input.

| Method | Input | Output | Failures |
| --- | --- | --- | --- |
| `await analyze_food` | Image bytes and MIME string | `FoodEstimate` with estimated grams, cooking method, confidence and uncertainty | `ValueError` for invalid images, `ModelUnavailable` when live routing is exhausted |
| `calculate_nutrition` | Up to 100 `Portion` objects | `NutritionReport` with matched records, known totals and completeness | `ValueError` for invalid inputs. Unmatched foods and unavailable USDA results are unresolved lines |
| `calculate_daily_targets` | `Profile`, optional consumed `Nutrients`, optional `intake_complete` flag | `Targets` with estimated BMR, TDEE, daily and remaining nutrients | `SpecializedGuidanceRequired` when individualized guidance is required |
| `recommend_meals` | `Preferences`, optional `target` per meal and meal-name `history` | `MealPlan` with ranked catalog options | Empty plan when no candidate satisfies the constraints |
| `await generate_recipe` | `Preferences`, optional `RecipeDraft` and optional guidance up to 1,000 characters | Validated `Recipe` with ingredients, servings, nutrition, estimated cost and pantry shortages | `ValueError` for invalid instructions, nutrition, restrictions or cost, `ModelUnavailable` for exhausted live generation |
| `await search_groceries` | Product query string | List of simulated `Product` quotes | `ValidationError` for invalid arguments or results, `ToolUnavailable` if MCP fails |
| `await search_restaurants` | `Preferences` including a city and optional per-meal `target` | List of ranked simulated `RestaurantOption` records | `ValidationError` for invalid results, `ToolUnavailable` if MCP fails |
| `await run_agent` | Trusted `Principal`, thread ID and `Request` | `Interaction` with a result, a pending prompt or a workflow error | `ValueError` when the thread already has unfinished work |
| `await resume_agent` | Same principal and thread ID, current interrupt ID and typed answer | Next pending prompt or final `Interaction` | `ValueError` for a missing or stale interrupt, `ValidationError` for incompatible answer |
| `await preview_order` | Trusted `Principal`, order thread ID, `OrderRequest` | `Interaction` with approval prompt, existing confirmation or error | `PermissionError` without the order scope, `ValueError` for another pending order |
| `await confirm_order` | Same principal and order thread ID, current interrupt ID and `Approval` | Confirmed order, cancellation, refreshed approval prompt or error | `PermissionError` without scope, `ValueError` or `ValidationError` for stale or invalid approval |

Wrap synchronous calculations in a worker if used from async endpoints, especially with USDA lookup enabled. SQLite and filesystem failures propagate to the application boundary.

## Graph requests

| Intent | Request fields | Results and prompts |
| --- | --- | --- |
| `food_log` | `day` and either `portions` or a previously returned `estimate` | Nutrition report. Estimated food first asks for `FoodConfirmation(confirmed, corrections)` |
| `goals` | `day` and `profile` | Saved profile, progress totals and targets or specialized guidance |
| `progress` | `day` | Totals, completeness, log count and available targets |
| `meals` | `day`, optional `preferences`, `can_cook` and `groceries` | A missing cooking answer raises a `CookingAnswer(can_cook)` prompt. The next prompt includes `choices` and `recommendations`, and accepts `MealSelection(selection)`. Use the offered recipe name or restaurant SKU, or `None` to finish without selecting |

Mock natural-language commands are `log food`, `update goals`, `recommend meals` and `show progress`. Other text needs an explicit intent or live classification. A run returns `status="completed"`, `"waiting"` or `"error"`. The transport should send the exact returned interrupt ID and prompt to the authenticated client. A completed restaurant selection includes a simulated cart. A recipe selection can create a simulated grocery cart when requested.

## Ordering calls

Order requests take `channel`, SKU and quantity `selections`, an optional budget and an idempotency key. Use the `simulate_order` principal scope. Send the cart and fingerprint from `prompt` for display. Submit `Approval(approved=True, fingerprint=...)` only after the user approves that specific cart. A fresh waiting response supersedes the previous approval. For a network retry after confirmation, replay `preview_order` with the original request and idempotency key to retrieve the confirmed order. Prices and availability are validated against the simulated catalog.

## Web backend integrations

The React + TypeScript client should call future FastAPI handlers that use these Python service methods. Serialize schema responses with `model_dump(mode="json")`. Supply Google coordinates from a user-authorized location or a chosen map point. Provider credentials belong on the backend.

| Service method | Input | Output |
| --- | --- | --- |
| `await discover_nearby_restaurants(query)` | `NearbyRestaurantQuery(center=Coordinates(latitude, longitude), radius_m=2500, limit=10)` | `RestaurantDiscovery` from Places Nearby Search. Radius is 1–50,000 metres, limit 1–20. |
| `await search_restaurant_places(query)` | `RestaurantTextQuery` with food and/or up to five cuisines, optional city or coordinate bias, and limit 1–20 | `RestaurantDiscovery` from Places Text Search. Location bias is approximate. An explicit city takes precedence. |
| `external_commerce_links(channel)` | `"restaurant"` or `"grocery"` | Typed external storefront links for Swiggy Food and Zomato, or Blinkit and Instamart. Users search or purchase on the provider site. |
| `await lookup_usda_food(portion)` | `Portion` with a food name and preparation | Matched USDA SR Legacy `FoodRecord` with per-100-gram nutrient values and FDC record ID in `source`. `None` means unresolved or ambiguous. `UsdaUnavailable.reason` is `not_configured`, `restricted`, `quota_exhausted` or `unavailable`. |

`RestaurantDiscovery.status` is `ok`, `not_configured`, `restricted`, `quota_exhausted` or `unavailable`. An empty `places` list with `ok` means Google returned no matches. Every response includes a keyless Google Maps search link and external ordering links. Place IDs, names, coordinates, ratings, rating counts, addresses, place types and Maps links come from Google. Omitted optional fields remain null. Food names and cuisines guide discovery and require independent verification of menu offerings. Use the source and attribution fields when displaying the data, and follow [Google’s display and storage policies](https://developers.google.com/maps/documentation/places/web-service/policies).

The existing `search_restaurants` and `search_groceries` methods continue to return simulated menu items and products. Their SKUs are the only identifiers accepted by the simulated order workflow. Use Maps Demo Key credentials in `GOOGLE_MAPS_API_KEY` and the USDA key in `USDA_API_KEY`. The explicit discovery and USDA methods are available even when `MOCK_MODE=true`. Handle upstream statuses without forwarding exceptions, raw provider responses or credential-bearing request URLs to the browser.

### IndiaRestros read-only catalog

The explicit catalog methods use IndiaRestros MCP by default. They can be called independently of the mock commerce methods.

| Service method | Input | Output |
| --- | --- | --- |
| `await search_catalog_restaurants(query)` | `CatalogRestaurantQuery` with a city slug, optional locality, name or cuisine, and optional coordinates | `CatalogResult[list[RecordedRestaurant]]` with source URLs, recorded addresses and coordinates where available. |
| `await search_catalog_dishes(query)` | `CatalogDishQuery` with dish words, city slug, optional locality or coordinates, vegetarian filter, and budget in paise | `CatalogResult[list[RecordedDish]]` with the provider's dish and restaurant IDs, recorded price, vegetarian marker and restaurant source. |
| `await get_catalog_restaurant(restaurant_id)` | IndiaRestros `IRR-` ID or its 10-character code | `CatalogResult[RecordedRestaurant]` with the restaurant record date if provided. |
| `await get_catalog_menu(restaurant_id)` | IndiaRestros restaurant ID | `CatalogResult[RecordedMenu]` with recorded sections, dishes, INR prices in paise, source and menu date when the provider supplies them. |
| `await rank_catalog_meals(request)` | `CatalogMealQuery` with dish search, optional preferences, nutrient ceilings, and optional portions keyed by restaurant and dish IDs | `CatalogMealDiscovery` with IndiaRestros catalog evidence, independent Google Places discovery, ranked meals and eligible options with incomplete nutrition evidence. |

Catalog results include `source="indiarestros"`, `retrieved_at` and external ordering links. The catalog statuses are `ok`, `not_found`, `missing_menu`, `rate_limited` and `unavailable`. An `ok` search can have zero matches. `retrieved_at` dates the lookup. Show `menu_updated_at` for menu freshness and indicate when that date is unknown. Show the IndiaRestros source and upstream attribution where provided. A `recorded_price_paise` is a historical quote from the catalog. Users confirm current prices, menus and delivery availability on the merchant's site. IndiaRestros IDs have no checkout route in the application. [IndiaRestros MCP documentation](https://indiarestros.com/blog/connect-indiarestros-mcp-server)

Ranked meals must meet the recorded budget, supported dietary filters and optional nutrient ceilings. The ranking uses the existing energy and protein fit score with recorded price as a tie-breaker. The typical portion for a plain or steamed rice entry is 150 g of cooked white rice. Other dishes require caller-supplied components and weights, including oils and sauces when known. Display the applicable `nutrition_basis`, assumed portions and USDA references. Only `ranked` entries have complete USDA matches. With declared allergies or unsupported diet tags, `dietary_evidence="insufficient"` and the result has no recommendations. `catalog.data` is raw discovery data, even when entries do not qualify for recommendations.
