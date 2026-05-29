#!/bin/bash
set -e

echo "🧹 Limpando builds antigos..."
rm -rf build dist AppDir *.AppImage linuxdeploy*.AppImage logo_tmp.png

echo "🐍 Criando ambiente virtual..."
python3 -m venv venv
source venv/bin/activate

echo "📦 Instalando dependencias Python..."
pip install --upgrade pip
pip install -r requirements.txt
pip install pyinstaller

echo "⚙️ Gerando build com PyInstaller..."
pyinstaller \
  --noconfirm \
  --windowed \
  --onedir \
  --name GeoFlight \
  --add-data "logo_geoflight.png:." \
  app.py

echo "🖼️ Ajustando logo para 256x256 automaticamente..."

python3 - <<'PY'
from PIL import Image

img = Image.open("logo_geoflight.png").convert("RGBA")
img.thumbnail((256, 256))

canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
x = (256 - img.width) // 2
y = (256 - img.height) // 2
canvas.paste(img, (x, y), img)

canvas.save("logo_tmp.png")
print("Logo convertida para 256x256")
PY

echo "📁 Criando AppDir..."
mkdir -p AppDir/usr/bin
mkdir -p AppDir/usr/share/applications
mkdir -p AppDir/usr/share/icons/hicolor/256x256/apps

cp -r dist/GeoFlight/* AppDir/usr/bin/
cp GeoFlight.desktop AppDir/usr/share/applications/
cp logo_tmp.png AppDir/usr/share/icons/hicolor/256x256/apps/logo_geoflight.png

echo "⬇️ Baixando linuxdeploy..."
wget -O linuxdeploy-x86_64.AppImage \
https://github.com/linuxdeploy/linuxdeploy/releases/download/continuous/linuxdeploy-x86_64.AppImage

chmod +x linuxdeploy-x86_64.AppImage

echo "📦 Gerando AppImage..."
./linuxdeploy-x86_64.AppImage \
  --appdir AppDir \
  --desktop-file AppDir/usr/share/applications/GeoFlight.desktop \
  --icon-file AppDir/usr/share/icons/hicolor/256x256/apps/logo_geoflight.png \
  --output appimage

echo "✅ AppImage pronto!"
ls -lh *.AppImage
