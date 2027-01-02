; 晴山文件连接 Windows 4.6.0 • Unicode NSIS 3.10+
Unicode true
RequestExecutionLevel user
ManifestSupportedOS all
ManifestDPIAware true
CRCCheck force
SetCompressor /SOLID lzma
SetCompressorDictSize 8
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "WinVer.nsh"
!include "x64.nsh"

!define APP "晴山文件连接"
!define VERSION "4.6.0"
!define ROOT "$LOCALAPPDATA\Programs\QingshanWindows"
!define RECORD "Software\Microsoft\Windows\CurrentVersion\Uninstall\QingshanWindows"
Name "${APP} ${VERSION}"
BrandingText "${APP}   ·   Windows   ${VERSION}"
OutFile "dist\Qingshan-Windows-4.6.0-Setup.exe"
InstallDir "${ROOT}"
ShowInstDetails nevershow
ShowUninstDetails nevershow
VIProductVersion "4.6.0.0"
VIAddVersionKey /LANG=2052 "ProductName" "${APP}"
VIAddVersionKey /LANG=2052 "FileDescription" "${APP} 安装程序"
VIAddVersionKey /LANG=2052 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=2052 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=2052 "LegalCopyright" "晴山"
!define MUI_ICON "build\Qingshan.ico"
!define MUI_UNICON "build\Qingshan.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "安装晴山文件连接"
!define MUI_WELCOMEPAGE_TEXT "仅为当前用户安装。桌面和开始菜单会添加快捷方式。$\r$\n$\r$\n内含 OpenAI 官方隧道客户端，支持 x64 和 ARM64。安装期间不会连接隧道或共享文件。$\r$\n$\r$\n运行环境为 .NET Framework 4.7.2 或更高版本。请先退出旧版晴山。"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "晴山文件连接已安装"
!define MUI_FINISHPAGE_TEXT "打开晴山文件连接，选择要共享的位置，完成本机自检后再连接。$\r$\n$\r$\n安装目录内有使用说明 Guide.txt。"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION Launch
!define MUI_FINISHPAGE_RUN_TEXT "立即打开晴山文件连接"
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "将移除晴山文件连接、快捷方式和已保存的本机隧道设置。共享的文件和恢复区将保留。"
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Var UiLock

; Only local, fixed installation entries may be changed. Reject NTFS
; junctions and symlinks, including pre-existing file links.
!macro Plain NAME
  System::Call 'kernel32::GetFileAttributesW(w "${NAME}") i.r0'
  ${If} $0 != -1
    IntOp $0 $0 & 0x400
    ${If} $0 != 0
      MessageBox MB_OK|MB_ICONSTOP "安装位置包含链接。请先核对晴山的安装目录。" /SD IDOK
      Abort
    ${EndIf}
  ${EndIf}
!macroend

!macro ProtectArch ARCH
  !insertmacro Plain "$INSTDIR\runtime\${ARCH}"
  !insertmacro Plain "$INSTDIR\runtime\${ARCH}\tunnel-client-runtime.exe"
  !insertmacro Plain "$INSTDIR\runtime\${ARCH}\LICENSE"
  !insertmacro Plain "$INSTDIR\runtime\${ARCH}\NOTICE"
  !insertmacro Plain "$INSTDIR\runtime\${ARCH}\third-party.txt"
!macroend

!macro Begin
  SetShellVarContext current
  SetRegView 64
  ${If} $LOCALAPPDATA == ""
    MessageBox MB_OK|MB_ICONSTOP "无法定位当前用户的应用目录。" /SD IDOK
    Abort
  ${EndIf}
  ; Do not accept an NSIS /D override or trust an editable registry path.
  StrCpy $INSTDIR "${ROOT}"
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\QingshanWindowsUI33") p.r1 ?e'
  Pop $0
  ${If} $0 == 183
    ; Allow an explicitly approved update to finish closing the old app.
    System::Call 'kernel32::CloseHandle(p r1)'
    Sleep 1800
    System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\QingshanWindowsUI33") p.r1 ?e'
    Pop $0
  ${EndIf}
  ${If} $1 == 0
  ${OrIf} $0 == 183
    MessageBox MB_OK|MB_ICONSTOP "请先退出正在运行的晴山文件连接或其他晴山安装窗口，然后重试。" /SD IDOK
    Abort
  ${EndIf}
  StrCpy $UiLock $1
  !insertmacro Plain "$LOCALAPPDATA\Programs"
  !insertmacro Plain "$INSTDIR"
  !insertmacro Plain "$INSTDIR\Qingshan.exe"
  !insertmacro Plain "$INSTDIR\Qingshan.ico"
  !insertmacro Plain "$INSTDIR\Guide.txt"
  !insertmacro Plain "$INSTDIR\Uninstall.exe"
  !insertmacro Plain "$INSTDIR\runtime"
  !insertmacro ProtectArch amd64
  !insertmacro ProtectArch arm64
!macroend

Function .onInit
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "请在 Windows 10 或更新版本上安装。" /SD IDOK
    Abort
  ${EndIf}
  ${IfNot} ${IsNativeAMD64}
  ${AndIfNot} ${IsNativeARM64}
    MessageBox MB_OK|MB_ICONSTOP "需要 64 位 Windows 系统，支持 x64 和 ARM64。" /SD IDOK
    Abort
  ${EndIf}
  !insertmacro Begin
FunctionEnd

Function un.onInit
  !insertmacro Begin
  !insertmacro Plain "$LOCALAPPDATA\Qingshan"
  !insertmacro Plain "$LOCALAPPDATA\Qingshan\Settings"
  !insertmacro Plain "$LOCALAPPDATA\Qingshan\Settings\tunnel.dat"
  !insertmacro Plain "$LOCALAPPDATA\Qingshan\Settings\center.dat"
FunctionEnd

Function Launch
  System::Call 'kernel32::CloseHandle(p $UiLock)'
  StrCpy $UiLock 0
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\Qingshan.exe"'
FunctionEnd

!macro InstallArch ARCH
  SetOutPath "$INSTDIR\runtime\${ARCH}"
  File "build\runtime\${ARCH}\tunnel-client-runtime.exe"
  File "build\runtime\${ARCH}\LICENSE"
  File "build\runtime\${ARCH}\NOTICE"
  File "build\runtime\${ARCH}\third-party.txt"
!macroend

Section "安装${APP}"
  SetOverwrite on
  AllowSkipFiles off
  !insertmacro InstallArch amd64
  !insertmacro InstallArch arm64
  SetOutPath "$INSTDIR"
  File "build\Qingshan.exe"
  File "build\Qingshan.ico"
  File "build\Guide.txt"
  ClearErrors
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${RECORD}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${RECORD}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${RECORD}" "Publisher" "晴山"
  WriteRegStr HKCU "${RECORD}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${RECORD}" "DisplayIcon" "$INSTDIR\Qingshan.ico"
  WriteRegStr HKCU "${RECORD}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${RECORD}" "NoModify" 1
  WriteRegDWORD HKCU "${RECORD}" "NoRepair" 1
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "无法登记当前用户的卸载信息，请检查目录和权限后重试。" /SD IDOK
    Abort
  ${EndIf}
  CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\Qingshan.exe" "" "$INSTDIR\Qingshan.ico"
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\Qingshan.exe" "" "$INSTDIR\Qingshan.ico"
SectionEnd

!macro RemoveArch ARCH
  Delete "$INSTDIR\runtime\${ARCH}\tunnel-client-runtime.exe"
  Delete "$INSTDIR\runtime\${ARCH}\LICENSE"
  Delete "$INSTDIR\runtime\${ARCH}\NOTICE"
  Delete "$INSTDIR\runtime\${ARCH}\third-party.txt"
!macroend

Section "Uninstall"
  SetOutPath "$TEMP"
  ClearErrors
  Delete "$INSTDIR\Qingshan.exe"
  !insertmacro RemoveArch amd64
  !insertmacro RemoveArch arm64
  Delete "$INSTDIR\Qingshan.ico"
  Delete "$INSTDIR\Guide.txt"
  IfFileExists "$LOCALAPPDATA\Qingshan\Settings\tunnel.dat" 0 +2
    Delete "$LOCALAPPDATA\Qingshan\Settings\tunnel.dat"
  IfFileExists "$LOCALAPPDATA\Qingshan\Settings\center.dat" 0 +2
    Delete "$LOCALAPPDATA\Qingshan\Settings\center.dat"
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "部分文件无法移除。请关闭相关程序后重试卸载。" /SD IDOK
    Abort
  ${EndIf}
  Delete "$DESKTOP\${APP}.lnk"
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$INSTDIR\Uninstall.exe"
  DeleteRegKey HKCU "${RECORD}"
  ; Nonrecursive removal only. Unknown contents and user files stay put.
  RMDir "$INSTDIR\runtime\amd64"
  RMDir "$INSTDIR\runtime\arm64"
  RMDir "$INSTDIR\runtime"
  RMDir "$INSTDIR"
  RMDir "$LOCALAPPDATA\Qingshan\Settings"
  RMDir "$LOCALAPPDATA\Qingshan"
SectionEnd
