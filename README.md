# Lumina Video AI

Interface gráfica para Linux que melhora e amplia vídeos com IA usando o motor **Video2X** — com pré-visualização de um trecho específico, comparação lado a lado (original × resultado) e exportação em 1080p com H.264, H.265, AV1 (SVT-AV1) ou NVENC.

## Recursos

- **Pré-visualização de um trecho:** arraste a barra deslizante até o tempo desejado e escolha o tamanho da amostra — 5, 10, 15 ou 30 segundos. O resultado fica em cache e muda sozinho quando você altera o modelo, a escala ou o trecho.
- **Original × pré-visualização ao mesmo tempo:** os dois vídeos tocam sincronizados, em loop no trecho, com o áudio do original.
- **Ajustes específicos por modelo:** o painel lateral mostra só os campos que valem para o motor/modelo escolhido (Real-CUGAN: ruído, syncgap e threads; Anime4K: shader e escala/resolução; Real-ESRGAN: modelo e escala; RIFE: modelo, detecção de cena e Ultra HD). Cada campo tem explicação ao passar o mouse, inclusive os parâmetros Video2X (`-n`, `--realcugan-syncgap`, `--realcugan-threads`, `--libplacebo-shader`, `--rife-model`, `-t`, `--rife-uhd`).
- **Modelos:** Real-ESRGAN (Plus live-action, General v3 live-action rápido, OpenProteus live-action 2× muito rápido, Plus Anime, Anime Video v3), Real-CUGAN (SE, Pro, No-Denoise), Anime4K v4 (7 shaders: A, A+A, B, B+B, C, C+A e 4.1 GAN) e RIFE (v4.6, v4.25 e v4.26) para 60 fps.
- **Fila de exportação em aba própria:** a fila fica na aba **Fila de exportação**, fora do editor. Enquanto a fila roda, a aba mostra o progresso do job atual no título (ex.: `Fila de exportação (2) · 40%`) e fica destacada. Adicione vários jobs (“Adicionar à fila”, “Adicionar vídeos…” ou “Exportar vídeo”), pause, retome, cancele ou remova cada job, e limpe os concluídos. A fila fica salva em `queue.json` e volta ao reabrir o app.
- **Pausa, cancelamento e retomada:** “Pausar” congela o processo atual (SIGSTOP no motor e no ffmpeg) e “Retomar” continua do mesmo ponto; “Cancelar” encerra e apaga o trabalho parcial. Se o app for fechado ou interrompido, os jobs em andamento voltam como interrompidos e continuam do checkpoint (chunks de 30 s nas exportações com segunda passada).
- **Motor embutido:** o AppImage já traz o Video2X 6.4.0 e os modelos (Real-ESRGAN, inclusive General v3 e OpenProteus, Real-CUGAN, Anime4K e RIFE v4.6, v4.25 e v4.26); não precisa instalar o Video2X.
- **Saída 1080p:** amplia com IA e reduz para 1080p com Lanczos em alta qualidade; mantém o áudio original.
- **Codificação:** H.264 (x264), H.265 (x265), AV1 (SVT-AV1), H.264/H.265 NVENC (detectados automaticamente).
- **Velocidade em fps:** durante o preview e a exportação, o andamento mostra quantos quadros por segundo (fps) estão sendo processados, além do tempo restante.
- **Saída em 60 fps:** a opção **Aumentar para 60 fps (RIFE)** interpola os quadros com IA na GPU (para vídeos com menos de 60 fps); o encode final deixa a saída em 60 fps exatos.
- **Versão visível:** a versão do app aparece no cabeçalho, no título da janela e no nome do arquivo exportado (ex.: `meu_video_lumina_v1.4.0_1080p.mp4`).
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
2. Escolha o motor, o modelo e a escala no painel lateral (passe o mouse nos campos para ver a explicação). Veja a resolução de saída logo abaixo. Se quiser, marque **Aumentar para 60 fps (RIFE)** e ajuste o RIFE.
3. Arraste a barra **Posição no vídeo** até o ponto desejado e escolha a **Amostra** (5, 10, 15 ou 30 s). O trecho do preview aparece destacado na linha do tempo. Clique em **Pré-visualizar trecho**.
4. Pressione ▶ para comparar o original e a pré-visualização lado a lado. O andamento mostra os fps e o tempo restante (também dá para pausar e retomar o preview).
5. Clique em **Exportar vídeo** (pede o nome do arquivo, adiciona o job à fila e inicia) ou em **Adicionar à fila** / **Adicionar vídeos…** para montar uma fila de vários jobs. O nome do arquivo gerado inclui a versão do app (ex.: `meu_video_lumina_v1.4.0_1080p.mp4`).

### Fila, pausa e retomada

- **Adicionar à fila** usa os ajustes atuais e não inicia; **Adicionar vídeos…** adiciona vários arquivos de uma vez (o primeiro recebe os ajustes atuais); **Exportar vídeo** adiciona e inicia. Cada job guarda uma cópia dos ajustes.
- Na linha de cada job: **Pausar** / **Retomar** (mesmo ponto, sem refazer), **Cancelar** (descarta o progresso) e **Remover** (para jobs concluídos). No topo da fila: **Iniciar fila**, **Pausar fila**, **Retomar fila** e **Limpar concluídos**.
- A fila fica em `~/.local/state/lumina-video-ai/queue.json` (`XDG_STATE_HOME` ou `LUMINA_STATE_DIR` mudam a pasta). Se o app for fechado com um job rodando, ele pergunta se deve pausar e sair, cancelar o job e sair, ou voltar.
- Se o app for interrompido (crash, `SIGKILL`, queda de energia), o job em andamento volta como “Interrompido — clique em Retomar para continuar.” e pode ser retomado após reabrir. Exportações com segunda passada (Reduzir para 1080p ou 60 fps/RIFE) processam a IA em chunks de 30 s (`RESUME_CHUNK_SECONDS`), salvos em FFV1 com `checkpoint.json` em `state/work/<job_id>/`; ao retomar, só o chunk que não terminou roda de novo. Jobs sem segunda passada usam checkpoint por estágio. Um processo órfão do motor é encerrado na reabertura pelo `active.pid` (PID + horário de início).
- **Parâmetros por modelo (Video2X 6.4.0):** Real-ESRGAN usa modelo e escala (Plus, General v3 e Plus Anime só em 4×; OpenProteus só em 2×; Anime Video v3 em 2×/3×/4×). O General v3 vem do Video2X master e é carregado pelo app no lugar do Plus, e o OpenProteus (convertido do modelo original para ncnn) no lugar do Anime Video v3 2×, porque o CLI 6.4.0 não aceita esses nomes. Real-CUGAN usa modelo, escala, ruído `-n`, `--realcugan-threads` (1–8, padrão 1) e `--realcugan-syncgap` (0–3, padrão 3; No-Denoise sempre 0); os níveis de `-n` válidos são: SE 2× → 0,1,2,3; SE 3×/4× → 0,3; Pro 2×/3× → 0,3; No-Denoise 2× → 0 (o CLI 6.4.0 rejeita `-n -1`). Anime4K/libplacebo usa o shader (`--libplacebo-shader`) e o tamanho de saída (`-w/-h`), sem ruído nem syncgap. RIFE usa `--rife-model` (v4.6, v4.25, v4.26), multiplicador `-m` calculado para chegar a 60 fps, `-t` (0–100, padrão 100) e `--rife-uhd`.

### Dicas de desempenho

- A inferência de IA é a parte lenta; a codificação usa presets rápidos e, na exportação, o encode final é feito em uma segunda etapa (o vídeo ampliado passa por escala Lanczos até 1080p e depois recebe o codec escolhido, sem recodificar o áudio).
- Para cenas reais, use **Real-ESRGAN Plus** com **Reduzir para 1080p** (melhor qualidade), **General v3** (mais rápido) ou **OpenProteus 2×** (muito rápido, para fontes HD limpas; use **Reduzir para 1080p** se a fonte for menor que 1080p). Para testar rápido em anime, use **Anime Video v3** ou **Anime4K**.
- Use **Diagnóstico de desempenho** (cartão DESEMPENHO) para medir o trecho selecionado: ele roda o Video2X com `-b` (benchmark, sem codificar) e depois com codificação, compara as duas velocidades e mostra se o gargalo é a IA ou a codificação, com sugestões do que ajustar.
- A pré-visualização é guardada em `~/.cache/lumina-video-ai/previews/`; repetir o mesmo trecho com os mesmos ajustes é instantâneo.
- Com **Aumentar para 60 fps (RIFE)** ligado, o RIFE roda na GPU (≈ 30–40 fps em 1080p) depois da IA e antes do encode final; para vídeos longos, o tempo extra é proporcional à duração. Teste RIFE v4.6, v4.25 e v4.26 em um trecho curto antes de exportar um vídeo inteiro.
- Pausar um job congela o processo (SIGSTOP) e retomar continua do mesmo ponto; só a retomada após fechar ou interromper o app usa os checkpoints em disco.

Valores de referência (RTX 3070 Ti, entrada 480×360): Real-ESRGAN Plus ≈ 1,7 fps; Anime Video v3 ≈ 25 fps; Anime4K ≈ 14–17 fps. O General v3 e o OpenProteus não foram medidos neste projeto; em testes públicos (PyTorch, entrada 1080p) o OpenProteus 2× ficou ≈ 2× mais rápido que o General v3 4× e ≈ 7× mais rápido que o Real-ESRGAN x2plus, e o General v3 fica entre o Plus e o Anime Video v3.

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
  app.py            janela principal, painel lateral, linha do tempo, fila, exportação e atualizações
  engine.py         motor Video2X: descoberta, pré-visualização, exportação, pausa/retomada e checkpoints
  models.py         catálogo de motores, modelos, níveis de ruído Real-CUGAN, shaders Anime4K, RIFE, codecs e resoluções
  jobqueue.py       fila persistente (queue.json), pastas de trabalho e checkpoints
  media.py          ffprobe/ffmpeg, detecção de codecs e formatação
  updater.py        autoupdater do AppImage via GitHub Releases
  theme.py          tema escuro (Qt)
  widgets/          painéis de vídeo, linha do tempo e linhas da fila (queue_panel.py)
packaging/          AppRun, .desktop e script do AppImage
assets/             ícone e imagens
```

## Licença

MIT — veja [LICENSE](LICENSE). O motor Video2X e os modelos de IA incluídos no AppImage mantêm suas próprias licenças (LGPL-2.1 e licenças dos respectivos projetos). O modelo OpenProteus 2× (conversão ncnn em `packaging/models/openproteus/`) é de Sirosky e está licenciado em CC BY-NC 4.0: uso não comercial, com atribuição. Veja [o aviso de licença](packaging/models/openproteus/NOTICE.md).
