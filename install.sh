#!/bin/sh
# Adds Ember to the app menu and (with --autostart) to login. The mod is installed separately, see README.
set -e
dir=$(cd "$(dirname "$0")" && pwd)
entry="[Desktop Entry]
Type=Application
Name=Ember
Comment=Companion for Claude Code
Exec=python3 $dir/ember.py
Icon=chat-bubble-text
StartupWMClass=dev.ember.Linux
Terminal=false
Categories=Development;"
mkdir -p ~/.local/share/applications
rm -f ~/.local/share/applications/ember.desktop ~/.config/autostart/ember.desktop  # names from the first version
printf '%s\n' "$entry" > ~/.local/share/applications/dev.ember.Linux.desktop
if [ "$1" = "--autostart" ]; then
  mkdir -p ~/.config/autostart
  printf '%s\n' "$entry" > ~/.config/autostart/dev.ember.Linux.desktop
fi
echo "Installed. Launch Ember from the app menu, or run: python3 $dir/ember.py"
