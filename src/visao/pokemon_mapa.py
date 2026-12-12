"""Acha Pokémon no mapa para tocar direto neles (em vez de tocar às cegas).

Ideia: o mapa tem poucas cores dominantes (azul/roxo à noite, verde/bege de dia),
aprendidas a cada print por um histograma; um Pokémon é uma mancha pequena de cor
RARA perto do avatar. Ficam de fora: ciano de pokéstop, roxo/rosa de pokéstop
girado, branco (anéis/bolhas), muito escuro, o próprio avatar e manchas com
formato de rua. Pokémon brancos podem escapar; pontos que não abrem nada são
descartados pela captura. Coordenadas na resolução da calibração.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Candidato:
    x: int
    y: int
    distancia: float
    area: int
    matiz: int = 0            # matiz mediano da mancha (para o aprendizado por recompensa)

    def tipo(self) -> str:
        """Categoria da mancha para o aprendizado: faixa de cor + tamanho."""
        tamanho = "p" if self.area < 600 else "m" if self.area < 1500 else "g"
        return f"h{self.matiz // 15}{tamanho}"


def alcance_avatar(img: np.ndarray, avatar: tuple[int, int]) -> tuple[float, float] | None:
    """Raios (horizontal, vertical) do círculo BRANCO de alcance em volta do avatar, medidos
    no print (o zoom da câmera muda). Só pokéstops dentro dele podem ser girados. Procura,
    em várias direções, o primeiro traço branco entre 60 e 330 px do avatar."""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    branco = (hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 215)
    ax, ay = avatar
    rx, ry = [], []
    for graus in range(0, 360, 10):
        ang = np.deg2rad(graus)
        cx, cy = np.cos(ang), np.sin(ang)
        for r in range(60, 331, 2):
            x, y = int(ax + r * cx), int(ay + r * cy)
            if not (0 <= x < w and 0 <= y < h):
                break
            if branco[y, x]:
                if abs(cx) > 0.9:
                    rx.append(r)
                elif abs(cy) > 0.9:
                    ry.append(r)
                break
    if len(rx) < 2 or len(ry) < 2:
        return None
    return float(np.median(rx)), float(np.median(ry))


def dentro_do_alcance(x: float, y: float, avatar: tuple[int, int], raios: tuple[float, float],
                      folga: float = 1.0) -> bool:
    ax, ay = avatar
    rx, ry = raios
    return ((x - ax) / rx) ** 2 + ((y - ay) / ry) ** 2 <= folga


def movimento_na_regiao(a: np.ndarray, b: np.ndarray, centro: tuple[int, int], raio: int = 110) -> float:
    """Quanto a imagem mudou em volta do Pokémon entre dois prints (0 = parado).
    Usado para não arremessar no meio de um pulo/ataque (a bola passa por baixo)."""
    h, w = a.shape[:2]
    x, y = centro
    x0, x1 = max(0, x - raio), min(w, x + raio)
    y0, y1 = max(0, y - int(raio * 1.3)), min(h, y + raio)
    ga = cv2.GaussianBlur(cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), (7, 7), 0)
    gb = cv2.GaussianBlur(cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), (7, 7), 0)
    if ga.size == 0:
        return 0.0
    return float(np.mean(cv2.absdiff(ga, gb) > 18))           # fração de pixels que mudaram


def _vermelho(img: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    return ((((H <= 6) | (H >= 174)) & (S >= 150) & (V >= 120)).astype(np.uint8) * 255)


def onde_caiu(antes: np.ndarray, quadros: list, alvo: tuple[int, int]) -> str:
    """Num arremesso que errou: 'curto' (a bola caiu à frente do Pokémon), 'longo' (passou
    por cima) ou 'indefinido'. Acha a bola como vermelho NOVO e pequeno (o vermelho que já
    estava no print de antes, ex.: um Pokémon vermelho, fica de fora) e olha a posição mais
    baixa dela no fim do voo. Validado em 37 erros gravados (32 curtos, 5 no alvo)."""
    if antes is None or len(quadros) < 3:
        return "indefinido"
    h = antes.shape[0]
    ja = cv2.dilate(_vermelho(antes), np.ones((15, 15), np.uint8))
    ultimo = None
    for _, img in quadros[2:]:                                 # do meio do voo em diante
        verm = _vermelho(img)
        verm[ja > 0] = 0
        verm[int(h * 0.85):] = 0                               # a bola de baixo (interface)
        n, _, st, ct = cv2.connectedComponentsWithStats(verm)
        bolas = [(int(ct[i][0]), int(ct[i][1])) for i in range(1, n) if 15 <= st[i][4] <= 3000]
        if bolas:
            ultimo = max(bolas, key=lambda b: b[1])
    if ultimo is None:
        return "indefinido"
    if ultimo[1] > alvo[1] + 60:
        return "curto"
    if ultimo[1] < alvo[1] - 120:
        return "longo"
    return "indefinido"


def bola_no_alvo(antes, img, alvo, raio: int = 90) -> bool:
    """A bola já está sobre o Pokémon? Vermelho NOVO (fora do que já era vermelho) perto do alvo.
    Só enxerga a Poké Bola comum: com outra bola responde False (e o fast catch não foge)."""
    if antes is None or alvo is None or antes.shape != img.shape:
        return False
    ja = cv2.dilate(_vermelho(antes), np.ones((15, 15), np.uint8))
    verm = _vermelho(img)
    verm[ja > 0] = 0
    n, _, st, ct = cv2.connectedComponentsWithStats(verm)
    return any(15 <= st[i][4] <= 3000 and abs(ct[i][0] - alvo[0]) <= raio and abs(ct[i][1] - alvo[1]) <= raio
               for i in range(1, n))


def _fim_etiqueta_pgsharp(img: np.ndarray) -> int:
    """Linha logo abaixo da etiqueta escura do PGSharp ("▼L17 w.. IV"), que fica centralizada
    acima do Pokémon no encontro. 0 se não achar."""
    h, w = img.shape[:2]
    ya, yb = int(h * 0.12), int(h * 0.45)
    xa, xb = int(w * 0.30), int(w * 0.70)
    hsv = cv2.cvtColor(img[ya:yb, xa:xb], cv2.COLOR_BGR2HSV)
    escuro = hsv[:, :, 2] < 65                                 # escura (de dia e de noite)
    cheias = escuro.sum(axis=1) >= 0.35 * (xb - xa)            # linha quase toda escura
    seguidas = 0
    for i, cheia in enumerate(cheias):
        seguidas = seguidas + 1 if cheia else 0
        if seguidas >= 8:                                      # faixa de 8+ linhas = a etiqueta
            j, buraco = i, 0
            while j + 1 < len(cheias) and buraco <= 6:         # as letras claras abrem buracos
                j += 1
                buraco = 0 if cheias[j] else buraco + 1
            return ya + j - buraco + 14
    return 0


def _faixa_nome(img: np.ndarray, desde: int) -> tuple[int, int] | None:
    """Faixa com o NOME do Pokémon ("Oddish PC 386"): linhas com bastante texto branco logo
    abaixo da etiqueta do PGSharp. Devolve (y_ini, y_fim) para excluir, ou None."""
    h, w = img.shape[:2]
    ya, yb = max(0, desde), min(h, desde + int(h * 0.16))
    xa, xb = int(w * 0.15), int(w * 0.85)
    if yb <= ya:
        return None
    hsv = cv2.cvtColor(img[ya:yb, xa:xb], cv2.COLOR_BGR2HSV)
    branco = ((hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 200)).sum(axis=1)
    linhas = np.nonzero(branco >= 10)[0]
    if len(linhas) == 0:
        return None
    ini = fim = int(linhas[0])
    for y in linhas[1:]:
        if y - fim > 8:
            break
        fim = int(y)
    if fim - ini < 8:                     # texto do nome tem pelo menos ~10 px de altura
        return None
    return ya + ini - 22, ya + fim + 22


ULTIMA_ALTURA: int | None = None


def achar_pokemon_encontro(img: np.ndarray) -> tuple[int, int] | None:
    """Centro do Pokémon na tela do ENCONTRO. Cor rara, mas SEM as cores do cenário (grama e
    árvores, céu, nuvens) e sem a faixa de baixo (flores, fruta, bola): antes as flores e o chão
    também eram "raros" e a bola ia para lá (conferido em 12 encontros reais: 11 certos)."""
    h, w = img.shape[:2]
    y0, y1, x0, x1 = int(h * 0.10), int(h * 0.66), int(w * 0.06), int(w * 0.94)
    y0 = max(y0, _fim_etiqueta_pgsharp(img))   # o Pokémon fica sempre ABAIXO da etiqueta do PGSharp
    nome = _faixa_nome(img, y0)                 # e a faixa do nome não é o Pokémon
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    fundo = (H >= 28) & (H <= 90) & (S >= 35)                         # grama / árvores
    fundo |= (H >= 88) & (H <= 125) & (S <= 140) & (V >= 120)         # céu
    fundo |= (S < 30) & (V > 170)                                     # nuvens / brancos
    idx = ((H.astype(np.int32) // 6) * 8 + S // 32) * 4 + V // 64
    freq = np.bincount(idx.ravel(), minlength=960).astype(np.float32) / idx.size
    # o jogo SEMPRE centraliza o Pokémon na horizontal (conferido em encontros reais: x entre 360
    # e 390 numa tela de 720): só procura numa faixa central e a mira horizontal é o centro
    faixa = np.zeros(H.shape, bool)
    fx0, fx1 = int(w * 0.20) - x0, int(w * 0.80) - x0
    faixa[:, max(0, fx0):fx1] = True
    if nome is not None:
        faixa[max(0, nome[0] - y0):max(0, nome[1] - y0), :] = False
    # 1,2% acerta mais; se nada passar (Pokémon grande de cor lisa, bem perto), afrouxa para 5%
    for raridade in (0.012, 0.05):
        rara = ((freq[idx] < raridade) & ~fundo & faixa).astype(np.uint8) * 255
        rara = cv2.morphologyEx(rara, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        rara = cv2.morphologyEx(rara, cv2.MORPH_CLOSE, np.ones((21, 21), np.uint8))
        n, _, st, ct = cv2.connectedComponentsWithStats(rara)
        melhor = None
        for i in range(1, n):
            x, y, bw, bh, a = (int(v) for v in st[i])
            if a < w * 0.5 or bw > w * 0.8:
                continue
            if bw > 2.2 * bh or bh < h * 0.039:   # etiqueta do PGSharp / faixa do nome: larga e baixa
                continue
            cx, cy = float(ct[i][0]) + x0, float(ct[i][1]) + y0
            nota = a / (1 + abs(cx - w / 2) / (w * 0.2))              # grande e perto do centro
            if melhor is None or nota > melhor[0]:
                melhor = (nota, int(cx), int(cy), int(bh))
        if melhor:
            global ULTIMA_ALTURA
            ULTIMA_ALTURA = melhor[3]                 # tamanho do Pokémon na tela (memória da mira)
            return melhor[1], melhor[2]
    return None


def detectar_pokemon(img: np.ndarray, avatar: tuple[int, int], alcance: float = 0.42,
                     raridade: float = 0.004, juncao: int = 9) -> list[Candidato]:
    """Candidatos a Pokémon, do mais perto do avatar para o mais longe."""
    h, w = img.shape[:2]
    y0, y1 = int(h * 0.28), int(h * 0.87)          # sem céu/menu do PGSharp e sem a barra de baixo
    area = cv2.cvtColor(img[y0:y1], cv2.COLOR_BGR2HSV)
    H, S, V = area[:, :, 0], area[:, :, 1], area[:, :, 2]
    idx = ((H.astype(np.int32) // 6) * 8 + S // 32) * 4 + V // 64
    freq = np.bincount(idx.ravel(), minlength=30 * 8 * 4).astype(np.float32) / idx.size
    rara = (freq[idx] < raridade).astype(np.uint8) * 255
    # faixas ESTREITAS dos discos (medidas em prints reais): Pokémon roxos e o redemoinho azul
    # debaixo dos Pokémon ficam de fora delas; o resto o aprendizado (recompensas) resolve.
    ciano = (H >= 88) & (H <= 100) & (S >= 150) & (V >= 230)        # disco de pokéstop azul
    roxo = (((H >= 134) & (H <= 143) & (S >= 70) & (S <= 135) & (V >= 165))      # disco girado
            | ((H >= 145) & (H <= 152) & (S >= 45) & (S <= 100) & (V >= 200)))   # mastro rosa
    fora = ciano | roxo | ((S < 45) & (V > 200)) | (V < 60)          # + branco (anéis) / escuro
    fora |= S < 60                                                  # ruas, prédios, cinzas do mapa
    fora |= (H >= 35) & (H <= 100) & (S < 120)                      # grama e terreno (dia e noite)
    fora |= (H >= 100) & (H <= 118) & (S > 150) & (V > 150)        # água
    fora |= (H >= 35) & (H <= 90) & (V < 150)                       # arbustos / árvores (verde escuro)
    rara[fora] = 0
    # tudo que encosta num disco de pokéstop (mastro, borda, brilho) também não é Pokémon
    pokestop = cv2.dilate((ciano | roxo).astype(np.uint8) * 255, np.ones((11, 11), np.uint8))
    # 7x7 apaga linhas finas (bordas laranja das ruas: eram a maior parte dos toques no vazio)
    rara = cv2.morphologyEx(rara, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    # junção pequena: com 9 px um Pokémon colado num ginásio/pokéstop da mesma cor virava uma
    # mancha grande e era descartado como estrutura
    rara = cv2.morphologyEx(rara, cv2.MORPH_CLOSE, np.ones((juncao, juncao), np.uint8))
    n, rotulos, st, ct = cv2.connectedComponentsWithStats(rara)
    ax, ay = avatar
    out: list[Candidato] = []
    pedacos: list[tuple[int, int, int, int, int, int, int, int]] = []   # (x, y, bw, bh, a, cx, cy, rótulo)
    for i in range(1, n):
        x, y, bw, bh, a = (int(v) for v in st[i])
        if bw > w * 0.15 or bh > h * 0.09:
            # mancha grande = estrutura (ginásio, Power Spot) com Pokémon COLADOS nela. Antes era
            # descartada inteira e os Pokémon do lado passavam batido; agora é afinada até as
            # partes se separarem, e cada parte vira candidato (a recompensa ensina o que é ginásio)
            # separa a mancha POR COR: o ginásio é vermelho/branco e os Pokémon colados nele têm
            # outras cores (afinar não serve: o Pokémon é pequeno e some antes de se soltar)
            base = rotulos[y:y + bh, x:x + bw] == i
            faixa_cor = H[y:y + bh, x:x + bw] // 15
            achados: list[tuple[int, int]] = []
            for b in range(12):
                sub = ((base & (faixa_cor == b)).astype(np.uint8)) * 255
                sub = cv2.morphologyEx(sub, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
                n2, _, st2, ct2 = cv2.connectedComponentsWithStats(sub)
                for j in range(1, n2):
                    sx, sy, sw, sh, sa = (int(v) for v in st2[j])
                    if sa < w * 0.25 or sw > w * 0.15 or sh > h * 0.09 or sw < w * 0.025:
                        continue
                    px, py = int(ct2[j][0]) + x, int(ct2[j][1]) + y + y0
                    if any(abs(px - qx) < 25 and abs(py - qy) < 25 for qx, qy in achados):
                        continue
                    achados.append((px, py))
                    pedacos.append((x + sx, y + sy, sw, sh, max(sa, int(w * 0.35)), px, py, -1))
            continue
        pedacos.append((x, y, bw, bh, a, int(ct[i][0]), int(ct[i][1]) + y0, i))
    for x, y, bw, bh, a, cx, cy, i in pedacos:
        if a < w * 0.35 or bw < w * 0.025:
            continue
        if not (0.45 <= bw / bh <= 2.4) or a / (bw * bh) < 0.3:    # rua: comprida, fina ou rala
            continue
        if cv2.countNonZero(pokestop[y:y + bh, x:x + bw]) > 0.4 * bw * bh:    # pedaço de pokéstop
            continue
        if abs(cx - ax) < w * 0.06 and -h * 0.06 < cy - ay < h * 0.05:   # o próprio avatar
            continue
        dist = ((cx - ax) ** 2 + ((cy - ay) * 1.4) ** 2) ** 0.5            # perspectiva
        if dist > w * alcance:
            continue
        # y/x aqui são da faixa recortada; parte de mancha grande (i = -1): usa a máscara de cor rara
        mancha = (rotulos[y:y + bh, x:x + bw] == i) if i >= 0 else (rara[y:y + bh, x:x + bw] > 0)
        matiz = int(np.median(H[y:y + bh, x:x + bw][mancha])) if mancha.any() else 0
        out.append(Candidato(cx, cy, dist, a, matiz))
    out.sort(key=lambda c: c.distancia)
    return out



def baloes_rosa(img: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Balões rosa com cronômetro que o jogo põe em cima de reides, ginásios com reide e
    Power Spots ("12:55:50", "18:12"): retângulo rosa vivo, largo e baixo. Devolve (x, y, w, h)."""
    h, w = img.shape[:2]
    # até 0,8 da altura: mais abaixo fica o balão "Há uma Rota por perto!" (interface)
    hsv = cv2.cvtColor(img[int(h * 0.12):int(h * 0.80)], cv2.COLOR_BGR2HSV)
    escuro = cv2.inRange(hsv, (158, 120, 170), (176, 255, 255))      # "20:30:44" (reide/Power Spot)
    claro = cv2.inRange(hsv, (168, 70, 215), (179, 175, 255))        # "42:22" (ginásio com reide)
    laranja = cv2.inRange(hsv, (5, 150, 200), (18, 255, 255))         # "13:56" (ovo de reide no ginásio)
    rosa = cv2.morphologyEx(escuro | claro | laranja, cv2.MORPH_CLOSE, np.ones((5, 9), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(rosa)
    out = []
    for i in range(1, n):
        x, y, bw, bh, a = (int(v) for v in st[i])
        if w * 0.05 <= bw <= w * 0.35 and h * 0.012 <= bh <= h * 0.06 and bw >= 1.8 * bh and a >= 0.4 * bw * bh:
            out.append((x, y + int(h * 0.12), bw, bh))
    return out


def perto_de_estrutura(x: int, y: int, baloes, largura: int = 110, altura: int = 260) -> bool:
    """O ponto fica na área da estrutura debaixo de um balão rosa (reide / Power Spot)?"""
    for bx, by, bw, bh in baloes:
        cx = bx + bw // 2
        if abs(x - cx) <= largura and by - 20 <= y <= by + bh + altura:
            return True
    return False
