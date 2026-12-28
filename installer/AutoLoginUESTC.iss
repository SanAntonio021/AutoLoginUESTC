#define MyAppName "AutoLoginUESTC"
#define MyAppVersion "0.8.0"
#define MyAppPublisher "AutoLoginUESTC contributors"
#define MyAppExeName "AutoLoginUESTC.exe"

#ifndef SourceDir
  #define SourceDir "..\dist\AutoLoginUESTC"
#endif
#ifndef OutputDir
  #define OutputDir "output"
#endif

[Setup]
AppId={{5F0926CE-80A2-4A2C-895A-65CB6D46C37C}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\AutoLoginUESTC
DefaultGroupName=AutoLoginUESTC
DisableDirPage=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
OutputDir={#OutputDir}
OutputBaseFilename=AutoLoginUESTC-v{#MyAppVersion}-windows-x64-setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
CloseApplications=yes
RestartApplications=no
LicenseFile=..\LICENSE
UninstallDisplayName=AutoLoginUESTC {#MyAppVersion}
UninstallDisplayIcon={app}\{#MyAppExeName}
VersionInfoVersion=0.8.0.0
VersionInfoProductName=AutoLoginUESTC
VersionInfoProductVersion=0.8.0
VersionInfoDescription=AutoLoginUESTC Windows 11 x64 installer

[Dirs]
Name: "{commonappdata}\AutoLoginUESTC"; Permissions: admins-full system-full

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\AutoLoginUESTC"; Filename: "{app}\AutoLoginUESTC.exe"
Name: "{autoprograms}\AutoLoginUESTC CLI"; Filename: "{app}\AutoLoginUESTC-CLI.exe"
Name: "{autoprograms}\AutoLoginUESTC Wi-Fi 登录"; Filename: "{app}\AutoLoginUESTC-WiFi.exe"

[InstallDelete]
Type: files; Name: "{commonstartup}\AutoLoginUESTC Wi-Fi.lnk"

[Run]
Filename: "{app}\AutoLoginUESTC.exe"; Description: "打开首次配置向导"; Flags: postinstall nowait skipifsilent

[Code]
var
  RestoreMonitorAfterUpgrade: Boolean;
  KeepCredentialsOnUninstall: Boolean;

function CliPath(): String;
begin
  Result := ExpandConstant('{app}\AutoLoginUESTC-CLI.exe');
end;

function ConfigPath(): String;
begin
  Result := ExpandConstant('{commonappdata}\AutoLoginUESTC\config.json');
end;

function FixedInstallDir(): String;
begin
  Result := RemoveBackslashUnlessRoot(
    ExpandConstant('{autopf}\AutoLoginUESTC')
  );
end;

function UsesFixedInstallDir(): Boolean;
begin
  Result := CompareText(
    RemoveBackslashUnlessRoot(ExpandConstant('{app}')),
    FixedInstallDir()
  ) = 0;
end;

function RunCli(const Arguments: String; var ResultCode: Integer): Boolean;
begin
  Result := Exec(
    CliPath(),
    '--config "' + ConfigPath() + '" ' + Arguments,
    '',
    SW_HIDE,
    ewWaitUntilTerminated,
    ResultCode
  );
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := '';
  RestoreMonitorAfterUpgrade := False;
  if not UsesFixedInstallDir() then
  begin
    Result := 'AutoLoginUESTC 只能安装到 ' + FixedInstallDir() +
      '。请重新运行安装程序，不要使用 /DIR 更改安装目录。';
    exit;
  end;
  if FileExists(CliPath()) then
  begin
    if RunCli('startup status', ResultCode) and (ResultCode = 0) then
      RestoreMonitorAfterUpgrade := True;
    if not RunCli('startup uninstall --yes --task-only', ResultCode) then
    begin
      Result := '无法停止旧版开机任务。请关闭安装程序并检查管理员权限。';
      exit;
    end;
    if ResultCode <> 0 then
      Result := '旧版开机任务停止失败。安装未继续。';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if (CurStep = ssPostInstall) and RestoreMonitorAfterUpgrade then
  begin
    if RunCli('startup self-test', ResultCode) and (ResultCode = 0) then
    begin
      if not RunCli('startup install', ResultCode) or (ResultCode <> 0) then
        Log('AutoLoginUESTC monitor task was not restored after upgrade.');
    end
    else
      Log('SYSTEM self-test failed; monitor task remains disabled after upgrade.');
  end;
end;

function InitializeUninstall(): Boolean;
var
  Choice: Integer;
begin
  if UninstallSilent then
  begin
    KeepCredentialsOnUninstall := False;
    Result := True;
    exit;
  end;
  Choice := MsgBox(
    '卸载会删除开机任务、日志和本机凭据。' + #13#10 + #13#10 +
    '选择“是”删除凭据；选择“否”保留配置和凭据；选择“取消”停止卸载。',
    mbConfirmation,
    MB_YESNOCANCEL
  );
  if Choice = IDCANCEL then
  begin
    Result := False;
    exit;
  end;
  KeepCredentialsOnUninstall := Choice = IDNO;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Arguments: String;
  ResultCode: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    Arguments := 'startup uninstall --yes';
    if KeepCredentialsOnUninstall then
      Arguments := Arguments + ' --keep-credentials';
    if not RunCli(Arguments, ResultCode) or (ResultCode <> 0) then
    begin
      if UninstallSilent then
        Log('AutoLoginUESTC startup task or local data cleanup failed during silent uninstall.')
      else
        MsgBox('开机任务或本机数据未完全删除。请查看卸载日志。', mbError, MB_OK);
    end;
  end;
end;
