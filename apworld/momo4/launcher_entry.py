"""Register the Momodora player client in the Archipelago Launcher. The world initializer calls this module once it has defined the game name."""
from ..LauncherComponents import Component, Type, components, launch


def launch_momodora_client(*args):
    """Start the client through Archipelago's Launcher process helper."""
    from .archipelago_client import run
    launch(run, name="MomodoraRUtMClient", args=args)


def register_launcher_client(game_name):
    """Offer the player client when Archipelago opens a room for this game."""
    components.append(Component(
        "Momodora RUtM Client",
        func=launch_momodora_client,
        game_name=game_name,
        component_type=Type.CLIENT,
    ))
