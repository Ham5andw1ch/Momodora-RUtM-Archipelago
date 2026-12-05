using System;

namespace Momodora.Memory
{
    internal static class Sources107
    {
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

        // Location index and terminal offset from the original 1.07 GameMonitor.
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
            new Source(true, 0x60), // 13
            new Source(true, 0x70), // 14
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
