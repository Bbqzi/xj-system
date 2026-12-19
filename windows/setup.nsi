Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"
Name "新能源检查工作台"
OutFile "EnergyDesk_Setup_2.2.0.exe"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\EnergyDesk"
Icon "energy.ico"
UninstallIcon "energy.ico"
SetCompressor zlib
VIProductVersion "2.2.0.0"
VIAddVersionKey "ProductName" "新能源检查工作台"
VIAddVersionKey "FileDescription" "新能源检查工作台安装程序"
VIAddVersionKey "FileVersion" "2.2.0"
VIAddVersionKey "LegalCopyright" "新能源检查工作台"
Var Lab
Var Label
Var Reg
Var Lock
!define MUI_WELCOMEPAGE_TEXT "安装 Windows 64 位独立客户端，保留本机网页版。$\r$\n$\r$\n程序按当前用户安装。正式数据与程序分开保存，卸载后保留。升级前请先完成备份并退出托盘中的桌面端。"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\app\EnergyDesk.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
!macro vars
 StrCpy $Label "新能源检查工作台"
 StrCpy $Reg "Software\Microsoft\Windows\CurrentVersion\Uninstall\EnergyDesk"
 StrCpy $Lock "Local\EnergyDeskWindows2"
 ${If} $Lab == "1"
 StrCpy $Label "EnergyDesk-QA-703"
 StrCpy $Reg "Software\Microsoft\Windows\CurrentVersion\Uninstall\EnergyDesk-QA-703"
 StrCpy $Lock "Local\EnergyDeskTest703"
 ${EndIf}
 System::Call 'kernel32::OpenMutexW(i 0x100000,i 0,w "$Lock") p.r1'
 ${If} $1 != 0
 MessageBox MB_OK|MB_ICONEXCLAMATION "请先从系统托盘退出工作台，再重试。" /SD IDOK
 SetErrorLevel 4
 Abort
 ${EndIf}
!macroend
!include "remove.nsh"
Function .onInit
 ${IfNot} ${RunningX64}
 MessageBox MB_OK "需要 64 位 Windows 系统。" /SD IDOK
 Abort
 ${EndIf}
 StrCpy $Lab 0
 StrCpy $INSTDIR "$LOCALAPPDATA\Programs\EnergyDesk"
 ${GetParameters} $0
 ClearErrors
 ${GetOptions} $0 "/LAB" $1
 IfErrors normal
 StrCpy $Lab 1
 StrCpy $INSTDIR "$LOCALAPPDATA\Programs\EnergyDesk-QA-703"
 normal:
 !insertmacro vars
FunctionEnd
Function un.onInit
 StrCpy $Lab 0
 IfFileExists "$INSTDIR\app\lab.flag" 0 +2
 StrCpy $Lab 1
 !insertmacro vars
FunctionEnd
Section
 SetShellVarContext current
 IfFileExists "$INSTDIR\app\*.*" 0 clean
 IfFileExists "$INSTDIR\app\EnergyDesk.exe" clean
 Abort "安装目录中存在其他文件，已取消操作。"
 clean:
 InitPluginsDir
 SetOutPath "$INSTDIR\stage"
 File /r /x __pycache__ /x *.pyc /x *.pyo /x segno.exe /x cffi-gen-src.exe "payload\*.*"
 ${If} $Lab == 1
 FileOpen $0 "$INSTDIR\stage\lab.flag" w
 FileClose $0
 ${EndIf}
 ExecWait '"$INSTDIR\stage\EnergyDesk.exe" --runtime' $0
 ${If} $0 != 0
 DetailPrint "正在安装 Microsoft Edge WebView2…"
 SetOutPath "$PLUGINSDIR"
 SetCompress off
 File "WebView2X64.exe"
 ExecWait '"$PLUGINSDIR\WebView2X64.exe" /silent /install' $0
 ExecWait '"$INSTDIR\stage\EnergyDesk.exe" --runtime' $0
 ${If} $0 != 0
 Abort "WebView2 未能安装。原有数据未修改。"
 ${EndIf}
 ${EndIf}
 SetOutPath "$INSTDIR"
 IfFileExists "$INSTDIR\app\EnergyDesk.exe" 0 swap
 !insertmacro removeFiles "previous"
 ClearErrors
 Rename "$INSTDIR\app" "$INSTDIR\previous"
 IfErrors failed
 swap:
 ClearErrors
 Rename "$INSTDIR\stage" "$INSTDIR\app"
 IfErrors 0 success
 Rename "$INSTDIR\previous" "$INSTDIR\app"
 failed:
 Abort "文件正在使用，已取消升级。请退出工作台。"
 success:
 WriteUninstaller "$INSTDIR\Uninstall.exe"
 CreateShortcut "$DESKTOP\$Label.lnk" "$INSTDIR\app\EnergyDesk.exe"
 CreateShortcut "$SMPROGRAMS\$Label.lnk" "$INSTDIR\app\EnergyDesk.exe"
 WriteRegStr HKCU "$Reg" "DisplayName" "$Label"
 WriteRegStr HKCU "$Reg" "DisplayVersion" "2.2.0"
 WriteRegStr HKCU "$Reg" "DisplayIcon" "$INSTDIR\app\EnergyDesk.exe"
 WriteRegStr HKCU "$Reg" "UninstallString" '"$INSTDIR\Uninstall.exe"'
 WriteRegStr HKCU "$Reg" "InstallLocation" "$INSTDIR"
SectionEnd
Section "Uninstall"
 SetShellVarContext current
 Delete "$DESKTOP\$Label.lnk"
 Delete "$SMPROGRAMS\$Label.lnk"
 DeleteRegKey HKCU "$Reg"
 ${If} $Lab != 1
 DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "EnergyDesk"
 ${EndIf}
 !insertmacro removeFiles "app"
 !insertmacro removeFiles "previous"
 Delete "$INSTDIR\Uninstall.exe"
 RMDir "$INSTDIR"
SectionEnd




