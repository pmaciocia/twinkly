"""Studio: the web UI's working state.

Holds the layout being previewed, the most recent rendered previews (so
"upload" sends exactly what was previewed) and the saved scenes on disk.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from pydantic import ValidationError

from layout import Layout
from movie import Movie
from scene import SavedScene, Scene


class Studio:
    def __init__(self, scenes_dir: Path, layout: Layout | None = None, layout_source="tree", previews_kept=2):
        self.scenes_dir = scenes_dir
        self.layout = layout or Layout.tree(seed=1)
        self.layout_source = layout_source
        self._previews: dict[str, Movie] = {}
        self._previews_kept = previews_kept

    def use_layout(self, layout: Layout, source: str):
        """Switch layout. Previews rendered for the old one can no longer be uploaded."""
        self.layout, self.layout_source = layout, source
        self._previews.clear()

    def preview(self, scene: Scene) -> tuple[str, Movie]:
        """Render `scene` against the current layout and keep it for upload. Returns (preview id, movie)."""
        movie = scene.render(self.layout)
        preview_id = uuid.uuid4().hex
        self._previews[preview_id] = movie
        while len(self._previews) > self._previews_kept:
            del self._previews[next(iter(self._previews))]
        return preview_id, movie

    def previewed(self, preview_id: str) -> Movie | None:
        return self._previews.get(preview_id)

    def saved_scenes(self) -> list[SavedScene]:
        """Saved scenes by file name. Files that no longer validate are skipped."""
        scenes = []
        for path in sorted(self.scenes_dir.glob("*.json")):
            try:
                scenes.append(SavedScene.model_validate_json(path.read_text()))
            except ValidationError:
                continue
        return scenes

    def save_scene(self, saved: SavedScene):
        self.scenes_dir.mkdir(parents=True, exist_ok=True)
        self._path(saved.name).write_text(json.dumps(saved.model_dump(), indent=2))

    def delete_scene(self, name: str):
        self._path(name).unlink(missing_ok=True)

    def _path(self, name: str) -> Path:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
        if not slug:
            raise ValueError("Scene names need at least one letter or digit")
        return self.scenes_dir / f"{slug}.json"
