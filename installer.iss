; Build dist\ with build_exe.cmd first, then run build_installer.cmd.
#ifndef AppVersion
  #error Run build_installer.cmd, which passes the version from desktop_app\__init__.py
#endif
#define AppName "PlayEdit"
#define AppExe "PlayEdit.exe"
#define AppKey "Software\Classes\Applications\PlayEdit.exe"

[Setup]
AppId={{7C1E4A52-9B3D-4F6A-A8E2-5D0B9C3F71AE}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Rajesh Mondal
DefaultDirName={autopf}\PlayEdit
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist\installer
OutputBaseFilename=PlayEdit-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Files]
Source: "dist\PlayEdit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; Adds the app to Explorer's "Open with" without taking over the default player.
Root: HKA; Subkey: "{#AppKey}"; Flags: uninsdeletekey
Root: HKA; Subkey: "{#AppKey}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"
Root: HKA; Subkey: "{#AppKey}\DefaultIcon"; ValueType: string; ValueData: "{app}\{#AppExe},0"
Root: HKA; Subkey: "{#AppKey}\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".mp4"; ValueData: ""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".mkv"; ValueData: ""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".mov"; ValueData: ""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".avi"; ValueData: ""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".webm"; ValueData: ""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".m4v"; ValueData: ""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".wmv"; ValueData: ""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".flv"; ValueData: ""
Root: HKA; Subkey: "{#AppKey}\SupportedTypes"; ValueType: string; ValueName: ".ts"; ValueData: ""

; Registers PlayEdit as a video app (Open with / Default apps) without taking any default.
Root: HKA; Subkey: "Software\Classes\PlayEdit.Video"; ValueType: string; ValueData: "Video file"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\PlayEdit.Video\DefaultIcon"; ValueType: string; ValueData: "{app}\{#AppExe},0"
Root: HKA; Subkey: "Software\Classes\PlayEdit.Video\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKA; Subkey: "Software\PlayEdit"; Flags: uninsdeletekeyifempty
Root: HKA; Subkey: "Software\PlayEdit\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\PlayEdit\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Video and music player, image and video editor"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "PlayEdit"; ValueData: "Software\PlayEdit\Capabilities"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mp4"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.mp4\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mkv"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.mkv\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mov"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.mov\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".avi"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.avi\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".webm"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.webm\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".m4v"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.m4v\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".wmv"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.wmv\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".flv"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.flv\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\PlayEdit\Capabilities\FileAssociations"; ValueType: string; ValueName: ".ts"; ValueData: "PlayEdit.Video"
Root: HKA; Subkey: "Software\Classes\.ts\OpenWithProgids"; ValueType: string; ValueName: "PlayEdit.Video"; ValueData: ""; Flags: uninsdeletevalue
; PlayEdit project files open with PlayEdit.
Root: HKA; Subkey: "Software\Classes\.playedit"; ValueType: string; ValueData: "PlayEdit.Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\PlayEdit.Project"; ValueType: string; ValueData: "PlayEdit project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\PlayEdit.Project\DefaultIcon"; ValueType: string; ValueData: "{app}\{#AppExe},0"
Root: HKA; Subkey: "Software\Classes\PlayEdit.Project\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent
