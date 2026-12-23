using System.IO.Compression;
using System.Text;

/// <summary>Minimal single-sheet log in centimetres. No office application or macros.</summary>
internal static class SurveyBook
{
    internal static void Write(string path, string[] dates, bool repeat)
    {
        using var zip = ZipFile.Open(path, ZipArchiveMode.Create);
        void Part(string name, string xml)
        {
            var entry = zip.CreateEntry(name);
            entry.LastWriteTime = new DateTimeOffset(2022, 12, 31, 0, 0, 0, TimeSpan.Zero);
            using var writer = new StreamWriter(entry.Open(), new UTF8Encoding(false));
            writer.Write(xml);
        }
        Part("[Content_Types].xml", """
            <Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
              <Default Extension="xml" ContentType="application/xml"/>
              <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
              <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
              <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
            </Types>
            """);
        static string Relationship(string type, string target) => $"""
            <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
              <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{type}" Target="{target}"/>
            </Relationships>
            """;
        Part("_rels/.rels", Relationship("officeDocument", "xl/workbook.xml"));
        Part("xl/_rels/workbook.xml.rels", Relationship("worksheet", "worksheets/sheet1.xml"));
        Part("xl/workbook.xml", """
            <workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
                      xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
              <sheets><sheet name="현장기록" sheetId="1" r:id="rId1"/></sheets>
            </workbook>
            """);
        var sheet = new StringBuilder("""
            <worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
              <row r="1"><c r="A1" t="inlineStr"><is><t>관리번호: P1</t></is></c></row>
              <row r="2">
                <c r="B2" t="inlineStr"><is><t>일자</t></is></c>
                <c r="F2" t="inlineStr"><is><t>침하량(cm)</t></is></c>
                <c r="G2" t="inlineStr"><is><t>누계</t></is></c>
              </row>
            """);
        decimal[] down = [0, .2m, .4m, 1.2m];
        for (int i = 0; i < dates.Length + (repeat ? 1 : 0); i++)
        {
            int row = i + 3, index = i % dates.Length;
            sheet.Append($"""
                <row r="{row}">
                  <c r="B{row}" t="inlineStr"><is><t>{dates[index]}</t></is></c>
                  <c r="G{row}"><v>{down[index]}</v></c>
                </row>
                """);
        }
        Part("xl/worksheets/sheet1.xml", sheet.Append("</sheetData></worksheet>").ToString());
    }
}
