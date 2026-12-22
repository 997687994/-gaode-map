# 学区智能地图 · 一键启动（Windows PowerShell 7）
# 用法：右键“使用 PowerShell 运行”，或  powershell -ExecutionPolicy Bypass -File start.ps1
#       -Port 自定义端口：  .\start.ps1 8001

param(
  [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root 'backend'
$py = 'py'

Write-Host "== 学区智能地图 启动检查 ==" -ForegroundColor Cyan

# 1) Python
$ver = $null
$ver = (& $py -3 -c "import sys;print(sys.version.split()[0])" 2>$null)
if ($LASTEXITCODE -ne 0 -or -not $ver) {
  Write-Host "[1/4] 未找到 py 启动器，请先安装 Python 3.10+ 并勾选 py launcher" -ForegroundColor Red
  exit 1
}
Write-Host "[1/4] Python $ver  OK"

# 2) 依赖
& $py -3 -c "import fastapi,uvicorn,sqlalchemy,pymysql,requests" 2>$null
if ($LASTEXITCODE -ne 0) {
  Write-Host "[2/4] 缺依赖，正在安装 backend/requirements.txt ..." -ForegroundColor Yellow
  & $py -3 -m pip install -r (Join-Path $backend 'requirements.txt')
  if ($LASTEXITCODE -ne 0) { Write-Host "依赖安装失败，请手动 pip install" -ForegroundColor Red; exit 1 }
} else {
  Write-Host "[2/4] 依赖 fastapi/uvicorn/sqlalchemy/pymysql/requests  OK"
}

# 3) 端口
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
  $pid0 = ($busy | Select-Object -First 1).OwningProcess
  $proc = Get-Process -Id $pid0 -ErrorAction SilentlyContinue
  Write-Host "[3/4] 端口 $Port 已被占用：PID $pid0 ($($proc.ProcessName))" -ForegroundColor Yellow
  $ans = Read-Host "是否结束该进程并继续？(y/N)"
  if ($ans -eq 'y' -or $ans -eq 'Y') {
    Stop-Process -Id $pid0 -Force
    Start-Sleep -Seconds 2
    Write-Host "      已结束 PID $pid0"
  } else {
    Write-Host "      已取消。可换端口： .\start.ps1 8001" -ForegroundColor Red
    exit 1
  }
} else {
  Write-Host "[3/4] 端口 $Port 空闲  OK"
}

# 4) 数据库与配置
Push-Location $backend
try {
  $cfg = & $py -3 -c "from app import config;print(config.VERSION);print('map' if config.AMAP_JS_KEY else 'no-map');print('ai' if config.LLM_API_KEY else 'no-ai')"
  $ver2, $mapSt, $aiSt = $cfg
  & $py -3 -c "from app import db;print('db', 'ok' if db.ping() else 'fail')" | ForEach-Object {
    if ($_ -like '*fail*') { Write-Host "[4/4] 数据库连不上，请检查 backend/.env 的 MYSQL_DSN" -ForegroundColor Red; Pop-Location; exit 1 }
  }
  Write-Host "[4/4] 版本 v$ver2 · 地图=$(if($mapSt -eq 'map'){'就绪'}else{'未配置'}) · AI=$(if($aiSt -eq 'ai'){'就绪'}else{'降级'})  OK"
} finally {
  Pop-Location
}

Write-Host ""
Write-Host "启动中： http://127.0.0.1:$Port/" -ForegroundColor Green
Write-Host "接口文档： http://127.0.0.1:$Port/docs" -ForegroundColor DarkGray
Write-Host "停止：在本窗口按 Ctrl+C" -ForegroundColor DarkGray
Write-Host ""

Set-Location $backend
& $py -3 -m uvicorn app.main:app --host 127.0.0.1 --port $Port
