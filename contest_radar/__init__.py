"""競賽雷達：搜尋並整理工程與科技競賽。"""

__version__ = "0.2.0"

import platform
import sys


def _no_wmi(*_):
    raise OSError("not supported")


# Windows 上的 platform.release() 會另開執行緒查 WMI；電腦忙碌而逾時的話，整個程式可能當掉（CPython gh-125315）。
# 回報 OSError 時，platform 會改用不需要 WMI 的方式取得同樣的資訊。anthropic 與 uvicorn 也會用到，所以在這裡統一處理。
if sys.platform == "win32" and hasattr(platform, "_wmi_query"):
    platform._wmi_query = _no_wmi
