using System.Globalization;
using System.Text;
using System.Text.Json;
using Studio.Backend;
using Studio.MintPy;

namespace Studio.Host;

internal static class Program
{
    private const string Help = """
        SatSonar  |  지표 변화 검토
        압축을 푼 폴더에서 PowerShell을 열고 다음과 같이 실행하세요.

        .\engine\SatSonar.Engine.exe check
        .\engine\SatSonar.Engine.exe guide [ko|en|ja]
        .\engine\SatSonar.Engine.exe find <검색어> [ko|en|ja]
        .\engine\SatSonar.Engine.exe explain-example [ko|en|ja]
        .\engine\SatSonar.Engine.exe projects <동작> [인수] [--workspace 폴더]
          list | recent | removed | index | inputs <프로젝트 ID>
          remove | restore <프로젝트 ID> <버전>
          copy | rename <프로젝트 ID> <버전> <이름>
          relink <프로젝트 ID> <버전> <자료 ID> <시계열 경로>
          explain | retry <프로젝트 ID> <작업 ID>
          pack <프로젝트 ID> <버전> [--include-sources]
          inspect <프로젝트.zip> | unpack <프로젝트.zip> <SHA256>
        index는 원본을 읽어 로컬 목록 색인을 갱신합니다.
        앱을 닫은 뒤 실행하세요. remove는 목록에서만 제거합니다.
        프로젝트 묶음에는 작업 경로와 계측값이 들어갈 수 있습니다.
        .\engine\SatSonar.Engine.exe v11 inspect <project.json> [항목] [--source 원본] [--with-network]
        .\engine\SatSonar.Engine.exe v11 import <project.json> <항목> <프로젝트 지문> <자료 지문> <새 이름>
          [--source 원본] [--with-network] [--workspace 폴더]
        --with-network는 선택한 파일 옆의 관측망 자료를 함께 읽습니다.
        .\engine\SatSonar.Engine.exe demo [새 작업 폴더]
        .\engine\SatSonar.Engine.exe inspect-velocity <속도.h5> [--point 행,열] [--mask 파일] [--coherence 파일 --threshold 값]
        .\engine\SatSonar.Engine.exe plan <자료.h5> <새 작업 폴더> <change|velocity|epoch> [설정]
          --point 행,열   --start YYYY-MM-DD   --end YYYY-MM-DD   --dataset timeseries
          --window 행,열,높이,너비   --reference 행,열   --reference-date YYYY-MM-DD
          --minimum 개수   --exclude 날짜,날짜   --mask 파일   --coherence 파일 --threshold 값
        .\engine\SatSonar.Engine.exe run <작업 폴더> [--retry]
        .\engine\SatSonar.Engine.exe review <작업 폴더>
        .\engine\SatSonar.Engine.exe compare <작업 폴더> <계측.csv|xlsx|xls> --positive down|up
          [--coordinates 파일.csv] [--incidence 각도 --assume-zero-horizontal] [--same-reference] [--minimum 개수]
        .\engine\SatSonar.Engine.exe export <작업 폴더> [--retry]
        .\engine\SatSonar.Engine.exe verify <공유.zip>

        명령은 로컬에서 실행합니다. 행·열은 등록한 영역에서 0부터 셉니다.
        시선 방향 변위만으로 수직 침하를 판단할 수 없습니다.
        계측 대조에서 --same-reference는 변경한 기준점과 같은 기준임을 직접 확인했을 때만 사용하세요.

        Local processing host (protocol 1)
        .\engine\SatSonar.Engine.exe --workspace <directory> [--engine <python.exe> [--engine-timeout-seconds N]] [--offline] [--batch] [--draft-projects]
        .\engine\SatSonar.Engine.exe --schema
        .\engine\SatSonar.Engine.exe --mcp

        Use UTF-8 JSON Lines on stdin and stdout. --batch runs requests in order.
        --draft-projects defers empty project creation until the first attachment or job.
        --offline disables remote data services. An engine is optional for native analysis.
        --mcp reads a temporary SATSONAR_MCP_GRANT from the environment. No workspace argument is allowed.
        """;

    public static async Task<int> Main(string[] args)
    {
        // A raw control character is invalid anywhere in JSON. Reject only the
        // damaged line, even if the decoder already buffered the next request.
        var input = (Encoding)new UTF8Encoding(false).Clone();
        input.DecoderFallback = new DecoderReplacementFallback("\u0001");
        Console.InputEncoding = input;
        Console.OutputEncoding = new UTF8Encoding(false);
        if (args is ["--schema"])
        {
            Console.WriteLine(Schema.Export());
            return 0;
        }
        if (args is ["--help"] or ["-h"])
        {
            Console.WriteLine(Help);
            return 0;
        }
        using var shutdown = new CancellationTokenSource();
        Console.CancelKeyPress += (_, e) => { e.Cancel = true; shutdown.Cancel(); };
        if (args is ["--mcp"]) return await ProjectMcp.RunAsync(Console.In, Console.Out, shutdown.Token);
        if (args.Length != 0 && !args[0].StartsWith('-'))
            return await RunLocal(args, shutdown.Token, Console.Out, Console.Error);
        string? directory = null, python = null;
        int? timeout = null;
        bool batch = false, offline = false, draftProjects = false;
        for (int i = 0; i < args.Length; i++)
        {
            bool hasValue = i + 1 < args.Length && !string.IsNullOrWhiteSpace(args[i + 1]) && !args[i + 1].StartsWith('-');
            switch (args[i])
            {
                case "--workspace" when hasValue && directory is null: directory = args[++i]; break;
                case "--engine" when hasValue && python is null: python = args[++i]; break;
                case "--engine-timeout-seconds" when hasValue && timeout is null:
                    if (!int.TryParse(args[++i], NumberStyles.None, CultureInfo.InvariantCulture, out int seconds) ||
                        seconds is < 1 or > MintPyEngine.MaxTimeoutSeconds)
                    {
                        Console.Error.WriteLine($"Use 1 through {MintPyEngine.MaxTimeoutSeconds} seconds.");
                        return 2;
                    }
                    timeout = seconds;
                    break;
                case "--offline": offline = true; break;
                case "--batch": batch = true; break;
                case "--draft-projects": draftProjects = true; break;
                default: Console.Error.WriteLine(Help); return 2;
            }
        }
        if (string.IsNullOrWhiteSpace(directory) || (timeout.HasValue && python is null))
        {
            Console.Error.WriteLine(Help);
            return 2;
        }
        try
        {
            await using var session = new Session(DeskOptions.PathOf(directory), python, offline, timeout, draftProjects);
            using var output = Console.OpenStandardOutput();
            var protocol = new Protocol(session, output);
            return await protocol.Serve(Console.In, batch, shutdown.Token);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(JsonSerializer.Serialize(Failure.From(ex), StudioJson.Options));
            return 1;
        }
    }

    internal static async Task<int> RunLocal(string[] args, CancellationToken token, TextWriter output, TextWriter error)
    {
        try
        {
            return args is ["check"] ? await LocalCheck.Run(token) : await DeskCommands.Execute(args, token, output);
        }
        catch (OperationCanceledException) { error.WriteLine("작업을 취소했습니다."); return 130; }
        catch (Exception ex)
        {
            var failure = Failure.From(ex);
            error.WriteLine($"[{failure.Code}] {failure.Message}");
            return ex is ArgumentException or FormatException ? 2 : 1;
        }
    }
}
