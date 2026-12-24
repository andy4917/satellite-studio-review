using System.Diagnostics;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using PureHDF;
using Studio.Backend;
using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Host;

/// <summary>One offline exercise of the installed executable. All inputs and damage are local to this run.</summary>
internal static class LocalCheck
{
    public static async Task<int> Run(CancellationToken stop)
    {
        var clock = Stopwatch.StartNew();
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(stop);
        limit.CancelAfter(TimeSpan.FromSeconds(45));
        DirectoryInfo? dir = null;
        string stage = "로컬 임시 폴더 확인";
        try
        {
            LocalPaths.Absolute(Path.GetTempPath());
            dir = Directory.CreateTempSubdirectory("지표 점검 ");
            stage = "합성 자료";
            string root = dir.FullName;
            string FileOf(string name) => dir.GetFiles(name, SearchOption.AllDirectories).Single().FullName;
            JsonElement Read(string name) => JsonSerializer.Deserialize<JsonElement>(File.ReadAllBytes(FileOf(name)));
            string folder = Path.Combine(root, "작업");
            string Id() => Read("case.json").GetProperty("runId").GetString()!;
            WriteInputs(root);
            string input = Path.Combine(root, "input.h5");
            byte[] bytes = File.ReadAllBytes(input);
            var stamp = File.GetLastWriteTimeUtc(input);
            async Task Call(string expected, params string[] args)
            {
                using var output = new StringWriter();
                using var error = new StringWriter();
                int code = await Program.RunLocal(args, limit.Token, output, error);
                bool ok = expected.Length == 0
                    ? code == 0 && error.GetStringBuilder().Length == 0 && output.GetStringBuilder().Length != 0
                    : code != 0 && error.ToString().Contains($"[{expected}]", StringComparison.Ordinal) &&
                        output.GetStringBuilder().Length == 0;
                if (!ok) throw new InvalidDataException($"{args[0]} 종료 {code} · {error.ToString().Trim()}");
            }

            stage = "등록과 기존 파일 보호";
            try
            {
                MintPyReader.Read(input, new RasterReadOptions(MaxBytes: 1), limit.Token);
                throw new InvalidDataException("래스터 읽기 한도 초과를 감지하지 못했습니다.");
            }
            catch (RasterInputException error)
            {
                Check(Failure.From(error) is { Code: "raster_memory_limit", Retryable: false });
            }
            foreach (var measure in new[] { Measure.Velocity, Measure.Change })
            {
                int max = MapBuilder.MaxCells(measure);
                var grid = new RasterGrid(1, max, 32652, 400000, 4100000, 0.01, -0.01);
                MapBuilder.CheckCapacity(grid, measure);
                try
                {
                    MapBuilder.CheckCapacity(grid with { Width = max + 1 }, measure);
                    throw new InvalidDataException("전체 지도 크기 한도를 넘었습니다.");
                }
                catch (MapCapacityException error)
                {
                    Check(Failure.From(error) is { Code: "map_cell_limit", Retryable: false });
                }
            }
            var rates = new VelocityInput(Path.Combine(root, "velocity.h5"), MaskPath: Path.Combine(root, "mask.h5"));
            var summary = VelocityReader.Read(rates, limit.Token, GeoRaster.CoordinateUnit);
            var supplied = VelocityReader.ReadWindows(rates, summary.Sources, [new(0, 0, 2, 2)], limit.Token, GeoRaster.CoordinateUnit)[0];
            Check(supplied.Values is [0, -12, null, null] &&
                supplied.Support is [RateSupport.Numeric, RateSupport.Numeric, RateSupport.NoData, RateSupport.Filtered]);
            var filters = new RasterReadOptions(MaskPath: rates.MaskPath, CoherencePath: rates.MaskPath,
                CoherenceThreshold: 0.8)
            { CaptureExclusions = true };
            int visited = 0;
            MintPyReader.VisitWindows(input, filters, [new(0, 0, 2, 2), new(0, 1, 1, 1)], (index, tile) =>
            {
                if (index == 0)
                    Check(tile.Exclusions is [QualityExclusion.None, QualityExclusion.Coherence,
                        QualityExclusion.Mask, QualityExclusion.Mask]);
                else
                    Check(tile.Exclusions is [QualityExclusion.Coherence] && tile.ValuesMeters.All(double.IsNaN));
                visited++;
            }, limit.Token);
            Check(visited == 2);
            await using (var empty = new Session(Path.Combine(root, "빈 영역"), null, offline: true))
            {
                var project = empty.Workspace.Create(Guid.NewGuid(), "관측 공백");
                var id = Guid.NewGuid();
                var masked = new DatasetInput(input, new(1, 1, 1, 1), Path.Combine(root, "mask.h5"));
                empty.Datasets.Attach(new(project.Id, project.Revision, id, masked), limit.Token);
                var blocked = empty.Studies.Plan(new(project.Id, id, new(Measure.Velocity)), limit.Token);
                Check(blocked is { Valid: 0, Summary: null, CanRun: false, Status: StudyStatus.NoObservations });

                // Preserve the exact native cell centers and caller order across row batching.
                string fractional = Path.Combine(root, "profile.h5");
                new H5File
                {
                    Attributes = new()
                    {
                        ["UNIT"] = "mm",
                        ["FILE_TYPE"] = "timeseries",
                        ["EPSG"] = 4326,
                        ["X_FIRST"] = 126.0,
                        ["Y_FIRST"] = 37.0,
                        ["X_STEP"] = .01,
                        ["Y_STEP"] = -.01
                    },
                    ["date"] = new[] { "20240101", "20240106" },
                    ["timeseries"] = new double[,,] { { { 0, 1, 2, 3, 4 } }, { { 5, 6, 7, 8, 9 } } }
                }.Write(fractional);
                var key = new DatasetKey(project.Id, Guid.NewGuid());
                empty.Datasets.Attach(new(project.Id, empty.Workspace.Open(project.Id).Revision,
                    key.DatasetId, new(fractional)), limit.Token);
                StudyPoint[] points = [new(0, 2), new(0, 1), new(0, 4), new(0, 0), new(0, 2)];
                var profiles = empty.Datasets.Profiles(new(project.Id, key.DatasetId, points), limit.Token);
                Check(profiles.Length == points.Length);
                for (int i = 0; i < points.Length; i++)
                {
                    var sample = empty.Datasets.Sample(key, 0, points[i].Column, limit.Token);
                    Check(profiles[i].Millimetres.SequenceEqual(sample.Millimetres) &&
                        profiles[i].X == sample.X && profiles[i].Column == sample.Column);
                }

                var relativeId = Guid.NewGuid();
                empty.Datasets.Attach(new(project.Id, empty.Workspace.Open(project.Id).Revision,
                    relativeId, new(input)), limit.Token);
                var relative = empty.Datasets.Profiles(new(project.Id, relativeId,
                    [new(0, 1), new(1, 0), new(0, 1)], new(new(0, 0), new(2024, 1, 6))), limit.Token);
                Check(relative.Length == 3 && relative[1].Millimetres.All(v => v is null) &&
                    relative[0].Millimetres.SequenceEqual(relative[2].Millimetres));
                Near(relative[0].Millimetres[0], 1);
                Near(relative[0].Millimetres[1], 0);
                Near(relative[0].Millimetres[4], -5);
            }
            await Call("", "plan", input, folder, "velocity", "--point", "0,1", "--mask", Path.Combine(root, "mask.h5"),
                "--reference", "0,0", "--reference-date", "2024-01-06", "--exclude", "2024-01-21");
            string first = Id();
            await Call("folder_in_use", "demo", folder);
            Check(Id() == first && bytes.SequenceEqual(File.ReadAllBytes(input)));

            stage = "원본 변경 차단과 재시도";
            void ChangeInput(bool changed)
            {
                var copy = (byte[])bytes.Clone();
                if (changed) copy[^1] ^= 1;
                File.WriteAllBytes(input, copy);
                File.SetLastWriteTimeUtc(input, stamp);
            }
            ChangeInput(true);
            await Call("source_changed", "run", folder);
            Check(Read("job.json").GetProperty("status").GetString() == "failed");
            ChangeInput(false);
            await Call("", "run", folder, "--retry");
            string retry = Id();
            Check(retry != first && dir.GetFiles("job.json", SearchOption.AllDirectories).Length == 2);

            stage = "수치·기준·결측과 재개방";
            var plan = Read("study.json");
            await Reopen(folder, Read("case.json"), limit.Token);
            Check(Id() == retry && plan.GetProperty("planId").GetString() == Read("case.json").GetProperty("planId").GetString());
            Check(plan.GetProperty("valid").GetInt32() == 2 && plan.GetProperty("includedDates").Deserialize<string[]>()
                is ["2024-01-01", "2024-01-06", "2024-01-11", "2024-01-31"]);
            var series = plan.GetProperty("focus").GetProperty("series");
            Check(series.GetProperty("dates").Deserialize<string[]>()
                is ["2024-01-01", "2024-01-06", "2024-01-11", "2024-01-21", "2024-01-31"]);
            var values = series.GetProperty("millimetres");
            Near(values[0].GetDouble(), 1);
            Near(values[1].GetDouble(), 0);
            Near(values[4].GetDouble(), -5);
            var map = GeoRaster.ReadWindow(FileOf("map.tif"), new(0, 0, 2, 2));
            Check(map.Grid.Epsg == 32652 && map.Grid.XStep == 20 && map.Grid.YStep == -20);
            Check(map.Values[0] == 0 && map.Values[2] is null && map.Values[3] is null);
            Near(map.Values[1], -73.05);
            var row = File.ReadLines(FileOf("map.csv")).Skip(2).First().Split(',');
            Check(row is ["0", "1", "400030", "4099990", "32652", "los", _, "mm/year", "4", ..]);
            Near(double.Parse(row[6], System.Globalization.CultureInfo.InvariantCulture), -73.05);
            Near(GeoRaster.ReadPoint(FileOf("map-samples.tif"), 0, 1), 4);
            Near(GeoRaster.ReadPoint(FileOf("map-fit-rmse.tif"), 0, 1), 0);

            string copy = Path.Combine(root, "copy.tif");
            File.Copy(FileOf("map.tif"), copy);
            var version = GeoRaster.Inspect(copy, limit.Token).SourceVersion;
            var pixel = new RasterWindow(0, 1, 1, 1);
            Near(GeoRaster.ReadWindow(copy, pixel, limit.Token, version).Values[0], -73.05);
            var lastWrite = File.GetLastWriteTimeUtc(copy);
            var changed = File.ReadAllBytes(copy);
            changed[^1] ^= 1;
            File.WriteAllBytes(copy, changed);
            File.SetLastWriteTimeUtc(copy, lastWrite);
            try
            {
                GeoRaster.ReadWindow(copy, pixel, limit.Token, version);
                throw new InvalidDataException("변경된 지도 조각을 이전 원본의 값으로 읽었습니다.");
            }
            catch (SourceChangedException error) { Check(error.Path == copy); }
            CheckTileWrites(root, limit.Token);

            stage = "현장 계측과 공통 관측일";
            string[] compare = ["compare", folder, Path.Combine(root, "field.csv"), "--positive", "down", "--incidence", "60",
                "--assume-zero-horizontal"];
            await Call("reference_unconfirmed", compare);
            await Call("", [.. compare, "--same-reference"]);
            var station = Read("comparison.json").GetProperty("stations")[0];
            Check(station.GetProperty("pairs").GetArrayLength() == 3);
            Near(station.GetProperty("rmseMm").GetDouble(), Math.Sqrt(2d / 3));

            stage = "공유 파일과 손상 감지";
            ChangeInput(true);
            await Call("source_changed", "review", folder);
            await Call("source_changed", "export", folder);
            Check(dir.GetFiles("*.zip", SearchOption.AllDirectories).Length == 0);
            ChangeInput(false);
            await Call("", "export", folder);
            string archive = FileOf("ground-motion.zip");
            await Call("", "verify", archive);
            await Call("retry_unavailable", "export", folder, "--retry");
            using (var zip = ZipFile.Open(archive, ZipArchiveMode.Update))
            {
                string[] names = ["manifest.json", "study.json", "map.csv", "map.tif", "map-samples.tif",
                    "map-fit-rmse.tif", "README.ko.txt"];
                Check(zip.Entries.Count == names.Length && names.All(name => zip.GetEntry(name) != null));
                using var csv = zip.GetEntry("map.csv")!.Open();
                Check(SHA256.HashData(csv).SequenceEqual(SHA256.HashData(File.ReadAllBytes(FileOf("map.csv")))));
                csv.Position = csv.Length - 3;
                int original = csv.ReadByte();
                csv.Position--;
                csv.WriteByte((byte)(original ^ 1));
            }
            await Call("invalid_data", "verify", archive);
            await Call("", "export", folder, "--retry");
            Check(dir.GetFiles("ground-motion.zip", SearchOption.AllDirectories).Length == 2);
            string mapCsv = FileOf("map.csv");
            byte[] savedCsv = File.ReadAllBytes(mapCsv);
            var altered = (byte[])savedCsv.Clone();
            altered[altered.Length / 2] ^= 1;
            File.WriteAllBytes(mapCsv, altered);
            await Call("output_changed", "review", folder);
            File.WriteAllBytes(mapCsv, savedCsv);
            await Call("", "review", folder);
            File.AppendAllText(mapCsv, " ");
            await Call("output_changed", "review", folder);
            await Call("", "run", folder, "--retry");
            Check(Id() != retry && dir.GetFiles("map.csv", SearchOption.AllDirectories).Length == 2);
            Check(bytes.SequenceEqual(File.ReadAllBytes(input)));
        }
        catch (Exception error)
        {
            Console.Error.WriteLine($"FAIL · {stage} · {(error is OperationCanceledException ? "시간 초과 또는 취소" : error.Message)}");
            return stop.IsCancellationRequested ? 130 : 1;
        }
        finally { dir?.Delete(recursive: true); }
        Console.WriteLine($"PASS · 등록, 재시도, 지도, 현장 대조, 공유 검증 · {clock.Elapsed.TotalSeconds:F2}초");
        return 0;
    }

    // Only the restart needs another process. Other steps run the exact same command dispatcher.
    private static async Task Reopen(string folder, JsonElement saved, CancellationToken token)
    {
        var start = new ProcessStartInfo(Environment.ProcessPath!)
        {
            WorkingDirectory = folder,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardInputEncoding = new UTF8Encoding(false)
        };
        if (Path.GetFileNameWithoutExtension(start.FileName).Equals("dotnet", StringComparison.OrdinalIgnoreCase))
            start.ArgumentList.Add(typeof(LocalCheck).Assembly.Location);
        foreach (var arg in new[] { "--workspace", folder, "--batch", "--offline" }) start.ArgumentList.Add(arg);
        using var child = Process.Start(start) ?? throw new IOException("실행 파일을 열 수 없습니다.");
        var planId = saved.GetProperty("planId").GetString();
        var draft = saved.GetProperty("draft");
        var key = new { projectId = draft.GetProperty("projectId"), jobId = saved.GetProperty("runId"), selectedPlanId = planId };
        await child.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new { version = 1, id = "reopen", method = "study.review", @params = key }));
        var window = new { row = 0, column = 1, height = 2, width = 1 };
        var preview = new
        {
            key.projectId,
            datasetId = draft.GetProperty("datasetId"),
            period = draft.GetProperty("period"),
            relativeTo = draft.GetProperty("relativeTo"),
            window
        };
        await child.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new { version = 1, id = "view", method = "analysis.preview", @params = preview }));
        var batch = new
        {
            preview.projectId,
            preview.datasetId,
            preview.period,
            preview.relativeTo,
            windows = new[] { window with { row = 1, height = 1 }, window }
        };
        await child.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new { version = 1, id = "tiles", method = "analysis.previewBatch", @params = batch }));
        child.StandardInput.Close();
        var output = child.StandardOutput.ReadToEndAsync();
        var errors = child.StandardError.ReadToEndAsync();
        try { await child.WaitForExitAsync(token); }
        catch { if (!child.HasExited) child.Kill(true); throw; }
        Check(child.ExitCode == 0 && (await errors).Length == 0);
        var replies = (await output).Split('\n', StringSplitOptions.RemoveEmptyEntries);
        Check(replies.Length == 3);
        var reply = JsonSerializer.Deserialize<JsonElement>(replies[0]);
        var result = reply.GetProperty("result");
        Check(reply.GetProperty("ok").GetBoolean() && reply.GetProperty("id").GetString() == "reopen" &&
            result.GetProperty("canExport").GetBoolean() && result.GetProperty("plan").GetProperty("planId").GetString() == planId);
        var tile = JsonSerializer.Deserialize<JsonElement>(replies[1]).GetProperty("result");
        Check(!tile.GetProperty("isExample").GetBoolean() &&
            tile.GetProperty("support").Deserialize<string[]>() is ["observed", "maskExcluded"] &&
            tile.GetProperty("values")[1].ValueKind == JsonValueKind.Null);
        Near(tile.GetProperty("values")[0].GetDouble(), -73.05);
        var tiles = JsonSerializer.Deserialize<JsonElement>(replies[2]).GetProperty("result");
        Check(tiles.GetArrayLength() == 2 && tiles[0].GetProperty("summary").ValueKind == JsonValueKind.Null &&
            tiles[0].GetProperty("support")[0].GetString() == "maskExcluded" && JsonElement.DeepEquals(tiles[1], tile));
    }

    private static void Check(bool ok)
    {
        if (!ok) throw new InvalidDataException("예상한 결과와 다릅니다.");
    }

    private static void Near(double? actual, double expected)
    {
        if (actual is not double value || !double.IsFinite(value) || Math.Abs(value - expected) > 1e-7)
            throw new InvalidDataException($"기대값 {expected}, 실제 {actual}");
    }

    private static void CheckTileWrites(string root, CancellationToken token)
    {
        var grid = new RasterGrid(259, 257, 32652, 400000, 4100000, 20, -20);
        var all = new RasterWindow(0, 0, grid.Height, grid.Width);
        int size = grid.Height * grid.Width;
        int[] counts = Enumerable.Range(0, size).Select(i => i % 131).ToArray();
        long[] labels = Enumerable.Range(0, size).Select(i => i == 0 ? 0L : 8_000_000_000L + i).ToArray();
        bool[] flags = Array.ConvertAll(counts, n => n % 3 == 1);
        string a = Path.Combine(root, "counts.tif"), b = Path.Combine(root, "zones.tif"), c = Path.Combine(root, "mask.tif");
        GeoRaster.WriteIntegers(a, grid, counts, "Samples", token);
        GeoRaster.WriteIntegers(b, grid, labels, "Labels", token);
        GeoRaster.WriteMask(c, grid, flags, "Covered", token);
        var samples = GeoRaster.ReadWindow(a, all, token).Values;
        var zones = GeoRaster.ReadWindow(b, all, token).Values;
        var coverage = GeoRaster.ReadWindow(c, all, token).Values;
        for (int i = 0; i < size; i++)
            Check(samples[i] == counts[i] && zones[i] == labels[i] && coverage[i] == (flags[i] ? 1 : 0));
    }

    private static void WriteInputs(string root)
    {
        // After point and date subtraction the retained LOS is [1, 0, -1, -5] mm at [0, 5, 10, 30] days.
        Dictionary<string, object> grid = new()
        {
            ["EPSG"] = 32652,
            ["X_FIRST"] = 400000,
            ["Y_FIRST"] = 4100000,
            ["X_STEP"] = 20,
            ["Y_STEP"] = -20
        };
        new H5File
        {
            Attributes = new(grid) { ["FILE_TYPE"] = "timeseries", ["UNIT"] = "cm" },
            ["date"] = new[] { "20240101", "20240106", "20240111", "20240121", "20240131" },
            ["timeseries"] = new H5Dataset(new double[,,]
            {
                { { 1, 2 }, { double.NaN, 5 } }, { { .9, 1.8 }, { double.NaN, 6 } },
                { { .8, 1.6 }, { double.NaN, 7 } }, { { .6, 99 }, { double.NaN, 8 } },
                { { .4, .8 }, { double.NaN, 9 } }
            }, [3, 1, 1])
        }.Write(Path.Combine(root, "input.h5"));
        var mask = new H5Dataset(new float[,] { { 1, 1 }, { -9999.9f, 0 } }, [2, 2])
        { Attributes = new() { ["missing_value"] = "-9999.9" } };
        new H5File
        {
            Attributes = grid,
            ["mask"] = mask,
            ["temporalCoherence"] = new H5Dataset(new float[,] { { 1, .5f }, { .5f, 1 } }, [2, 2])
        }.Write(Path.Combine(root, "mask.h5"));
        new H5File
        {
            Attributes = new(grid) { ["FILE_TYPE"] = "velocity", ["UNIT"] = "m/year" },
            ["velocity"] = new double[,] { { 0, -.012 }, { double.NaN, 1 } }
        }.Write(Path.Combine(root, "velocity.h5"));
        File.WriteAllText(Path.Combine(root, "field.csv"), """
            gauge_id,date,ground_mm,row,col,input_positive,is_actual
            A,20240101,100,0,1,down,1
            A,20240106,103,0,1,down,1
            A,20240111,999,0,1,down,0
            A,20240121,500,0,1,down,1
            A,20240131,111,0,1,down,1
            """);
    }
}
