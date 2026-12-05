using System;
using System.ComponentModel;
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

        private GameMemory(SafeProcessHandle handle, long moduleBase, bool writable)
        {
            this.handle = handle;
            this.moduleBase = moduleBase;
            this.writable = writable;
        }

        public static GameMemory Attach(bool writable)
        {
            if (Environment.OSVersion.Platform != PlatformID.Win32NT)
                throw new PlatformNotSupportedException("Attach from Windows or a Windows runtime under Wine.");

            var processes = Process.GetProcessesByName("MomodoraRUtM");
            try
            {
                if (processes.Length != 1)
                    throw new InvalidOperationException("Start exactly one Momodora: Reverie Under the Moonlight process.");

                var process = processes[0];
                var module = process.MainModule;
                if (module.ModuleMemorySize != 40222720)
                    throw new InvalidOperationException("Unsupported game build. Expected Momodora 1.07.");

                const uint processVmRead = 0x0010;
                const uint processVmWrite = 0x0020;
                const uint processVmOperation = 0x0008;
                var access = processVmRead;
                if (writable)
                    access |= processVmWrite | processVmOperation;

                var handle = OpenProcess(access, false, process.Id);
                if (!handle.IsInvalid)
                    return new GameMemory(handle, module.BaseAddress.ToInt64(), writable);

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

        public bool InGame => ReadDouble(Follow(0x2379600, 0x0, 0x4) + 0x790) != 0;
        public int Room => ReadInt32(moduleBase + 0x237C360);
        public double SaveCount => ReadDouble(SaveState());
        public double DeathCount => ReadDouble(Follow(0x2371EA8, 0x4) + 0x530);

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

        public bool RestoreCrestFragment(int id)
        {
            if (!writable)
                throw new InvalidOperationException("Attach with write access to restore items.");
            if (id < 50 || id > 53)
                throw new ArgumentOutOfRangeException(nameof(id));

            RequireLoadedSave();
            var header = Follow(0x23782DC, 0x1ac);
            var start = ReadPointer(header + 0xC);
            var countAddress = header + 4;
            var count = ReadInt32(countAddress);
            var capacity = InventoryCapacity(start);
            var items = ReadInventory(start, count, capacity);
            if (items.Contains((double)id))
                return false;
            if (count == capacity)
                throw new InvalidOperationException("The inventory has no allocated slot for a crest.");

            var slot = start + count * 16;
            var crestCountAddress = SaveState() + 0x5f0;
            var priorSlot = Read(slot, 8);
            var priorCrestCount = Read(crestCountAddress, 8);
            var crestCount = Math.Min(4, items.Count(item => item >= 50 && item <= 53) + 1);

            // Publish the inventory count after the new entry and derived crest count are ready.
            Write(slot, BitConverter.GetBytes((double)id));
            try
            {
                Write(crestCountAddress, BitConverter.GetBytes((double)crestCount));
                Write(countAddress, BitConverter.GetBytes(count + 1));
            }
            catch (Win32Exception)
            {
                Write(slot, priorSlot);
                Write(crestCountAddress, priorCrestCount);
                throw;
            }
            return true;
        }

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
        private static extern SafeProcessHandle OpenProcess(uint access, bool inherit, int processId);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool ReadProcessMemory(SafeProcessHandle process, IntPtr address,
            [Out] byte[] buffer, UIntPtr count, out UIntPtr transferred);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool WriteProcessMemory(SafeProcessHandle process, IntPtr address,
            byte[] buffer, UIntPtr count, out UIntPtr transferred);
    }
}
