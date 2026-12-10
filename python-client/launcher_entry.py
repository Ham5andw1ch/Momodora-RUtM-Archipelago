"""Register the Momodora player client in the Archipelago Launcher. The packager appends the registration import to the upstream APWorld."""
from ..LauncherComponents import Component, Type, components, launch


def launch_momodora_client(*args):
    """Start the client through Archipelago's Launcher process helper."""
    from .archipelago_client import run
    launch(run, name="MomodoraRUtMClient", args=args)


components.append(Component(
    "Momodora RUtM Client",
    func=launch_momodora_client,
    game_name=Momo4World.game,
    component_type=Type.CLIENT,
))
