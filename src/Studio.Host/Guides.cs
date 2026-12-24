using System.Text;
using Studio.Backend;

namespace Studio.Host;

internal enum TaskRequirement { Local, Network, Account, Engine, Approval }
internal enum EnvironmentBlock { Offline, EngineNotConfigured }
internal sealed record GuidePage(GuideLanguage Language, string Markdown);
internal sealed record FindTopic(string Query, GuideLanguage? Language = null);
internal sealed record TaskMatch(string Id, string Method, string Title, TaskRequirement Requirement, EnvironmentBlock? Block);

internal static class Guides
{
    private sealed record Entry(string Id, string Method, TaskRequirement Requirement, string[] Labels, string[] Terms);
    private static readonly Lazy<Entry[]> Index = new(ReadIndex);
    internal static GuidePage Guide(GuideLanguage language) =>
        new(language, Read($"Guide.{language.ToString().ToLowerInvariant()}.md"));

    private static string Read(string name)
    {
        using var stream = typeof(Guides).Assembly.GetManifestResourceStream(name)
            ?? throw new InvalidDataException("The local guide is incomplete.");
        using var reader = new StreamReader(stream, new UTF8Encoding(false, true));
        return reader.ReadToEnd();
    }

    private static string Key(string s) => new(s.Normalize(NormalizationForm.FormKC).ToLowerInvariant()
        .Where(char.IsLetterOrDigit).ToArray());

    private static Entry[] ReadIndex()
    {
        var rows = Read("GuideTopics.tsv").Split('\n', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        HashSet<string> ids = [];
        return Array.ConvertAll(rows, row =>
        {
            var parts = row.Split('\t');
            if (parts.Length != 7 || !ids.Add(parts[0]) || !Operations.Methods.ContainsKey(parts[1]) ||
                !Enum.TryParse<TaskRequirement>(parts[2], out var dependency) || parts.Any(string.IsNullOrWhiteSpace))
                throw new InvalidDataException("Invalid task entry in the local guide.");
            var labels = parts[3..6];
            string[] terms = [parts[0], parts[1], .. labels, .. parts[6].Split(';')];
            return new Entry(parts[0], parts[1], dependency, labels, terms.Select(Key).Distinct().ToArray());
        });
    }

    internal static TaskMatch[] Search(string query, GuideLanguage language, bool offline, bool configured)
    {
        if (query.Length > 256) throw new ArgumentException("Use a shorter search term.");
        string key = Key(query);
        if (key.Length == 0 && !string.IsNullOrWhiteSpace(query)) return [];
        int Score(Entry item)
        {
            if (key.Length == 0) return 1;
            int best = 0;
            foreach (string term in item.Terms)
            {
                if (term == key) return 3;
                if (term.StartsWith(key, StringComparison.Ordinal)) best = 2;
                else if (best == 0 && term.Contains(key, StringComparison.Ordinal)) best = 1;
            }
            return best;
        }
        EnvironmentBlock? Block(TaskRequirement dependency) => dependency switch
        {
            TaskRequirement.Account or TaskRequirement.Network when offline => EnvironmentBlock.Offline,
            TaskRequirement.Engine when !configured => EnvironmentBlock.EngineNotConfigured,
            _ => null
        };
        return Index.Value.Select(item => (item, rank: Score(item))).Where(x => x.rank > 0)
            .OrderByDescending(x => x.rank)
            .Select(x => new TaskMatch(x.item.Id, x.item.Method, x.item.Labels[(int)language],
                x.item.Requirement, Block(x.item.Requirement))).ToArray();
    }
}
