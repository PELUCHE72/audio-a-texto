@echo off
chcp 65001 >nul
title Audio a Texto
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo No se encuentra Python en este equipo.
  echo Instala Python 3.10 o superior y vuelve a ejecutar este archivo.
  echo.
  pause
  exit /b 1
)
python servidor.py
if errorlevel 1 (
  echo.
  echo La app se cerro con un error. Revisa el mensaje de arriba.
  pause
)
