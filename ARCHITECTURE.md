# Architecture

## Request flow

```mermaid
flowchart TD
  API[NutritionService] --> S[Supervisor]
  S --> F[Confirm food and calculate nutrition]
  S --> G[Save profile and calculate targets]
  S --> P[Read nutrition history]
  S --> C{Can the user cook?}
  C -->|Yes| R[Validate and rank recipes]
  C -->|No| M[Discover and rank menus]
  R --> H[Confirm meal selection]
  M --> H
  H --> T[Prepare simulated cart]
  API --> O[Preview simulated order]
  O --> A[Interrupt for approval]
  A --> V[Revalidate current offer]
  V -->|Changed| A
  V -->|Matches approval| W[Atomic simulated confirmation]
```

Known intents and Boolean answers route deterministically. The meal planner scores a small local catalog against a per-meal share of the daily target, remaining daily nutrition, diet, allergies, favourites, preparation, cost and recent selections. When the local plan is empty and live inference is enabled, up to two model proposals can be validated and ranked. Plans contain alternatives for one meal. Grocery search and menu retrieval use an allowlist and validated MCP argument and result schemas. Independent reads have bounded concurrency. The FastMCP servers run over stdio and have no order or billing tools. The `CommerceTools` protocol is the replacement seam for authorized catalogs.

Nutrition comes from per-100-gram values scaled by edible weight. Unknown or ambiguous portions remain explicitly unresolved. `known_total` is a subtotal when `complete=false`. The bundled SQLite database is generated from a synthetic food fixture and should be replaced with validated composition data before consumer-facing use. Recipe costs use the fixture rates and actual package carts carry independently quoted costs. Pantry keys include preparation, such as `cooked rice`. Grocery planning compares total package cost per product, with lower overage as the tie-breaker.

The targets module uses Mifflin–St Jeor with one activity multiplier. Steps infer activity when an explicit level is absent. The macro split, step bands and daily adjustments are application heuristics. Targets are withheld outside the equation’s reference age range, for declared specialized nutrition needs, and below the application’s adult BMI threshold. Allergy filtering depends on recorded ingredients and disclosures. Cross-contact requires separate provider evidence. [Mifflin–St Jeor study](https://pubmed.ncbi.nlm.nih.gov/2305711/)

## Persistence and approval

The service uses a single app-scoped async SQLite checkpointer. User identity, thread ID and graph namespace derive a checkpoint key. Checkpoints retain the latest request, up to 30 request messages, interrupts, choices and workflow results. Long-term profile and history tables use the authenticated user ID. Food and meal writes are idempotent per graph event. Run one service instance per database or coordinate graph operations on the same thread across workers. The simulated order insert is idempotent across workers via a SQLite uniqueness constraint on user and idempotency key.

Approval binds the exact simulated cart to a digest covering the channel, SKU, quantity, offer revision, prices and total. Changed valid offers return a new preview and require another approval. Unavailable offers, incompatible saved restrictions and breached budgets end that attempt. SQLite records the order and its simulated confirmation atomically. The integration layer must derive identities and scopes from trusted authentication. Checkpoints and history contain personal nutrition data, so protect the database with the host application's access and retention controls.

Implementation references include [LangGraph interrupts and resume](https://docs.langchain.com/oss/python/langgraph/interrupts), [LangChain MCP adapters](https://github.com/langchain-ai/langchain-mcp-adapters), and the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).

## React and FastAPI integration

The future React + TypeScript frontend calls the future FastAPI transport. The transport is responsible for authenticated principals, per-user limits, user-authorized coordinates and response serialization. It calls the existing nutrition and ordering service and the new independent discovery methods. Browser code receives typed results and public links. Backend configuration provides provider secrets server-side.

- **Live place discovery.** `RestaurantDiscoveryProvider` is injected through `NutritionService.open(restaurant_discovery=...)` and defaults to Google Places (New). Nearby Search restricts results to a circle. Text Search uses food and cuisine terms with an optional city or coordinate bias. One bounded request uses a fixed field mask and returns typed status and keyless fallback links on failure. Live place results stay outside LangGraph and SQLite. Display Google Maps attribution and observe the provider’s content restrictions. [Maps Demo Key](https://developers.google.com/maps/demo-key) · [Places API policies](https://developers.google.com/maps/documentation/places/web-service/policies)
- **Commerce providers.** `CommerceTools` supplies the read-only catalog contract. `CommerceRouter(grocery=..., restaurant=...)` mounts separate providers by tool namespace, validates requests and denies ordering tools. Today both namespaces use the existing FastMCP simulator. An authorized Swiggy integration will implement the read adapter for each namespace and expose live offers with their own provenance, separate from the simulation-only `MenuItem`, `Product` and `Cart` schemas. The checkout workflow remains a local simulated confirmation. External links point to the public storefronts, with purchase decisions made there by the user.
- **Nutrition.** USDA SR Legacy lookup validates per-100-gram units, preparation and plausible nutrient totals. The direct service method surfaces provider status. The existing live nutrition workflow uses USDA for missing local matches and records unresolved portions when the provider is unavailable. The USDA key travels in a server-side authentication header. [USDA FoodData Central API](https://fdc.nal.usda.gov/api-guide/)

### IndiaRestros MCP discovery

The typed `RestaurantCatalogProvider` is injected through `NutritionService.open(restaurant_catalog=...)` and defaults to IndiaRestros. The MCP SDK initializes a stateless Streamable HTTP session, discovers the tool list and checks that the requested tool is locally allowed and marked read-only by the server. The adapter calls `search_restaurants`, `search_dishes`, `get_restaurant` and `get_menu` only. IndiaRestros failure statuses leave the external links available. Where IndiaRestros links to a merchant listing, the detail or menu response can use that link. Otherwise, links open the public storefronts.

A combined meal search sends the search area to the catalog and the existing Google Places provider. It returns the two providers' results independently. Google IDs and coordinates do not establish a match to an IndiaRestros restaurant or menu. The application does not fetch menu data from Swiggy or Zomato. The read-only catalog types stay outside the simulated order workflow, with the `CommerceRouter` and existing mock MCP adapters available independently.

Nutrition reuses USDA lookup and deterministic portion calculations. Dish titles and descriptions do not establish recipes or serving weights. The ranker keeps incomplete estimates separately and excludes unsupported dietary claims. Within each ranking request, a bounded in-memory cache avoids repeating USDA lookups. [IndiaRestros MCP tools](https://indiarestros.com/mcp)
