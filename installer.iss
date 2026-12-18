; Inno Setup: tạo file cài đặt TA-LiveSub-Setup-<phiên bản>.exe từ dist\TA-LiveSub.
; Chạy qua build.bat, không cần gọi tay.
#define AppVersion "3.1.1"

[Setup]
AppId={{6E1C4F0B-5B1A-4C1E-9D2B-7A0E2F8C3D11}
AppName=TA-LiveSub
AppVersion={#AppVersion}
AppPublisher=TA-LiveSub
; Trang giấy phép người cài phải đồng ý (MIT + ghi chú thư viện, model đi kèm).
LicenseFile=installer-license.txt
DefaultDirName={localappdata}\Programs\TA-LiveSub
DefaultGroupName=TA-LiveSub
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=TA-LiveSub-Setup-{#AppVersion}
SetupIconFile=build\icon.ico
UninstallDisplayIcon={app}\TA-LiveSub.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng ngoài màn hình (Desktop)"; GroupDescription: "Biểu tượng:"

[Files]
Source: "dist\TA-LiveSub\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\TA-LiveSub"; Filename: "{app}\TA-LiveSub.exe"
Name: "{group}\Gỡ cài đặt TA-LiveSub"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TA-LiveSub"; Filename: "{app}\TA-LiveSub.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TA-LiveSub.exe"; Description: "Mở TA-LiveSub ngay"; Flags: nowait postinstall skipifsilent

; Gỡ cài đặt chỉ xoá app. Thư mục model/giọng đọc (TA-LiveSub Data) giữ nguyên để cài lại không phải tải lại;
; muốn xoá hẳn thì tự xoá thư mục đó.
