using Studio.Backend;
using Studio.MintPy;

namespace Studio.Host;

internal static class V11Commands
{
    public static int Execute(string[] args, CancellationToken token, TextWriter output)
    {
        string workspace = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "SatSonar", "workspace");
        if (args is [.., "--workspace", var root])
        {
            workspace = DeskOptions.PathOf(root);
            args = args[..^2];
        }
        bool network = args is [.., "--with-network"];
        if (network) args = args[..^1];
        string? external = null;
        if (args is [.., "--source", var path])
        {
            external = DeskOptions.PathOf(path);
            args = args[..^2];
        }
        bool inspect = args is ["v11", "inspect", _] or ["v11", "inspect", _, _];
        if (!inspect && args is not ["v11", "import", _, _, _, _, _]) throw Usage();
        string manifest = DeskOptions.PathOf(args[2]);
        string? key = args.Length > 3 ? args[3] : null;
        if (key is null && (network || external is not null)) throw Usage();
        if (inspect)
        {
            var data = Workspace.InspectV11(new(manifest, key is null ? null : [new(key, external, network)]), token);
            output.WriteLine($"{data.Name}  ·  기존 실행 {data.RunCount}건");
            output.WriteLine($"프로젝트 지문  {data.ProjectVersion}");
            foreach (var item in data.Entries.Where(i => key is null || i.Key == key))
            {
                string status = item.State switch
                {
                    V11State.Ready => "시계열 확인",
                    V11State.ExternalSelectionRequired => "외부 자료를 직접 선택하세요.",
                    V11State.Missing => "원본이 없습니다.",
                    V11State.BlockedPath or V11State.LinkedStorage => "다른 위치로 연결된 자료를 읽지 않았습니다.",
                    V11State.NoSamples => "유효한 관측이 없습니다.",
                    V11State.UnsupportedModule => "지원하지 않는 프로젝트 종류입니다.",
                    V11State.UnsupportedFormat or V11State.NotTimeSeries => "가져올 수 있는 시계열 형식이 아닙니다.",
                    V11State.Unavailable => "파일에 접근할 수 없습니다.",
                    _ => "자료 형식과 내용을 확인하세요."
                };
                output.WriteLine($"{item.Key}  {item.FileName}  ·  {status}");
                if (item.Series is not { } series || item.State != V11State.Ready) continue;
                output.WriteLine($"{series.FirstDate:yyyy-MM-dd} – {series.LastDate:yyyy-MM-dd}  ·  {series.DateCount}일");
                output.WriteLine(StudyText.Direction(series.Component));
                if (series.Component == "los")
                    output.WriteLine(series.ReadNetwork
                        ? $"관측망 연결 {series.Network.Connected}칸 · 미확인 {series.Network.Unknown}칸 · 단절 {series.Network.Disconnected}칸 · 없음 {series.Network.Missing}칸"
                        : "동반 관측망을 읽지 않았습니다. 연결 여부는 미확인입니다.");
                output.WriteLine($"자료 지문  {series.SourceVersion}");
            }
            output.WriteLine("과거 실행과 보정 설정은 이전하지 않습니다. 필요한 분석은 새로 계산하세요.");
            if (key is not null && !data.Entries.Any(v => v.Key == key && v.State == V11State.Ready)) return 1;
            return data.Module != V11Module.Unsupported && data.Entries.Any(v => v.State == V11State.Ready) ? 0 : 1;
        }
        string source = Directory.Exists(manifest) ? manifest : Path.GetDirectoryName(manifest)!;
        if (LocalPaths.Within(workspace, source))
            throw new DomainException("v11_overlap", "원본 프로젝트와 다른 위치에 작업공간을 지정하세요.");
        using var store = new Workspace(DeskOptions.PathOf(workspace));
        V11Selection selected = new(key!, Guid.NewGuid(), args[5], external, network);
        var result = store.ImportV11(new(manifest, args[4], Guid.NewGuid(), args[6], [selected]), token);
        output.WriteLine($"{result.Project.Id:D}  {result.Project.Revision}  {result.Project.Name}");
        output.WriteLine("선택한 시계열을 읽기 전용으로 연결했습니다. 기존 분석은 새로 계산하세요.");
        return 0;
    }

    private static ArgumentException Usage() => new("v11 inspect 또는 v11 import의 인수를 확인하세요. --help에서 사용법을 볼 수 있습니다.");
}
