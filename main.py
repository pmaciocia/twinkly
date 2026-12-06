"""Render a scene and play it: in a preview window, or on the lights.

    uv run main.py                         # preview two blended sweeps on a random tree
    uv run main.py --layout device --output upload
    uv run main.py --scene scenes/my_scene.json --output stream
    uv run main.py --front 90               # the front of the tree is at 90 degrees
"""

import argparse
from pathlib import Path

from device import Device, DeviceError, DeviceStream, DeviceUpload
from display import PygamePreview
from layout import Layout
from scene import Layer, SavedScene, Scene
from studio import Settings

SETTINGS_FILE = Path(__file__).parent / "studio.json"


def default_scene() -> Scene:
    """A red band sweeping bottom to top, blended with one sweeping left to right."""
    return Scene(fps=250, layers=[
        Layer(effect="sweep", frames=632, params={"order": "y", "width": 30}),
        Layer(effect="sweep", frames=632, params={"order": "x", "width": 30}),
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scene", type=Path, help="a scene saved from the web UI (default: two sweeps)")
    parser.add_argument("--layout", choices=["tree", "device"], default="tree", help="LED positions to render against")
    parser.add_argument("--seed", type=int, help="seed for the random tree and for effects")
    parser.add_argument("--front", type=float,
                        help="where the front of the tree is, in degrees (default: as set in the web UI)")
    parser.add_argument("--output", choices=["preview", "upload", "stream"], default="preview")
    parser.add_argument("--name", default="scene", help="movie name when uploading")
    args = parser.parse_args()

    device = Device()
    try:
        layout = device.layout() if args.layout == "device" else Layout.tree(seed=args.seed)
        scene = SavedScene.model_validate_json(args.scene.read_text()).scene if args.scene else default_scene()
        front = Settings.load(SETTINGS_FILE).front if args.front is None else args.front
        movie = scene.render(layout.facing(front), seed=args.seed)
        sinks = {
            "preview": lambda: PygamePreview(layout),
            "upload": lambda: DeviceUpload(device, args.name),
            "stream": lambda: DeviceStream(device),
        }
        sinks[args.output]().play(movie)
    except DeviceError as e:
        raise SystemExit(str(e))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
