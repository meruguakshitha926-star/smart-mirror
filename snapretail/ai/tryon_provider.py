"""
ai/tryon_provider.py

NEW FILE â€” Step D of the Virtual Try-On upgrade (Realistic AI Try-On).

Calls a PRETRAINED image-based virtual try-on model (CatVTON /
IDM-VTON) running on a FREE external GPU endpoint. Nothing in this
file, or anywhere else in SnapRetail, runs a diffusion model locally â€”
this project targets a laptop with only Intel integrated graphics and
no CUDA GPU, and heavy local inference would freeze it. No paid API is
used or required (see config.RealisticTryOnConfig â€” no API key is
billed; an optional free Hugging Face account token is only needed if
your chosen Space requires sign-in).

Provider abstraction:
  - get_provider() reads settings.realistic_tryon and returns a
    ready-to-use provider, or None if no endpoint has been configured
    (blank TRYON_SPACE_ID). Callers MUST treat None (and any
    TryOnProviderError) as "temporarily unavailable" and continue
    without crashing â€” the Live AR Preview from Step C keeps working
    either way.
  - Swapping to a different free endpoint later, or your own deployed
    Space, is a .env change only (TRYON_SPACE_ID and friends) â€” no
    code in web/main.py or the frontend ever hard-codes a URL.

Current backend: "gradio_space" â€” calls any public/community Hugging
Face Space that exposes an IDM-VTON- or CatVTON-style Gradio API,
using the official `gradio_client` package (free, MIT-licensed,
maintained by the Gradio project â€” it handles the queueing/upload
protocol so this file doesn't have to reimplement that by hand).

IMPORTANT â€” verify against your chosen Space before relying on this:
every public Gradio Space's exact input schema (parameter names,
order, and whether the "human" image is a plain image or a newer
{"background": ..., "layers": ..., "composite": ...} editor dict) can
differ between forks and Gradio versions. Check yours at:

    https://huggingface.co/spaces/<space_id>?view=api

and adjust the settings in .env (TRYON_SPACE_API_NAME,
TRYON_HUMAN_IMAGE_AS_EDITOR_DICT) to match â€” no code change needed for
those two. This file fails soft regardless: any schema mismatch,
timeout, or offline Space surfaces as TryOnProviderError, which the
/api/tryon/realistic route turns into a friendly "temporarily
unavailable" response rather than a crash or a 500.
"""

from __future__ import annotations

import concurrent.futures
import tempfile
from pathlib import Path
from typing import Optional

from config import settings
from utils.logger import get_logger

logger = get_logger("tryon_provider")


class TryOnProviderError(Exception):
    """Raised for any Realistic Try-On failure: not configured,
    unreachable, timed out, or an unexpected response shape. Always
    caught by the route and turned into a shopper-friendly message â€”
    never a raw 500, never a crash."""


class BaseTryOnProvider:
    """Every provider backend implements this one method. Swapping
    backends (adding a second free option later) means adding a new
    subclass here and one branch in get_provider() â€” nothing else in
    the app needs to change."""

    def generate(self, person_bytes: bytes, garment_bytes: bytes, category: str) -> bytes:
        raise NotImplementedError


class GradioSpaceTryOnProvider(BaseTryOnProvider):
    """Calls a public/community Hugging Face Space running an
    IDM-VTON/CatVTON-style Gradio demo, via the free `gradio_client`
    package (added to requirements-web.txt)."""

    def __init__(self, cfg) -> None:
        self._cfg = cfg
        self._client = None  # created lazily, on first real use

    def _get_client(self):
        # Imported lazily so the rest of the app has no hard dependency
        # on gradio_client unless Realistic Try-On is actually configured
        # (keeps this optional, matching "no unnecessary dependencies").
        from gradio_client import Client

        if self._client is None:
            logger.info("Connecting to Realistic Try-On Space: %s", self._cfg.space_id)
            self._client = Client(
                self._cfg.space_id,
                token=self._cfg.hf_token or None,
                verbose=False,
            )
        return self._client

    def generate(self, person_bytes: bytes, garment_bytes: bytes, category: str) -> bytes:
        from gradio_client import handle_file

        tmp_dir = Path(tempfile.mkdtemp(prefix="snapretail_tryon_"))
        person_path = tmp_dir / "person.jpg"
        garment_path = tmp_dir / "garment.jpg"
        try:
            person_path.write_bytes(person_bytes)
            garment_path.write_bytes(garment_bytes)

            client = self._get_client()
            human_image = (
                {"background": handle_file(str(person_path)), "layers": [], "composite": None}
                if self._cfg.human_image_as_editor_dict
                else handle_file(str(person_path))
            )
            description = self._cfg.garment_description or f"a {category}"

            def _call():
                return client.predict(
                    human_image,
                    handle_file(str(garment_path)),
                    description,
                    self._cfg.auto_mask,
                    self._cfg.auto_crop,
                    self._cfg.denoise_steps,
                    self._cfg.seed,
                    api_name=self._cfg.api_name,
                )

            # gradio_client's predict() is a blocking call with no
            # built-in timeout, and a sleeping/overloaded Space can
            # hang far longer than any shopper should wait â€” enforce
            # a hard timeout here (project requirement: "add request
            # timeouts").
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(_call)
                try:
                    result = future.result(timeout=self._cfg.request_timeout_sec)
                except concurrent.futures.TimeoutError as exc:
                    raise TryOnProviderError(
                        "The realistic try-on service is taking too long to respond. "
                        "Please try again in a moment."
                    ) from exc

            output_path = self._extract_image_path(result)
            if not output_path or not Path(output_path).exists():
                raise TryOnProviderError("The try-on service returned an unexpected response.")
            return Path(output_path).read_bytes()

        except TryOnProviderError:
            raise
        except Exception as exc:
            logger.exception("Realistic try-on provider call failed")
            raise TryOnProviderError("Realistic Try-On is temporarily unavailable.") from exc
        finally:
            person_path.unlink(missing_ok=True)
            garment_path.unlink(missing_ok=True)
            try:
                tmp_dir.rmdir()
            except OSError:
                pass  # gradio_client may have left its own downloaded output file in here

    @staticmethod
    def _extract_image_path(result) -> Optional[str]:
        """Gradio predict() results vary by Space: a bare file-path
        string, a dict with a 'path'/'image'/'name' key (a Gradio
        FileData-style payload), or a tuple/list of outputs (the
        generated image is usually first). Handle the common shapes
        rather than assuming just one."""
        if result is None:
            return None
        if isinstance(result, str):
            return result
        if isinstance(result, dict):
            return result.get("path") or result.get("image") or result.get("name")
        if isinstance(result, (list, tuple)) and result:
            return GradioSpaceTryOnProvider._extract_image_path(result[0])
        return None


def get_provider() -> Optional[BaseTryOnProvider]:
    """Returns a ready-to-use provider, or None if Realistic Try-On
    isn't configured. None is an expected, normal state (not an
    error) until TRYON_SPACE_ID is set in .env â€” callers show
    "temporarily unavailable" in that case, they never crash."""
    cfg = settings.realistic_tryon
    if not cfg.enabled or not cfg.space_id.strip():
        return None
    if cfg.backend == "gradio_space":
        return GradioSpaceTryOnProvider(cfg)
    logger.warning("Unknown TRYON_BACKEND %r â€” Realistic Try-On disabled.", cfg.backend)
    return None

