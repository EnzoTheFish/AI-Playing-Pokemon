#!/usr/bin/env bash
# Compila o mgba-headless (mGBA sem janela, com Lua) em tools/mgba/bin/.
#
# Uso (Ubuntu/Debian, inclusive numa VM do Google Cloud):
#   bash scripts/build_mgba_headless.sh --install-deps   # instala o compilador e as bibliotecas (sudo)
#   bash scripts/build_mgba_headless.sh                  # só compila
#
# Por que compilar: o frontend "headless" com --script só existe na versão
# de desenvolvimento do mGBA (0.11). Fixamos um commit para todo mundo ter o
# mesmo binário e aplicamos um patch pequeno que dá ao headless um buffer de
# vídeo (sem ele, os prints saem vazios).
set -euo pipefail

MGBA_COMMIT="568c431e0dbd32c1a1ef24230a423d6414178195"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/tools/mgba-src"
PREFIX="$ROOT/tools/mgba"

if [[ "${1:-}" == "--install-deps" ]]; then
  sudo apt-get update
  sudo apt-get install -y build-essential cmake git pkg-config \
    liblua5.4-dev libpng-dev zlib1g-dev libsqlite3-dev
fi

for tool in git cmake make cc pkg-config; do
  command -v "$tool" >/dev/null || { echo "Falta '$tool'. Rode com --install-deps." >&2; exit 1; }
done
pkg-config --exists lua5.4 || pkg-config --exists lua || {
  echo "Falta a biblioteca do Lua (liblua5.4-dev). Rode com --install-deps." >&2; exit 1; }

if [[ ! -d "$SRC/.git" ]]; then
  git init -q "$SRC"
  git -C "$SRC" remote add origin https://github.com/mgba-emu/mgba.git
fi
git -C "$SRC" fetch -q --depth 1 origin "$MGBA_COMMIT"
git -C "$SRC" checkout -q --force FETCH_HEAD
git -C "$SRC" apply "$ROOT/scripts/mgba-headless-video-buffer.patch"

cmake -S "$SRC" -B "$SRC/build" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="$PREFIX" \
  -DBUILD_HEADLESS=ON -DBUILD_QT=OFF -DBUILD_SDL=OFF -DBUILD_LIBRETRO=OFF \
  -DBUILD_STATIC=ON -DBUILD_SHARED=OFF \
  -DUSE_LUA=ON -DUSE_FFMPEG=OFF -DUSE_LIBZIP=OFF -DUSE_MINIZIP=OFF \
  -DUSE_EDITLINE=OFF -DUSE_DISCORD_RPC=OFF -DUSE_ELF=OFF
cmake --build "$SRC/build" --target mgba-headless -j "$(nproc 2>/dev/null || echo 2)"

mkdir -p "$PREFIX/bin"
cp "$SRC/build/mgba-headless" "$PREFIX/bin/mgba-headless"
echo
echo "Pronto: $PREFIX/bin/mgba-headless"
"$PREFIX/bin/mgba-headless" --version || true
