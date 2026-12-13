// The Memory Bridge's view of one Steam 1.07 process. This file owns process access,
// snapshots, and inventory transactions. The other GameMemory files handle shops and
// pickup presentation.

using System;
using System.ComponentModel;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace Momodora.Memory
{
    public sealed partial class GameMemory : IDisposable
    {
        private readonly SafeProcessHandle handle;
        private readonly long moduleBase;
        private readonly bool writable;

        private GameMemory(SafeProcessHandle handle, long moduleBase, bool writable, int processId)
        {
            this.handle = handle;
            this.moduleBase = moduleBase;
            this.writable = writable;
            ProcessId = processId;
        }

        // Check the executable layout before exposing version-specific addresses to callers.
        public static GameMemory Attach(bool writable, int? processId = null)
        {
            if (Environment.OSVersion.Platform != PlatformID.Win32NT)
                throw new PlatformNotSupportedException("Attach from Windows or a Windows runtime under Wine.");

            var processes = Process.GetProcessesByName("MomodoraRUtM");
            try
            {
                var matching = processes.Where(candidate => !processId.HasValue || candidate.Id == processId.Value).ToArray();
                if (matching.Length != 1)
                    throw new InvalidOperationException("Start exactly one Momodora: Reverie Under the Moonlight process.");

                var process = matching[0];
                var module = process.MainModule;
                // GameMonitor selects the Steam 1.07 layout using the loaded PE
                // image size. This is a layout selector, with narrower type and
                // expected-value checks at the risky write sites below.
                if (module.ModuleMemorySize != 40222720)
                    throw new InvalidOperationException("Unsupported game build. Expected Momodora 1.07.");

                const uint processVmRead = 0x0010;
                const uint processVmWrite = 0x0020;
                const uint processVmOperation = 0x0008;
                const uint synchronize = 0x00100000;
                var access = processVmRead | synchronize;
                if (writable)
                    access |= processVmWrite | processVmOperation;

                var handle = OpenProcess(access, false, process.Id);
                if (!handle.IsInvalid)
                    return new GameMemory(handle, module.BaseAddress.ToInt64(), writable, process.Id);

                var error = Marshal.GetLastWin32Error();
                handle.Dispose();
                throw new Win32Exception(error, "Could not open the Momodora process.");
            }
            finally
            {
                foreach (var process in processes)
                    process.Dispose();
            }
        }

        // Process attachment and read-only state observations.
        public int ProcessId { get; }
        public bool IsRunning
        {
            get
            {
                const uint waitTimeout = 258;
                var result = WaitForSingleObject(handle, 0);
                if (result == uint.MaxValue)
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Could not check the Momodora process.");
                return result == waitTimeout;
            }
        }

        // GameMonitor reads these GameMaker real-valued flags from the short
        // global-state path. SaveState() follows that path farther into loaded
        // save data. Room is separate: GameMonitor reads it as a direct Int32.
        public bool InConversation => ReadDouble(Follow(0x2379600, 0x0, 0x4) + 0x670) != 0;
        public bool InventoryOpen => ReadDouble(Follow(0x2379600, 0x0, 0x4) + 0xAD0) != 0;
        public bool InGame => ReadDouble(Follow(0x2379600, 0x0, 0x4) + 0x790) != 0;
        public int Room => ReadInt32(moduleBase + 0x237C360);
        public double SaveCount => ReadDouble(SaveState());
        public double DeathCount => ReadDouble(Follow(0x2371EA8, 0x4) + 0x530);

        // The upstream Munny pointer uses the short global-state path. The live
        // wallet can change between bell saves, so pair it with life and save
        // observations before restoring an Archipelago balance.
        private long MunnyAddress() => Follow(0x2379600, 0x0, 0x4) + 0x540;

        // Convert the GameMaker numeric value to the integer supported by room storage.
        private int ReadMunny()
        {
            var balance = ReadDouble(MunnyAddress());
            if (double.IsNaN(balance) || balance < 0 || balance > int.MaxValue || balance != Math.Truncate(balance))
                throw new InvalidOperationException("Unexpected munny balance.");
            return (int)balance;
        }

        // Pair the current balance with a death counter for guarded restores.
        public string ObserveMunny()
        {
            if (!InGame || ReadDouble(Follow(0x2371EA8, 0x4)) <= 0)
                return "";
            return $"{ReadMunny()}|{DeathCount:R}";
        }

        // Clear the shared pickup and door flag only when the diagnostic snapshot still matches.
        public bool ClearGardenKeyFlag(int expectedProcess, double expectedSaves, double expectedDeaths, int expectedRoom,
            Action<string> audit = null)
        {
            if (!writable)
                throw new InvalidOperationException("Start the memory bridge with --write to clear the Garden Key flag.");
            RequireLoadedSave();
            if (InConversation || InventoryOpen)
                throw new InvalidOperationException("Close menus and conversations before changing the Garden Key flag.");

            var state = SaveState();
            var room = Room;
            var deaths = DeathCount;
            var saves = ReadDouble(state);
            if (expectedProcess != ProcessId || expectedRoom != room || expectedSaves != saves || expectedDeaths != deaths)
                throw new InvalidOperationException("The live game changed since the Garden Key flag was observed. Observe it again.");

            var flag = Sources107.Address(this, 4);
            var before = ReadDouble(flag);
            if (before != 1)
                throw new InvalidOperationException("The Garden Key flag is not checked.");

            var changes = new List<MemoryChange>();
            QueueDouble(changes, flag, 0);
            if (InConversation || InventoryOpen || !InGame || SaveState() != state || Room != room ||
                ProcessId != expectedProcess || ReadDouble(state) != saves || DeathCount != deaths ||
                !MatchesMemory(changes))
                throw new InvalidOperationException("The game changed while preparing the Garden Key flag update. Try again.");

            audit?.Invoke($"prepared Garden Key flag room={room} saves={saves:R} deaths={deaths:R} " +
                $"process={ProcessId} {changes[0].Describe()}");
            ApplyChanges(changes, 37, audit);
            audit?.Invoke($"cleared Garden Key flag room={room} saves={saves:R} deaths={deaths:R} process={ProcessId}");
            return true;
        }

        // Compare the live balance and save markers before applying a requested replacement.
        public bool RestoreMunny(int expected, double deaths, int balance, int? process = null, double? saves = null)
        {
            if (!writable || expected < 0 || balance < 0 || !InGame || InConversation)
                return false;
            var address = MunnyAddress();
            var player = Follow(0x2371EA8, 0x4);
            if (ReadDouble(player) <= 0 || ReadDouble(player + 0x530) != deaths ||
                (process.HasValue && process.Value != ProcessId) || (saves.HasValue && saves.Value != SaveCount) ||
                ReadDouble(address) != expected || address != MunnyAddress() || !InGame || InConversation)
                return false;
            Write(address, BitConverter.GetBytes((double)balance));
            return true;
        }

        // Resolve the source ID through the versioned map before reading its game value.
        public double ReadSource(int source)
        {
            RequireLoadedSave();
            return ReadDouble(Sources107.Address(this, source));
        }

        // Read the active item IDs using the bounds of the game's allocated array.
        public double[] ReadInventory()
        {
            RequireLoadedSave();
            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            return ReadInventory(start, ReadInt32(header + 4), InventoryCapacity(start));
        }

        // Inventory and equipment are separate containers. The five equipped
        // item IDs include three active slots with a parallel uses array. The
        // other two have no corresponding entry in the active uses array.
        private const int EquipmentSlotCount = 5;
        private const int ActiveSlotCount = 3;
        private const double UnlimitedUses = -1;

        // GameMonitor follows two sibling list headers. Both have a count at
        // +0x04 and a pointer to 16-byte GameMaker values at +0x0C. Item ID
        // i and uses value i form one logical inventory entry.
        private long InventoryUsesHeader() => Follow(0x23782DC, 0x1b0);

        // The live active-use array is a separate copy of the remaining uses.
        // A correction to the inventory list alone leaves equipped uses stale.
        private long EquippedUsesSlots() => PlayerArray(0xc60, ActiveSlotCount);

        private long EquipmentSlots() => PlayerArray(0x560, EquipmentSlotCount);

        // A GameMaker array value points to an array object, whose +0x04 points
        // to a dimension record. That record starts with the length and has
        // the element pointer at +0x04. Check the outer tag and dimension first.
        private long PlayerArray(int offset, int length)
        {
            var player = Follow(0x2371EA8, 0x4);
            var equipment = player + offset;
            const int arrayKind = 2;
            if (ReadInt32(equipment + 12) != arrayKind)
                throw new InvalidOperationException("The game has not initialized its equipment array.");

            var array = ReadPointer(equipment);
            var dimension = ReadPointer(array + 4);
            if (ReadInt32(dimension) != length)
                throw new InvalidOperationException("Unexpected equipment slot count.");
            return ReadPointer(dimension + 4);
        }

        public double[] ReadEquipment()
        {
            RequireLoadedSave();
            return ReadEquipment(EquipmentSlots());
        }

        private double[] ReadEquipment(long slots)
        {
            var equipment = Read(slots, EquipmentSlotCount * 16);
            var items = new double[EquipmentSlotCount];
            for (int i = 0; i < items.Length; i++)
            {
                if (BitConverter.ToInt32(equipment, i * 16 + 12) != 0)
                    throw new InvalidOperationException("Unexpected equipment item type.");
                items[i] = BitConverter.ToDouble(equipment, i * 16);
            }
            return items;
        }

        // Produce an audit snapshot that can explain the next reconciliation decision.
        public string ObserveInventory()
        {
            RequireLoadedSave();
            var state = SaveState();
            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            var count = ReadInt32(header + 4);
            var items = ReadInventory(start, count, InventoryCapacity(start));
            return $"room={Room} saves={ReadDouble(state):R} deaths={DeathCount:R} " +
                $"state=0x{state:X} inventory=0x{start:X} " +
                $"items=[{string.Join(",", items)}] equipment=[{string.Join(",", ReadEquipment())}] " +
                $"kinds=[{string.Join(",", Enumerable.Range(0, count).Select(index => ReadInt32(start + index * 16 + 12)))}] " +
                $"crests={ReadDouble(state + 0x5f0):R} bugs={ReadDouble(state + 0x3C0):R} " +
                $"vitality={ReadDouble(state + 0xAE0):R} bellflower={ReadDouble(state + 0x3f0):R} " +
                $"passiflora={ReadDouble(state + 0x9d0):R} missive={ReadDouble(state + 0x400):R}";
        }

        // Serialize a polling sample in the field order expected by Python Snapshot.parse.
        public string ObserveGameplay(bool includeMunny = false)
        {
            RequireLoadedSave();
            int room = Room;
            var state = SaveState();
            var baseState = Follow(0x2379600, 0x0, 0x4);
            var player = Follow(0x2371EA8, 0x4);
            var checkedSources = CheckedFieldSources(state);
            var roomSources = FieldSources.Where(id => Sources107.IsInRoom(id, room));
            var saves = ReadDouble(state);
            var deaths = ReadDouble(player + 0x530);
            var health = ReadDouble(player);
            var munny = includeMunny && health > 0 ? $"|{ReadMunny()}" : "";
            if (includeMunny && (ReadDouble(state) != saves || ReadDouble(player + 0x530) != deaths))
                throw new InvalidOperationException("The game saved or respawned during observation. Try again.");
            return $"{room}|{saves:R}|{deaths:R}|{health:R}|" +
                $"{ReadDouble(baseState + 0xAC0):R}|{ReadDouble(baseState + 0x670) != 0}|" +
                $"{string.Join(",", checkedSources)}|{ReadDouble(state + 0xD0):R}|{string.Join(",", roomSources)}|{ReadDouble(state + 0x760):R}|{ProcessId}{munny}";
        }

        private static readonly int[] FieldSources =
            Enumerable.Range(0, 83).Where(id => !Sources107.IsShop(id)).ToArray();

        private IEnumerable<int> CheckedFieldSources(long state)
        {
            var flags = Read(state, FieldSources.Max(Sources107.FieldOffset) + sizeof(double));
            return FieldSources.Where(id => BitConverter.ToDouble(flags, Sources107.FieldOffset(id)) == 1);
        }

        // Reject Save Sync writes if the game process, save, life, or pickup flags have changed.
        private bool MatchesInventoryGuard(long state, string guard)
        {
            if (guard == null)
                return true;
            var player = Follow(0x2371EA8, 0x4);
            return ReadDouble(player) > 0 && guard ==
                $"{ProcessId}|{ReadDouble(state):R}|{ReadDouble(player + 0x530):R}|{string.Join(",", CheckedFieldSources(state))}";
        }

        // Apply the requested death only while the game is still in the room that triggered it.
        public void KillPlayer(int expectedRoom)
        {
            RequireWritableSave();
            if (Room != expectedRoom)
                throw new InvalidOperationException("The game changed rooms before the death could be applied.");
            var health = Follow(0x2371EA8, 0x4);
            if (ReadDouble(health) > 0)
                Write(health, BitConverter.GetBytes(0.0));
        }

        // Enforce write mode and a loaded save outside blocking dialogue.
        private void RequireWritableSave()
        {
            if (!writable)
                throw new InvalidOperationException("Start the memory bridge with --write.");
            RequireLoadedSave();
            if (InConversation)
                throw new InvalidOperationException("Wait until the conversation or shop is closed.");
        }

        // All item IDs exposed by the APWorld except Final Boss Clear, which is an event.
        private static readonly HashSet<int> ItemIds = new HashSet<int> {
            1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 13, 14, 15, 16, 17, 18, 21, 22, 23, 24,
            25, 26, 27, 31, 32, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46,
            47, 48, 49, 50, 51, 52, 53, 54
        };

        private const int HazelBadge = 25;
        private const int EriHazelBadgeTrade = 29;
        private const int SoftTissue = 36;
        // The Choir hand-in removes item 36 and sets save-state entry 152.
        private const int ChoirSoftTissueTradeOffset = 0x980;
        private const int MapleLeaf = 42;
        private const int FreshSpringLeaf = 43;

        // Preserve scripted item trades recorded in the save even if the room delivered the item.
        private bool ItemSpent(long state, int item)
        {
            switch (item)
            {
                case HazelBadge:
                    return ReadDouble(state + Sources107.FieldOffset(EriHazelBadgeTrade)) == 1;
                case SoftTissue:
                    return ReadDouble(state + ChoirSoftTissueTradeOffset) == 1;
                default:
                    return false;
            }
        }

        // Remove excess managed entries while preserving unrelated pickups and saved trades.
        public string TrimInventory(Dictionary<int, int> earned, HashSet<int> managed, Action<string> audit = null,
            string guard = null)
        {
            RequireWritableSave();
            if (InventoryOpen)
                throw new InvalidOperationException("Close the inventory menu before reconciling.");

            if (managed.Any(id => !ItemIds.Contains(id)) ||
                earned.Any(item => !ItemIds.Contains(item.Key) || item.Value < 1 || item.Value > 10000))
                throw new ArgumentException("Invalid server item totals.");

            var state = SaveState();
            if (!MatchesInventoryGuard(state, guard))
                return "";
            var consumables = new[] { HazelBadge, SoftTissue }.Where(managed.Contains).ToArray();
            var spent = consumables.Where(item => ItemSpent(state, item)).ToArray();
            foreach (int item in spent)
                earned.Remove(item);
            var room = Room;
            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            var count = ReadInt32(header + 4);
            var inventory = ReadInventory(start, count, InventoryCapacity(start));
            var changes = new List<MemoryChange>();
            var removed = new List<int>();
            var unequipped = new List<int>();
            var equipmentAddress = EquipmentSlots();
            var equipment = ReadEquipment(equipmentAddress);
            for (int slot = 0; slot < equipment.Length; slot++)
            {
                var value = equipment[slot];
                int id = (int)value;
                if (value == id && managed.Contains(id) && !earned.ContainsKey(id))
                {
                    QueueDouble(changes, equipmentAddress + slot * 16, -1);
                    unequipped.Add(id);
                }
            }
            // Room quantities describe entitlements. For managed IDs the game
            // keeps one list entry per owned item. Stack-like rewards have
            // their own charge or count fields below.
            // Compact the item array in place. Preserve source indices so the
            // parallel uses array follows the same ordering and replacements.
            var seen = new HashSet<int>();
            var retained = new List<int>();
            bool springLeafEarned = earned.ContainsKey(FreshSpringLeaf);
            bool removeMapleLeaf = springLeafEarned && inventory.Contains(FreshSpringLeaf);
            int downgradeIndex = managed.Contains(FreshSpringLeaf) && !springLeafEarned &&
                !inventory.Contains(MapleLeaf) ? Array.IndexOf(inventory, (double)FreshSpringLeaf) : -1;
            int kept = 0;
            for (int i = 0; i < count; i++)
            {
                var value = inventory[i];
                int id = (int)value;
                if (i != downgradeIndex && (value == MapleLeaf && removeMapleLeaf ||
                    value == id && managed.Contains(id) && (!earned.ContainsKey(id) || !seen.Add(id))))
                {
                    removed.Add(id);
                    continue;
                }

                if (kept != i || i == downgradeIndex)
                {
                    var destination = start + kept * 16;
                    var before = Read(destination, 16);
                    var after = i == downgradeIndex ? InventoryEntry(MapleLeaf) : Read(start + i * 16, 16);
                    changes.Add(new MemoryChange(destination, before, after));
                    if (i == downgradeIndex)
                        removed.Add(FreshSpringLeaf);
                }
                retained.Add(i);
                kept++;
            }

            var counters = new List<string>();
            // The game uses these pickup flags to authorize their corresponding doors.
            // Clear them only at the doors so the vanilla pickup can still be detected.
            if (room == 145 || room == 84)
                TrimDoorKeyFlag(changes, counters, "Garden Key flag", 37, 4, managed, earned);
            if (room == 183)
                TrimDoorKeyFlag(changes, counters, "Cinder Key flag", 49, 5, managed, earned);
            if (room == 99)
                TrimDoorKeyFlag(changes, counters, "Monastery Key flag", 27, 6, managed, earned);

            // GameMonitor has two addresses for each of these capacities. The
            // item grid governs live limits and the save field survives reload.
            // Per-slot remaining uses are handled by the separate uses list.
            var charges = Follow(0x23782F4, 0x14, 0x0);
            TrimCharge(changes, counters, "Bellflower", charges + 0x1c0, state + 0x3f0, 4, earned);
            TrimCharge(changes, counters, "Passiflora", charges + 0x580, state + 0x9d0, 14, earned);
            TrimCharge(changes, counters, "Tainted Missive", charges + 0x6a0, state + 0x400, 17, earned);
            if (managed.Contains(34))
                TrimCounter(changes, counters, "Ivory Bugs", state + 0x3C0, Quantity(earned, 34));

            // A Vitality Fragment is a save counter plus a max-HP change. Trim
            // the health bonus by the same difficulty-dependent amount that
            // a grant adds. Cap current HP if the new maximum drops below it.
            var fragmentAddress = state + 0xAE0;
            var vitality = Quantity(earned, 54);
            var current = ReadDouble(fragmentAddress);
            if (managed.Contains(54) && current > vitality)
            {
                var difficulty = (int)ReadDouble(state + 0x630);
                if (difficulty < 1 || difficulty > 4)
                    throw new InvalidOperationException("Unexpected game difficulty.");
                var player = Follow(0x2371EA8, 0x4);
                var max = ReadDouble(player + 0xa0);
                var target = Math.Max(1, max - (current - vitality) * (difficulty <= 2 ? 2 : 1));
                QueueDouble(changes, player + 0xa0, target);
                if (ReadDouble(player) > target)
                    QueueDouble(changes, player, target);
                TrimCounter(changes, counters, "Vitality Fragments", fragmentAddress, vitality);
            }

            TrimCounter(changes, counters, "Crest Fragment count", state + 0x5f0,
                inventory.Count(item => item >= 50 && item <= 53 && !managed.Contains((int)item)) +
                seen.Count(id => id >= 50 && id <= 53));
            Func<bool> usesUnchanged = () => true;
            if (kept != count || downgradeIndex >= 0)
            {
                usesUnchanged = QueueInventoryUses(changes, inventory, retained, new double[0], downgradeIndex, MapleLeaf);
                if (kept != count)
                    changes.Add(new MemoryChange(header + 4, BitConverter.GetBytes(count), BitConverter.GetBytes(kept)));
            }

            if (changes.Count == 0)
                return "";

            // The game continues running while the diff is built. Recheck its
            // pointers and guards before committing the staged writes.
            RequireWritableSave();
            if (InventoryOpen || Room != room || SaveState() != state ||
                !MatchesInventoryGuard(state, guard) ||
                !consumables.Where(item => ItemSpent(state, item)).SequenceEqual(spent) ||
                !usesUnchanged() || Follow(0x23782DC, 0x1ac) != header ||
                ReadPointer(header + 0xC) != start || ReadInt32(header + 4) != count ||
                !ReadInventory(start, count, InventoryCapacity(start)).SequenceEqual(inventory) ||
                EquipmentSlots() != equipmentAddress || !ReadEquipment(equipmentAddress).SequenceEqual(equipment) ||
                !MatchesMemory(changes))
                throw new InvalidOperationException("The game changed while preparing the inventory diff. Try again.");

            ApplyChanges(changes, 0, audit);
            var summary = $"removed=[{string.Join(",", removed)}] unequipped=[{string.Join(",", unequipped)}] " +
                $"reduced=[{string.Join(",", counters)}]";
            audit?.Invoke($"inventory diff {summary}");
            return summary;
        }

        private static int Quantity(Dictionary<int, int> earned, int id) =>
            earned.TryGetValue(id, out var quantity) ? quantity : 0;

        private void TrimDoorKeyFlag(List<MemoryChange> changes, List<string> counters,
            string name, int item, int source, HashSet<int> managed, Dictionary<int, int> earned)
        {
            if (managed.Contains(item) && !earned.ContainsKey(item))
                TrimCounter(changes, counters, name, Sources107.Address(this, source), 0);
        }

        private void TrimCharge(List<MemoryChange> changes, List<string> counters, string name,
            long runtime, long saved, int id, Dictionary<int, int> earned)
        {
            var target = ChargeCapacity(id, Quantity(earned, id));
            var before = changes.Count;
            TrimCounter(changes, null, name, runtime, target);
            TrimCounter(changes, null, name, saved, target);
            if (before != changes.Count)
                counters.Add(name);
        }

        private void TrimCounter(List<MemoryChange> changes, List<string> counters, string name,
            long address, double limit)
        {
            if (ReadDouble(address) > limit)
            {
                QueueDouble(changes, address, limit);
                counters?.Add(name);
            }
        }

        // Bring an earned item up to the requested quantity, including its counters and game flags.
        public string ReconcileItem(int id, int quantity, Action<string> audit = null, string guard = null)
        {
            if (!writable)
                throw new InvalidOperationException("Start the memory bridge with --write to reconcile inventory.");
            if (!ItemIds.Contains(id))
                throw new ArgumentOutOfRangeException(nameof(id));
            if (quantity < 1 || quantity > 10000)
                throw new ArgumentOutOfRangeException(nameof(quantity));

            RequireLoadedSave();
            if (InConversation)
                throw new InvalidOperationException("Close the conversation or shop before reconciling inventory.");

            var state = SaveState();
            if (!MatchesInventoryGuard(state, guard) || ItemSpent(state, id))
                return "False";

            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            var countAddress = header + 4;
            var count = ReadInt32(countAddress);
            var capacity = InventoryCapacity(start);
            var inventory = ReadInventory(start, count, capacity);
            var room = Room;
            var changes = new List<MemoryChange>();
            var equipmentAddress = EquipmentSlots();
            var equipment = ReadEquipment(equipmentAddress);
            bool addEntry = id != 54 && !inventory.Contains(id) && !equipment.Contains(id);
            int upgradeIndex = id == FreshSpringLeaf && addEntry ? Array.IndexOf(inventory, (double)MapleLeaf) : -1;

            var grid = Follow(0x23782F4, 0x14, 0x0);
            bool repairedDoorFlag = false;
            var initialUses = ItemMaxUses(grid, id);
            bool unlimited = initialUses == UnlimitedUses;

            if (id == 4 || id == 14 || id == 17)
            {
                int runtimeOffset = id == 4 ? 0x1c0 : id == 14 ? 0x580 : 0x6a0;
                int saveOffset = id == 4 ? 0x3f0 : id == 14 ? 0x9d0 : 0x400;
                var runtimeAddress = grid + runtimeOffset;
                var savedAddress = state + saveOffset;
                var target = Math.Max(ChargeCapacity(id, quantity),
                    Math.Max(ReadDouble(runtimeAddress), ReadDouble(savedAddress)));
                initialUses = target;
                QueueDouble(changes, runtimeAddress, target);
                QueueDouble(changes, savedAddress, target);
            }
            else if (id == 34)
            {
                var address = state + 0x3C0;
                QueueDouble(changes, address, Math.Max(quantity, ReadDouble(address)));
            }
            else if (id == 54)
            {
                var fragmentAddress = state + 0xAE0;
                var current = ReadDouble(fragmentAddress);
                if (quantity > current)
                {
                    var difficulty = (int)ReadDouble(state + 0x630);
                    if (difficulty < 1 || difficulty > 4)
                        throw new InvalidOperationException("Unexpected game difficulty.");
                    var healthAddress = Follow(0x2371EA8, 0x4) + 0xa0;
                    var increase = (quantity - current) * (difficulty <= 2 ? 2 : 1);
                    QueueDouble(changes, healthAddress, ReadDouble(healthAddress) + increase);
                    QueueDouble(changes, fragmentAddress, quantity);
                }
            }
            else if (id == FreshSpringLeaf && addEntry && guard == null)
            {
                // A permanent spring upgrade also marks the pool interaction
                // completed. A guarded Temporary Item leaves that flag alone.
                QueueDouble(changes, Sources107.Address(this, 28), 1);
            }
            else if (id == 37 && (room == 145 || room == 84))
            {
                QueueDouble(changes, Sources107.Address(this, 4), 1);
                repairedDoorFlag = changes.Count != 0;
            }
            else if (id == 49 && room == 183)
            {
                QueueDouble(changes, Sources107.Address(this, 5), 1);
                repairedDoorFlag = changes.Count != 0;
            }
            else if (id == 27 && room == 99)
            {
                QueueDouble(changes, Sources107.Address(this, 6), 1);
                repairedDoorFlag = changes.Count != 0;
            }
            else if (id >= 50 && id <= 53)
            {
                var fragments = inventory.Count(item => item >= 50 && item <= 53);
                QueueDouble(changes, state + 0x5f0, Math.Min(4, fragments + (addEntry ? 1 : 0)));
            }

            var equippedUses = 0L;
            if (unlimited && equipment.Take(ActiveSlotCount).Contains(id))
            {
                equippedUses = EquippedUsesSlots();
                for (int slot = 0; slot < ActiveSlotCount; slot++)
                {
                    if (equipment[slot] == id)
                        QueueUsesValue(changes, equippedUses + slot * 16, UnlimitedUses);
                }
            }

            Func<bool> usesUnchanged = () => true;
            bool appendEntry = addEntry && upgradeIndex < 0;
            if (addEntry || unlimited)
                usesUnchanged = QueueInventoryUses(changes, inventory, Enumerable.Range(0, count),
                    appendEntry ? new[] { initialUses } : new double[0], upgradeIndex, id);
            if (addEntry)
            {
                if (appendEntry && count == capacity)
                    throw new InvalidOperationException("The game has no allocated inventory slot for this item.");
                var slot = start + (appendEntry ? count : upgradeIndex) * 16;
                var prior = Read(slot, 16);
                changes.Add(new MemoryChange(slot, prior, InventoryEntry(id)));
                if (appendEntry)
                    changes.Add(new MemoryChange(countAddress, BitConverter.GetBytes(count), BitConverter.GetBytes(count + 1)));
            }
            if (changes.Count == 0)
                return "False";

            audit?.Invoke($"prepared item={id} quantity={quantity} room={room} " +
                $"state=0x{state:X} inventory=0x{start:X} " +
                string.Join(" ", changes.Select(change => change.Describe())));

            if (InConversation || InventoryOpen || !InGame || SaveState() != state || Room != room ||
                !MatchesInventoryGuard(state, guard) || ItemSpent(state, id) ||
                !usesUnchanged() || (equippedUses != 0 && EquippedUsesSlots() != equippedUses) ||
                Follow(0x23782DC, 0x1ac) != header || ReadPointer(header + 0xC) != start ||
                ReadInt32(countAddress) != count ||
                !ReadInventory(start, count, capacity).SequenceEqual(inventory) ||
                EquipmentSlots() != equipmentAddress || !ReadEquipment(equipmentAddress).SequenceEqual(equipment) ||
                !MatchesMemory(changes))
                throw new InvalidOperationException("The game changed while preparing the inventory update. Try again.");

            ApplyChanges(changes, id, audit);
            audit?.Invoke($"wrote item={id} quantity={quantity} inventory_count={count + (appendEntry ? 1 : 0)}");
            return repairedDoorFlag && !addEntry ? "FlagOnly" : "True";
        }

        // Encode an item ID in one GameMaker array cell.
        private static byte[] InventoryEntry(int id)
        {
            // Initialize the entire GameMaker real value, including its flags and type.
            var entry = new byte[16];
            Buffer.BlockCopy(BitConverter.GetBytes((double)id), 0, entry, 0, sizeof(double));
            return entry;
        }

        // Native inventory additions append a use count at the same index as the item ID.
        // Rebuild remaining uses in the new inventory order and return a pre-write check for the old array.
        private Func<bool> QueueInventoryUses(List<MemoryChange> changes, double[] inventory,
            IEnumerable<int> retained, double[] appendedUses, int replacementIndex = -1, int replacementId = 0)
        {
            var header = InventoryUsesHeader();
            var start = ReadPointer(header + 0xc);
            var count = ReadInt32(header + 4);
            var capacity = InventoryCapacity(start);
            if (count < 0 || count > capacity)
                throw new InvalidOperationException("Unexpected inventory uses list size.");

            var grid = Follow(0x23782F4, 0x14, 0x0);
            var priorUses = count == 0 ? new byte[0] : Read(start, count * 16);
            var values = new List<double>();
            foreach (int index in retained)
            {
                bool replaced = index == replacementIndex;
                var maximum = ItemMaxUses(grid, replaced ? replacementId : (int)inventory[index]);
                if (replaced || maximum == UnlimitedUses || index >= count ||
                    BitConverter.ToInt32(priorUses, index * 16 + 12) != 0)
                {
                    values.Add(maximum);
                    continue;
                }

                // Preserve finite charges from the previous cell. An unlimited
                // sentinel carried over from another item cannot be reused.
                var current = BitConverter.ToDouble(priorUses, index * 16);
                values.Add(current == UnlimitedUses ? maximum : current);
            }
            values.AddRange(appendedUses);
            if (values.Count > capacity)
                throw new InvalidOperationException("The game has no allocated inventory uses slot for this item.");
            for (int index = 0; index < values.Count; index++)
                QueueUsesValue(changes, start + index * 16, values[index]);

            if (values.Count != count)
                changes.Add(new MemoryChange(header + 4, BitConverter.GetBytes(count), BitConverter.GetBytes(values.Count)));

            return () => InventoryUsesHeader() == header && ReadPointer(header + 0xc) == start &&
                ReadInt32(header + 4) == count && Follow(0x23782F4, 0x14, 0x0) == grid &&
                (count == 0 || Read(start, count * 16).SequenceEqual(priorUses));
        }

        // The item-info grid is laid out as six 16-byte values per item.
        // The fifth value supplies the default/max uses. Real -1 is the
        // unlimited sentinel, including for already equipped active items.
        private double ItemMaxUses(long grid, int id)
        {
            if (!ItemIds.Contains(id) && id != 33) // Local Return Charm is outside the AP item pool.
                return 0;
            var cell = Read(grid + id * 0x60 + 0x40, 16);
            return BitConverter.ToInt32(cell, 12) == 0 ? BitConverter.ToDouble(cell, 0) : 0;
        }

        private void QueueUsesValue(List<MemoryChange> changes, long address, double value)
        {
            var before = Read(address, 16);
            if (BitConverter.ToInt32(before, 12) == 0 && BitConverter.ToDouble(before, 0) == value)
                return;
            var after = new byte[16];
            Buffer.BlockCopy(BitConverter.GetBytes(value), 0, after, 0, sizeof(double));
            changes.Add(new MemoryChange(address, before, after));
        }

        // Verify the bytes targeted by the transaction still match their captured values.
        private bool MatchesMemory(List<MemoryChange> changes) =>
            changes.All(change => Read(change.Address, change.Before.Length).SequenceEqual(change.Before));

        // The game runs throughout these writes. Callers compare the original
        // layout and values immediately beforehand. If Windows reports an I/O
        // failure, this method tries to restore the attempted spans in reverse
        // order and reports rollback failures too. This is best-effort recovery.
        private void ApplyChanges(List<MemoryChange> changes, int id, Action<string> audit)
        {
            int attempted = 0;
            try
            {
                foreach (var change in changes)
                {
                    attempted++;
                    Write(change.Address, change.After);
                }
            }
            catch (Win32Exception error)
            {
                // Include a failed write because Windows may have transferred part of it.
                var failures = new List<Exception> { error };
                for (int i = attempted - 1; i >= 0; i--)
                {
                    var change = changes[i];
                    try { Write(change.Address, change.Before); }
                    catch (Win32Exception rollbackError) { failures.Add(rollbackError); }
                }
                audit?.Invoke($"rollback item={id} attempted={attempted} failures={failures.Count - 1}");
                if (failures.Count > 1)
                    throw new AggregateException("Inventory update and memory rollback failed.", failures);
                throw;
            }
        }

        // Convert room item quantities into the game's charge capacity.
        // Replay the native increments mirrored in the upstream Randomizer.
        // Bellflower gives 3 for the first pickup, then 2 until the current
        // capacity exceeds 8. Passiflora gives 1 first and 3 thereafter.
        // Tainted Missive uses the upstream default of 2 per pickup.
        internal static int ChargeCapacity(int id, int quantity)
        {
            int charges = 0;
            for (int i = 0; i < quantity; i++)
            {
                if (id == 4)
                    charges += charges == 0 ? 3 : charges > 8 ? 1 : 2;
                else if (id == 14)
                    charges += charges == 0 ? 1 : 3;
                else
                    charges += 2;
            }
            return charges;
        }

        // Stage a numeric write only when the target differs from the current value.
        private void QueueDouble(List<MemoryChange> changes, long address, double target)
        {
            var before = Read(address, 8);
            if (BitConverter.ToDouble(before, 0) != target)
                changes.Add(new MemoryChange(address, before, BitConverter.GetBytes(target)));
        }

        private sealed class MemoryChange
        {
            public readonly long Address;
            public readonly byte[] Before;
            public readonly byte[] After;

            public MemoryChange(long address, byte[] before, byte[] after)
            {
                Address = address;
                Before = before;
                After = after;
            }

            public string Describe() => $"0x{Address:X}:{Value(Before)}->{Value(After)}";

            private static string Value(byte[] bytes)
            {
                if (bytes.Length == 4)
                    return BitConverter.ToInt32(bytes, 0).ToString();
                string number = BitConverter.ToDouble(bytes, 0).ToString("R");
                return bytes.Length == 16
                    ? $"{number}(flags={BitConverter.ToInt32(bytes, 8)},kind={BitConverter.ToInt32(bytes, 12)})"
                    : number;
            }
        }

        // Pointer traversal and exact process-memory I/O primitives.
        // Begin at the module-relative pointer slot. Each offset belongs to
        // the object after dereferencing the previous slot. Dereference the
        // final slot as well. Callers add field offsets to the returned object.
        internal long Follow(int root, params int[] offsets)
        {
            var address = moduleBase + root;
            foreach (var offset in offsets)
                address = ReadPointer(address) + offset;
            return ReadPointer(address);
        }

        // The long form of GameMonitor's global-state path lands on the array
        // used for persistent counters, pickup flags, and scripted hand-ins.
        private long SaveState() => Follow(0x2379600, 0x0, 0x4, 0x60, 0x4, 0x4);

        private void RequireLoadedSave()
        {
            if (!InGame)
                throw new InvalidOperationException("Load a game before accessing its live inventory or locations.");
        }

        // The bridge interprets the word 16 bytes before the element buffer as
        // allocated bytes. A nonnegative multiple of the cell size is credible
        // only within the bridge's sanity limit. Live count comes from the header.
        private int InventoryCapacity(long start)
        {
            var bytes = ReadInt32(start - 0x10);
            if (bytes < 0 || bytes % 16 != 0 || bytes > 65536)
                throw new InvalidOperationException("Unexpected inventory allocation.");
            return bytes / 16;
        }

        private double[] ReadInventory(long start, int count, int capacity)
        {
            if (count < 0 || count > capacity)
                throw new InvalidOperationException("Unexpected inventory size.");

            // This reader extracts numeric payloads after checking the list
            // bounds. The equipment reader additionally checks each value tag.
            var items = new double[count];
            if (count == 0)
                return items;

            var bytes = Read(start, count * 16);
            for (var i = 0; i < count; i++)
                items[i] = BitConverter.ToDouble(bytes, i * 16);
            return items;
        }

        // Read a game address as a 32-bit value even on a 64-bit host.
        private long ReadPointer(long address)
        {
            var pointer = BitConverter.ToUInt32(Read(address, 4), 0);
            if (pointer == 0)
                throw new InvalidOperationException("A game pointer is not initialized yet.");
            return pointer;
        }

        // Require a complete transfer because callers decode fixed-size game structures.
        private int ReadInt32(long address) => BitConverter.ToInt32(Read(address, 4), 0);
        private double ReadDouble(long address) => BitConverter.ToDouble(Read(address, 8), 0);

        private byte[] Read(long address, int size)
        {
            var bytes = new byte[size];
            if (!ReadProcessMemory(handle, new IntPtr(address), bytes, (UIntPtr)size, out var transferred)
                || transferred.ToUInt64() != (ulong)size)
                throw new Win32Exception(Marshal.GetLastWin32Error(), $"Memory read failed at 0x{address:X}.");
            return bytes;
        }

        // Require a complete transfer so callers can roll back partial writes.
        private void Write(long address, byte[] bytes)
        {
            if (!WriteProcessMemory(handle, new IntPtr(address), bytes, (UIntPtr)bytes.Length, out var transferred)
                || transferred.ToUInt64() != (ulong)bytes.Length)
                throw new Win32Exception(Marshal.GetLastWin32Error(), $"Memory write failed at 0x{address:X}.");
        }

        public void Dispose() => handle.Dispose();

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr VirtualAllocEx(SafeProcessHandle process, IntPtr address,
            UIntPtr size, uint allocationType, uint protect);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool VirtualFreeEx(SafeProcessHandle process, IntPtr address,
            UIntPtr size, uint freeType);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint WaitForSingleObject(SafeProcessHandle process, uint milliseconds);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern SafeProcessHandle OpenProcess(uint access, bool inherit, int processId);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool ReadProcessMemory(SafeProcessHandle process, IntPtr address,
            [Out] byte[] buffer, UIntPtr count, out UIntPtr transferred);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool WriteProcessMemory(SafeProcessHandle process, IntPtr address,
            byte[] buffer, UIntPtr count, out UIntPtr transferred);
    }
}
