// 업데이트 시험용 가짜 StartupManager.exe.
// 자기 폴더의 ver.txt(판)와 mode.txt(run|crash|exit0)를 읽고, 인수와 판을 %SM_TEST_LOG% 에 한 줄 남긴다.
//   run   : 60초 동안 살아 있다(창·감시 흉내)
//   crash : 곧바로 1 로 끝난다(새 판이 켜지자마자 죽는 경우)
//   exit0 : 곧바로 0 으로 끝난다
using System;
using System.IO;
using System.Threading;

class FakeApp {
    static int Main(string[] args) {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string ver = File.Exists(Path.Combine(dir, "ver.txt")) ? File.ReadAllText(Path.Combine(dir, "ver.txt")).Trim() : "?";
        string mode = File.Exists(Path.Combine(dir, "mode.txt")) ? File.ReadAllText(Path.Combine(dir, "mode.txt")).Trim() : "run";
        string log = Environment.GetEnvironmentVariable("SM_TEST_LOG");
        if (!string.IsNullOrEmpty(log)) {
            // 여러 개가 동시에 쓰면 파일이 잠길 수 있어 몇 번 다시 시도한다
            for (int i = 0; i < 50; i++) {
                try { File.AppendAllText(log, ver + " " + string.Join(" ", args) + Environment.NewLine); break; }
                catch (IOException) { Thread.Sleep(20); }
            }
        }
        if (mode == "crash") return 1;
        if (mode == "exit0") return 0;
        Thread.Sleep(60000);
        return 0;
    }
}
