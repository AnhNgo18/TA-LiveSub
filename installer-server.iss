; Inno Setup: tạo file cài đặt TA-LiveSub-Server-Setup-<phiên bản>.exe từ dist\TA-LiveSub-Server.
; Chạy qua build-server.bat, không cần gọi tay. Cài lên máy chạy model (ví dụ máy có card đồ hoạ trong mạng nhà).
#define AppVersion "1.3.1"

[Setup]
AppId={{B3F0A6D2-7C41-4E8A-9A55-2D9C61E4F7A3}
AppName=TA-LiveSub Server
AppVersion={#AppVersion}
AppPublisher=TA-LiveSub
LicenseFile=installer-license.txt
DefaultDirName={localappdata}\Programs\TA-LiveSub Server
DefaultGroupName=TA-LiveSub Server
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=TA-LiveSub-Server-Setup-{#AppVersion}
SetupIconFile=build\icon.ico
UninstallDisplayIcon={app}\TA-LiveSub-Server.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=force

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "autostart"; Description: "Tự bật server khi đăng nhập Windows (chạy ẩn dưới khay)"; GroupDescription: "Khởi động:"
Name: "desktopicon"; Description: "Tạo biểu tượng ngoài màn hình (Desktop)"; GroupDescription: "Biểu tượng:"

[Files]
Source: "dist\TA-LiveSub-Server\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\TA-LiveSub Server"; Filename: "{app}\TA-LiveSub-Server.exe"
Name: "{group}\Gỡ cài đặt TA-LiveSub Server"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TA-LiveSub Server"; Filename: "{app}\TA-LiveSub-Server.exe"; Tasks: desktopicon

[Registry]
; Cùng tên với nút "Tự bật cùng Windows" trong app: bật/tắt ở đâu cũng là một mục.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "TA-LiveSub Server"; ValueData: """{app}\TA-LiveSub-Server.exe"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\TA-LiveSub-Server.exe"; Description: "Mở TA-LiveSub Server ngay"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Tắt server (và model đang chạy) trước khi gỡ.
Filename: "{sys}\taskkill.exe"; Parameters: "/f /t /im TA-LiveSub-Server.exe"; Flags: runhidden; RunOnceId: "StopServer"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

; Gỡ cài đặt chỉ xoá app. Thư mục dữ liệu (model, giọng đọc) giữ nguyên để cài lại không phải tải lại;
; muốn xoá hẳn thì tự xoá thư mục đó (xem trong app: Model & dữ liệu → Mở thư mục).
