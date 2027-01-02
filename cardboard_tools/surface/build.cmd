@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Run in an x64 Visual Studio Developer Command Prompt, with COMSPEC set.
cl.exe /nologo /O2 /fp:fast /EHsc /std:c++17 /MD /LD /W3 /Fo"%TEMP%\cardboard_bake.obj" "%~dp0bake.cpp" /link /INCREMENTAL:NO /OUT:"%~dp0cardboard_bake.dll" /IMPLIB:"%TEMP%\cardboard_bake.lib"
