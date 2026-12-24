// 이름만 같은 무해한 프로그램. 실행되면 자기 옆에 표시 파일을 남긴다.
static class Decoy { static void Main() { System.IO.File.WriteAllText(System.Reflection.Assembly.GetExecutingAssembly().Location + ".ran", "ran"); } }
