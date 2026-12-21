#!/usr/bin/env bash
# Build the Lumina Video AI AppImage (PyInstaller onedir + bundled Video2X engine + appimagetool).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VERSION="$(.venv/bin/python -c 'import lumina_video_ai; print(lumina_video_ai.__version__)')"
BUILD="$ROOT/build"
PY_DIST="$BUILD/pyinstaller/dist"
APPDIR="$BUILD/AppDir"
OUT="$ROOT/dist/Lumina-Video-AI-x86_64.AppImage"
ENGINE_CACHE="${VIDEO2X_APPIMAGE:-$HOME/.cache/lumina-tools/Video2X-x86_64.AppImage}"
APPIMAGETOOL="${APPIMAGETOOL:-$HOME/.cache/lumina-tools/appimagetool-x86_64.AppImage}"
EXTRACT_DIR="$BUILD/engine"
ENGINE="$EXTRACT_DIR/squashfs-root"

echo "==> Lumina Video AI v$VERSION"

# ----------------------------------------------------------------- icons
if [ ! -f "$ROOT/assets/icon-16.png" ] || [ ! -f "$ROOT/assets/check.png" ]; then
    if ! command -v rsvg-convert >/dev/null 2>&1; then
        echo "ERRO: ícones PNG ausentes e rsvg-convert não está instalado." >&2
        exit 1
    fi
    echo "==> Gerando ícones PNG a partir dos SVGs…"
    for size in 16 24 32 48 64 128 256 512 1024; do
        rsvg-convert -w "$size" -h "$size" "$ROOT/assets/icon.svg" -o "$ROOT/assets/icon-$size.png"
    done
    rsvg-convert -w 32 -h 32 "$ROOT/assets/check.svg" -o "$ROOT/assets/check.png"
fi

# ---------------------------------------------------------------- engine
if [ ! -x "$ENGINE/usr/bin/video2x" ]; then
    if [ ! -f "$ENGINE_CACHE" ]; then
        echo "ERRO: AppImage oficial do Video2X não encontrado em $ENGINE_CACHE" >&2
        exit 1
    fi
    echo "==> Extraindo o motor Video2X…"
    rm -rf "$EXTRACT_DIR"
    mkdir -p "$EXTRACT_DIR"
    ( cd "$EXTRACT_DIR" && "$ENGINE_CACHE" --appimage-extract >/dev/null )
fi
if [ ! -x "$ENGINE/usr/bin/video2x" ]; then
    echo "ERRO: falha ao extrair o motor Video2X." >&2
    exit 1
fi

# ------------------------------------------------------------ pyinstaller
echo "==> Compilando o aplicativo com PyInstaller…"
rm -rf "$BUILD/pyinstaller"
.venv/bin/pyinstaller \
    --noconfirm --clean --onedir --name lumina-video-ai \
    --icon "$ROOT/assets/icon-256.png" \
    --add-data "$ROOT/assets:assets" \
    --paths "$ROOT" \
    --distpath "$PY_DIST" \
    --workpath "$BUILD/pyinstaller/work" \
    --specpath "$BUILD/pyinstaller" \
    "$ROOT/run.py" >"$BUILD/pyinstaller.log" 2>&1 || {
        tail -40 "$BUILD/pyinstaller.log" >&2
        echo "ERRO: PyInstaller falhou (veja $BUILD/pyinstaller.log)." >&2
        exit 1
    }
if [ ! -x "$PY_DIST/lumina-video-ai/lumina-video-ai" ]; then
    echo "ERRO: executável do PyInstaller não foi gerado." >&2
    exit 1
fi

# ---------------------------------------------------------------- AppDir
echo "==> Montando o AppDir…"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib" \
         "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor" \
         "$APPDIR/usr/share/lumina/engine/usr/bin" \
         "$APPDIR/usr/share/lumina/engine/usr/lib" \
         "$APPDIR/usr/share/lumina/engine/usr/share/video2x/models" \
         "$APPDIR/usr/share/lumina/assets"

cp -a "$PY_DIST/lumina-video-ai" "$APPDIR/usr/lib/lumina-video-ai"

# Engine (modelos de IA usados pelo app + apenas o modelo RIFE rife-v4.6; sem headers)
cp -a "$ENGINE/usr/bin/video2x" "$APPDIR/usr/share/lumina/engine/usr/bin/video2x"
cp -a "$ENGINE/usr/lib/." "$APPDIR/usr/share/lumina/engine/usr/lib/"
for model in realesrgan realcugan libplacebo; do
    cp -a "$ENGINE/usr/share/video2x/models/$model" \
          "$APPDIR/usr/share/lumina/engine/usr/share/video2x/models/"
done
# Real-ESRGAN general v3 entrou no Video2X depois do 6.4.0. O motor 6.4.0 carrega esses arquivos
# quando eles têm o nome "realesrgan-plus-x4"; o app monta esse apelido em tempo de execução.
GEN_DIR="$APPDIR/usr/share/lumina/engine/usr/share/video2x/models/realesrgan"
GEN_BASE="https://raw.githubusercontent.com/k4yt3x/video2x/afa37f9e58ec86d032321831b96c76ffbfdb383e/models/realesrgan"
echo "==> Baixando o modelo Real-ESRGAN general v3…"
for file in realesr-generalv3-x4.param realesr-generalv3-x4.bin; do
    curl -fL --retry 3 -o "$GEN_DIR/$file" "$GEN_BASE/$file"
done
( cd "$GEN_DIR" && printf '%s  %s\n' \
    "c39f063276971559c79dfdcb2586430191d5c1e7cd005f35a50e6305f74560a0  realesr-generalv3-x4.param" \
    "bfdfaebf0b26be9442faa30b8cec617fe04a808ae2aa3616ece85b92d81ae0ce  realesr-generalv3-x4.bin" \
    | sha256sum -c - )
# OpenProteus 2×: modelo compacto de live-action convertido para ncnn pelo projeto. O Video2X 6.4.0
# não aceita esse nome: o app o carrega como "realesr-animevideov3" em 2× (apelido em tempo de execução).
# URL fixa no commit que contém os arquivos convertidos; sem rede, usa a cópia do repositório.
OPEN_BASE="${LUMINA_OPENPROTEUS_BASE:-https://raw.githubusercontent.com/brodrigos/lumina-video-ai/2eff3a30671005d585390de745f4f2af086035c8/packaging/models/openproteus}"
echo "==> Obtendo o modelo OpenProteus 2× (ncnn)…"
for file in realesr-openproteus-x2.param realesr-openproteus-x2.bin; do
    if ! curl -fsSL --retry 2 -o "$GEN_DIR/$file" "$OPEN_BASE/$file"; then
        cp "$ROOT/packaging/models/openproteus/$file" "$GEN_DIR/$file"
    fi
done
( cd "$GEN_DIR" && printf '%s  %s\n' \
    "deaab71954f0955937ae8394fa3b84ad1941b90bc7eb6eb8b44bfc4e54b7c2ae  realesr-openproteus-x2.param" \
    "8ee9563c6f94f4fe153aefce7a7b16d1bcb8ab19eb2ac4708e921bbcbb29a920  realesr-openproteus-x2.bin" \
    | sha256sum -c - )
mkdir -p "$APPDIR/usr/share/lumina/engine/usr/share/licenses"
cp "$ROOT/packaging/models/openproteus/NOTICE.md" \
   "$APPDIR/usr/share/lumina/engine/usr/share/licenses/OpenProteus-CC-BY-NC-4.0.md"
mkdir -p "$APPDIR/usr/share/lumina/engine/usr/share/video2x/models/rife"
for rife in rife-v4.6 rife-v4.25 rife-v4.26; do
    if [ -d "$ENGINE/usr/share/video2x/models/rife/$rife" ]; then
        cp -a "$ENGINE/usr/share/video2x/models/rife/$rife" \
              "$APPDIR/usr/share/lumina/engine/usr/share/video2x/models/rife/"
    fi
done
for extra in licenses; do
    if [ -d "$ENGINE/usr/share/$extra" ]; then
        cp -a "$ENGINE/usr/share/$extra" "$APPDIR/usr/share/lumina/engine/usr/share/"
    fi
done

# Assets (tema e ícones)
cp -a "$ROOT/assets/." "$APPDIR/usr/share/lumina/assets/"
for size in 16 24 32 48 64 128 256 512 1024; do
    dir="$APPDIR/usr/share/icons/hicolor/${size}x${size}/apps"
    mkdir -p "$dir"
    cp "$ROOT/assets/icon-$size.png" "$dir/lumina-video-ai.png"
done
cp "$ROOT/assets/icon-256.png" "$APPDIR/lumina-video-ai.png"
cp "$ROOT/packaging/lumina-video-ai.desktop" "$APPDIR/lumina-video-ai.desktop"
cp "$ROOT/packaging/lumina-video-ai.desktop" "$APPDIR/usr/share/applications/lumina-video-ai.desktop"
cp "$ROOT/packaging/AppRun" "$APPDIR/AppRun"
chmod +x "$APPDIR/AppRun"
ln -sf ../../AppRun "$APPDIR/usr/bin/lumina-video-ai"

# ------------------------------------------------------------- appimagetool
echo "==> Gerando o AppImage…"
mkdir -p "$ROOT/dist"
rm -f "$OUT" "$OUT.sha256"
if [ ! -f "$APPIMAGETOOL" ]; then
    echo "ERRO: appimagetool não encontrado em $APPIMAGETOOL" >&2
    exit 1
fi
chmod +x "$APPIMAGETOOL" 2>/dev/null || true
if ! ARCH=x86_64 "$APPIMAGETOOL" --no-appstream "$APPDIR" "$OUT" >"$BUILD/appimagetool.log" 2>&1; then
    # Fallback para sistemas sem FUSE funcional
    ARCH=x86_64 "$APPIMAGETOOL" --appimage-extract-and-run --no-appstream "$APPDIR" "$OUT" >"$BUILD/appimagetool.log" 2>&1 || {
        tail -30 "$BUILD/appimagetool.log" >&2
        echo "ERRO: appimagetool falhou (veja $BUILD/appimagetool.log)." >&2
        exit 1
    }
fi
chmod +x "$OUT"
( cd "$ROOT/dist" && sha256sum "Lumina-Video-AI-x86_64.AppImage" > "Lumina-Video-AI-x86_64.AppImage.sha256" )

echo "==> Pronto:"
ls -lh "$OUT" "$OUT.sha256"
cat "$OUT.sha256"
