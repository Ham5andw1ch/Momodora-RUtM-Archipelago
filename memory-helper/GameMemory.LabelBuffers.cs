// Allocate immutable native label strings shared by shops and field pickups. The game
// renderer can retain pointers after a bridge request returns.

using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Runtime.InteropServices;

namespace Momodora.Memory
{
    public sealed partial class GameMemory
    {
        // Share process-lifetime GameMaker string storage between shop and pickup labels.
        private const int LabelTitleSize = 64;
        private const int LabelDescriptionSize = 256;
        private const int LabelPairSize = LabelTitleSize + LabelDescriptionSize;
        private const int LabelStringHeaderSize = 16;
        private static int labelBufferProcess;
        private static readonly Dictionary<string, long> LabelBuffers = new Dictionary<string, long>();

        // Reuse a string allocation within the same game process and publish it only after initialization.
        private long StoreLabelPair(byte[] title, byte[] description)
        {
            if (labelBufferProcess != ProcessId)
            {
                LabelBuffers.Clear();
                labelBufferProcess = ProcessId;
            }

            // Published strings are immutable because the renderer may hold references to them.
            var key = Convert.ToBase64String(title) + ":" + Convert.ToBase64String(description);
            if (LabelBuffers.TryGetValue(key, out var address))
                return address;

            // The game dereferences these pointers in its own address space.
            // Allocate both records there and initialize the complete buffer
            // before any caller publishes either pointer into the game.
            var allocation = VirtualAllocEx(handle, IntPtr.Zero, (UIntPtr)LabelPairSize, 0x3000, 0x04);
            if (allocation == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Could not allocate native labels.");
            address = allocation.ToInt64();
            try
            {
                var data = new byte[LabelPairSize];
                WriteLabelString(data, address, 0, title);
                WriteLabelString(data, address, LabelTitleSize, description);
                Write(address, data);
            }
            catch
            {
                VirtualFreeEx(handle, allocation, UIntPtr.Zero, 0x8000);
                throw;
            }

            LabelBuffers.Add(key, address);
            return address;
        }

        // Build the native reference header followed by the text bytes.
        private static void WriteLabelString(byte[] buffer, long address, int offset, byte[] bytes)
        {
            // Layout of the string reference used by 1.07: data pointer at
            // +0x00, reference count at +0x04, byte length at +0x08, and text
            // at +0x10. The zero-filled buffer leaves a trailing NUL. The high
            // reference count keeps game releases from reclaiming our buffer
            // while the renderer may still read it. Allocations live until exit.
            Buffer.BlockCopy(BitConverter.GetBytes(checked((uint)(address + offset + LabelStringHeaderSize))),
                0, buffer, offset, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(0x10000000), 0, buffer, offset + 4, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(bytes.Length), 0, buffer, offset + 8, 4);
            Buffer.BlockCopy(bytes, 0, buffer, offset + LabelStringHeaderSize, bytes.Length);
        }
    }
}
