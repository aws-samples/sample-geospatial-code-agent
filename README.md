# Geospatial Agent

An AI-powered geospatial analysis agent that enables natural language interaction with satellite imagery. Users draw a polygon on a map, ask a question (e.g., "What is the NDVI in this area?"), and the agent autonomously writes and executes Python code to fetch satellite data, run analyses, and return results — including images, statistics, and map overlays.

[See Blog Post: From Polygon to Insight: Building an Open-Source Geospatial AI Agent on AWS](https://builder.aws.com/content/3GXHeJ8OmdUtoNgaE3Mf65VoyJr/from-polygon-to-insight-building-an-open-source-geospatial-ai-agent-on-aws)

[![Demo Video](https://img.youtube.com/vi/Q5G0DdFtpTo/maxresdefault.jpg)](https://youtu.be/Q5G0DdFtpTo)

**Keywords:** geospatial AI agent, satellite imagery analysis, remote sensing, Earth observation, natural language GIS, CodeAct / code agent, Strands Agents, Amazon Bedrock AgentCore, Amazon Bedrock, Amazon Location Service, Amazon SageMaker, Sentinel-2, Landsat, NAIP, STAC, Cloud Optimized GeoTIFF (COG), NDVI, NDWI, NBR, dNBR, BSI, vegetation health, deforestation, land clearing, urban development, wildfire burn severity, flood and water body mapping, drought, land surface temperature, urban heat island, land cover change detection, iMAD, object detection (Falcon-Perception), OpenStreetMap boundaries, environmental impact (CO2, water volume), React, MapLibre GL interactive map, Folium overlays, AWS CDK.

This is a [Code Agent](#the-coding-agent) providing better accuracy, higher speed, and lower cost compared to a traditional tool-invoking agent.

For a traditional tool-invoking Geospatial Agent solution, you can use: https://github.com/aws-samples/sample-geospatial-agent-on-aws

## Table of Contents

1. [Architecture](#architecture)
2. [Capabilities](#capabilities)
3. [The Coding Agent](#the-coding-agent)
4. [Geospatial Library](#geospatial-library)
5. [User Interface](#user-interface)
6. [Infrastructure](#infrastructure)
7. [Deployment](#deployment)
8. [Local Development](#local-development)
   - [Continuous Integration](#continuous-integration)
9. [Evaluation](#evaluation)
10. [Extending the Agent](#extending-the-agent)

## Architecture

| Component | Description | Directory |
|---|---|---|
| Coding Agent | Receives user questions, writes and executes Python code, returns results | `./agent/geospatial_agent/` |
| Geospatial Library | Satellite data retrieval, spectral indices, change detection, AOI geometry, scene quality, impact estimates, COG export, thermal analysis, object detection | `./agent/geospatial/` |
| User Interface | React web app with chat panel and interactive map | `./user-interface/` |
| Infrastructure | AWS CDK stacks — VPC, AgentCore, Cognito, CloudFront | `./infrastructure/` |

The agent is hosted on **Amazon Bedrock AgentCore**, which manages the container lifecycle, scaling, and API endpoint. The web application is a **serverless static site** (S3 + CloudFront) with **Amazon Cognito** authentication.

## Capabilities

### Satellite Data Sources

| Satellite | Collection | Resolution | Notes |
|---|---|---|---|
| Sentinel-2 | `sentinel-2-l2a` | 10–20m | Visible + NIR/SWIR bands |
| Landsat | `landsat-c2-l2` | 30m | Includes thermal band (`lwir11`); archive from 1982 |
| NAIP | `naip` | 0.3–0.6m | High-resolution aerial RGB + NIR imagery, contiguous United States only; used for visual inspection and [object detection](#object-detection-and-high-resolution-imagery) |

Data is retrieved via STAC (SpatioTemporal Asset Catalog) from the Element84 Earth Search API and loaded as Cloud-Optimized GeoTIFFs (COGs).

### Spectral Index Analysis

| Index | Formula | Use Case |
|---|---|---|
| NDVI | (NIR − Red) / (NIR + Red) | Vegetation health and density |
| NDWI | (Green − NIR) / (Green + NIR) | Water body detection and moisture |
| NBR | (NIR − SWIR2) / (NIR + SWIR2) | Burn scar detection |
| dNBR | pre-fire NBR − post-fire NBR | Burn severity assessment |
| BSI | ((SWIR2 + Red) − (NIR + Blue)) / ((SWIR2 + Red) + (NIR + Blue)) | Bare soil, land clearing, construction, built-up areas |

Each index produces classified maps with statistics (mean, median, percentiles, class distribution) and transparent overlays rendered directly on the interactive map.

### Change Detection

Compares two dates of the same area (before/after a wildfire, flood, deforestation, construction, urban expansion):

- **Spectral composite change score** (`compute_change_composite`) — weighted absolute change of NDVI, NDWI, NBR and BSI, in [0, 1], classified in no / low / moderate / high change (`classify_change`) with fixed or adaptive (percentile-based) thresholds.
- **iMAD** (`imad_change_score`) — Iteratively Reweighted Multivariate Alteration Detection, a statistical multi-band method based on canonical correlation analysis.
- **Change statistics** (`compute_change_statistics`) — pixel count, percentage and area (m²) per change class.

### Area of Interest (AOI) and Geocoding

- **Polygon drawn by the user** on the map, or a GeoJSON passed to `geojson_to_bbox_coordinates`.
- **Named places** — `get_aoi_polygon` uses the real administrative boundary from OpenStreetMap (OSMnx, `get_place_boundary`) and falls back to a square around the point from Amazon Location Service when the boundary is missing or too large.
- Helpers: `bbox_around_point`, `polygon_area_km2`, `haversine_distance`, `geocode`.

### Scene Quality and Cloud Filtering

Scenes are filtered by cloud cover and ranked by AOI coverage. `assess_scene_quality` measures clouds, cloud shadows, cirrus, snow and no-data pixels inside the AOI from the Sentinel-2 Scene Classification Layer (SCL).

### Area Statistics, Environmental Impact and Export

- Class areas in m² / km² (`ComputedIndex.get_class_areas`, `get_pixel_area_m2`).
- **Environmental impact estimates** (`estimate_environmental_impact`): CO2 sequestration lost by vegetation loss (NDVI, change detection), CO2 emitted by burned vegetation (NBR), water volume (NDWI). Rough, rule-of-thumb values.
- **Export** results as Cloud Optimized GeoTIFF (`save_cog`), PNG overlays, interactive Plotly charts, CSV and reports.

### Object Detection and High-Resolution Imagery

`get_high_resolution_image` retrieves NAIP aerial imagery and `detect_objects` runs open-vocabulary object detection and instance segmentation (cars, airplanes, ships, buildings…) with Falcon-Perception on a SageMaker endpoint (optional, see [Object Detection Endpoint](#optional-object-detection-endpoint-falcon-perception)).

### Additional Analysis
- **Thermal Analysis** — Converts Landsat's `lwir11` band from Kelvin to Celsius for surface temperature analysis
- **Urban Heat Island Analysis** — Combines Landsat thermal data with NDVI vegetation indices to correlate surface temperature with vegetation coverage
- **Time series and charts** — Interactive Plotly charts (zoom, pan, hover) streamed to the web client
- **Geocoding** — Converts place names to coordinates via Amazon Location Service
- **Report Generation** — Generates downloadable files (CSV, reports) via pre-signed S3 URLs

## The Coding Agent

### Coding Agent vs. Tool Agent

A critical architectural decision is the use of a **coding agent** rather than a traditional **tool-calling agent**.

**Tool-calling agents** define a fixed set of tools (functions) that the LLM can invoke. Each tool call is a single function invocation, and the LLM receives the full result back in its context window. This has several limitations:
- **Context flooding**: Large objects (e.g., satellite image arrays) must be serialized and sent back to the LLM, consuming context window space.
- **Sequential actions**: The LLM must make one tool call at a time, wait for the result, then decide the next step.
- **Rigid interfaces**: Every capability must be pre-defined as a tool with a fixed signature.

**Coding agents** give the LLM a Python interpreter instead. The LLM writes and executes Python scripts, which provides:
- **Efficient data handling**: Intermediate results stay in Python variables without flooding the LLM context.
- **Larger action plans**: Multi-step scripts perform complex analyses in a single execution.
- **No serialization overhead**: Data stays in Python memory — no need to serialize NumPy arrays to JSON and back.
- **Self-extending**: The agent can write helper functions on the fly if needed.

The agent is built with the [Strands Agents SDK](https://github.com/strands-agents/sdk-python) and the [`strands-code-agent`](https://pypi.org/project/strands-code-agent/) library, and has four tools:
- `python_repl` — Executes Python code (primary tool)
- `visualize_image` — Sends a PNG image to the UI
- `visualize_map_raster_layer` — Adds a raster overlay to the map
- `share_file_with_client` — Uploads a file to S3 and shares a pre-signed URL

The `visualize_image` and `visualize_map_raster_layer` tools are "UI tools" — they don't return a meaningful result to the LLM. Instead, they trigger the user interface to display an image or add a map layer.

### AgentCore

Amazon Bedrock AgentCore is a managed service that hosts and runs AI agents. You provide a Docker image containing your agent code, and AgentCore takes care of running it, exposing an API endpoint, managing sessions, and handling scaling.

The agent container is built from `./agent/` and pushed to ECR during deployment. The entry point (`./agent/geospatial_agent/agent_service.py`) receives a JSON payload containing the user's message, polygon coordinates, and conversation history. The agent streams back events (text, tool calls, images, results) as server-sent events.

### The Python Environment

The Python interpreter (provided by `strands-code-agent`) defaults to a sandboxed environment:
- **State persistence within a turn**: Variables persist across multiple `python_repl` calls within a single user message — the agent can fetch data in one code block, then analyze it in the next.
- **State reset between turns**: The interpreter resets completely with each new user message.
- **Pre-loaded environment**: The geospatial library functions, NumPy, datetime utilities, and matplotlib are pre-loaded — the agent does not need to import them.

### Restricted Python Interpreter

The agent's code runs in a restricted interpreter (smolagents `LocalPythonExecutor`). Known limitations, also stated in the agent's system prompt so the LLM avoids them:

- Only the authorized imports work (the libraries listed in `GEOSPATIAL_LIBRARIES`, the `geospatial` functions, and a few standard modules). `traceback`, `sys` and `os` are not available.
- `with` statements on numpy objects (e.g. `with np.errstate(...)`) fail.
- `**` unpacking inside a dict literal (`{"a": 1, **other}`) fails; use `row.update(other)`.
- Prefer the library functions (`compute_NDVI(...)`, `ComputedIndex.get_statistics()`, `ComputedIndex.summary()`) over rewriting formulas: library code runs outside these restrictions.

### Code Documentation

The `strands-code-agent` library automatically extracts documentation from Python functions and classes using `inspect`. This documentation is injected into the agent's system prompt so the LLM knows what functions are available and how to use them. When you add a new function to the geospatial library with a proper docstring and type hints, it is automatically available to the agent.

### Supported LLM Models

The agent supports multiple foundation models through Amazon Bedrock, configured in `./agent/geospatial_agent/bedrock_models.py`. Each model entry includes per-token cost information used to calculate the on-demand cost of each agent invocation, displayed to the user after each response. The default model is Claude Haiku 5.5 (`global.anthropic.claude-haiku-5-5`). See [Model Benchmark](#model-benchmark) for a comparison of their accuracy, latency and cost on the evaluation test set.

## Geospatial Library

The geospatial library (`./agent/geospatial/`) is the heart of the agent's capabilities. The agent's LLM does not perform geospatial analysis itself — it writes Python code that calls functions from this library.

**To expand the agent's capabilities, you expand this library.**

### Satellite Data Retrieval

**File**: `./agent/geospatial/satellite_data.py`

This module retrieves satellite imagery from Sentinel-2 and Landsat using the STAC protocol and Cloud-Optimized GeoTIFFs:

1. **Scene Search** (`search_satellite_scenes`): Queries the Element84 Earth Search STAC server for scenes intersecting the user's polygon, within the specified date range and cloud cover threshold. Results are grouped by grid cell (e.g., MGRS tiles for Sentinel-2).
2. **Scene Selection** (`select_best_scene`): Selects the scene with the best coverage and lowest cloud cover — finds the grid cell with the largest overlap with the AOI, then picks the scene with the lowest cloud coverage.
3. **Band Fetching** (`fetch_scene_bands`): Uses `stackstac` to load spectral bands from COG files on S3, clipped to the polygon (pixels outside are NaN), into an `xarray.DataArray` scaled to reflectance. The Sentinel-2 BOA offset listed in the STAC metadata is not applied, because Earth Search already removed it from the pixel values. Band names are normalized across satellites (e.g., Landsat's `nir08` → `nir`).
4. **Main Entry Point** (`get_satellite_data`): Orchestrates the full workflow and returns a dictionary with `cell`, `aoi_coverage`, `cloud_coverage`, `date` (acquisition date, `YYYY-MM-DD`), `scene` (STAC item) and `data`. `data` is a `(band, y, x)` array: it has **no `time` dimension** because it is a single acquisition. It raises `ValueError` when no scene matches.
5. **Time Series** (`get_satellite_data_series`, `month_periods`): Retrieve one image per period, e.g. every August of the last five years (`month_periods(8, range(2021, 2026))`). Periods without a usable scene return an `error` entry instead of stopping the loop.

The module also includes a `geocode` function using Amazon Location Service to convert place names to coordinates.

**Key concepts:**
- **STAC**: An open standard for describing geospatial data — a search engine for satellite imagery.
- **COG**: Cloud-Optimized GeoTIFF — allows reading only a portion of an image without downloading the entire file.
- **Spectral Bands**: Satellites capture light at different wavelengths (`red`, `green`, `blue` for visible; `nir` for near-infrared reflected by vegetation; `swir` for shortwave infrared useful for moisture and burn scars).

### Spectral Index Analysis

**File**: `./agent/geospatial/index_analysis.py`

Spectral indices are mathematical combinations of satellite bands that highlight specific surface properties. The module defines an extensible framework built around two classes:

Available indices: `compute_NDVI`, `compute_NDWI`, `compute_NBR`, `compute_dNBR`, `compute_BSI`.

- **`Index`** — Defines an index's metadata: name, required bands, valid range, colormap, and classification thresholds.
- **`ComputedIndex`** — Stores computed values and provides `get_statistics()` (min, max, mean, median, std, percentiles), `get_class_percentages()` (pixel distribution per class), `get_class_areas()` (area per class in m²), and `class_to_rgba()` (RGBA image for visualization).

### Additional Modules

- **Change Detection** (`change_detection.py`): composite spectral change score, iMAD, change classes and statistics.
- **Geometry** (`geometry.py`): OpenStreetMap place boundaries (OSMnx), AOI polygon builder with point-bbox fallback, GeoJSON → bounding box, polygon area, haversine distance.
- **Raster Utilities** (`raster_utils.py`): pixel area, clipping to a polygon, export as Cloud Optimized GeoTIFF.
- **Scene Quality** (`quality.py`): AOI-level cloud / shadow / no-data percentage from the Sentinel-2 SCL band.
- **Environmental Impact** (`impact.py`): CO2 and water-volume estimates from affected area.
- **Object Detection** (`object_detection.py`): open-vocabulary detection on high-resolution imagery.
- **Thermal Analysis** (`thermal.py`): Converts Landsat's `lwir11` thermal band from Kelvin to Celsius for surface temperature analysis.
- **Visualization** (`visualization.py`): `generate_overlay` creates transparent PNG images from analysis data (e.g., NDVI maps) that can be overlaid on the web map.
- **Data Manipulation** (`data_manipulation.py`): Utility functions for safe division (handling division by zero), band extraction from xarray DataArrays, and array classification.

## User Interface

The user interface is a **serverless React web application** that runs entirely in the browser. It connects to Amazon Cognito for authentication and to the AgentCore API for agent interactions. There is no backend server — it is a static site served from S3 through CloudFront.

**Directory**: `./user-interface/src/`

The application uses the [Cloudscape Design System](https://cloudscape.design/) and includes:

- **Interactive Map** (`MapView.tsx`): Built with MapLibre GL JS. Supports multiple base maps (CARTO Dark, Google Roads, Google Satellite, Esri Satellite), polygon drawing, layer management (toggle visibility, zoom to, remove), and image overlays for raster analysis results at correct geographic positions.
- **Chat Interface** (`ChatSidebar.tsx`): Markdown rendering (GitHub Flavored Markdown), syntax-highlighted code blocks, inline image display, polygon input (draw or paste JSON), conversation history, print/export, and session management.
- **Authentication** (`auth/`): Amazon Cognito via AWS Amplify — login, first-login password change, and scoped IAM credentials for AgentCore invocation.
- **AgentCore Streaming** (`services/api.ts`): Async generator that yields typed events (`text`, `python_code`, `execution_output`, `image`, `file_link`, `result`, `error`) from the server-sent event stream. Supports both remote (AgentCore) and local (`localhost:8080`) modes.

## Infrastructure

All infrastructure is defined in **AWS CDK** (Python). Three stacks deployed in order:

```
VPCStack → AgentCoreStack → WebAppStack
         → FalconPerceptionStack (optional)
```

All stacks are validated against **cdk-nag** (AWS Solutions checks).

### VPC Stack

**File**: `./infrastructure/stacks/vpc_stack.py`

- 2 Availability Zones for high availability
- Public subnets with NAT Gateway for outbound internet access
- Private isolated subnets for agent containers (no direct internet access — outbound via NAT Gateway)
- VPC Flow Logs to CloudWatch for network traffic monitoring

### AgentCore Stack

**File**: `./infrastructure/stacks/agentcore_stack.py`

- **Container Build Pipeline**: ECR repository, CodeBuild project, Lambda-backed Custom Resource that triggers builds on code changes (tracked via source asset hash)
- **S3 Buckets**: `client-file-sharing` for temporary file sharing with users (7-day expiration), plus access logs bucket
- **Amazon Location Service**: Place Index (Esri) for geocoding
- **AgentCore Runtime**: `CfnRuntime` resource with container image, VPC configuration, IAM execution role, and environment variables
- **IAM Role**: Permissions for Bedrock model invocation, S3 read/write, Location Service, CloudWatch Logs, and X-Ray

### Web Application Stack

**File**: `./infrastructure/stacks/webapp_stack.py`

- **Amazon Cognito**: User Pool (password policy), User Pool Client (no client secret), Identity Pool mapping authenticated users to IAM roles
- **IAM for Authenticated Users**: Single permission — `bedrock-agentcore:InvokeAgentRuntime` scoped to the specific agent runtime ARN
- **Static Hosting**: S3 bucket + CloudFront distribution with Origin Access Control, HTTPS with TLS 1.2, SPA routing (404/403 → `index.html`)

## Deployment

```bash
./scripts/deploy.sh --cdk
```

This will:
1. Deploy all CDK stacks (VPC → AgentCore → WebApp)
2. Retrieve CloudFormation outputs (Cognito IDs, bucket names, etc.)
3. Generate the `.env` file for the React app
4. Build the React application (`npm run build`)
5. Upload the build to S3
6. Invalidate the CloudFront cache

To deploy in a specific region:
```bash
AWS_REGION=eu-west-2 ./scripts/deploy.sh --cdk
```

To include the optional object detection endpoint:
```bash
DEPLOY_OBJECT_DETECTION=true ./scripts/deploy.sh --cdk
```

To skip CDK deployment (e.g., UI-only changes):
```bash
./scripts/deploy.sh
```

### Post-Deployment: Create a User

```bash
aws cognito-idp admin-create-user \
  --user-pool-id <user-pool-id> \
  --username <username> \
  --temporary-password <password>
```

The user will be prompted to change their password on first login.

### Optional: Object Detection Endpoint (Falcon-Perception)

> **This is an optional feature.** The geospatial agent works without it. Deploy only if you need real-time object detection on satellite imagery via a SageMaker endpoint.

Deploys [Falcon-Perception](https://github.com/tiiuae/Falcon-Perception) (0.6B parameter vision-language model) as a SageMaker real-time endpoint for open-vocabulary object detection and instance segmentation.

#### Cost

| Resource | Cost | Notes |
|----------|------|-------|
| ml.g6e.xlarge instance | ~$2.61/hour | L40S GPU, 48 GB VRAM — billed only while running |
| ECR image storage | ~$1.50/month | ~15 GB container image |

> **Cost tip:** The endpoint automatically scales to zero after 60 minutes of inactivity — GPU billing stops once the instance is released. You only pay for the hours the model is actively serving requests. When a user invokes object detection while scaled to zero, the endpoint automatically provisions an instance (~5-8 minutes cold start). During cold start, the agent informs the user to retry shortly.

#### Deploy

```bash
cdk deploy FalconPerceptionStack -c deploy_object_detection=true
```

This single command builds the container image via CodeBuild (~10 min), creates the SageMaker endpoint, and deploys the inference component. The container build is triggered automatically whenever the source files change (`infrastructure/sagemaker/falcon-perception/`).

The endpoint takes **5–10 minutes** to become `InService` after the image is built (model download from HuggingFace + torch.compile + CUDA graph capture).

#### Auto Scaling Behavior

The endpoint uses Application Auto Scaling for fully automatic scale-to-zero:

- **Scale to zero**: After 60 minutes of no invocations, the endpoint releases its GPU instance — billing stops.
- **Scale from zero**: When a user invokes object detection while scaled to zero, a CloudWatch alarm triggers automatic instance provisioning (~5-8 minutes cold start). The agent catches the cold-start error and advises the user to retry shortly.

No manual intervention is needed — the endpoint is self-managing.

#### Teardown

To fully remove the endpoint and all associated resources:

```bash
cdk destroy FalconPerceptionStack
```

## Local Development

### Run the Agent Locally
```bash
cd agent
python -m geospatial_agent.agent_service
```
Starts the agent on `http://localhost:8080`. Requires AWS credentials configured for Bedrock, S3, etc.

### Run the UI Locally

Connecting to the remote AgentCore endpoint:
```bash
./scripts/start-ui-local.sh
```

Connecting to a local agent on localhost:
```bash
./scripts/start-ui-local.sh --local
```

The script retrieves configuration from CloudFormation, generates `.env.local`, and starts the dev server. Infrastructure must be deployed first.

### Continuous Integration

The [CI workflow](.github/workflows/ci.yml) runs on every pull request (including Dependabot security updates) and on pushes to `main`. It needs no AWS account, secrets or internet services: AWS is emulated with [moto](https://github.com/getmoto/moto) and in-test fakes, satellite imagery is served by a local STAC API over synthetic GeoTIFFs, map tiles are faked, and the LLM is replaced by a scripted model, so the real agent and UI code paths run deterministically.

| Job | What it checks |
| --- | --- |
| UI - type-check & build | `tsc` on the web app and the e2e tests, and `vite build` |
| Agent - dependencies & service tests | pinned `agent/requirements.txt` resolves; the geospatial library (STAC search, scene selection, COG loading, spectral indices, thermal, overlays, geocoding) and the agent service streaming a full NDVI analysis over `/invocations` |
| Agent - container image (ARM64) | the AgentCore image builds and imports its runtime dependencies |
| E2E - UI (Playwright) & full stack | the built UI: MapLibre map and polygon drawing, Cognito sign-in and password change, SigV4-signed AgentCore invocation, rendering of every agent event (code, output, images, map overlay, Plotly chart, shared file, metrics, errors), and a full-stack run against the real agent service |
| Infrastructure - CDK synth & cdk-nag | all stacks (with and without the object detection stack) synthesize and pass the `AwsSolutions` checks |

Use the `CI status` check as the required status check in the branch protection rules. To run the checks locally:
```bash
# Agent tests
cd agent
pip install -r requirements.txt -r requirements-test.txt
python -m pytest

# UI type-check, build and end-to-end tests (add E2E_AGENT_PYTHON for the full-stack test)
cd user-interface
npm ci && npm run typecheck && npm run build
npx playwright install chromium
E2E_AGENT_PYTHON=$(which python) npm run test:e2e
```

## Evaluation

The evaluation framework in `./evaluation/` benchmarks the deployed agent against the test cases in `./data/tests.json`. It runs each test against the AgentCore runtime, scores the answer with an LLM-as-Judge, and measures latency and cost. Run it for several models to compare the accuracy, latency and cost trade-offs before choosing the default model.

```bash
cd evaluation
python benchmark_agent.py                                      # All tests, agent default model
python benchmark_agent.py --use_case "fire analysis"           # Tests of one use case
python benchmark_agent.py --test_id fire_01 satellite_03       # Specific tests
python benchmark_agent.py --model_id global.anthropic.claude-haiku-5-5   # A specific model
python benchmark_agent.py --model_id all                       # Every model in bedrock_models.py, with a comparison table
python benchmark_agent.py --model_id all --runs 2              # Average 2 runs of each test, to reduce run-to-run variance
python agent_cli.py fire_01 --model_id global.anthropic.claude-haiku-5-5  # Run one test showing code, outputs and score
```

The scripts read the Cognito user credentials from `./evaluation/credentials.json` (`{"username": "...", "password": "..."}`, git-ignored) and find the stack outputs with the default AWS profile and region. The model is sent in the `model_id` field of the AgentCore payload, so no redeploy is needed to compare models. Tests run 5 at a time. Each run writes the answers, scores, rationales, latency and cost of every test to `./data/results/<timestamp>_<model>.json`, and the images produced by the agent to `./data/images/<model>/`.

Each test is defined as:
```json
{
    "id": "vegetation_02",
    "use-case": "vegetation analysis",
    "question": "Compute the NDVI of this agricultural area using the clearest Sentinel-2 scene of July 2025 (1 to 31 July). Report the scene date, the median NDVI and ...",
    "answer": "The clearest Sentinel-2 scene was acquired on 6 July 2025. The median NDVI is about 0.67 and ...",
    "aoi": [[lon1, lat1], [lon2, lat2], ...]
}
```

### Test Set

Every question asks for a specific date or date range, and for the method when several are possible (e.g. pre- and post-fire windows, water threshold), so that the expected answer (scene dates, statistics, percentages) is reproducible. The expected values were computed from the same STAC catalog with the functions of the geospatial library. Questions with an open method state a tolerance in the expected answer (e.g. `thermal_01`).

| Test | Use case | Area | Period | Checks |
|---|---|---|---|---|
| `thermal_01` | Urban Heat Island analysis | Dubai / Sharjah | August 2025 | LST, UHI and NDVI overlays; correlation of LST with NDVI, excluding water |
| `thermal_02` | Urban Heat Island analysis | Phoenix, AZ | July 2025 | Landsat LST in Celsius: scene date, mean, min and max |
| `thermal_03` | Urban Heat Island analysis | Phoenix, AZ | July 2025 | LST difference between sparsely vegetated and vegetated areas |
| `vegetation_01` | vegetation analysis | Park in Dubai | January 2016 vs January 2026 | Vegetation change over 10 years (needs Landsat for 2016) |
| `vegetation_02` | vegetation analysis | Farmland, Central Valley, CA | July 2025 | Sentinel-2 NDVI: scene date, median, share of dense vegetation |
| `fire_01` | fire analysis | Palisades Fire, CA | December 2024 vs February 2025 | dNBR burn severity shares of the land area |
| `fire_02` | fire analysis | Eaton Fire, CA | December 2024 vs February 2025 | dNBR burn severity shares |
| `water_01` | water analysis | Lake Mead, NV | June 2019 vs August 2025 | Sentinel-2 NDWI water area in km² and its change |
| `water_02` | water analysis | Palm Jumeirah, Dubai | November 2000 vs January 2024 | Land reclaimed from the sea (Landsat 5 and Landsat 8) |
| `satellite_01` | satellite data retrieval | Dubai | June 2025 | Clearest Sentinel-2 scene: date and cloud cover |
| `satellite_02` | satellite data retrieval | Phoenix, AZ | July 2025 | Clearest Landsat scene and number of scenes found |
| `satellite_03` | satellite data retrieval | Washington, DC | 2022 to 2023 | Most recent NAIP high-resolution aerial image |
| `satellite_04` | satellite data retrieval | Dubai | June 2017 | Reports that Sentinel-2 data starts in December 2018 |
| `satellite_05` | satellite data retrieval | Eaton Fire, CA | 17 January 2025 | Cloud and shadow share of the AOI from the scene classification layer, not the tile cloud cover |

Object detection tests are left out on purpose: the SageMaker endpoint scales to zero and its cold start takes 5 to 8 minutes, which is too slow for periodic model evaluations.

### LLM-as-Judge

Responses are scored by an **LLM-as-Judge** (Claude Opus 5.5, `global.anthropic.claude-opus-5-5`, without `temperature`, which Claude 5.5 models reject). The judge checks that the generated answer contains the information of the expected answer and returns a 0 to 1 score with a rationale. For numerical answers, the score degrades proportionally to the percentage error, with a 5% margin on approximate values and full score within a tolerance stated by the expected answer. Extra details and caveats are not penalized, and when an answer reports several results (e.g. before and after a correction), its final result is scored. A test fails below a 0.75 score. Results are cached on disk (`/tmp/.cache/Agent_Evaluator`) to avoid re-evaluating identical pairs.

The `AgentClient` class in `./evaluation/agent_client.py` handles Cognito authentication and AgentCore invocation, mirroring what the web UI does.

### Model Benchmark

Results of `python benchmark_agent.py --model_id all --runs 2` on the 14 tests (December 2026, `eu-north-1`, 5 tests in parallel, each test run twice). The scores are averaged over the 2 runs of each test. Latency is the end-to-end time of one AgentCore invocation, measured by the client. Cost is the on-demand Bedrock cost of the agent tokens, computed with the prices in `bedrock_models.py`. It excludes the judge and the AgentCore runtime.

| Model | Macro score | Tests passed | Mean latency (s) | Median latency (s) | Mean cost / test (USD) | Total cost, 28 runs (USD) |
|---|---|---|---|---|---|---|
| Claude Haiku 5.5 (`global.anthropic.claude-haiku-5-5`) | 98% | 14/14 | 36 | 36 | 0.006 | 0.16 |
| Claude Sonnet 5.5 (`global.anthropic.claude-sonnet-5-5`) | 99% | 14/14 | 39 | 32 | 0.104 | 2.90 |
| Claude Opus 5.5 (`global.anthropic.claude-opus-5-5`) | 100% | 14/14 | 56 | 49 | 0.287 | 8.03 |

Score by use case:

| Use case | Claude Haiku 5.5 | Claude Sonnet 5.5 | Claude Opus 5.5 |
|---|---|---|---|
| Urban Heat Island analysis (3 tests) | 100% | 100% | 100% |
| fire analysis (2 tests) | 100% | 98% | 100% |
| satellite data retrieval (5 tests) | 100% | 100% | 100% |
| vegetation analysis (2 tests) | 92% | 98% | 100% |
| water analysis (2 tests) | 100% | 100% | 100% |

<details>
<summary>Scores of the 2 runs, mean latency and mean cost of each test</summary>

| Test | Claude Haiku 5.5 | Claude Sonnet 5.5 | Claude Opus 5.5 |
|---|---|---|---|
| `fire_01` | 1.00, 1.00 / 50s / $0.006 | 1.00, 0.90 / 46s / $0.107 | 1.00, 1.00 / 59s / $0.294 |
| `fire_02` | 1.00, 1.00 / 34s / $0.004 | 1.00, 1.00 / 43s / $0.072 | 1.00, 1.00 / 66s / $0.360 |
| `satellite_01` | 1.00, 1.00 / 24s / $0.004 | 1.00, 1.00 / 21s / $0.066 | 1.00, 1.00 / 24s / $0.133 |
| `satellite_02` | 1.00, 1.00 / 39s / $0.010 | 1.00, 1.00 / 26s / $0.104 | 1.00, 1.00 / 32s / $0.247 |
| `satellite_03` | 1.00, 1.00 / 44s / $0.003 | 1.00, 1.00 / 50s / $0.065 | 1.00, 1.00 / 75s / $0.201 |
| `satellite_04` | 1.00, 1.00 / 15s / $0.003 | 1.00, 1.00 / 16s / $0.084 | 1.00, 1.00 / 78s / $0.464 |
| `satellite_05` | 1.00, 1.00 / 19s / $0.004 | 1.00, 1.00 / 23s / $0.122 | 1.00, 1.00 / 28s / $0.150 |
| `thermal_01` | 1.00, 1.00 / 67s / $0.012 | 1.00, 1.00 / 67s / $0.196 | 1.00, 1.00 / 92s / $0.504 |
| `thermal_02` | 1.00, 1.00 / 29s / $0.006 | 1.00, 1.00 / 24s / $0.068 | 1.00, 1.00 / 30s / $0.271 |
| `thermal_03` | 1.00, 1.00 / 27s / $0.005 | 1.00, 1.00 / 25s / $0.069 | 1.00, 1.00 / 29s / $0.143 |
| `vegetation_01` | 0.70, 1.00 / 55s / $0.011 | 0.90, 1.00 / 90s / $0.255 | 1.00, 1.00 / 135s / $0.613 |
| `vegetation_02` | 1.00, 1.00 / 24s / $0.004 | 1.00, 1.00 / 26s / $0.067 | 1.00, 1.00 / 31s / $0.144 |
| `water_01` | 1.00, 1.00 / 38s / $0.005 | 1.00, 1.00 / 51s / $0.071 | 1.00, 1.00 / 50s / $0.184 |
| `water_02` | 1.00, 1.00 / 36s / $0.006 | 1.00, 1.00 / 39s / $0.104 | 1.00, 1.00 / 58s / $0.303 |
</details>

How to read the results:
- **The three models reach the same accuracy** (98% to 100%). The few points lost come from single runs of `vegetation_01`, `fire_01` and, for Haiku, the choice of the January 2026 scene: Haiku used a Sentinel-2 scene of 2 January instead of the expected Landsat 8 scene of 11 January and got a bare-soil share of 14.5% instead of about 6% (score 0.70); Sonnet guessed the wrong sensors in a caveat (Landsat 8 vs 9 instead of Landsat 7 vs 8) and did not mention scan-line gaps (0.90) and added an unverified caveat to a correct burn figure in `fire_01` (0.90). The test set is close to its ceiling: use more runs (`--runs`) or harder tests to separate the models on accuracy.
- **Cost and latency make the difference.** Per test, Haiku 5.5 costs about 1/18 of Sonnet 5.5 and 1/50 of Opus 5.5. Haiku 5.5 and Sonnet 5.5 have similar latency (median 36s and 32s), and Opus 5.5 is the slowest (median 49s).
- **Opus 5.5 is the most careful analyst.** Before the Sentinel-2 reflectance fix below, it was the only model that noticed the negative reflectances, corrected them, and returned the right NDVI and burn severity values. It scored lowest because the expected answers had been computed from the wrong data. It also prefers Landsat 8 to Landsat 7 scenes, which have scan-line gaps.
- **Haiku 5.5 is the default model** of the agent, and a good choice for periodic evaluations. Opus 5.5 is worth its cost when the data may hold problems that a careful analyst would catch.

**Sentinel-2 reflectance fix:** Earth Search harmonizes the Sentinel-2 L2A pixel values: the BOA offset of processing baseline 04.00 is already removed. The `raster:bands` metadata of the items still lists `offset: -0.1`, whatever the value of `earthsearch:boa_offset_applied`, and `stackstac` applied it a second time. As a result, `get_satellite_data` returned reflectances 0.1 too low: about a third of the red values over the `vegetation_02` farmland were negative, and the burn severities of the fire tests were wrong. `fetch_scene_bands` now drops the offset of Sentinel-2 scenes (keeping the 0.0001 scale), and the expected answers were recomputed with the fixed library.

## Extending the Agent

### Adding New Geospatial Capabilities

1. Add functions (with docstrings and type hints) to `./agent/geospatial/`
2. Export in `__init__.py` and register in the `domain_specific_code` list in `agent.py`
3. Redeploy — CDK detects code changes and rebuilds the container automatically

The agent auto-discovers function documentation via `strands-code-agent`, so new functions are immediately available to the LLM.

### Adding a New Spectral Index

1. Define an `Index` dataclass with metadata (bands, valid range, colormap, classification thresholds)
2. Write a `compute_*` function with docstring and type hints
3. Export it in `./agent/geospatial/__init__.py`
4. Register it in the `domain_specific_code` list in `./agent/geospatial_agent/agent.py`

```python
MY_INDEX = Index(
    name="My Custom Index",
    bands=["band1", "band2"],
    valid_range=(-1.0, 1.0),
    index_cmap='RdYlGn',
    classes=[
        ("Low",    (-1.0, 0.0), "#FF0000"),
        ("Medium", ( 0.0, 0.5), "#FFFF00"),
        ("High",   ( 0.5, 1.0), "#00FF00"),
    ]
)

def compute_my_index(data: xr.DataArray) -> ComputedIndex:
    """Compute My Custom Index. MY_INDEX = (band1 - band2) / (band1 + band2)"""
    bands = get_bands(data, MY_INDEX.bands)
    return ComputedIndex(
        MY_INDEX,
        safe_divide(bands['band1'] - bands['band2'], bands['band1'] + bands['band2'])
    )
```

### Adding New Satellite Sources

Add an entry to the `SATELLITES` dictionary in `satellite_data.py` with the STAC collection name, start date, and band name mappings. If the new satellite uses a different STAC server, you may need to modify `search_satellite_scenes` to support multiple servers.

### Changing the LLM Model

Edit `./agent/geospatial_agent/bedrock_models.py`. The `DEFAULT_MODEL_ID` variable controls which model is used. Each model entry includes per-token cost info for the metrics display.

## Authors
* Emilio Monti
* Ozan Cihangir
* Luis Orus

## Security

### Network Access Control

The agent requires outbound internet access to retrieve satellite imagery from external sources such as **Element84 Earth Search STAC API** (`earth-search.aws.element84.com`).

To prevent the agent from accessing unintended public domains, we recommend network level restriction of egress traffic to only the required endpoints. [AWS Network Firewall](https://docs.aws.amazon.com/network-firewall/latest/developerguide/what-is-aws-network-firewall.html) supports domain-based filtering with stateful rules, allowing you to create an HTTPS allow-list that restricts the agent's outbound traffic at the network level.

### Reporting security issues

See [CONTRIBUTING](CONTRIBUTING.md#security-issue-notifications) for more information.

## License

This library is licensed under the MIT-0 License. See the LICENSE file.
