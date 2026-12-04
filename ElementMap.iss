[Setup]
AppId=ElementMap
AppName=Element Map
AppVersion=1.0.0
DefaultDirName={localappdata}\Programs\ElementMap
PrivilegesRequired=lowest
OutputDir=installer
OutputBaseFilename=ElementMap-Setup

[Files]
Source: "dist\ElementMap\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Element Map"; Filename: "{app}\ElementMap.exe"