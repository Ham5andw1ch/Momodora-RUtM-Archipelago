// Loopback console host for the Memory Bridge. It negotiates the client version,
// attaches to the game as requests arrive, and translates line commands into GameMemory
// calls.

using System;
using System.Globalization;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Text;
using Momodora.Memory;

internal static class MemoryHost
{
    private const int Port = 43807;
    // Read the build's embedded release version for the handshake.
    private static readonly string Version = ReadVersion();
    private static readonly string Greeting = $"momodora-memory/2 {Version}";

    private static string ReadVersion()
    {
        using (var reader = new StreamReader(typeof(MemoryHost).Assembly.GetManifestResourceStream("Momodora.Version")))
            return reader.ReadToEnd().Trim();
    }

    private static readonly string LogPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "inventory-bridge.log");

    // Write optional diagnostics without making audit availability a game requirement.
    private static void Audit(string message)
    {
        try
        {
            if (File.Exists(LogPath) && new FileInfo(LogPath).Length >= 1024 * 1024)
            {
                File.Delete(LogPath + ".1");
                File.Move(LogPath, LogPath + ".1");
            }
            File.AppendAllText(LogPath, $"{DateTime.UtcNow:O} {message}{Environment.NewLine}");
        }
        catch (Exception error) when (error is IOException || error is UnauthorizedAccessException) { }
    }

    // Parse host flags, bind loopback, and serve clients until the configured parent exits.
    private static int Main(string[] args)
    {
        CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        bool writable = false;
        int? parentId = null;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--write")
                writable = true;
            else if (args[i] == "--parent" && i + 1 < args.Length &&
                int.TryParse(args[++i], out var pid) && pid > 0)
                parentId = pid;
            else
            {
                Console.Error.WriteLine("Usage: Momodora.MemoryHost.exe [--write] [--parent PID]");
                return 2;
            }
        }
        if (Environment.OSVersion.Platform != PlatformID.Win32NT)
        {
            Console.Error.WriteLine("Run the bridge beside the 1.07 game, on Windows or under Wine.");
            return 1;
        }

        var listener = new TcpListener(IPAddress.Loopback, Port);
        Process parent = null;
        try
        {
            if (parentId.HasValue)
            {
                parent = Process.GetProcessById(parentId.Value);
                if (!string.Equals(parent.ProcessName, "MomodoraRUtM", StringComparison.OrdinalIgnoreCase))
                    throw new ArgumentException("Parent PID is not Momodora.");
            }

            listener.Start();
            if (parent != null)
            {
                parent.Exited += (_, __) => listener.Stop();
                parent.EnableRaisingEvents = true;
            }
            Audit($"started parent={parentId} writable={writable}");
            Console.WriteLine("Momodora bridge listening on 127.0.0.1:" + Port);
            while (parent == null || !parent.HasExited)
            {
                using (var client = listener.AcceptTcpClient())
                {
                    client.NoDelay = true;
                    client.ReceiveTimeout = 10000;
                    client.SendTimeout = 5000;
                    try { Serve(client.GetStream(), writable, parentId); }
                    catch (IOException) { }
                }
            }
            return 0;
        }
        catch (Exception error) when (error is SocketException || error is InvalidOperationException ||
            error is ArgumentException)
        {
            if (parent != null && parent.HasExited)
                return 0;
            Console.Error.WriteLine(error.Message);
            return 1;
        }
        finally
        {
            listener.Stop();
            parent?.Dispose();
        }
    }

    // Require the version handshake before accepting commands on this connection.
    private static void Serve(Stream stream, bool writable, int? parentId)
    {
        using (var reader = new StreamReader(stream, Encoding.UTF8, false, 1024, true))
        using (var writer = new StreamWriter(stream, new UTF8Encoding(false), 1024, true) { AutoFlush = true })
        {
            GameMemory game = null;
            string trace = "-";
            try
            {
                writer.WriteLine("ok\t" + Greeting);
                string hello = reader.ReadLine();
                if (hello == null)
                    return;
                if (hello != "hello " + Greeting)
                {
                    writer.WriteLine($"error\tMomodora memory bridge requires client v{Version}. Update the client and bridge together.");
                    return;
                }
                writer.WriteLine("ok\t" + Greeting);

                string request;
                while ((request = reader.ReadLine()) != null)
                {
                    try
                    {
                        if (request == "bridge-info")
                        {
                            writer.WriteLine($"ok\t{writable}|{typeof(MemoryHost).Module.ModuleVersionId:D}");
                            continue;
                        }
                        // bridge-info is available before the player starts the game.
                        // Other requests attach on demand and reopen stale handles.
                        if (game == null || !game.IsRunning)
                        {
                            game?.Dispose();
                            game = null;
                            game = GameMemory.Attach(writable, parentId);
                        }
                        if (request.StartsWith("observe ", StringComparison.Ordinal))
                        {
                            trace = request.Substring("observe ".Length);
                            if (trace.Length != 12 || !trace.All(Uri.IsHexDigit))
                                throw new ArgumentException("Invalid inventory trace ID.");
                            writer.WriteLine("ok\t" + game.ObserveInventory());
                        }
                        else
                            writer.WriteLine("ok\t" + Execute(game, request, message => Audit($"trace={trace} {message}")));
                    }
                    catch (Exception error) when (!(error is IOException))
                    {
                        var message = error.Message.Replace('\r', ' ').Replace('\n', ' ');
                        if (request.StartsWith("reconcile ", StringComparison.Ordinal) ||
                            request.StartsWith("trim-inventory ", StringComparison.Ordinal) ||
                            request.StartsWith("clear-garden-key-flag ", StringComparison.Ordinal))
                            Audit($"trace={trace} request={request} error={message}");
                        writer.WriteLine("error\t" + message);
                    }
                }
            }
            finally
            {
                game?.Dispose();
            }
        }
    }

    // Decode the line protocol and route each validated request to its game operation.
    private static string Execute(GameMemory game, string request, Action<string> audit)
    {
        switch (request)
        {
            case "pid": return game.ProcessId.ToString();
            case "in-game": return game.InGame.ToString();
            case "conversation": return game.InConversation.ToString();
            case "room": return game.Room.ToString();
            case "gameplay": return game.ObserveGameplay();
            case "gameplay save-sync": return game.ObserveGameplay(includeMunny: true);
            case "shop-stock": return game.ObserveShopStock();
            case "munny": return game.ObserveMunny();
            case "saves": return game.SaveCount.ToString("R");
            case "deaths": return game.DeathCount.ToString("R");
            case "equipment": return string.Join(",", game.ReadEquipment().Select(item => item.ToString("R")));
            case "inventory": return string.Join(",", game.ReadInventory().Select(item => item.ToString("R")));
        }

        var fields = request.Split(' ');
        if ((fields.Length == 4 || fields.Length == 6) && fields[0] == "restore-munny" &&
            int.TryParse(fields[1], out var expectedMunny) &&
            double.TryParse(fields[2], out var deaths) && int.TryParse(fields[3], out var munny))
        {
            if (fields.Length == 4)
                return game.RestoreMunny(expectedMunny, deaths, munny).ToString();
            if (int.TryParse(fields[4], out var process) && double.TryParse(fields[5], out var saves))
                return game.RestoreMunny(expectedMunny, deaths, munny, process, saves).ToString();
        }

        if (fields.Length == 5 && fields[0] == "clear-garden-key-flag" &&
            int.TryParse(fields[1], out var expectedProcess) &&
            double.TryParse(fields[2], out var expectedSaves) &&
            double.TryParse(fields[3], out var expectedDeaths) &&
            int.TryParse(fields[4], out var expectedRoom))
            return game.ClearGardenKeyFlag(expectedProcess, expectedSaves, expectedDeaths, expectedRoom, audit).ToString();

        if (fields.Length >= 2 && fields[0] == "pickup-labels" && int.TryParse(fields[1], out var pickupRoom))
        {
            var labels = new Dictionary<int, byte[]>();
            var icons = new Dictionary<int, int>();
            foreach (var field in fields.Skip(2))
            {
                var pair = field.Split(':');
                if (pair.Length != 3 || !int.TryParse(pair[0], out var pickupSource) ||
                    !int.TryParse(pair[1], out var icon) || icon < -1 || icon > 54 ||
                    Sources107.PickupStringOffset(pickupSource) < 0 || pickupRoom < 0)
                    throw new ArgumentException("Invalid pickup source.");
                var label = Convert.FromBase64String(pair[2]);
                if (label.Length == 0 || label.Length > 239 || label.Contains((byte)0))
                    throw new ArgumentException("Invalid pickup text.");
                labels.Add(pickupSource, label);
                icons.Add(pickupSource, icon);
            }
            return game.UpdatePickupLabels(pickupRoom, labels, icons, audit);
        }

        if ((fields.Length == 4 || fields.Length == 5) && fields[0] == "shop-set" &&
            int.TryParse(fields[1], out var source) &&
            double.TryParse(fields[2], out var expected) && double.TryParse(fields[3], out var replacement))
            return game.SetShopStock(source, expected, replacement,
                fields.Length == 5 ? Convert.FromBase64String(fields[4]) : null).ToString();

        if (fields.Length == 4 && fields[0] == "shop-label" && int.TryParse(fields[1], out var labelSource) &&
            int.TryParse(fields[2], out var labelToken))
            return game.RefreshShopLabels(labelSource, labelToken, Convert.FromBase64String(fields[3])).ToString();

        if (fields.Length == 2 && fields[0] == "shop-hold")
        {
            var stock = fields[1].Split(',').Select(entry => entry.Split(':'))
                .ToDictionary(pair => int.Parse(pair[0]), pair => int.Parse(pair[1]));
            return game.HoldSoldOutShopItems(stock).ToString();
        }

        if (fields.Length == 2 && (fields[0] == "shop-receipts" || fields[0] == "shop-clear"))
        {
            var receipts = game.TakeShopReceipts(fields[1].Split(',').Select(int.Parse).ToArray(), fields[0] == "shop-clear");
            if (receipts.Length != 0)
                audit($"shop receipts={string.Join(",", receipts)}");
            return string.Join(",", receipts);
        }

        if ((fields.Length == 3 || fields.Length == 4) && fields[0] == "trim-inventory")
        {
            var earned = new Dictionary<int, int>();
            if (fields[1] != "-")
            {
                foreach (string entry in fields[1].Split(','))
                {
                    var pair = entry.Split(':');
                    if (pair.Length != 2 || !int.TryParse(pair[0], out var id) ||
                        !int.TryParse(pair[1], out var total) || earned.ContainsKey(id))
                        throw new ArgumentException("Invalid server item totals.");
                    earned.Add(id, total);
                }
            }
            var managed = fields[2] == "-" ? new HashSet<int>() : new HashSet<int>(fields[2].Split(',').Select(int.Parse));
            return game.TrimInventory(earned, managed, audit, fields.Length == 4 ? fields[3] : null);
        }

        if ((fields.Length == 3 || fields.Length == 4) && fields[0] == "reconcile" &&
            int.TryParse(fields[1], out var itemId) && int.TryParse(fields[2], out var quantity))
            return game.ReconcileItem(itemId, quantity, audit, fields.Length == 4 ? fields[3] : null);

        if (fields.Length == 2 && fields[0] == "kill" && int.TryParse(fields[1], out var room))
        {
            game.KillPlayer(room);
            audit($"kill room={room}");
            return "True";
        }

        throw new ArgumentException("Unknown memory helper request.");
    }
}
