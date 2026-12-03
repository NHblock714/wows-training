from pathlib import Path
import os
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from wows_training.app import main

if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        log_root = Path.home() / "Documents/WOWSTraining"
        if "--smoke-output" in sys.argv:
            log_root = Path(sys.argv[sys.argv.index("--smoke-output") + 1])
        log_root.mkdir(parents=True, exist_ok=True)
        log = log_root / "startup-error.log"
        log.write_text(traceback.format_exc(), encoding="utf-8")
        if sys.stderr:
            traceback.print_exc()
        if "--smoke-output" not in sys.argv and "--parse-worker" not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"程序启动失败，请保留完整程序目录。诊断记录：\n{log}", "WOWS 赛训工作台", 0x10)
        code = 2
    raise SystemExit(code)
