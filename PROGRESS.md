# Implementation progress

## Implemented

- Three-provider model manager with a verified capability allowlist, bounded fallback, retry handling, schema validation and token usage tracking.
- Image validation, mock and live vision paths, human correction, deterministic nutrition estimates, a reproducible synthetic SQLite catalog and optional USDA search.
- Adult goal estimates, saved profiles, nutrition history, personalized recipes and ranking, cooking and meal-selection prompts, grocery package comparison and restaurant filtering.
- Two local FastMCP servers and a permissioned LangChain MCP client with typed discovery and bounded reads.
- LangGraph supervisor, meal subgraph and separate simulated order workflow. SQLite stores scoped checkpoints, nutrition logs, meal selections and idempotent order confirmations.
- Typed service interfaces, environment template, dependency lock, architecture and API contracts, and three runnable examples.

## Verified

`uv run --locked --offline pytest -q` passed 24 tests and skipped the opt-in live provider smoke test. All three examples ran successfully. The complete workflow launched the local FastMCP subprocesses and executed an approved simulated restaurant order. Provider fallback and USDA responses were tested with HTTP mocks.

## External integration

See the web backend update below for provider verification. The local nutrition and commerce catalogs are synthetic. Recipe nutrition depends on the recorded ingredient quantities. Production Swiggy access and live transactions remain unavailable. The planned React + TypeScript frontend and FastAPI transport will use the typed service. The eventual transport must supply authenticated principals and scopes.

## Recording demo

`demo.py` presents the food log, daily targets, both meal recommendation routes, both local FastMCP catalogs and simulated checkout with Rich. Meal-selection prompts include recommendations for display before the user resumes the graph. The recording commands and narration are in [DEMO.md](DEMO.md). The updated suite passed 25 tests with the opt-in live provider test skipped. A separate order-first run verified image correction, a lower budget and declining approval.

## Web backend update

- Added typed Google Places (New) nearby and text search. Results include Google provenance, available place information and fallback links. Missing keys, restrictions, quotas and upstream errors return typed statuses.
- Added public Swiggy Food, Zomato, Blinkit and Instamart fallback links. The read-only commerce router supports separate grocery and restaurant adapters. The existing MCP servers and simulated checkout remain in use.
- Added an explicit USDA lookup and improved validation of preparation, nutrient units and ambiguous results. Updated the React + TypeScript and FastAPI integration contracts. Frontend and transport implementation are pending.

`uv run --locked --offline pytest -q` passed 41 tests and skipped five opt-in live tests. The real USDA API returned a validated cooked quinoa record using its public free `DEMO_KEY`. Gemini’s configured key returned HTTP 200 for model metadata, which advertised text generation. No inference call ran because Gemini had no verified free-plan opt-in in this environment.

The local configuration did not provide Maps, USDA, Groq or OpenRouter keys. Live Places and configured USDA credentials remain unverified, and Groq and OpenRouter completion checks remain pending. Swiggy Food and Instamart authorization is pending.


### Credential recheck

The saved local configuration now has Gemini, Groq, OpenRouter and Maps credentials under their expected names. Live Maps nearby search passed. Gemini and Groq model metadata each returned HTTP 200. Their inference checks remain disabled pending free-plan opt-in. OpenRouter's free-only completion returned HTTP 429. The configured USDA credential passed a live lookup when supplied to the smoke test as `USDA_API_KEY`. The saved entry still uses a different name. Real orders remain disabled.

### IndiaRestros MCP

- Verified the public Streamable HTTP handshake and tool schemas. The app allows only `search_restaurants`, `search_dishes`, `get_restaurant` and `get_menu` and checks their read-only annotations.
- Hyderabad probes returned restaurants and dishes for biryani, idli, dosa and rice. Restaurant details, recorded menu items and prices, source attribution, menu timestamps, and the missing-menu response were verified.
- The live combined Hyderabad run returned six IndiaRestros dish records and six Google Places results. Five plain-rice listings received a USDA estimate based on an assumed 150 g serving and one listing remained unestimated. The USDA credential was supplied under its canonical name for the test process only.
- `uv run --locked pytest -q` passed 48 tests with six opt-in tests skipped. The separately enabled IndiaRestros Hyderabad smoke test passed.
- Authorized Swiggy Food and Instamart MCP access remains pending. Google Places and IndiaRestros discovery are available in the typed service. Checkout stays simulated. The React and FastAPI transport layers remain pending.
