"""Espécies lendárias, míticas e Ultracriaturas (nunca transferidas).

Os nomes são iguais em português e inglês no jogo. A comparação é tolerante a
erros de OCR: na dúvida, o Pokémon é tratado como protegido.
"""
from __future__ import annotations

from difflib import SequenceMatcher

from .visao.ocr import normalizar_texto

LENDARIOS = """
Articuno Zapdos Moltres Mewtwo Raikou Entei Suicune Lugia Ho-Oh Regirock Regice Registeel
Latias Latios Kyogre Groudon Rayquaza Uxie Mesprit Azelf Dialga Palkia Heatran Regigigas
Giratina Cresselia Cobalion Terrakion Virizion Tornadus Thundurus Reshiram Zekrom Landorus
Kyurem Xerneas Yveltal Zygarde Type:Null Silvally Tapu-Koko Tapu-Lele Tapu-Bulu Tapu-Fini
Cosmog Cosmoem Solgaleo Lunala Necrozma Zacian Zamazenta Eternatus Kubfu Urshifu Regieleki
Regidrago Glastrier Spectrier Calyrex Enamorus Wo-Chien Chien-Pao Ting-Lu Chi-Yu Koraidon
Miraidon Okidogi Munkidori Fezandipiti Ogerpon Terapagos
""".split()

MITICOS = """
Mew Celebi Jirachi Deoxys Phione Manaphy Darkrai Shaymin Arceus Victini Keldeo Meloetta
Genesect Diancie Hoopa Volcanion Magearna Marshadow Zeraora Meltan Melmetal Zarude Pecharunt
""".split()

ULTRACRIATURAS = """
Nihilego Buzzwole Pheromosa Xurkitree Celesteela Kartana Guzzlord Poipole Naganadel
Stakataka Blacephalon
""".split()

_PROTEGIDOS = {normalizar_texto(n.replace("-", " ").replace(":", " ")): n
               for n in LENDARIOS + MITICOS + ULTRACRIATURAS}


def eh_lendario_ou_mitico(nome: str, similaridade: float = 0.82) -> bool:
    alvo = normalizar_texto((nome or "").replace("-", " ").replace(":", " "))
    if not alvo:
        return False
    if alvo in _PROTEGIDOS:
        return True
    alvo_sem_espaco = alvo.replace(" ", "")
    for chave in _PROTEGIDOS:
        k = chave.replace(" ", "")
        if alvo_sem_espaco == k:
            return True
        # Nomes curtos (Mew, Uxie) só por igualdade; evita 'Meowth' ~ 'Mew'.
        if len(k) >= 5 and len(alvo_sem_espaco) >= 5:
            if SequenceMatcher(None, alvo_sem_espaco, k).ratio() >= similaridade:
                return True
    return False
