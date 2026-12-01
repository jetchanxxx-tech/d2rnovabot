#define AppVersion "0.2.4-cn.20261202.1"
#ifndef StageDir
  #error StageDir must point to the staged BottyCN directory
#endif
#ifndef OutputRoot
  #error OutputRoot must point to the release directory
#endif

[Setup]
AppId={{5D847762-8F53-47A8-957F-EFD83131D180}
AppName=Botty CN
AppVersion={#AppVersion}
AppVerName=Botty CN {#AppVersion} (Experimental)
AppPublisher=Botty CN Local Project
AppComments=Chinese client Nova KP/K3C experimental build
DefaultDirName={localappdata}\Programs\BottyCN
DefaultGroupName=Botty CN
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputRoot}
OutputBaseFilename=BottyCN-{#AppVersion}-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\BottyCN.exe
LicenseFile={#StageDir}\LICENSE.txt
InfoBeforeFile={#SourcePath}\安装前须知.txt
CloseApplications=yes
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
#if FileExists(SourcePath + "ChineseSimplified.isl")
Name: "chinesesimp"; MessagesFile: "{#SourcePath}\ChineseSimplified.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式 / Desktop shortcut"; GroupDescription: "快捷方式 / Shortcuts:"

[Dirs]
Name: "{app}\log"; Flags: uninsneveruninstall

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Excludes: "config\*,profiles\*,log\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageDir}\config\*"; DestDir: "{app}\config"; Excludes: "custom.ini"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageDir}\config\custom.ini"; DestDir: "{app}\config"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#StageDir}\profiles\*"; DestDir: "{app}\profiles"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Botty CN"; Filename: "{app}\BottyCN.exe"; WorkingDir: "{app}"
Name: "{group}\Botty CN GUI 单轮试跑"; Filename: "{app}\BottyCN.exe"; Parameters: "--max-routes 1"; WorkingDir: "{app}"
Name: "{group}\Botty CN 离线自检"; Filename: "{app}\离线自检.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\BottyCN.exe"
Name: "{group}\Botty CN 使用说明"; Filename: "{app}\使用说明.html"
Name: "{group}\Botty CN 安装目录"; Filename: "{app}"
Name: "{group}\卸载 Botty CN"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Botty CN"; Filename: "{app}\BottyCN.exe"; WorkingDir: "{app}"; Tasks: desktopicon

; Deliberately no [Run] section: installing never starts game automation.
