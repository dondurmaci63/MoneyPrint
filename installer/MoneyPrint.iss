; MoneyPrint Windows kurulumu (Inno Setup 6).
; Tek dosya (onefile) exe bazı bilgisayarlarda "Failed to load Python DLL" hatası verdiği için
; 1.2'den itibaren uygulama klasör halinde (onedir) kurulur. Yönetici izni gerekmez.
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{6B0E8F3A-4C1D-4E7B-9A55-2D7C1F0B9E61}
AppName=MoneyPrint
AppVersion={#MyAppVersion}
AppPublisher=MoneyPrint
DefaultDirName={localappdata}\Programs\MoneyPrint
DefaultGroupName=MoneyPrint
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=MoneyPrint-Setup
SetupIconFile=..\assets\logo.ico
UninstallDisplayIcon={app}\MoneyPrint.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "desktopicon"; Description: "Masaüstüne kısayol oluştur"; Flags: checkedonce

[InstallDelete]
; eski sürümün kalıntıları yeni dosyalarla karışmasın
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\MoneyPrint\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\MoneyPrint"; Filename: "{app}\MoneyPrint.exe"
Name: "{autodesktop}\MoneyPrint"; Filename: "{app}\MoneyPrint.exe"; Tasks: desktopicon

[Run]
; skipifsilent yok: tek tıkla (sessiz) güncellemeden sonra da uygulama kendiliğinden açılır
Filename: "{app}\MoneyPrint.exe"; Description: "MoneyPrint'i aç"; Flags: nowait postinstall
