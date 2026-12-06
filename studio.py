"""Studio: the web UI's working state.

Holds the layout being previewed and where its front is, the most recent
rendered previews (so "upload" sends exactly what was previewed), the saved
scenes and the design library. Everything lives under one data folder:

    scenes/*.json     saved scenes
    library/*.json    designs saved from the designer
    studio.json       settings (the front of the tree)
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError

from designs import BUILTIN_DESIGNS, BUILTIN_NAMES, Design
from layout import Layout
from movie import Movie
from scene import SavedScene, Scene

Item = TypeVar("Item", SavedScene, Design)


class Settings(BaseModel):
    front: float = 0.0  # degrees, see Layout.facing

    @classmethod
    def load(cls, path: Path) -> Settings:
        try:
            return cls.model_validate_json(path.read_text())
        except (OSError, ValidationError):
            return cls()

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2))


class Shelf(Generic[Item]):
    """A folder of named JSON items, one file per name."""

    def __init__(self, folder: Path, model: type[Item]):
        self.folder, self.model = folder, model

    def items(self) -> list[Item]:
        """Items by file name. Files that no longer validate are skipped."""
        found = []
        for path in sorted(self.folder.glob("*.json")):
            try:
                found.append(self.model.model_validate_json(path.read_text()))
            except ValidationError:
                continue
        return found

    def save(self, item: Item):
        self.folder.mkdir(parents=True, exist_ok=True)
        self._path(item.name).write_text(json.dumps(item.model_dump(), indent=2))

    def delete(self, name: str):
        self._path(name).unlink(missing_ok=True)

    def _path(self, name: str) -> Path:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
        if not slug:
            raise ValueError("Names need at least one letter or digit")
        return self.folder / f"{slug}.json"


class Studio:
    def __init__(self, data_dir: Path, layout: Layout | None = None, layout_source="tree", previews_kept=2):
        self.layout = layout or Layout.tree(seed=1)
        self.layout_source = layout_source
        self._scenes = Shelf(data_dir / "scenes", SavedScene)
        self._designs = Shelf(data_dir / "library", Design)
        self._settings_path = data_dir / "studio.json"
        self._settings = Settings.load(self._settings_path)
        self._previews: dict[str, Movie] = {}
        self._previews_kept = previews_kept

    # --- layout ---

    def use_layout(self, layout: Layout, source: str):
        """Switch layout. Previews rendered for the old one can no longer be uploaded."""
        self.layout, self.layout_source = layout, source
        self._previews.clear()

    @property
    def front(self) -> float:
        return self._settings.front

    def set_front(self, degrees: float):
        """Where the front of the tree is (see Layout.facing). Saved for next time."""
        self._settings.front = degrees % 360
        self._settings.save(self._settings_path)

    # --- previews ---

    def preview(self, scene: Scene) -> tuple[str, Movie]:
        """Render `scene` against the current layout, turned to face its front, and keep
        it for upload. Returns (preview id, movie)."""
        movie = scene.render(self.layout.facing(self.front))
        preview_id = uuid.uuid4().hex
        self._previews[preview_id] = movie
        while len(self._previews) > self._previews_kept:
            del self._previews[next(iter(self._previews))]
        return preview_id, movie

    def previewed(self, preview_id: str) -> Movie | None:
        return self._previews.get(preview_id)

    # --- saved scenes ---

    def saved_scenes(self) -> list[SavedScene]:
        return self._scenes.items()

    def save_scene(self, saved: SavedScene):
        self._scenes.save(saved)

    def delete_scene(self, name: str):
        self._scenes.delete(name)

    # --- design library ---

    def designs(self) -> list[Design]:
        """The library: built-in designs first, then saved ones."""
        saved = [d for d in self._designs.items() if d.name.casefold() not in BUILTIN_NAMES]
        return [*BUILTIN_DESIGNS, *saved]

    def save_design(self, design: Design):
        self._refuse_builtin(design.name, "replace")
        design = design.model_copy(update={"builtin": False, "layer": design.layer.model_copy(update={"design": design.name})})
        self._designs.save(design)

    def delete_design(self, name: str):
        self._refuse_builtin(name, "delete")
        self._designs.delete(name)

    @staticmethod
    def _refuse_builtin(name: str, action: str):
        if name.casefold() in BUILTIN_NAMES:
            raise ValueError(f'"{name}" is a built-in design and can\'t be {action}d; pick another name')
