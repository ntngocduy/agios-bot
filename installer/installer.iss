; Inno Setup - tạo AgiosBot-Setup.exe (cài cho từng người dùng, không cần quyền Admin)
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{B7E2C9A4-3D51-4F6E-8A07-5C1D9E2F4B63}
AppName=Agios Bot
AppVersion={#AppVersion}
AppPublisher=Agios Bot
DefaultDirName={localappdata}\Programs\AgiosBot
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=AgiosBot-Setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=AgiosBot.ico
UninstallDisplayIcon={app}\AgiosBot.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; xóa mã cũ trước khi chép mã mới (dữ liệu người dùng nằm ở thư mục khác nên không bị xóa)
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\app.new"
Type: filesandordirs; Name: "{app}\app.old"

[Files]
Source: "..\build\runtime\*"; DestDir: "{app}\runtime"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\build\app\*"; DestDir: "{app}\app"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\build\launcher.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "AgiosBot.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Agios Bot"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\AgiosBot.ico"
Name: "{autodesktop}\Agios Bot"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\AgiosBot.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\launcher.py"""; WorkingDir: "{app}"; Description: "Open Agios Bot now"; Flags: nowait postinstall skipifsilent
