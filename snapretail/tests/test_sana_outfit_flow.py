"""Offline tests for the Sana generation client (stubbed gradio_client; no network)."""
import io, sys, time, types, unittest
from pathlib import Path
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ai import sana_client  # noqa: E402


def _png(tmp, name="out.webp"):
    p = Path(tmp) / name
    Image.new("RGB", (64, 80), (156, 49, 80)).save(p, format="WEBP")
    return str(p)


def _install_fake(predict):
    mod = types.ModuleType("gradio_client")
    calls = {}

    class Client:
        def __init__(self, space, token=None, verbose=False):
            calls["init"] = (space, token)
        def predict(self, *a, **k):
            calls["args"], calls["kwargs"] = a, k
            return predict(*a, **k)

    mod.Client = Client
    sys.modules["gradio_client"] = mod
    return calls


class PromptTests(unittest.TestCase):
    def test_prompt_contains_all_fields(self):
        p = sana_client.build_prompt("Lehenga", "#9c3150", "Silk", "Royal", "Kundan", "Zari", "short sleeves")
        for t in ("Lehenga", "#9c3150", "Silk", "Royal", "Kundan", "Zari", "short sleeves", "no person"):
            self.assertIn(t, p)

    def test_none_values_omitted(self):
        p = sana_client.build_prompt("Dress", "red", "Cotton", "Minimal", "None", "None")
        self.assertNotIn("embroidery", p.split(". Professional")[0])
        self.assertNotIn("embellished", p)


class ClientTests(unittest.TestCase):
    def test_success_returns_jpeg_and_seed_and_uses_token(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = _png(tmp)
            calls = _install_fake(lambda *a, **k: (path, 1234))
            img, seed = sana_client.generate_garment_image("a red silk saree")
            self.assertEqual(seed, 1234)
            self.assertEqual(Image.open(io.BytesIO(img)).format, "JPEG")
            self.assertEqual(calls["kwargs"]["api_name"], "/infer")
            self.assertEqual(calls["args"][0], "a red silk saree")
            self.assertEqual(calls["args"][1], "1.6B")

    def test_failure_is_sanitized(self):
        def boom(*a, **k):
            raise RuntimeError("secret hf_ABC123 quota exceeded")
        _install_fake(boom)
        with self.assertRaises(sana_client.SanaError) as cm:
            sana_client.generate_garment_image("x")
        self.assertNotIn("hf_ABC123", str(cm.exception))

    def test_timeout(self):
        _install_fake(lambda *a, **k: time.sleep(2))
        object.__setattr__(sana_client.settings.sana, "request_timeout_sec", 0.2)
        try:
            with self.assertRaises(sana_client.SanaError) as cm:
                sana_client.generate_garment_image("x")
            self.assertIn("too long", str(cm.exception))
        finally:
            object.__setattr__(sana_client.settings.sana, "request_timeout_sec", 120.0)

    def test_bad_response(self):
        _install_fake(lambda *a, **k: ("/nonexistent/file.webp", 1))
        with self.assertRaises(sana_client.SanaError):
            sana_client.generate_garment_image("x")

    def test_disabled_when_space_blank(self):
        object.__setattr__(sana_client.settings.sana, "space_id", "")
        try:
            self.assertFalse(sana_client.sana_available())
            with self.assertRaises(sana_client.SanaError):
                sana_client.generate_garment_image("x")
        finally:
            object.__setattr__(sana_client.settings.sana, "space_id", "Efficient-Large-Model/SanaSprint")


if __name__ == "__main__":
    unittest.main()
