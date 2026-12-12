# Avisos de terceiros

O código do PokemonGO-BOT está sob a **GNU AGPL-3.0** (arquivo `LICENSE`). O pacote para Windows
(`PokemonGO-BOT-vX.Y.Z-windows.zip`) também traz programas, bibliotecas e modelos de terceiros,
cada um sob a sua própria licença:

| Componente | Uso no bot | Licença |
|---|---|---|
| [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) e dados `por`/`eng`/`osd` ([tessdata](https://github.com/tesseract-ocr/tessdata)) | leitura de textos da tela | Apache-2.0 (texto em `_internal/tesseract/LICENSE.txt`) |
| DLLs do Tesseract (Leptonica, libpng, libjpeg, libtiff, libwebp, zlib, OpenSSL etc., do build [UB-Mannheim](https://github.com/UB-Mannheim/tesseract)) | dependências do Tesseract | licenças permissivas de cada projeto |
| [Ultralytics YOLO](https://github.com/ultralytics/ultralytics) e o modelo base `yolov8n.pt` | detector de Pokémon no mapa | **AGPL-3.0** |
| [PyTorch](https://pytorch.org) e torchvision | redes do detector | BSD-3-Clause |
| [MobileNetV2 (ONNX Model Zoo)](https://github.com/onnx/models) | classificador de imagem | Apache-2.0 |
| [Qt for Python (PySide6)](https://www.qt.io/qt-for-python) | janela | LGPL-3.0 (bibliotecas Qt em arquivos separados, substituíveis) |
| [OpenCV](https://opencv.org) | reconhecimento de imagem | Apache-2.0 |
| [NumPy](https://numpy.org) | cálculo | BSD-3-Clause |
| [Pillow](https://python-pillow.org) | imagens | MIT-CMU |
| [pytesseract](https://github.com/madmaze/pytesseract) | ponte com o Tesseract | Apache-2.0 |
| [adbutils](https://github.com/openatx/adbutils) | comunicação ADB | MIT |
| [Python](https://www.python.org) | interpretador embutido | PSF-2.0 |

O código-fonte completo do PokemonGO-BOT está no repositório do projeto no GitHub; os códigos-fonte
dos componentes acima estão nos links de cada um.

"Pokémon" e "Pokémon GO" são marcas de seus respectivos donos (Nintendo, Creatures, GAME FREAK,
The Pokémon Company, Niantic). PGSharp e MuMu Player pertencem aos seus desenvolvedores. Este
projeto não tem relação com nenhum deles.
