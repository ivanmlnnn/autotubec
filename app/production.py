"""Production entrypoint that enables the cinematic Blender look-dev stack."""
from app import auto
from blender import film
from blender import lookdev

_original_build = film.build
_original_setup_scene = film.setup_scene


def _build_with_lookdev(setting):
    result = _original_build(setting)
    lookdev.decorate_scene(setting)
    return result


def _setup_with_lookdev(width, height):
    scene = _original_setup_scene(width, height)
    lookdev.configure_scene(scene)
    return scene


film.build = _build_with_lookdev
film.setup_scene = _setup_with_lookdev


if __name__ == "__main__":
    auto.main()
