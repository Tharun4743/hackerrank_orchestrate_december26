import json
import os
import threading
import time
from typing import Any, Dict, Optional

from google import genai
from google.genai import types


class MediaInspector:
    """Inspects local ad media (images/videos) via Gemini multimodal and caches descriptions."""

    def __init__(self, dataset_dir: str = "dataset", cache_path: str = "code/media_cache.json", model: str = "gemini-3.5-flash-lite"):
        self.dataset_dir = dataset_dir
        self.cache_path = cache_path
        self.model = model
        self._lock = threading.Lock()
        self._cache: Dict[str, str] = self._load_cache()
        self.client = genai.Client()
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}

    def _load_cache(self) -> Dict[str, str]:
        if os.path.exists(self.cache_path):
            try:
                with open(self.cache_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def _save_cache(self) -> None:
        os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
        with open(self.cache_path, "w", encoding="utf-8") as f:
            json.dump(self._cache, f, indent=2)

    def inspect(self, media_path: str) -> str:
        if not media_path:
            return ""
        with self._lock:
            if media_path in self._cache:
                return self._cache[media_path]

        full_path = os.path.join(self.dataset_dir, media_path)
        if not os.path.exists(full_path):
            return f"[Media file not found: {media_path}]"

        ext = os.path.splitext(full_path)[1].lower()
        try:
            if ext in (".png", ".jpg", ".jpeg", ".webp"):
                mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
                with open(full_path, "rb") as f:
                    data = f.read()
                part = types.Part.from_bytes(data=data, mime_type=mime)
                prompt = (
                    "Describe this ad image concisely for a marketing analyst. "
                    "Include key visual subjects, text overlays, offer/CTA, background, and any details that could affect ad performance."
                )
                resp = self.client.models.generate_content(
                    model=self.model,
                    contents=[part, prompt],
                )
            elif ext in (".mp4", ".mov", ".webm"):
                uploaded = self.client.files.upload(file=full_path)
                while uploaded.state.name == "PROCESSING":
                    time.sleep(2)
                    uploaded = self.client.files.get(name=uploaded.name)
                prompt = (
                    "Describe this ad video concisely with exact timestamps (MM:SS-MM:SS) for each scene. "
                    "Note the opening scene, when the product/demo/offer appears, any text overlays, audio/voiceover, and the closing CTA."
                )
                resp = self.client.models.generate_content(
                    model=self.model,
                    contents=[uploaded, prompt],
                )
            else:
                return f"[Unsupported media format: {media_path}]"

            text = (resp.text or "").strip()
            um = getattr(resp, "usage_metadata", None)
            with self._lock:
                if um:
                    self.usage["calls"] += 1
                    self.usage["input_tokens"] += getattr(um, "prompt_token_count", 0) or 0
                    self.usage["output_tokens"] += getattr(um, "candidates_token_count", 0) or 0
                self._cache[media_path] = text
                self._save_cache()
            return text
        except Exception as e:
            return f"[Media inspection error for {media_path}: {e}]"
