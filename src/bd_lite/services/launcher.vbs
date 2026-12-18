' Starts Python hidden; the backup waits so Task Scheduler tracks completion.
Set shell = CreateObject("WScript.Shell")
shell.Environment("Process")("BD_LITE_HOME") = "@SERVER_HOME@"
shell.Environment("Process")("BD_LITE_CONFIG_HOME") = "@CONFIG_HOME@"
shell.Environment("Process")("BD_LITE_FRAME_ANCESTORS") = "@ANCESTORS@"
shell.Environment("Process")("BD_LITE_ALLOWED_HOSTS") = "@HOSTS@"
result = shell.Run("""@PYTHONW@"" -m bd_lite.server.serve @COMMAND@", 0, @WAIT@)
WScript.Quit result
