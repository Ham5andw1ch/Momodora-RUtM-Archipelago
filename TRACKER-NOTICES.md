# Momodora RUtM Archipelago Tracker notices

The browser interface was written for Momodora RUtM Archipelago. PopTracker informed
its feature design. We credit anonymous-heap for their work on the Castlevania:
Aria of Sorrow randomizer, which inspired this tracker.

We credit Sassyvania for their work on the [Momodora RUtM Maptracker
pack](https://github.com/sassyvania/Momodora-Reverie-Under-the-Moonlight-Maptracker/tree/a194b709fd57d96e2209f8adee627f797e65d1ab),
from which the browser's vector map pieces are derived. The map depicts
Momodora: Reverie Under the Moonlight by Bombservice.

The bundled AP check coordinate table uses locations from Sassyvania’s pack and
room positions cross-referenced with kickerntaru’s
[100% Full Map with Items](https://steamcommunity.com/sharedfiles/filedetails/?id=642031075)
and the Momodora 1.07 room IDs used by the existing bridge.

The application uses Ordinary Magician’s Momodora APWorld for zone topology,
location metadata, and reachability rules. The APWorld is distributed under the
MIT license included as `momo4/LICENSE`.

The tracker calls the installed Archipelago runtime and the aiohttp
dependency. It distributes no copies of those libraries.
