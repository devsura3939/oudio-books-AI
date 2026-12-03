import sys
import os

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import socket
import uvicorn
import webbrowser
import threading
import time

PORT = int(os.environ.get("PORT", "8000"))
# Phone access over Wi-Fi is opt-in (it exposes the server to your network):
#   set AUDIOREAD_LAN=1   (or run:  python main.py --lan)
LAN_MODE = os.environ.get("AUDIOREAD_LAN", "").strip().lower() in ("1", "true", "yes") or "--lan" in sys.argv
HOST = "0.0.0.0" if LAN_MODE else "127.0.0.1"


def lan_ip() -> str:
    """Best-effort LAN address of this PC (no packets are actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return ""
    finally:
        s.close()


def open_browser():
    time.sleep(1.5)
    print("Opening AudioRead Studio in your web browser...")
    webbrowser.open(f"http://127.0.0.1:{PORT}")


if __name__ == "__main__":
    print("=" * 65)
    print("  [AudioRead Studio] - High-Definition AI Audiobook Creator")
    print(f"  This PC:  http://127.0.0.1:{PORT}")
    if LAN_MODE:
        ip = lan_ip()
        if ip:
            print(f"  Phone  :  http://{ip}:{PORT}   (same Wi-Fi)")
        print("  Note: plain-http LAN pages can be bookmarked, but one-tap app install")
        print("        needs HTTPS - use your hosted https:// address on the phone for that.")
    else:
        print("  Phone access is OFF. Start with:  python main.py --lan")
    print("  100% Free - Unlimited Neural Voices - Zero API Keys Required")
    print("=" * 65)

    # Launch browser automatically
    threading.Thread(target=open_browser, daemon=True).start()

    uvicorn.run("app.main:app", host=HOST, port=PORT, log_level="info")
