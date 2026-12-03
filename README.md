# Agentic Nutrition Assistant

A local-first Python service for food logging, nutrition totals, daily targets, recipes, restaurant suggestions and simulated checkout. The typed `NutritionService` interface is ready to call from a future FastAPI layer.

## Run locally

Use Python 3.13 and run commands from the repository root.

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked python -m examples.test_food_image
uv run --locked python -m examples.test_meal_recommendation
uv run --locked python -m examples.test_complete_workflow
```

The pip alternative is `python -m pip install -r requirements.txt`. The examples use temporary databases and synthetic catalog data. The image example optionally accepts a path to a PNG, JPEG or WebP. Mock image analysis returns a fixed example that the caller can confirm or replace.

The default service setup reads environment variables and an optional local `.env`. Copy `.env.example` to `.env` if you want to customize them. Leave `MOCK_MODE=true` to run without credentials or external inference. The default application database is `.nutrition/app.db`. Rebuild the bundled synthetic food database with `python -m backend.data.build_nutrition_db`.

## Provider configuration

To use live LLM inference, set `MOCK_MODE=false`, supply the relevant key and explicitly list the provider in `FREE_TIER_PROVIDERS`, for example `gemini,groq,openrouter`. Use keys issued for free-plan accounts or projects. Gemini and Groq offer the allowlisted models on their free tiers and also expose billable plans, so verify the account or project plan before enabling either provider. The app cannot verify provider account billing status. OpenRouter requests are restricted to the verified free model and a zero-price route. An optional USDA key enables an SR Legacy lookup for foods without a local match. The local nutrition data and commerce data are synthetic demonstration fixtures.

| Provider | Default models | Verified routing |
| --- | --- | --- |
| Gemini | `gemini-3.5-flash-lite` | Text, image, structured output, tools |
| Groq | `openai/gpt-oss-120b`, `qwen/qwen3.8-27b` | GPT-OSS for text, Qwen for images, both eligible for separate schema and tool calls |
| OpenRouter | `google/gemma-4-31b-it:free` | Text, image, tools. Schema output is excluded because the endpoint metadata did not verify JSON Schema support |

Model overrides must be in the capability allowlist. Groq GPT-OSS 20B is also allowlisted for text. The application uses a separate call for each of schema output and tool use. Tool calls returned by a model are data. Only application code dispatches allowed catalog tools.

Sources checked during implementation include [Gemini model options](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite), [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite), [Gemini REST compatibility](https://ai.google.dev/gemini-api/docs/openai), [Groq free-plan limits](https://console.groq.com/docs/rate-limits), [Groq vision](https://console.groq.com/docs/vision), [Groq structured outputs](https://console.groq.com/docs/structured-outputs), [Groq local tool calling](https://console.groq.com/docs/tool-use/local-tool-calling), [OpenRouter model endpoints](https://openrouter.ai/api/v1/models/google/gemma-4-31b-it:free/endpoints), [OpenRouter price routing](https://openrouter.ai/docs/guides/routing/provider-selection), and the [USDA API guide](https://fdc.nal.usda.gov/api-guide/).

## Swiggy Builders Club demo

Run `uv run --locked streamlit run streamlit_app.py` for the browser demo or `uv run --locked python demo.py` for the terminal demo. Both cover the cook and order routes, the local FastMCP catalogs and simulated checkout. [Recording walkthrough](DEMO.md)

## Integration and data

[API contracts](API_CONTRACTS.md) list each callable, interrupt payload and failure mode. [Architecture](ARCHITECTURE.md) describes persistence, routing and approval. [Progress](PROGRESS.md) records verification and integration limits.

Simulated orders use the Swiggy Instamart and Swiggy Food catalogs. All cart charges use Indian paise. Restaurant discovery can return an ordinary Google Maps search link. Provider order access is unavailable. A future backend supplies the authenticated principal, authorization scopes and local calendar day.

## Live discovery and provider checks

Set `GOOGLE_MAPS_API_KEY` to your **no-billing Maps Demo Key** and `USDA_API_KEY` to your FoodData Central key in the local `.env`. Live restaurant discovery and explicit USDA lookup are available independently from the simulated commerce workflows. [Web backend contracts](API_CONTRACTS.md#web-backend-integrations)

The standard test suite uses mocks for external APIs. Opt-in checks run only when their credentials and flags are present. For LLM completion checks, set `FREE_TIER_PROVIDERS` only for accounts you have verified are on their free plans. Each configured provider is tested individually.

```sh
RUN_LIVE_MAPS_TEST=1 RUN_LIVE_USDA_TEST=1 RUN_LIVE_MODEL_TEST=1 \
  uv run --locked pytest -q -rs tests/test_live_integrations.py
```

## IndiaRestros restaurant catalog

Explicit catalog calls can use the public IndiaRestros MCP service without Swiggy approval. Google Places remains available for geographic discovery, and the local catalogs and checkout remain simulated. [Catalog API and data limits](API_CONTRACTS.md#indiarestros-read-only-catalog)

To exercise the public endpoint and Hyderabad coverage:

```sh
RUN_LIVE_INDIARESTROS_TEST=1 uv run --locked pytest -q tests/test_live_integrations.py -k indiarestros
```
