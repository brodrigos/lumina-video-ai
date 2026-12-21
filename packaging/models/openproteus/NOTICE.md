# OpenProteus [Compact] — aviso de licença e atribuição

Os arquivos `realesr-openproteus-x2.param` e `realesr-openproteus-x2.bin` deste diretório são uma
conversão para o formato ncnn do modelo OpenProteus [Compact] 2×.

- Modelo original: OpenProteus [Compact] (`2x_OpenProteus_Compact_i2_70K.pth` / `2x_OpenProteus_Compact_i2_70K_fp32.onnx`)
- Autor: Sirosky — https://github.com/Sirosky/Upscale-Hub/releases/tag/OpenProteus
- Licença: Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0) —
  https://creativecommons.org/licenses/by-nc/4.0/
- Alteração: conversão do ONNX fp32 oficial para ncnn com o pnnx, com os blobs de entrada e saída
  renomeados para `data` e `output`.

O modelo e esta conversão destinam-se apenas a uso não comercial, com atribuição ao autor.
O código do Lumina Video AI continua sob licença MIT (veja `LICENSE` na raiz do repositório).
