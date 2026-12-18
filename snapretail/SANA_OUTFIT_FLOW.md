# Design Your Outfit: Sana generation + try-on + Send to Designer

Flow: **Generate My Outfit** -> Sana image preview -> **Try It On** (camera photo + existing IDM-VTON provider) -> **Retry Try-On / Continue** -> **Send to Designer**.
Nothing is stored until Send to Designer.

## Setup
1. `pip install -r requirements-web.txt` (gradio_client is already listed).
2. In `.env` set `HF_TOKEN` (server-side only) and keep the `SANA_*` defaults from `.env.example`. IDM-VTON still uses the existing `TRYON_*` settings.
3. Restart the app: the schema migration runs on startup (3 nullable columns on `custom_orders`, `custom_order_files.file_kind` widened to allow `generated`/`tryon`).

## Sana hosted-inference facts (verified from the public Space source, not by a live call)
- Space `Efficient-Large-Model/SanaSprint`, ZeroGPU, endpoint `/infer(prompt, model_size, seed, randomize_seed, width, height, guidance_scale, num_inference_steps) -> (image, seed)`.
- **Text-to-image only.** No image input exists, so reference images cannot guide generation; they are saved for the designer.
- ZeroGPU queues and per-account quotas apply; failures surface as a friendly "unavailable" message.

## Changes
- `ai/sana_client.py` (new), `config.py` (`SanaConfig`), `.env.example`
- `web/main.py`: `POST /api/custom-orders/generate`, `POST /api/custom-orders/tryon`; `POST /api/custom-orders` accepts optional `generated_garment`, `tryon_result`, `generation_prompt`; media route serves `generated`/`tryon`
- `database/repository.py`: migration + `create_custom_order` stores files in one transaction
- `web/static/{index.html,app.js,style.css}`: preview/try-on panel, button now "Generate My Outfit"; admin and designer cards show the generated garment and try-on
- `tests/test_sana_outfit_flow.py`

## Known limits
- IDM-VTON is built for tops/dresses; sarees, lehengas and gowns may look wrong (the UI says so).
- Rotate any Hugging Face token that was ever in a shared `.env`.
