import win32serviceutil
import win32service
import win32event

class TestService(win32serviceutil.ServiceFramework):
    _svc_name_ = "INDUSTRIXPyWin32Test"
    _svc_display_name_ = "INDUSTRIX pywin32 Test"

    def __init__(self, args):
        super().__init__(args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.stop_event)

    def SvcDoRun(self):
        win32event.WaitForSingleObject(self.stop_event, win32event.INFINITE)

if __name__ == "__main__":
    win32serviceutil.HandleCommandLine(TestService)
