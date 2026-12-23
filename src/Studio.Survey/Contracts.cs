namespace Studio.Survey;

/// <summary>Values are always in mm. InputUnit describes the original file.
/// A compatibility default without an explicit source or caller sign has SignDeclared=false.</summary>
public sealed record SurveyDocument(
    string SourcePath, string SourceFormat, string InputUnit, string InputPositive,
    bool SignDeclared, IReadOnlyList<SurveyStation> Stations, string SourceSha256);

public sealed record SurveyStation(
    string Id, string Name, string Site, double? Longitude, double? Latitude,
    int? Row, int? Column, DateOnly? Installed, string Note, IReadOnlyList<SurveyObservation> Observations);

/// <summary>IsActual = null means the source does not identify actual versus interpolated.</summary>
public sealed record SurveyObservation(DateOnly Date, double ValueMm, bool? IsActual, string Note);

public sealed record SurveyCoordinate(string Id, double X, double Y, string Crs);

/// <summary>Source row and column numbers are one-based. Grid row and column are zero-based.</summary>
public sealed class SurveyInputException(
    string code, string message, string? sheet = null, int? row = null, int? column = null, Exception? inner = null)
    : ArgumentException(Location(sheet, row, column) + message, inner)
{
    public string Code { get; } = code;
    public string? Sheet { get; } = sheet;
    public int? Row { get; } = row;
    public int? Column { get; } = column;

    internal SurveyInputException AtRow(int actualRow) => new(Code, message, Sheet, actualRow, Column, this);

    private static string Location(string? sheet, int? row, int? column)
    {
        if (sheet is null) return "";
        var label = sheet;
        if (row is not null) label += $" {row}행";
        if (column is not null) label += $" {column}열";
        return label + " · ";
    }
}
