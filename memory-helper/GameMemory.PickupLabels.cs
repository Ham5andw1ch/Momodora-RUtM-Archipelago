// Own room-scoped pickup text and icon overrides. Keep the original bytes so they can
// be restored after the player leaves the room.

using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Linq;
using System.Text;

namespace Momodora.Memory
{
    public sealed partial class GameMemory
    {
        // Apply and restore room-scoped native pickup text and sprite overrides.
        private static int pickupLabelProcess;
        private static int pickupLabelRoom = -1;
        private static List<MemoryChange> ivoryBugRenderChanges;
        private static readonly Dictionary<int, List<MemoryChange>> PickupIconChanges =
            new Dictionary<int, List<MemoryChange>>();
        private const int ArchipelagoPickupFrame = 33;
        private static readonly Dictionary<int, MemoryChange> PickupLabels =
            new Dictionary<int, MemoryChange>();
        private static readonly HashSet<string> PickupDiagnostics = new HashSet<string>();

        // Verify the native dialogue key before returning the address of its value pointer.
        private long PickupLabelSlot(int offset, int room, string stage, Action<string> audit)
        {
            var key = Sources107.PickupStringKey(offset);
            var expected = Encoding.ASCII.GetBytes(key + "\0");
            long table = 0, entry = 0;
            int? tag = null;
            byte[] observed = null;
            string failure = null;
            try
            {
                return ResolvePickupLabelSlot(0xC, offset, expected, out table, out entry, out tag, out observed);
            }
            catch (Exception error) when (error is Win32Exception || error is InvalidOperationException)
            {
                failure = error.Message;
                throw;
            }
            finally
            {
                var result = failure == null ? "resolved" : "failed";
                // Keep diagnostic reads and disk I/O out of successful cleanup and final rechecks.
                if (audit != null && (failure != null || stage == "prepare") &&
                    PickupDiagnostics.Add($"{stage}:{offset}:{result}"))
                {
                    var primary = DescribePickupLookup(table, entry, tag, observed, failure);
                    audit($"pickup-lookup pid={ProcessId} room={room} stage={stage} offset=0x{offset:X} " +
                          $"key={key} result={result} primary+0xC=[{primary}] " +
                          $"alternate+0x8=[{ProbePickupLookup(offset, expected)}]");
                }
            }
        }

        private string ProbePickupLookup(int offset, byte[] expected)
        {
            long table = 0, entry = 0;
            int? tag = null;
            byte[] observed = null;
            string failure = null;
            try
            {
                ResolvePickupLabelSlot(0x8, offset, expected, out table, out entry, out tag, out observed);
            }
            catch (Exception error) when (error is Win32Exception || error is InvalidOperationException)
            {
                failure = error.Message;
            }
            return DescribePickupLookup(table, entry, tag, observed, failure);
        }

        private static string DescribePickupLookup(long table, long entry, int? tag, byte[] observed, string failure)
        {
            var keyBytes = observed == null ? "-" : BitConverter.ToString(observed);
            return $"table=0x{table:X} entry=0x{entry:X} tag={tag} key_bytes={keyBytes} error={failure ?? "-"}";
        }

        private long ResolvePickupLabelSlot(int path, int offset, byte[] expected,
            out long table, out long entry, out int? tag, out byte[] observed)
        {
            // At a known displacement the localization table yields a record
            // with a tagged key at +0x00 and the value cell at +0x10. The
            // nested key pointers resolve to the UTF-8 bytes. Verify the tag
            // and the full expected key including its terminator.
            table = Follow(0x23782B8, path, 0x0, 0x0);
            entry = ReadPointer(ReadPointer(table + offset) + 0xC);
            tag = ReadInt32(entry + 12);
            observed = tag == 1 ? Read(ReadPointer(ReadPointer(entry)), expected.Length) : null;
            if (observed == null || !observed.SequenceEqual(expected))
                throw new InvalidOperationException("Native pickup dialogue entry does not match its expected key.");
            return entry + 0x10;
        }

        // Select the native plain-text rendering path to suppress the Ivory Bug count suffix.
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

        // Stage sprite metadata edits only when the expected source frames are present.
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

            // The candidate RVAs were identified as dialogPushEmoji frame
            // constants. Validate the full observed value cell before changing
            // only the upper word of its little-endian double. Supported frame
            // IDs have the same lower word. The other eight bytes stay zero.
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

        // Restore the captured originals where the applied replacement is still present.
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

        // Report the sources actually patched for the client's toast fallback.
        private static string PickupLabelResult(bool success, IEnumerable<int> sources)
        {
            return (success ? "True" : "False") + "|" + string.Join(",", sources.OrderBy(source => source));
        }

        // Refresh or clear room overrides and report applied source IDs to the gameplay watcher.
        public string UpdatePickupLabels(int room, Dictionary<int, byte[]> labels, Dictionary<int, int> icons,
            Action<string> audit)
        {
            var appliedSources = new HashSet<int>();
            if (!writable)
                return PickupLabelResult(false, appliedSources);
            if (pickupLabelProcess != ProcessId)
            {
                PickupLabels.Clear();
                PickupIconChanges.Clear();
                PickupDiagnostics.Clear();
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

            // The game may recreate the table or replace an entry. If either
            // the slot or our replacement differs, the saved pointer is stale
            // and must not be written back into the new game state.
            foreach (var offset in PickupLabels.Keys.ToArray())
            {
                var change = PickupLabels[offset];
                var slot = PickupLabelSlot(offset, room, "cleanup", audit);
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
                var slot = PickupLabelSlot(entry.Key, room, "prepare", audit);
                var before = Read(slot, 4);
                if (ReadInt32(slot + 12) != 1 || BitConverter.ToUInt32(before, 0) == 0)
                    throw new InvalidOperationException("Native pickup text has an unexpected format.");
                var buffer = StoreLabelPair(new byte[0], entry.Value) + LabelTitleSize;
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
                    PickupLabelSlot(entry.Key, room, "recheck", audit) != slot || !MatchesMemory(changes))
                {
                    if (audit != null && PickupDiagnostics.Add($"deferred:{entry.Key}"))
                        audit($"pickup-write pid={ProcessId} room={room} offset=0x{entry.Key:X} result=deferred");
                    return PickupLabelResult(false, appliedSources);
                }
                ApplyChanges(changes, entry.Key, audit);
                if (audit != null && PickupDiagnostics.Add($"applied:{entry.Key}"))
                    audit($"pickup-write pid={ProcessId} room={room} offset=0x{entry.Key:X} result=applied");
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
    }
}
