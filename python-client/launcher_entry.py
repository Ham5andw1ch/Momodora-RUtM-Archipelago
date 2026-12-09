"""Launcher registration appended to the upstream momo4 world initializer."""
from ..LauncherComponents import Component, Type, components, launch


def launch_momodora_client(*args):
    from .archipelago_client import run
    launch(run, name="MomodoraRUtMClient", args=args)


components.append(Component(
    "Momodora RUtM Client",
    func=launch_momodora_client,
    game_name=Momo4World.game,
    component_type=Type.CLIENT,
))
