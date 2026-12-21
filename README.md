# Lumina Video AI

Interface gráfica para Linux que melhora e amplia vídeos com IA usando o motor **Video2X** — com pré-visualização de um trecho específico, comparação lado a lado (original × resultado) e exportação em 1080p com H.264, H.265, AV1 (SVT-AV1) ou NVENC.

## Recursos

- **Pré-visualização de um trecho:** arraste a barra deslizante até o tempo desejado e escolha o tamanho da amostra — 5, 10, 15 ou 30 segundos. O resultado fica em cache e muda sozinho quando você altera o modelo, a escala ou o trecho.
- **Original × pré-visualização ao mesmo tempo:** os dois vídeos tocam sincronizados, em loop no trecho, com o áudio do original.
- **Painel lateral com os parâmetros:** motor, modelo, escala, redução de ruído, saída, codec, preset e qualidade.
- **Modelos:** Real-ESRGAN (Plus live-action, Plus Anime, Anime Video v3), Real-CUGAN (SE, Pro, No-Denoise) e Anime4K v4 (libplacebo). Para 60 fps, o RIFE 4.6 interpola os quadros.
- **Motor embutido:** o AppImage já traz o Video2X 6.4.0 e os modelos (Real-ESRGAN, Real-CUGAN, Anime4K e RIFE 4.6); não precisa instalar o Video2X.
- **Saída 1080p:** amplia com IA e reduz para 1080p com Lanczos em alta qualidade; mantém o áudio original.
- **Codificação:** H.264 (x264), H.265 (x265), AV1 (SVT-AV1), H.264/H.265 NVENC (detectados automaticamente).
- **Velocidade em fps:** durante o preview e a exportação, o andamento mostra quantos quadros por segundo (fps) estão sendo processados, além do tempo restante.
- **Saída em 60 fps:** a opção **Aumentar para 60 fps (RIFE)** interpola os quadros com IA na GPU (para vídeos com menos de 60 fps); o encode final deixa a saída em 60 fps exatos.
- **Versão visível:** a versão do app aparece no cabeçalho, no título da janela e no nome do arquivo exportado (ex.: `meu_video_lumina_v1.1.0_1080p.mp4`).
- **Atualização automática:** o AppImage verifica as releases no GitHub, baixa a nova versão, confere o SHA-256, troca o próprio arquivo (com backup `.old`) e reinicia.
- **Atalhos:** `Espaço` reproduz/pausa. Também aceita arrastar e soltar vídeos.

## Requisitos

- Linux x86_64 com GPU Vulkan (NVIDIA, AMD ou Intel) e driver atualizado.
- `ffmpeg` e `ffprobe` instalados no sistema (o AppImage usa o FFmpeg do sistema).

## Instalação

1. Baixe o `Lumina-Video-AI-x86_64.AppImage` na página de [releases](https://github.com/brodrigos/lumina-video-ai/releases).
2. Torne o arquivo executável e abra:

```bash
chmod +x Lumina-Video-AI-x86_64.AppImage
./Lumina-Video-AI-x86_64.AppImage
```

As próximas versões chegam pelo botão **Atualizações** (ou automaticamente ao abrir o app).

## Como usar

1. Abra um vídeo (botão **Abrir vídeo…** ou arraste para a janela).
2. Escolha o motor, o modelo e a escala no painel lateral. Veja a resolução de saída logo abaixo. Se quiser, marque **Aumentar para 60 fps (RIFE)**.
3. Arraste a barra **Posição no vídeo** até o ponto desejado e escolha a **Amostra** (5, 10, 15 ou 30 s). O trecho do preview aparece destacado na linha do tempo. Clique em **Pré-visualizar trecho**.
4. Pressione ▶ para comparar o original e a pré-visualização lado a lado. O andamento mostra os fps e o tempo restante.
5. Clique em **Exportar vídeo** para processar o arquivo inteiro com o codec escolhido. O nome do arquivo gerado inclui a versão do app (ex.: `meu_video_lumina_v1.1.0_1080p.mp4`).

### Dicas de desempenho

- A inferência de IA é a parte lenta; a codificação usa presets rápidos e, na exportação, o encode final é feito em uma segunda etapa (o vídeo ampliado passa por escala Lanczos até 1080p e depois recebe o codec escolhido, sem recodificar o áudio).
- Para testar rápido, use **Anime Video v3** ou **Anime4K**; para a melhor qualidade em cenas reais, use **Real-ESRGAN Plus** com **Reduzir para 1080p**.
- A pré-visualização é guardada em `~/.cache/lumina-video-ai/previews/`; repetir o mesmo trecho com os mesmos ajustes é instantâneo.
- Com **Aumentar para 60 fps (RIFE)** ligado, o RIFE roda na GPU (≈ 30–40 fps em 1080p) depois da IA e antes do encode final; para vídeos longos, o tempo extra é proporcional à duração.

Valores de referência (RTX 3070 Ti, entrada 480×360): Real-ESRGAN Plus ≈ 1,7 fps; Anime Video v3 ≈ 25 fps; Anime4K ≈ 14–17 fps.

## Atualizações automáticas

- O app consulta a última release ao iniciar e pelo botão **Atualizações**.
- Ao aceitar a atualização, o download é feito em segundo plano, verificado contra o SHA-256 publicado no release (ou o arquivo `.sha256`) e aplicado no próprio AppImage. Depois o app reinicia já na versão nova.
- Linha de comando:

```bash
./Lumina-Video-AI-x86_64.AppImage --version
./Lumina-Video-AI-x86_64.AppImage --check-updates
./Lumina-Video-AI-x86_64.AppImage --list-codecs
```

## Compilar do código

```bash
python3 -m venv .venv
.venv/bin/pip install PySide6-Essentials PySide6-Addons pyinstaller
bash packaging/build_appimage.sh
```

O script `packaging/build_appimage.sh` usa o PyInstaller, o AppImage oficial do Video2X e o `appimagetool` (por padrão em `~/.cache/lumina-tools/`). Para rodar em desenvolvimento: `.venv/bin/python run.py`.

O workflow `.github/workflows/release.yml` compila o AppImage no GitHub Actions a cada tag `v*` (ou execução manual) e anexa o AppImage e o `.sha256` à release correspondente — é ele que alimenta o autoupdater.

## Estrutura

```
lumina_video_ai/
  app.py            janela principal, painel lateral, linha do tempo, exportação e atualizações
  engine.py         motor Video2X: descoberta, pré-visualização, exportação e progresso
  models.py         catálogo de motores, modelos, codecs e resoluções
  media.py          ffprobe/ffmpeg, detecção de codecs e formatação
  updater.py        autoupdater do AppImage via GitHub Releases
  theme.py          tema escuro (Qt)
  widgets/          painéis de vídeo (reprodução sincronizada) e linha do tempo
packaging/          AppRun, .desktop e script do AppImage
assets/             ícone e imagens
```

## Licença

MIT — veja [LICENSE](LICENSE). O motor Video2X e os modelos de IA incluídos no AppImage mantêm suas próprias licenças (LGPL-2.1 e licenças dos respectivos projetos).
