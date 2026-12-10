; Inno Setup 설정. packaging\build.py --installer 가 실행한다.
; 관리자 권한 없이 사용자 폴더에 설치한다(기관 PC에서 권한 요청을 피하기 위함).
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\공개적합성검토기"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
AppId={{6E0B7C52-3A1F-4C7E-9B7D-5F2C0A9E4D11}
AppName=공개적합성 검토기
AppVersion={#AppVersion}
AppPublisher=기관 내부용
DefaultDirName={localappdata}\Programs\공개적합성검토기
DefaultGroupName=공개적합성 검토기
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir={#OutputDir}
OutputBaseFilename=공개적합성검토기-{#AppVersion}-설치
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
InfoBeforeFile={#SourceDir}\읽어보세요.txt

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕 화면에 바로 가기 만들기"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\공개적합성 검토기"; Filename: "{app}\공개적합성검토기.exe"
Name: "{group}\읽어보세요"; Filename: "{app}\읽어보세요.txt"
Name: "{autodesktop}\공개적합성 검토기"; Filename: "{app}\공개적합성검토기.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\공개적합성검토기.exe"; Description: "지금 실행"; Flags: nowait postinstall skipifsilent

; 판별 이력과 설정(사용자 폴더의 .gonggae-checker)은 제거할 때 지우지 않는다.
