// Own the live shop transaction. Item tokens mark randomized stock and let the client
// detect purchases through inventory and equipment.

using System;
using System.Collections.Generic;
using System.Linq;

namespace Momodora.Memory
{
    public sealed partial class GameMemory
    {
        // Observe stock and manage the tokens that stand in for randomized purchases.
        // Read only the current room’s stock so the client can save its original values.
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

        // Find the native item record used to display this token.
        // The same item-info grid supplies shop strings and inventory defaults.
        // Shop title and second-page text are string cells at +0x10 and +0x20
        // inside the 0x60-byte item row. Check both tags before changing pointers.
        private long ShopItemInfo(int token) => Follow(0x23782F4, 0x14, 0) + token * 0x60;

        // Decode the title and description and stage their native pointer replacements.
        private void QueueShopLabels(List<MemoryChange> changes, long itemInfo, byte[] payload)
        {
            var separator = Array.IndexOf(payload, (byte)0);
            var title = separator < 0
                ? System.Text.Encoding.ASCII.GetBytes("Archipelago Item")
                : payload.Take(separator).ToArray();
            var description = separator < 0 ? payload : payload.Skip(separator + 1).ToArray();
            if (title.Length == 0 || title.Length >= LabelTitleSize - LabelStringHeaderSize ||
                description.Length >= LabelDescriptionSize - LabelStringHeaderSize || description.Contains((byte)0))
                throw new ArgumentException("Invalid shop label.");

            const int stringKind = 1;
            if (ReadInt32(itemInfo + 0x10 + 12) != stringKind ||
                ReadInt32(itemInfo + 0x20 + 12) != stringKind)
                throw new InvalidOperationException("Shop item text has an unexpected format.");

            var labels = StoreLabelPair(title, description);
            QueueShopLabelPointer(changes, itemInfo + 0x10, labels);
            QueueShopLabelPointer(changes, itemInfo + 0x20, labels + LabelTitleSize);
        }

        // Stage a pointer replacement only when the item record needs it.
        private void QueueShopLabelPointer(List<MemoryChange> changes, long address, long label)
        {
            var previous = Read(address, 4);
            var replacement = checked((uint)label);
            if (BitConverter.ToUInt32(previous, 0) != replacement)
                changes.Add(new MemoryChange(address, previous, BitConverter.GetBytes(replacement)));
        }

        // Reapply a stock token's text after the game rebuilds its label pointers.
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

        // Compare the live stock with the client’s snapshot before installing or restoring a token.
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

        // Give the dialogue temporary tokens for sold-out purchases without recording new receipts.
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
            // The native shop treats a stocked item already in inventory as
            // unavailable. These entries persist only through the dialogue;
            // the watcher clears them before reading actual purchase receipts.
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

        // Recheck that the intended shop still owns the tokens being edited.
        private bool MatchesShopStock(Dictionary<int, int> stock, int room) =>
            stock.All(entry => Sources107.IsInRoom(entry.Key, room) && ReadSource(entry.Key) == entry.Value);

        // Remove tokens from inventory and equipment before reporting the purchases they represent.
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
            // Bought tokens can appear in inventory or equipment. Use a set
            // so one token represented in both places reports one receipt.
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
    }
}
