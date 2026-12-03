# Swiggy Builders Club recording

From the project root, run:

```sh
uv run --locked python demo.py
```

Use a terminal at least 90 columns wide. The default run uses synthetic data and local FastMCP subprocesses, with a fresh temporary SQLite database each time. It shows both meal routes in whichever order you choose. Checkout waits for an explicit answer and defaults to declining.

For a live vision segment, use a food photo you can show publicly and privately configure a supported free-plan vision provider as described in the [README](README.md). The rest of the demo remains local and simulated. A rice photo is a good fit for the bundled nutrition fixture. Rehearse this option before recording because the model and free-tier availability can vary.

```sh
uv run --locked python demo.py --live-vision --image /path/to/food-photo.jpg
```

## Three-to-four-minute narration

| Time | Terminal action | Suggested narration |
| --- | --- | --- |
| 0:00–0:35 | Start the demo. Choose goal **1**, Muscle Gain, and budget **₹230**. | “This nutrition agent saves a profile, including a fitness goal, dietary preference, pantry and meal budget. It computes a daily target from the profile and activity.” |
| 0:35–1:15 | Review the vision result. Type **accept**, or **edit** to demonstrate a correction. Pause on the daily nutrition table. | “The vision step returns an estimated food and portion. The graph waits for my review, then the app calculates calories and macros from the confirmed grams and updates what's left for today.” If using the default run, say that the vision response and nutrition catalog are simulated. |
| 1:15–2:05 | Choose **cook**, then recipe rank **1**. Pause on the recipe, pantry shortages, grocery offers and prepared cart. | “The cook branch ranks recipes for this profile. It checks the pantry, queries the local Instamart demo MCP server for missing ingredients and compares package costs to prepare the cart.” |
| 2:05–2:55 | Choose **order** at the second cooking prompt. Show the retrieved menu and shortlist. Select rank **1**. | “The other branch discovers restaurants and retrieves menus through the local Swiggy Food demo MCP server. The agent filters by budget and diet, then ranks the eligible meals against the user's energy and protein targets.” |
| 2:55–3:35 | Pause on the order preview. Type **y** and show the confirmation ID. | “The order workflow pauses for my approval. After I approve, it revalidates the quote and produces a simulated confirmation. The existing catalog interface is where an authorized Swiggy integration would connect.” |

The recording can show the terminal alone. Keep credentials and environment files out of the capture. After uploading, verify that the application’s video link opens in a signed-out browser.

## Streamlit recording

From the project root, launch the browser demo:

```sh
uv run --locked streamlit run streamlit_app.py
```

Open the local URL shown in the terminal. The browser demo starts with simulated vision, synthetic nutrition data, and the local FastMCP catalogs. Select **Start fresh demo** in the sidebar to begin a clean recording session.

| Time | Browser actions and narration |
| --- | --- |
| 0:00–0:40 | In **Profile & goals**, click **Save Profile & Calculate Targets**. Explain that the fictional profile's goal and activity determine its daily targets, and the diet, pantry and ₹230 budget guide the meal choices. |
| 0:40–1:20 | In **Food log**, click **Use Sample Test Image**, **Analyze Food Image**, and **Confirm & Log Food**. Explain that offline vision returns a sample estimate, the user reviews the portion, and the nutrition calculation uses that approved weight. Return to **Profile & goals** to show the remaining macros. |
| 1:20–2:15 | In **Meal planner**, click **Recommend Next Meal**, **Yes, I can cook**, and **Preview Recipe & Missing Groceries**. Show the recipe, shortages and mock Instamart product prices. Click **Confirm Recipe Selection** to prepare the cart. |
| 2:15–3:05 | Click **Recommend Next Meal** again and choose **No, find nearby restaurants**. Show the mock Swiggy Food menu and the nutrition-ranked shortlist. Choose a meal and click **Select Meal & Prepare Cart**. |
| 3:05–3:45 | Click **Continue to simulated checkout**, then **Preview & Validate Order Cart**. Pause on the pending quote. Click **Approve & Place Simulated Order** and show the receipt. Explain that authorized Swiggy integrations would replace the two mock catalogs at the existing MCP interface. |
