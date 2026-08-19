# Windows 打包说明

## 文件与目录

- `climate_station_explorer_launcher.py`：PyInstaller 入口。
- `climate_station_explorer.spec`：单文件 Windows x64 构建配置。
- `build/`：PyInstaller 中间文件，可重新生成。
- `dist/`：构建器直接输出目录，仅供构建使用；运行其中的 exe 会生成 `data/`，
  因此不得直接将整个目录对外分发。
- `verification/20260817/`：已完成的独立 exe 运行验证副本。

正式对外分发文件位于项目根目录的 `release/`，不应从 `dist/` 或 `verification/`
目录分发。发布 ZIP 中不得包含 `data/` 或 `climate.sqlite3`。

## 重新构建

在项目根目录执行：

```powershell
pyinstaller --clean --noconfirm packaging/climate_station_explorer.spec
```

生成的单文件默认位于 `dist/ClimateStationExplorer.exe`。构建完成后应在独立目录中
验证 `/api/health`、首页、静态资源以及运行数据是否写到 exe 同目录，再复制到
`release/ClimateStationExplorer-windows-x64/` 并更新 SHA-256。
