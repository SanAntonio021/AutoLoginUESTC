# SmartScreen and SHA-256

`v0.4.0` 第一版不签名。Windows 可能显示“Windows 已保护你的电脑”或“未知发布者”。
这不等于文件已确认恶意，也不等于文件安全；必须先验证来源和 SHA-256。

## 验证

只从本 Fork 的同一 Draft/正式 Release 下载安装器和 `SHA256SUMS.txt`。在下载目录运行：

```powershell
Get-FileHash .\AutoLoginUESTC-v0.4.0-windows-x64-setup.exe -Algorithm SHA256
Get-Content .\SHA256SUMS.txt
```

安装器哈希必须与清单中同名文件完全一致。文件名、版本或哈希任一不符时停止安装。

## 继续运行

哈希一致后，可在 SmartScreen 窗口选择“更多信息”，再次核对应用名和文件路径，再选择
“仍要运行”。不要全局关闭 SmartScreen、防病毒或 UAC。

学校或单位策略禁止未知发布者时，不要绕过策略；改用源码审查，或等待后续签名版本。
