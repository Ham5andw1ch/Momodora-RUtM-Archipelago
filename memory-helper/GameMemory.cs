using System;
using System.ComponentModel;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace Momodora.Memory
{
    public sealed class GameMemory : IDisposable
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

        public bool InConversation => ReadDouble(Follow(0x2379600, 0x0, 0x4) + 0x670) != 0;
        public bool InventoryOpen => ReadDouble(Follow(0x2379600, 0x0, 0x4) + 0xAD0) != 0;
        public bool InGame => ReadDouble(Follow(0x2379600, 0x0, 0x4) + 0x790) != 0;
        public int Room => ReadInt32(moduleBase + 0x237C360);
        public double SaveCount => ReadDouble(SaveState());
        public double DeathCount => ReadDouble(Follow(0x2371EA8, 0x4) + 0x530);

        private long MunnyAddress() => Follow(0x2379600, 0x0, 0x4) + 0x540;

        private int ReadMunny()
        {
            var balance = ReadDouble(MunnyAddress());
            if (double.IsNaN(balance) || balance < 0 || balance > int.MaxValue || balance != Math.Truncate(balance))
                throw new InvalidOperationException("Unexpected munny balance.");
            return (int)balance;
        }

        public string ObserveMunny()
        {
            if (!InGame || ReadDouble(Follow(0x2371EA8, 0x4)) <= 0)
                return "";
            return $"{ReadMunny()}|{DeathCount:R}";
        }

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

        public double ReadSource(int source)
        {
            RequireLoadedSave();
            return ReadDouble(Sources107.Address(this, source));
        }

        public double[] ReadInventory()
        {
            RequireLoadedSave();
            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            return ReadInventory(start, ReadInt32(header + 4), InventoryCapacity(start));
        }

        private const int EquipmentSlotCount = 5;
        private const int ActiveSlotCount = 3;
        private const double UnlimitedUses = -1;

        private long InventoryUsesHeader() => Follow(0x23782DC, 0x1b0);

        private long EquippedUsesSlots() => PlayerArray(0xc60, ActiveSlotCount);

        private long EquipmentSlots() => PlayerArray(0x560, EquipmentSlotCount);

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

        public string ObserveGameplay(bool includeMunny = false)
        {
            RequireLoadedSave();
            int room = Room;
            var state = SaveState();
            var baseState = Follow(0x2379600, 0x0, 0x4);
            var player = Follow(0x2371EA8, 0x4);
            var charges = Follow(0x23782F4, 0x14, 0x0);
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
                $"{ReadDouble(charges + 0x1c0):R}|{ReadDouble(state + 0x3f0):R}|" +
                $"{string.Join(",", checkedSources)}|{ReadDouble(state + 0xD0):R}|{string.Join(",", roomSources)}|{ReadDouble(state + 0x760):R}|{ProcessId}{munny}";
        }

        private static readonly int[] FieldSources =
            Enumerable.Range(0, 83).Where(id => !Sources107.IsShop(id)).ToArray();

        private IEnumerable<int> CheckedFieldSources(long state)
        {
            var flags = Read(state, FieldSources.Max(Sources107.FieldOffset) + sizeof(double));
            return FieldSources.Where(id => BitConverter.ToDouble(flags, Sources107.FieldOffset(id)) == 1);
        }

        private bool MatchesInventoryGuard(long state, string guard)
        {
            if (guard == null)
                return true;
            var player = Follow(0x2371EA8, 0x4);
            return ReadDouble(player) > 0 && guard ==
                $"{ProcessId}|{ReadDouble(state):R}|{ReadDouble(player + 0x530):R}|{string.Join(",", CheckedFieldSources(state))}";
        }

        public string ObserveShopStock()
        {
            RequireLoadedSave();
            var room = Room;
            return string.Join(",", Enumerable.Range(8, 12)
                .Where(id => Sources107.IsInRoom(id, room))
                .Select(id => $"{id}:{ReadSource(id):R}"));
        }

        // Shop stock temporarily uses item tokens so purchases can be detected safely.
        private static readonly int[] ShopTokens = { 19, 20, 29, 30 };
        private const int ShopTitleSize = 64;
        private const int ShopDescriptionSize = 256;
        private const int ShopLabelSize = ShopTitleSize + ShopDescriptionSize;
        private const int ShopStringHeaderSize = 16;
        private static int shopLabelProcess;
        private static readonly Dictionary<string, long> ShopLabelBuffers = new Dictionary<string, long>();

        private long ShopLabels(byte[] title, byte[] description)
        {
            if (shopLabelProcess != ProcessId)
            {
                ShopLabelBuffers.Clear();
                shopLabelProcess = ProcessId;
            }

            // Published strings are immutable because the renderer may hold references to them.
            var key = Convert.ToBase64String(title) + ":" + Convert.ToBase64String(description);
            if (ShopLabelBuffers.TryGetValue(key, out var address))
                return address;

            var allocation = VirtualAllocEx(handle, IntPtr.Zero, (UIntPtr)ShopLabelSize, 0x3000, 0x04);
            if (allocation == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Could not allocate shop labels.");
            address = allocation.ToInt64();
            try
            {
                var data = new byte[ShopLabelSize];
                WriteShopString(data, address, 0, title);
                WriteShopString(data, address, ShopTitleSize, description);
                Write(address, data);
            }
            catch
            {
                VirtualFreeEx(handle, allocation, UIntPtr.Zero, 0x8000);
                throw;
            }

            ShopLabelBuffers.Add(key, address);
            return address;
        }

        private static void WriteShopString(byte[] buffer, long address, int offset, byte[] bytes)
        {
            // GameMaker's 32-bit string reference stores a data pointer, reference count,
            // and byte length. Each token's records are rooted for the game process lifetime.
            Buffer.BlockCopy(BitConverter.GetBytes(checked((uint)(address + offset + ShopStringHeaderSize))),
                0, buffer, offset, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(0x10000000), 0, buffer, offset + 4, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(bytes.Length), 0, buffer, offset + 8, 4);
            Buffer.BlockCopy(bytes, 0, buffer, offset + ShopStringHeaderSize, bytes.Length);
        }

        private static int pickupLabelProcess;
        private static int pickupLabelRoom = -1;
        private static List<MemoryChange> ivoryBugRenderChanges;
        private static readonly Dictionary<int, List<MemoryChange>> PickupIconChanges =
            new Dictionary<int, List<MemoryChange>>();
        private const int ArchipelagoPickupFrame = 33;
        private static readonly Dictionary<int, MemoryChange> PickupLabels =
            new Dictionary<int, MemoryChange>();

        private long PickupLabelSlot(int offset)
        {
            var table = Follow(0x23782B8, 0xC, 0x0, 0x0);
            var entry = ReadPointer(ReadPointer(table + offset) + 0xC);
            var key = System.Text.Encoding.ASCII.GetBytes(Sources107.PickupStringKey(offset) + "\0");
            if (ReadInt32(entry + 12) != 1 || !Read(ReadPointer(ReadPointer(entry)), key.Length).SequenceEqual(key))
                throw new InvalidOperationException("Native pickup dialogue entry does not match its expected key.");
            return entry + 0x10;
        }

        private List<MemoryChange> IvoryBugRenderOverrides()
        {
            // The renderer has a plain-text case for the unused sys_dia11 key.
            // Give that case the Ivory Bug key, then disable the earlier count case.
            // These are comparison literals, separate from pickup and localization keys.
            var plainKey = moduleBase + Sources107.PlainDialogueRenderKeyRva;
            var bugKey = moduleBase + Sources107.IvoryBugRenderKeyRva;
            var plain = System.Text.Encoding.ASCII.GetBytes("sys_dia11\0");
            var bug = System.Text.Encoding.ASCII.GetBytes("sys_dia03\0");
            if (!Read(plainKey, plain.Length).SequenceEqual(plain) ||
                !Read(bugKey, bug.Length).SequenceEqual(bug))
                throw new InvalidOperationException("Ivory Bug renderer keys do not match Steam 1.07.");

            return new List<MemoryChange>
            {
                new MemoryChange(plainKey + 7, new[] { plain[7], plain[8] }, new[] { bug[7], bug[8] }),
                new MemoryChange(bugKey, new[] { bug[0] }, new[] { (byte)'!' }),
            };
        }

        private List<MemoryChange> PickupIconOverrides(int offset, int item)
        {
            var frames = Sources107.PickupFrames(offset);
            if (frames.Length == 0)
                return new List<MemoryChange>();
            if (item == -1)
            {
                if (!System.Threading.EventWaitHandle.TryOpenExisting(
                    $@"Local\MomodoraPickupIcon-{ProcessId}", out var ready))
                    return new List<MemoryChange>();
                using (ready)
                    if (!ready.WaitOne(0))
                        return new List<MemoryChange>();
                item = ArchipelagoPickupFrame;
            }
            // The inventory sheet shares one frame across the crest fragments.
            // Vitality has no inventory frame, so reuse the fragment icon.
            item = Math.Min(item, 53);

            var vanilla = BitConverter.GetBytes((double)frames[0]);
            var replacement = BitConverter.GetBytes((double)item).Skip(4).ToArray();
            var changes = new List<MemoryChange>();
            PickupIconChanges.TryGetValue(offset, out var previous);
            foreach (var rva in frames.Skip(1))
            {
                var address = moduleBase + rva;
                var current = Read(address, 16);
                var original = previous?.FirstOrDefault(change => change.Address == address + 4);
                var expected = original == null ? vanilla.Skip(4) : original.After;
                if (!current.Take(4).SequenceEqual(vanilla.Take(4)) ||
                    !current.Skip(4).Take(4).SequenceEqual(expected) ||
                    current.Skip(8).Any(value => value != 0))
                    return new List<MemoryChange>();
                if (!expected.SequenceEqual(replacement))
                    changes.Add(new MemoryChange(address + 4, expected.ToArray(), replacement));
            }
            return changes;
        }

        private void RestorePickupIcons(int offset)
        {
            if (!PickupIconChanges.TryGetValue(offset, out var changes))
                return;
            var restore = changes
                .Where(change => Read(change.Address, 4).SequenceEqual(change.After))
                .Select(change => new MemoryChange(change.Address, change.After, change.Before)).ToList();
            ApplyChanges(restore, offset, null);
            PickupIconChanges.Remove(offset);
        }

        private static string PickupLabelResult(bool success, IEnumerable<int> sources)
        {
            return (success ? "True" : "False") + "|" + string.Join(",", sources.OrderBy(source => source));
        }

        public string UpdatePickupLabels(int room, Dictionary<int, byte[]> labels, Dictionary<int, int> icons)
        {
            var appliedSources = new HashSet<int>();
            if (!writable)
                return PickupLabelResult(false, appliedSources);
            if (pickupLabelProcess != ProcessId)
            {
                PickupLabels.Clear();
                PickupIconChanges.Clear();
                ivoryBugRenderChanges = null;
                pickupLabelRoom = -1;
                pickupLabelProcess = ProcessId;
            }
            if (labels.Count == 0 && PickupLabels.Count == 0 && PickupIconChanges.Count == 0 && ivoryBugRenderChanges == null)
                return PickupLabelResult(true, appliedSources);
            if (!InGame || (room >= 0 && Room != room) || InConversation)
                return PickupLabelResult(false, appliedSources);

            var desired = new Dictionary<int, byte[]>();
            var desiredIcons = new Dictionary<int, int>();
            var desiredSources = new Dictionary<int, int>();
            if (labels.Count != 0)
            {
                // A generic popup may be shared by several pickups. Only label it when
                // one live source can trigger it in this room.
                foreach (var group in FieldSources.Where(source => Sources107.IsInRoom(source, room))
                    .GroupBy(Sources107.PickupStringOffset))
                {
                    if (group.Key < 0)
                        continue;
                    var available = group.Where(source => ReadSource(source) == 0).Take(2).ToArray();
                    if (available.Length == 1 && labels.TryGetValue(available[0], out var label))
                    {
                        desired.Add(group.Key, label);
                        desiredIcons.Add(group.Key, icons[available[0]]);
                        desiredSources.Add(group.Key, available[0]);
                    }
                }
                // The game appends a separate HP line to its Vitality Fragment popup.
                if (desired.ContainsKey(Sources107.VitalityPickupOffset))
                    desired.Add(Sources107.VitalityHpSuffixOffset, new byte[0]);
            }

            foreach (var offset in PickupLabels.Keys.ToArray())
            {
                var change = PickupLabels[offset];
                var slot = PickupLabelSlot(offset);
                if (slot != change.Address || ReadInt32(slot + 12) != 1 ||
                    !Read(slot, 4).SequenceEqual(change.After))
                    PickupLabels.Remove(offset);
                // The pickup flag can change before the game finishes opening its popup.
                else if (room != pickupLabelRoom)
                {
                    Write(slot, change.Before);
                    PickupLabels.Remove(offset);
                }
            }

            foreach (var offset in PickupIconChanges.Keys.Where(offset => !PickupLabels.ContainsKey(offset)).ToArray())
                RestorePickupIcons(offset);

            if (ivoryBugRenderChanges != null && !PickupLabels.ContainsKey(Sources107.IvoryBugPickupOffset))
            {
                var restore = ivoryBugRenderChanges.AsEnumerable().Reverse()
                    .Where(change => Read(change.Address, change.After.Length).SequenceEqual(change.After))
                    .Select(change => new MemoryChange(change.Address, change.After, change.Before)).ToList();
                ApplyChanges(restore, Sources107.IvoryBugPickupOffset, null);
                ivoryBugRenderChanges = null;
            }

            pickupLabelRoom = room;
            foreach (var entry in desired)
            {
                var slot = PickupLabelSlot(entry.Key);
                var before = Read(slot, 4);
                if (ReadInt32(slot + 12) != 1 || BitConverter.ToUInt32(before, 0) == 0)
                    throw new InvalidOperationException("Native pickup text has an unexpected format.");
                var buffer = ShopLabels(new byte[0], entry.Value) + ShopTitleSize;
                var after = BitConverter.GetBytes(checked((uint)buffer));
                var iconChanges = desiredIcons.TryGetValue(entry.Key, out var item)
                    ? PickupIconOverrides(entry.Key, item) : new List<MemoryChange>();
                var renderChanges = entry.Key == Sources107.IvoryBugPickupOffset && ivoryBugRenderChanges == null
                    ? IvoryBugRenderOverrides() : null;
                var changes = new List<MemoryChange>(iconChanges);
                if (renderChanges != null)
                    changes.AddRange(renderChanges);
                if (!before.SequenceEqual(after))
                    changes.Add(new MemoryChange(slot, before, after));
                if (changes.Count == 0)
                {
                    if (desiredSources.TryGetValue(entry.Key, out var unchangedSource))
                        appliedSources.Add(unchangedSource);
                    continue;
                }
                if (!InGame || Room != room || InConversation ||
                    PickupLabelSlot(entry.Key) != slot || !MatchesMemory(changes))
                    return PickupLabelResult(false, appliedSources);
                ApplyChanges(changes, entry.Key, null);
                if (desiredSources.TryGetValue(entry.Key, out var appliedSource))
                    appliedSources.Add(appliedSource);
                if (renderChanges != null)
                    ivoryBugRenderChanges = renderChanges;

                if (iconChanges.Count != 0)
                {
                    if (!PickupIconChanges.TryGetValue(entry.Key, out var originals))
                    {
                        originals = new List<MemoryChange>();
                        PickupIconChanges.Add(entry.Key, originals);
                    }
                    foreach (var change in iconChanges)
                    {
                        var original = originals.FindIndex(value => value.Address == change.Address);
                        if (original < 0)
                            originals.Add(change);
                        else
                            originals[original] = new MemoryChange(change.Address, originals[original].Before, change.After);
                    }
                }
                PickupLabels[entry.Key] = new MemoryChange(slot,
                    PickupLabels.TryGetValue(entry.Key, out var previous) ? previous.Before : before, after);
            }
            return PickupLabelResult(true, appliedSources);
        }

        private long ShopItemInfo(int token) => Follow(0x23782F4, 0x14, 0) + token * 0x60;

        private void QueueShopLabels(List<MemoryChange> changes, long itemInfo, byte[] payload)
        {
            var separator = Array.IndexOf(payload, (byte)0);
            var title = separator < 0
                ? System.Text.Encoding.ASCII.GetBytes("Archipelago Item")
                : payload.Take(separator).ToArray();
            var description = separator < 0 ? payload : payload.Skip(separator + 1).ToArray();
            if (title.Length == 0 || title.Length >= ShopTitleSize - ShopStringHeaderSize ||
                description.Length >= ShopDescriptionSize - ShopStringHeaderSize || description.Contains((byte)0))
                throw new ArgumentException("Invalid shop label.");

            const int stringKind = 1;
            if (ReadInt32(itemInfo + 0x10 + 12) != stringKind ||
                ReadInt32(itemInfo + 0x20 + 12) != stringKind)
                throw new InvalidOperationException("Shop item text has an unexpected format.");

            var labels = ShopLabels(title, description);
            QueueShopLabelPointer(changes, itemInfo + 0x10, labels);
            QueueShopLabelPointer(changes, itemInfo + 0x20, labels + ShopTitleSize);
        }

        private void QueueShopLabelPointer(List<MemoryChange> changes, long address, long label)
        {
            var previous = Read(address, 4);
            var replacement = checked((uint)label);
            if (BitConverter.ToUInt32(previous, 0) != replacement)
                changes.Add(new MemoryChange(address, previous, BitConverter.GetBytes(replacement)));
        }

        public bool RefreshShopLabels(int source, int token, byte[] description)
        {
            if (!writable)
                throw new InvalidOperationException("Start the memory bridge with --write.");
            RequireLoadedSave();
            if (source < 8 || source > 18 || !ShopTokens.Contains(token))
                throw new ArgumentOutOfRangeException(nameof(source));

            var room = Room;
            if (!Sources107.IsInRoom(source, room) || ReadSource(source) != token)
                return false;

            var changes = new List<MemoryChange>();
            var itemInfo = ShopItemInfo(token);
            QueueShopLabels(changes, itemInfo, description);
            if (changes.Count == 0)
                return true;
            // The game can rebuild its item text after stock was installed. Repair only
            // text pointers to fully initialized strings, even while the shop is drawing.
            if (!InGame || Room != room || ReadSource(source) != token ||
                ShopItemInfo(token) != itemInfo || !MatchesMemory(changes))
                return false;
            ApplyChanges(changes, token, null);
            return true;
        }

        public bool SetShopStock(int source, double expected, double replacement,
            byte[] description = null)
        {
            RequireWritableSave();
            if (source < 8 || source > 18)
                throw new ArgumentOutOfRangeException(nameof(source));
            if (InventoryOpen)
                return false;
            bool installing = ShopTokens.Contains((int)replacement);
            if (!installing && !ShopTokens.Contains((int)expected))
                throw new ArgumentException("Expected a shop token when restoring stock.");

            var room = Room;
            var state = SaveState();
            if (installing && !Sources107.IsInRoom(source, room))
                return false;
            var address = Sources107.Address(this, source);
            if (ReadDouble(address) != expected)
                return !installing; // The old shop token has already been replaced.

            var changes = new List<MemoryChange>();
            if (installing)
                QueueShopLabels(changes, ShopItemInfo((int)replacement),
                    description ?? System.Text.Encoding.ASCII.GetBytes("Use /shop in Archipelago."));
            changes.Add(new MemoryChange(address, BitConverter.GetBytes(expected), BitConverter.GetBytes(replacement)));
            RequireWritableSave();
            if (InventoryOpen || Room != room || SaveState() != state ||
                Sources107.Address(this, source) != address || !MatchesMemory(changes))
                return false;
            ApplyChanges(changes, (int)replacement, null);
            return true;
        }

        public bool HoldSoldOutShopItems(Dictionary<int, int> stock)
        {
            if (!writable)
                throw new InvalidOperationException("Start the memory bridge with --write.");
            RequireLoadedSave();
            if (stock.Any(entry => entry.Key < 8 || entry.Key > 18 || !ShopTokens.Contains(entry.Value)))
                throw new ArgumentException("Invalid sold-out shop stock.");

            var room = Room;
            if (!InConversation || InventoryOpen || !MatchesShopStock(stock, room))
                return false;

            var state = SaveState();
            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            var countAddress = header + 4;
            var count = ReadInt32(countAddress);
            var capacity = InventoryCapacity(start);
            var inventory = ReadInventory(start, count, capacity);
            var missing = stock.Values.Distinct().Where(token => !inventory.Contains(token)).ToArray();
            if (missing.Length == 0)
                return true;
            if (missing.Length > capacity - count)
                return false;

            var changes = new List<MemoryChange>();
            for (var index = 0; index < missing.Length; index++)
            {
                var address = start + (count + index) * 16;
                var entry = new byte[16];
                Buffer.BlockCopy(BitConverter.GetBytes((double)missing[index]), 0, entry, 0, sizeof(double));
                changes.Add(new MemoryChange(address, Read(address, 16), entry));
            }
            changes.Add(new MemoryChange(countAddress, BitConverter.GetBytes(count),
                BitConverter.GetBytes(count + missing.Length)));
            var usesUnchanged = QueueInventoryUses(changes, inventory, Enumerable.Range(0, count), new double[missing.Length]);
            if (!InGame || !InConversation || InventoryOpen || Room != room || SaveState() != state ||
                !usesUnchanged() || !MatchesShopStock(stock, room) || Follow(0x23782DC, 0x1ac) != header ||
                ReadPointer(header + 0xC) != start || ReadInt32(countAddress) != count ||
                !ReadInventory(start, count, InventoryCapacity(start)).SequenceEqual(inventory) ||
                !MatchesMemory(changes))
                return false;

            ApplyChanges(changes, 0, null);
            return true;
        }

        private bool MatchesShopStock(Dictionary<int, int> stock, int room) =>
            stock.All(entry => Sources107.IsInRoom(entry.Key, room) && ReadSource(entry.Key) == entry.Value);

        public int[] TakeShopReceipts(int[] tokens, bool requireClosedInventory = false)
        {
            RequireWritableSave();
            if (tokens.Any(token => !ShopTokens.Contains(token)))
                throw new ArgumentOutOfRangeException(nameof(tokens));
            if (InventoryOpen)
            {
                if (requireClosedInventory)
                    throw new InvalidOperationException("Close the inventory before releasing shop tokens.");
                return new int[0];
            }

            var state = SaveState();
            var room = Room;
            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            var count = ReadInt32(header + 4);
            var inventory = ReadInventory(start, count, InventoryCapacity(start));
            var changes = new List<MemoryChange>();
            var receipts = new HashSet<int>();
            var retained = new List<int>();
            int kept = 0;
            for (int i = 0; i < count; i++)
            {
                int id = (int)inventory[i];
                if (inventory[i] == id && tokens.Contains(id))
                {
                    receipts.Add(id);
                    continue;
                }
                if (i != kept)
                {
                    var address = start + kept * 16;
                    changes.Add(new MemoryChange(address, Read(address, 16), Read(start + i * 16, 16)));
                }
                retained.Add(i);
                kept++;
            }

            var equippedAddress = EquipmentSlots();
            var equipped = ReadEquipment(equippedAddress);
            for (int i = 0; i < equipped.Length; i++)
            {
                int id = (int)equipped[i];
                if (equipped[i] == id && tokens.Contains(id))
                {
                    receipts.Add(id);
                    QueueDouble(changes, equippedAddress + i * 16, -1);
                }
            }
            if (kept != count)
                changes.Add(new MemoryChange(header + 4, BitConverter.GetBytes(count), BitConverter.GetBytes(kept)));
            if (changes.Count == 0)
                return new int[0];
            var usesUnchanged = QueueInventoryUses(changes, inventory, retained, new double[0]);

            RequireWritableSave();
            if (InventoryOpen || Room != room || SaveState() != state || !usesUnchanged() ||
                Follow(0x23782DC, 0x1ac) != header ||
                ReadPointer(header + 0xC) != start || ReadInt32(header + 4) != count ||
                !ReadInventory(start, count, InventoryCapacity(start)).SequenceEqual(inventory) ||
                EquipmentSlots() != equippedAddress || !ReadEquipment(equippedAddress).SequenceEqual(equipped) ||
                !MatchesMemory(changes))
                throw new InvalidOperationException("The game changed while handling shop purchases. Try again.");

            ApplyChanges(changes, 0, null);
            return receipts.OrderBy(id => id).ToArray();
        }

        // Guarded gameplay writes and inventory reconciliation.
        public bool ReplaceBellflower(double beforeRuntime, double beforeSaved)
        {
            RequireWritableSave();
            if (Room != 25 || ReadSource(0) != 1)
                return false;
            if (beforeRuntime < 0 || beforeSaved < 0 ||
                double.IsNaN(beforeRuntime) || double.IsNaN(beforeSaved))
                throw new ArgumentOutOfRangeException(nameof(beforeRuntime));

            long state = SaveState();
            long runtime = Follow(0x23782F4, 0x14, 0x0) + 0x1c0;
            long saved = state + 0x3f0;
            double runtimeDelta = ReadDouble(runtime) - beforeRuntime;
            double savedDelta = ReadDouble(saved) - beforeSaved;
            // The inventory diff may already have removed the vanilla charges.
            if (runtimeDelta == 0 && savedDelta == 0)
                return true;
            if (runtimeDelta <= 0 || runtimeDelta > 3 || savedDelta != runtimeDelta)
                return false;

            var changes = new List<MemoryChange>();
            QueueDouble(changes, runtime, beforeRuntime);
            QueueDouble(changes, saved, beforeSaved);

            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            var count = ReadInt32(header + 4);
            var inventory = ReadInventory(start, count, InventoryCapacity(start));
            Func<bool> usesUnchanged = () => true;
            if (beforeRuntime == 0 && inventory.Contains(4))
            {
                if (inventory[count - 1] != 4)
                    return false;
                usesUnchanged = QueueInventoryUses(changes, inventory, Enumerable.Range(0, count - 1), new double[0]);
                changes.Add(new MemoryChange(header + 4, BitConverter.GetBytes(count), BitConverter.GetBytes(count - 1)));
            }

            RequireWritableSave();
            if (Room != 25 || SaveState() != state || ReadSource(0) != 1 ||
                Follow(0x23782DC, 0x1ac) != header || ReadPointer(header + 0xC) != start ||
                ReadInt32(header + 4) != count || !usesUnchanged() || !MatchesMemory(changes))
                return false;
            ApplyChanges(changes, 4, null);
            return true;
        }

        public void KillPlayer(int expectedRoom)
        {
            RequireWritableSave();
            if (Room != expectedRoom)
                throw new InvalidOperationException("The game changed rooms before the death could be applied.");
            var health = Follow(0x2371EA8, 0x4);
            if (ReadDouble(health) > 0)
                Write(health, BitConverter.GetBytes(0.0));
        }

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

            var charges = Follow(0x23782F4, 0x14, 0x0);
            TrimCharge(changes, counters, "Bellflower", charges + 0x1c0, state + 0x3f0, 4, earned);
            TrimCharge(changes, counters, "Passiflora", charges + 0x580, state + 0x9d0, 14, earned);
            TrimCharge(changes, counters, "Tainted Missive", charges + 0x6a0, state + 0x400, 17, earned);
            if (managed.Contains(34))
                TrimCounter(changes, counters, "Ivory Bugs", state + 0x3C0, Quantity(earned, 34));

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

        private static byte[] InventoryEntry(int id)
        {
            // Initialize the entire GameMaker real value, including its flags and type.
            var entry = new byte[16];
            Buffer.BlockCopy(BitConverter.GetBytes((double)id), 0, entry, 0, sizeof(double));
            return entry;
        }

        // Native inventory additions append a use count at the same index as the item ID.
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

        private double ItemMaxUses(long grid, int id)
        {
            if (!ItemIds.Contains(id))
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

        private bool MatchesMemory(List<MemoryChange> changes) =>
            changes.All(change => Read(change.Address, change.Before.Length).SequenceEqual(change.Before));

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
        internal long Follow(int root, params int[] offsets)
        {
            var address = moduleBase + root;
            foreach (var offset in offsets)
                address = ReadPointer(address) + offset;
            return ReadPointer(address);
        }

        private long SaveState() => Follow(0x2379600, 0x0, 0x4, 0x60, 0x4, 0x4);

        private void RequireLoadedSave()
        {
            if (!InGame)
                throw new InvalidOperationException("Load a game before accessing its live inventory or locations.");
        }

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

            var items = new double[count];
            if (count == 0)
                return items;

            var bytes = Read(start, count * 16);
            for (var i = 0; i < count; i++)
                items[i] = BitConverter.ToDouble(bytes, i * 16);
            return items;
        }

        private long ReadPointer(long address)
        {
            var pointer = BitConverter.ToUInt32(Read(address, 4), 0);
            if (pointer == 0)
                throw new InvalidOperationException("A game pointer is not initialized yet.");
            return pointer;
        }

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
