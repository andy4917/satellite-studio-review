using System.Globalization;

namespace Studio.Backend;

public enum GuideLanguage { Ko, En, Ja }
public sealed record LanguageChoice(GuideLanguage? Language = null);
public sealed record GuideSettings(GuideLanguage Language, GuideLanguage[] Available);

public sealed partial class Workspace
{
    private sealed record Preference(GuideLanguage Language);

    public GuideSettings GuideSettings(LanguageChoice choice)
    {
        lock (_writer)
        {
            var file = Path.Combine(Path.GetDirectoryName(_projects)!, "guide-language.json");
            if (choice.Language is { } language)
                StudioJson.Save(file, new Preference(language));
            var current = choice.Language ?? (File.Exists(file) ? StudioJson.Read<Preference>(file).Language :
                CultureInfo.CurrentUICulture.TwoLetterISOLanguageName switch
                {
                    "en" => GuideLanguage.En,
                    "ja" => GuideLanguage.Ja,
                    _ => GuideLanguage.Ko
                });
            return new(current, Enum.GetValues<GuideLanguage>());
        }
    }
}
