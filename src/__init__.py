# pacote principal do PokemonGO-BOT
"""Ajustes de desempenho aplicados antes de qualquer uso do OpenCV.

O MuMu desenha o jogo na placa de vídeo; em máquinas com gráfico integrado
(memória compartilhada) o OpenCV usando OpenCL ou todos os núcleos disputa a
GPU com o emulador e já causou "tempo limite do driver" da AMD, derrubando o
MuMu. Por isso: OpenCL desligado e poucas threads.
"""
import os

os.environ.setdefault("OPENCV_OPENCL_RUNTIME", "disabled")   # antes de carregar o cv2

THREADS_OPENCV = int(os.environ.get("POGO_THREADS_OPENCV", "2"))


def _ajustar_opencv() -> None:
    try:
        import cv2
    except ImportError:   # o verificar_ambiente.py roda mesmo sem o OpenCV
        return
    cv2.ocl.setUseOpenCL(False)
    cv2.setNumThreads(THREADS_OPENCV)


_ajustar_opencv()

__version__ = "1.0.0"
