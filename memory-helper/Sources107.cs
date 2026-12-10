// Version-specific lookup tables for the Steam 1.07 executable. Python and the bridge
// share source IDs, while this file maps them to save or shop storage, rooms, and
// pickup presentation.

using System;

namespace Momodora.Memory
{
    internal static class Sources107
    {
        internal const int IvoryBugPickupOffset = 0xcc4;
        // Steam 1.07 renderer comparison literals relative to the module base.
        internal const int IvoryBugRenderKeyRva = 0x8dfa54;
        internal const int PlainDialogueRenderKeyRva = 0x8dfa77;
        internal const int VitalityPickupOffset = 0xb1c;
        internal const int VitalityHpSuffixOffset = 0x3214;

        // Native pickup dialogue entries from the original 1.07 GameMonitor.
        private static readonly int[] PickupStringOffsets =
        {
            IvoryBugPickupOffset, 0x21dc, 0x256c, 0x28bc, 0x2c0c, 0x4084, 0x4434, VitalityPickupOffset,
            0x27c, 0x4a8c, 0x4e3c, 0x11b0, 0x35cc, 0x317c, 0x3cac, 0x5494,
            0x5020, 0x1f0c, 0x2934, 0x2d84, 0x9f8, 0x428, 0x68a0, 0x6c10,
            0x2338, 0x2788, 0x2a58, 0x2eec, 0x3f4, 0x740, 0x5a60, 0x160,
        };
        private static readonly string[] PickupStringKeys =
        {
            "sys_dia03", "sys_dia04", "sys_dia05", "sys_dia06", "sys_dia07", "sys_dia08", "sys_dia09", "sys_dia10",
            "sys_dia12", "sys_dia18", "sys_dia19", "sys_dia21", "sys_dia24", "sys_dia25", "sys_dia26", "sys_dia28",
            "sys_dia29", "sys_dia30", "sys_dia40", "sys_dia41", "sys_dia44", "sys_dia47", "sys_dia48", "sys_dia49",
            "sys_dia50", "sys_dia51", "sys_dia52", "sys_dia53", "sys_dia54", "sys_dia55", "eri03_dia07", "impnpc_dia08",
        };
        // Sources use the local AP location ID (network ID minus base offset).
        // This array maps source IDs to the parallel offset/key arrays above.
        // -1 means there is no field label mapped here. Shared indices explain
        // why a native label can be replaced only for an unambiguous pickup.
        private static readonly int[] PickupStrings =
        {
            1, 2, 1, 6, 10, 18, 8, 5,
            -1, -1, -1, -1, -1, -1, -1, -1,
            -1, -1, -1, -1, 20, 22, 1, 24,
            11, 12, 1, 9, 21, 30, 31, 3,
            4, 14, 19, 13, 5, 25, 23, 7,
            7, 7, 7, 7, 7, 7, 7, 7,
            7, 7, 7, 7, 7, 7, 7, 7,
            0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 27, 26, 28, 29,
            15, 16, 17,
        };

        // Find the native dialogue table offset for a field source.
        public static int PickupStringOffset(int source)
        {
            if (source < 0 || source >= PickupStrings.Length || PickupStrings[source] < 0)
                return -1;
            return PickupStringOffsets[PickupStrings[source]];
        }

        // Provide the expected native string key for validating a dialogue slot.
        public static string PickupStringKey(int offset) =>
            offset == VitalityHpSuffixOffset ? "sys_dia37" :
            PickupStringKeys[Array.IndexOf(PickupStringOffsets, offset)];

        // Each row contains the vanilla frame followed by the frame-value RVAs
        // passed to dialogPushEmoji by pickups sharing this dialogue key.
        // Identify the native pickup art associated with this dialogue offset.
        internal static int[] PickupFrames(int offset)
        {
            switch (offset)
            {
                case 0x21dc: return new[] { 4, 0x8dcf40, 0x8dd000, 0x8dd870, 0x8ddd80 };
                case 0x256c: return new[] { 5, 0x8dd080 };
                case 0x28bc: return new[] { 6, 0x8dd120 };
                case 0x2c0c: return new[] { 23, 0x8dd1c0 };
                case 0x4084: return new[] { 17, 0x8dd2a0, 0x8dd360 };
                case 0x4434: return new[] { 9, 0x8dd3e0 };
                case 0x4a8c: return new[] { 36, 0x8dd520 };
                case 0x4e3c: return new[] { 37, 0x8dd5c0 };
                case 0x27c: return new[] { 27, 0x8dcbd8 };
                case 0x5494: return new[] { 4, 0x8dc8e0 };
                case 0x1f0c: return new[] { 14, 0x8dc940 };
                case 0x11b0: return new[] { 32, 0x8dd480 };
                case 0x35cc: return new[] { 24, 0x8dd660 };
                case 0x317c: return new[] { 26, 0x8dd700 };
                case 0x3cac: return new[] { 38, 0x8dd7a0 };
                case 0x2934: return new[] { 49, 0x8dd8f0 };
                case 0x2d84: return new[] { 44, 0x8dd990 };
                case 0x9f8: return new[] { 18, 0x8dd9f0 };
                case 0x428: return new[] { 43, 0x8d9c58 };
                case 0x68a0: return new[] { 48, 0x8ddac0 };
                case 0x6c10: return new[] { 40, 0x8ddb60 };
                case 0x2338: return new[] { 14, 0x8ddc40 };
                case 0x2788: return new[] { 41, 0x8ddcb0 };
                case 0x5a60: return new[] { 39, 0x8d9e10 };
                case 0x160: return new[] { 10, 0x8d9b60 };
                default: return new int[0];
            }
        }

        private struct Source
        {
            public readonly bool Shop;
            public readonly int Offset;

            public Source(bool shop, int offset)
            {
                Shop = shop;
                Offset = offset;
            }
        }

        // Offsets are relative to the loaded save for field flags or to the
        // live player object for merchant stock. A field double of 1 is a set
        // flag. A shop double stores an item ID. The original GameMonitor is
        // the starting point; our source 13 and 14 corrections are called out.
        private static readonly Source[] Sources =
        {
            new Source(false, 0xF0), // 0
            new Source(false, 0x100), // 1
            new Source(false, 0x410), // 2
            new Source(false, 0x430), // 3
            new Source(false, 0x700), // 4
            new Source(false, 0x9B0), // 5
            new Source(false, 0x260), // 6
            new Source(false, 0x420), // 7
            new Source(true, 0xd00), // 8
            new Source(true, 0xcc0), // 9
            new Source(true, 0xd60), // 10
            new Source(true, 0xde0), // 11
            new Source(true, 0xc80), // 12
            new Source(true, 0x50), // 13, Dull Pearl merchant slot
            new Source(true, 0x80), // 14, Cinder Chambers Red Ring merchant slot
            new Source(true, 0xec0), // 15
            new Source(true, 0xce0), // 16
            new Source(true, 0xe10), // 17
            new Source(true, 0xeb0), // 18
            new Source(true, 0xb0), // 19
            new Source(false, 0xA00), // 20
            new Source(false, 0xA90), // 21
            new Source(false, 0x6D0), // 22
            new Source(false, 0x690), // 23
            new Source(false, 0x480), // 24
            new Source(false, 0x720), // 25
            new Source(false, 0x7E0), // 26
            new Source(false, 0x570), // 27
            new Source(false, 0x600), // 28
            new Source(false, 0x840), // 29
            new Source(false, 0x500), // 30
            new Source(false, 0x140), // 31
            new Source(false, 0x450), // 32
            new Source(false, 0x7D0), // 33
            new Source(false, 0x9F0), // 34
            new Source(false, 0x580), // 35
            new Source(false, 0x270), // 36
            new Source(false, 0x6B0), // 37
            new Source(false, 0x670), // 38
            new Source(false, 0x150), // 39
            new Source(false, 0x190), // 40
            new Source(false, 0x170), // 41
            new Source(false, 0x1B0), // 42
            new Source(false, 0x180), // 43
            new Source(false, 0x8C0), // 44
            new Source(false, 0x8D0), // 45
            new Source(false, 0x160), // 46
            new Source(false, 0x940), // 47
            new Source(false, 0x1C0), // 48
            new Source(false, 0x1A0), // 49
            new Source(false, 0x8E0), // 50
            new Source(false, 0x8F0), // 51
            new Source(false, 0x900), // 52
            new Source(false, 0x930), // 53
            new Source(false, 0x920), // 54
            new Source(false, 0x910), // 55
            new Source(false, 0x280), // 56
            new Source(false, 0x290), // 57
            new Source(false, 0x3A0), // 58
            new Source(false, 0x2A0), // 59
            new Source(false, 0x300), // 60
            new Source(false, 0x310), // 61
            new Source(false, 0x2F0), // 62
            new Source(false, 0x360), // 63
            new Source(false, 0x340), // 64
            new Source(false, 0x2E0), // 65
            new Source(false, 0x3B0), // 66
            new Source(false, 0x2C0), // 67
            new Source(false, 0x2D0), // 68
            new Source(false, 0x2B0), // 69
            new Source(false, 0x390), // 70
            new Source(false, 0x320), // 71
            new Source(false, 0x370), // 72
            new Source(false, 0x380), // 73
            new Source(false, 0x350), // 74
            new Source(false, 0x330), // 75
            new Source(false, 0x5B0), // 76
            new Source(false, 0x5D0), // 77
            new Source(false, 0x5A0), // 78
            new Source(false, 0x5C0), // 79
            new Source(false, 0x7A0), // 80
            new Source(false, 0x7B0), // 81
            new Source(false, 0x7C0), // 82
        };

        // Each row is indexed by local AP location ID. Several room IDs can
        // map to one persistent source, including stock shared by merchants.
        // The pickup watcher uses membership to attribute observed flag changes.
        private static readonly int[][] Rooms =
        {
            new[] { 25 }, // 0
            new[] { 37 }, // 1
            new[] { 70, 64 }, // 2
            new[] { 90 }, // 3
            new[] { 134 }, // 4
            new[] { 191 }, // 5
            new[] { 113 }, // 6
            new[] { 117 }, // 7
            new[] { 63 }, // 8
            new[] { 63, 111 }, // 9
            new[] { 63, 181, 187 }, // 10
            new[] { 127 }, // 11
            new[] { 127 }, // 12
            new[] { 160 }, // 13
            new[] { 181 }, // 14
            new[] { 187 }, // 15
            new[] { 187 }, // 16
            new[] { 205 }, // 17
            new[] { 205 }, // 18
            new[] { 205 }, // 19
            new[] { 204 }, // 20
            new[] { 220 }, // 21
            new[] { 269 }, // 22
            new[] { 261 }, // 23
            new[] { 126 }, // 24
            new[] { 149 }, // 25
            new[] { 162 }, // 26
            new[] { 103 }, // 27
            new[] { 83 }, // 28
            new[] { 52 }, // 29
            new[] { 46 }, // 30
            new[] { 53 }, // 31
            new[] { 73 }, // 32
            new[] { 141 }, // 33
            new[] { 193 }, // 34
            new[] { 153 }, // 35
            new[] { 104 }, // 36
            new[] { 97 }, // 37
            new[] { 212 }, // 38
            new[] { 39 }, // 39
            new[] { 47 }, // 40
            new[] { 67 }, // 41
            new[] { 81 }, // 42
            new[] { 144 }, // 43
            new[] { 168 }, // 44
            new[] { 191 }, // 45
            new[] { 108 }, // 46
            new[] { 35 }, // 47
            new[] { 58 }, // 48
            new[] { 185 }, // 49
            new[] { 199 }, // 50
            new[] { 205 }, // 51
            new[] { 210 }, // 52: VitFrag13 in rmPaint12B
            new[] { 270 }, // 53
            new[] { 246 }, // 54
            new[] { 264 }, // 55
            new[] { 41 }, // 56
            new[] { 50 }, // 57
            new[] { 62 }, // 58
            new[] { 78 }, // 59
            new[] { 170 }, // 60
            new[] { 191 }, // 61
            new[] { 183 }, // 62
            new[] { 40 }, // 63
            new[] { 56 }, // 64
            new[] { 123 }, // 65
            new[] { 152 }, // 66
            new[] { 155 }, // 67
            new[] { 156 }, // 68
            new[] { 102 }, // 69
            new[] { 103 }, // 70
            new[] { 211 }, // 71
            new[] { 249 }, // 72
            new[] { 255 }, // 73
            new[] { 214 }, // 74
            new[] { 213 }, // 75
            new[] { 142 }, // 76
            new[] { 195 }, // 77
            new[] { 105 }, // 78
            new[] { 60 }, // 79
            new[] { 163 }, // 80
            new[] { 163 }, // 81
            new[] { 163 }, // 82
        };

        internal static bool IsInRoom(int index, int room) =>
            Array.IndexOf(Rooms[index], room) >= 0;

        internal static bool IsShop(int index) => Sources[index].Shop;

        internal static int FieldOffset(int index) => Sources[index].Offset;

        // Resolve a source through the save or shop pointer chain selected by the table.
        internal static long Address(GameMemory game, int index)
        {
            if (index < 0 || index >= Sources.Length)
                throw new ArgumentOutOfRangeException(nameof(index));

            var source = Sources[index];
            var root = source.Shop
                ? game.Follow(0x2371EA8, 0x4)
                : game.Follow(0x2379600, 0x0, 0x4, 0x60, 0x4, 0x4);
            return root + source.Offset;
        }
    }
}
