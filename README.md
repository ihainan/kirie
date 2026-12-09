# Kirie

Kirie turns a single character illustration into an animated, Live2D-style puppet in the browser.
Bring a Gemini-compatible API endpoint and key, upload an image, and get a layered, rigged model with no manual steps.

## Overview

- An analysis model inspects the image and plans the layers and keypoints.
- An image model (Nano Banana 3 by default) draws each layer on its own, completing the areas hidden behind other layers.
- The backend keys out, aligns and checks every layer; the browser player deforms them with meshes for head turns, blinking, speech, breathing and hair physics.

Kirie produces its own model format and player. It does not export Live2D Cubism files.

## Getting Started

Requirements: Python 3.11 or newer, Node.js 20 or newer.

```bash
make setup   # create backend/.venv and install frontend dependencies
make dev     # backend on http://127.0.0.1:8000, frontend on http://127.0.0.1:5173
```

Open the frontend, enter the API base URL and key in Settings, and upload an image.

## Configuration

| Setting | Default | Where |
|---|---|---|
| API base URL | `https://generativelanguage.googleapis.com/v1beta` | Settings in the browser |
| API key | none | Settings in the browser; sent per request, never stored on the server |
| Image model | `gemini-nano-banana-3` | Settings in the browser |
| Analysis model | `gemini-4-neon` | Settings in the browser |
| `KIRIE_DATA_DIR` | `./data` | Backend environment; where jobs are stored |

## Documentation

- [Design](docs/design.md): pipeline, model format, player parameters, limits
- [Research probe](research/probe/): the standalone script used to validate the pipeline

## License

MIT
