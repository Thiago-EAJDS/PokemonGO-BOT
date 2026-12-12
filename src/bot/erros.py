class Parado(Exception):
    """O usuário pediu para parar."""


class ParadaSeguranca(Exception):
    """O bot precisa parar e avisar o usuário."""


class AlertaConta(ParadaSeguranca):
    """Tela de alerta (aviso de conta, atividade suspeita, login...)."""


class TempoEsgotado(Exception):
    """Uma tela esperada não apareceu a tempo."""


class TarefaFalhou(Exception):
    """Uma tarefa (limpeza, bolsa...) não pôde ser concluída; o bot volta ao mapa."""


class FimDoDia(Exception):
    """Meta batida ou teto de encontros atingido."""
