$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
& C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /win32icon:energy.ico /out:payload/EnergyDesk.exe /r:payload/Microsoft.Web.WebView2.Core.dll /r:payload/Microsoft.Web.WebView2.WinForms.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll Desk.cs

