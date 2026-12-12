"""Catálogo de tudo que o bot sabe procurar na tela.

Nada aqui tem coordenada ou aparência: cada item é preenchido pelo usuário na
ferramenta de calibração, a partir dos próprios prints. O catálogo só diz o
nome, o tipo, a descrição e quais funções dependem do item. Uma função cujo
item obrigatório não foi calibrado fica bloqueada, com aviso no log.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Categorias de tela
NORMAL = "normal"            # tela tratada por algum módulo
ALERTA = "alerta"            # para o bot e avisa o usuário
FECHAR = "fechar"            # fora do escopo / pop-up: fechar e voltar ao mapa
ESPERAR = "esperar"          # carregamento: só aguardar
ERRO = "erro"                # erro recuperável com ação própria

# Tipos de elemento
TEMPLATE = "template"        # recorte de imagem procurado numa região
PONTO = "ponto"              # coordenada fixa para tocar / arrastar
REGIAO = "regiao"            # retângulo para OCR ou análise
COR = "cor"                  # faixa de cor HSV (ex.: pokéstop azul)


@dataclass(frozen=True)
class ItemTela:
    id: str
    descricao: str
    categoria: str = NORMAL
    modulos: tuple[str, ...] = ()
    sobreposta: bool = False   # diálogo por cima de outra tela: vence a tela de baixo


@dataclass(frozen=True)
class ItemElemento:
    id: str
    tipo: str
    tela: str
    descricao: str
    modulos: tuple[str, ...] = ()
    obrigatorio: bool = True   # False = melhora o bot, mas não bloqueia a função


T = ItemTela
E = ItemElemento

TELAS: list[ItemTela] = [
    T("mapa", "Mapa principal com o avatar. Use como âncora algo que só existe no mapa "
              "(ex.: a Pokébola do menu, embaixo no centro).", NORMAL, ("base",)),
    T("encontro", "Encontro com Pokémon selvagem. Âncora: botão de fugir (canto superior esquerdo) "
                  "ou o botão de mochila/frutas.", NORMAL, ("capturar",)),
    T("lista_bolas", "Lista para escolher a Pokébola, aberta durante o encontro.", NORMAL, ("capturar",)),
    T("lista_frutas", "Lista para escolher a fruta (no encontro ou no companheiro).", NORMAL,
      ("capturar", "companheiro")),
    T("captura_sucesso", "Tela logo após a captura (estrelas / 'Capturado!' / registro na Pokédex).",
      NORMAL, ("capturar",)),
    T("pos_captura", "Página do Pokémon que o jogo mostra após a captura (com X para fechar).",
      NORMAL, ("capturar",)),
    T("pokestop", "Pokéstop aberto. Com o Giro Rápido do PGSharp, use como âncora o botão redondo de giro "
                  "(à esquerda); sem ele, algo fixo da tela do pokéstop não girado.", NORMAL, ("pokestops",)),
    T("pokestop_girado", "Pokéstop aberto já girado (disco roxo) ou soltando itens.", NORMAL, ("pokestops",)),
    T("menu_principal", "Menu aberto ao tocar na Pokébola do mapa (Pokémon, Itens, Loja...).",
      NORMAL, ("limpeza_caixa", "limpar_bolsa", "incubadora")),
    T("perfil", "Perfil do treinador (aberto ao tocar no avatar/foto no canto inferior esquerdo).",
      NORMAL, ("presentes", "companheiro")),
    T("bolsa", "Bolsa de itens (lista de itens com lixeira).", NORMAL, ("limpar_bolsa",)),
    T("bolsa_descartar", "Diálogo de descartar item (com + / - e a quantidade).", NORMAL, ("limpar_bolsa",),
      sobreposta=True),
    T("caixa_pokemon", "Caixa de Pokémon (grade de Pokémon, aba Pokémon).", NORMAL,
      ("limpeza_caixa", "incubadora")),
    T("pokemon_detalhe", "Página de um Pokémon aberto a partir da caixa.", NORMAL, ("limpeza_caixa",)),
    T("pokemon_menu", "Menu do Pokémon aberto pelo botão de 3 linhas (Avaliar, Transferir...).",
      NORMAL, ("limpeza_caixa",)),
    T("transferir_confirmar", "Diálogo final de transferência ('Quer transferir N Pokémon ao Professor?', "
                              "TRANSFERIR/CANCELAR). Âncora: o texto CANCELAR.", NORMAL, ("limpeza_caixa",),
      sobreposta=True),
    T("transferir_especiais", "Aviso 'Os Pokémon que você selecionou atendem aos seguintes critérios' "
                              "(Dinamax, XXS, XXL...), com INCLUIR / NÃO INCLUIR. Âncora: NÃO INCLUIR.",
      NORMAL, ("limpeza_caixa",), sobreposta=True),
    T("avaliacao_dialogo", "Fala do líder de equipe durante a avaliação (antes das barras).",
      NORMAL, ("limpeza_caixa",)),
    T("avaliacao_barras", "Avaliação com as três barras (Ataque, Defesa, PS) visíveis.",
      NORMAL, ("limpeza_caixa",)),
    T("ovos", "Aba de ovos na caixa de Pokémon.", NORMAL, ("incubadora",)),
    T("ovo_detalhe", "Ovo selecionado, com o botão 'Iniciar incubação'.", NORMAL, ("incubadora",)),
    T("escolher_incubadora", "Lista de incubadoras para escolher.", NORMAL, ("incubadora",)),
    T("ovo_chocando", "Animação de ovo chocando ('Oh?').", NORMAL, ("incubadora",)),
    T("companheiro", "Tela do companheiro (interagir/alimentar).", NORMAL, ("companheiro",)),
    T("amigos", "Lista de amigos.", NORMAL, ("presentes",)),
    T("amigo_detalhe", "Página de um amigo.", NORMAL, ("presentes",)),
    T("presente_abrir", "Presente aberto aguardando toque para revelar os itens.", NORMAL, ("presentes",)),
    T("escolher_presente", "Lista de presentes para enviar a um amigo.", NORMAL, ("presentes",)),
    # ----- esperar
    T("carregando", "Tela de carregamento/abertura do jogo. Âncora: 'The Pokémon Company' embaixo "
                    "(a arte de cima muda com os eventos).", ESPERAR, ("base",)),
    # ----- erros recuperáveis
    T("aviso_inicio", "Aviso de segurança ao abrir o jogo (botão OK).", ERRO, ("base",)),
    T("erro_rede", "Erro de conexão com botão 'Tentar novamente'.", ERRO, ("base",)),
    T("erro_gps", "'Falha ao detectar a localização' / GPS não encontrado.", ESPERAR, ("base",)),
    T("app_nao_responde", "Diálogo do Android 'O app não está respondendo'.", ERRO, ("base",)),
    T("aviso_caixa_cheia", "Aviso de que a caixa de Pokémon está cheia.", ERRO, ("limpeza_caixa",)),
    T("aviso_bolsa_cheia", "Aviso de que a bolsa de itens está cheia.", ERRO, ("limpar_bolsa",)),
    # ----- alertas: param o bot
    T("aviso_conta", "Aviso/strike na conta ou mensagem de suspensão.", ALERTA, ("base",)),
    T("atividade_suspeita", "Tela de atividade suspeita / termos violados.", ALERTA, ("base",)),
    T("login", "Tela de login / escolha de conta.", ALERTA, ("base",)),
    T("subiu_nivel", "Tela de subir de nível ('NÍVEL 37', estatísticas e RESGATAR RECOMPENSAS).",
      NORMAL, ("base",), sobreposta=True),
    T("estoque_cheio", "Aviso 'O seu estoque de Pokémon está cheio' (ao tocar num Pokémon com a caixa "
      "cheia): fecha, não conta como 'não é Pokémon' e manda transferir.", NORMAL, ("base",), sobreposta=True),
    # ----- fora do escopo: fechar
    T("reide", "Lobby ou tela de reide.", FECHAR, ("base",)),
    T("ginasio", "Tela de ginásio.", FECHAR, ("base",)),
    T("rocket", "Batalha / diálogo da Equipe Rocket.", FECHAR, ("base",)),
    T("pesquisa", "Tela de pesquisas de campo / 'Hoje'.", FECHAR, ("base",)),
    T("noticias", "Pop-up de notícias / novidades / loja (ex.: 'Dia Comunitário…' com IGNORAR embaixo). "
                  "Âncora: o texto IGNORAR. O bot fecha com o voltar do Android.", FECHAR, ("base",),
      sobreposta=True),
    T("popup_pgsharp", "Pop-up do PGSharp (anúncio, aviso, atualização).", FECHAR, ("base",), sobreposta=True),
    T("pgsharp_andar_auto", "Diálogo 'GPX Auto Gerada' do PGSharp (abre ao tocar em 'Andar Automático' "
                            "com ele desligado). Âncora: o título 'GPX Auto Gerada'.", NORMAL,
      ("andar_automatico",), sobreposta=True),
    T("pgsharp_parar_andar", "Pergunta do PGSharp 'Toque para Andar/Teleportar — Parar Andar Automático?' "
                             "(aparece ao tocar no mapa com o andar ligado). Âncora: o texto 'Parar Andar "
                             "Automático?'. O bot sempre responde CANCELAR.", NORMAL, ("base",),
      sobreposta=True),
    T("pgsharp_parar_pausar", "Pergunta do PGSharp 'Andar Automático — Parar/Pausar Andar Automático?' "
                              "(aparece ao tocar em 'Andar Automático' com ele ligado; não tem CANCELAR). "
                              "Âncora: o texto da pergunta. O bot fecha com o voltar do Android.", NORMAL,
      ("base",), sobreposta=True),
]

ELEMENTOS: list[ItemElemento] = [
    # ---------------------------------------------------------- genéricos
    E("botao_fechar", TEMPLATE, "*", "Botão X redondo de fechar (embaixo no centro, comum a várias telas).",
      ("base",)),
    E("botao_fechar_2", TEMPLATE, "*", "Opcional: o X no outro estilo (o jogo tem X claro e X escuro). "
      "Ex.: o X claro dos pokéstops se o primeiro for o escuro da página do Pokémon.", ("base",), False),
    E("botao_ok", TEMPLATE, "*", "Botão OK verde.", ("base",), obrigatorio=False),
    E("nivel_resgatar", PONTO, "subiu_nivel", "Botão RESGATAR RECOMPENSAS da tela de subir de nível.",
      ("base",), obrigatorio=False),
    E("botao_tentar_novamente", TEMPLATE, "erro_rede", "Botão 'Tentar novamente'.", ("base",), False),
    E("botao_fechar_app", TEMPLATE, "app_nao_responde", "Opção 'Fechar app' do Android.", ("base",), False),
    E("tela_centro", PONTO, "*", "Centro da tela (toque genérico para avançar animações).", ("base",)),
    # ---------------------------------------------------------- mapa
    E("mapa_avatar", PONTO, "mapa", "Centro do seu avatar no mapa.", ("capturar", "pokestops")),
    E("mapa_botao_menu", PONTO, "mapa", "Pokébola do menu principal (embaixo no centro).",
      ("limpeza_caixa", "limpar_bolsa", "incubadora")),
    E("mapa_botao_perfil", PONTO, "mapa", "Foto do treinador (canto inferior esquerdo).",
      ("presentes", "companheiro")),
    E("mapa_area_alcance", REGIAO, "mapa", "Área ao redor do avatar onde pokéstops estão ao alcance.",
      ("pokestops",)),
    E("cor_pokestop", COR, "mapa", "Amostra da cor de um pokéstop AZUL (não girado) no mapa.", ("pokestops",)),
    E("pokemon_mapa", TEMPLATE, "mapa", "Opcional: recorte genérico de Pokémon no mapa. Sem ele, o bot "
      "toca num anel de pontos ao redor do avatar.", ("capturar",), False),
    E("mapa_joystick", PONTO, "mapa", "Centro do joystick do PGSharp (só se usar movimento por joystick).",
      ("movimento_joystick",)),
    E("mapa_area_toque", REGIAO, "mapa", "Opcional (movimento por toque): área livre do mapa onde o bot pode "
      "tocar para andar, sem o menu do PGSharp nem botões. Sem ela, o bot toca a uma distância fixa do avatar.",
      ("movimento_toque",), False),
    # ---------------------------------------------------------- andar automático (PGSharp)
    E("pgsharp_andar_auto_texto", TEMPLATE, "mapa", "Texto 'Andar Automático' no menu do PGSharp. Retângulo "
      "justo SÓ no texto (sem o ícone) e marque 'procurar na tela inteira': o menu muda de altura.",
      ("andar_automatico",)),
    E("pgsharp_andar_pausado_texto", TEMPLATE, "mapa", "Texto 'AA(Pausado)' no menu do PGSharp (andar pausado). "
      "Retângulo justo no texto; 'procurar na tela inteira'. Necessário para caçar parado.",
      ("andar_automatico",), False),
    E("parar_pausar_pausar", PONTO, "pgsharp_parar_pausar", "Botão PAUSAR da pergunta 'Parar/Pausar Andar "
      "Automático?' (nunca o PARAR).", ("andar_automatico",), False),
    E("pgsharp_botao_menu", TEMPLATE, "mapa", "Estrela do PGSharp que abre/recolhe o menu dele (marque 'procurar "
      "na tela inteira'). O bot toca nela quando o menu está recolhido.", ("andar_automatico",), False),
    E("cor_andar_auto_ligado", COR, "mapa", "Azul do ícone do 'Andar Automático' LIGADO: retângulo pequeno "
      "dentro de um traço azul do ícone (use um print com o andar ligado).", ("andar_automatico",)),
    E("gpx_loop", PONTO, "pgsharp_andar_auto", "Opção 'Loop' do diálogo GPX Auto Gerada.", ("andar_automatico",)),
    E("gpx_ok", PONTO, "pgsharp_andar_auto", "Botão 'OK' do diálogo GPX Auto Gerada.", ("andar_automatico",)),
    E("parar_andar_cancelar", PONTO, "pgsharp_parar_andar", "Botão CANCELAR da pergunta 'Parar Andar "
      "Automático?' (nunca o OK). Sem ele, o bot usa o voltar do Android.", ("base",), False),
    E("gpx_quantidade", PONTO, "pgsharp_andar_auto", "Campo 'Nº PokéParadas/Ginásios' (só se for definir a "
      "quantidade na aba de movimento).", ("andar_automatico",), False),
    # ---------------------------------------------------------- encontro
    E("encontro_bola", PONTO, "encontro", "Centro da Pokébola (de onde o arremesso começa).", ("capturar",)),
    E("encontro_alvo", PONTO, "encontro", "Centro do Pokémon / do círculo de captura.", ("capturar",)),
    E("encontro_botao_fugir", PONTO, "encontro", "Botão de fugir (corredor, canto superior esquerdo). "
      "Opcional: sem ele o bot foge com o voltar do Android (o menu do PGSharp costuma cobrir o botão).",
      ("capturar",), False),
    E("encontro_botao_bolas", PONTO, "encontro", "Botão que abre a lista de bolas.", ("capturar",), False),
    E("encontro_botao_frutas", PONTO, "encontro", "Botão que abre a lista de frutas.", ("capturar",), False),
    E("encontro_bola_pronta", TEMPLATE, "encontro", "Pokébola parada embaixo, pronta para arremessar "
      "(sem ela o bot espera um tempo fixo após cada arremesso).", ("capturar",), False),
    E("encontro_qtd_bolas", REGIAO, "encontro", "Número de bolas mostrado junto à bola selecionada.",
      ("capturar",), False),
    E("encontro_iv", REGIAO, "encontro", "Texto de IV que o PGSharp mostra no encontro.", ("filtro_iv",)),
    E("encontro_nome", REGIAO, "encontro", "Nome do Pokémon no encontro (para o histórico).",
      ("capturar",), False),
    E("encontro_shiny", TEMPLATE, "encontro", "Indicador de shiny no encontro (brilho / ícone).",
      ("shiny",), False),
    E("encontro_info_shiny", REGIAO, "encontro", "Região de texto onde aparece 'Shiny' (PGSharp), lida por OCR.",
      ("shiny",), False),
    E("bola_pokebola", TEMPLATE, "lista_bolas", "Ícone da Poké Bola na lista.", ("capturar",), False),
    E("bola_grande_bola", TEMPLATE, "lista_bolas", "Ícone da Grande Bola na lista.", ("capturar",), False),
    E("bola_ultra_bola", TEMPLATE, "lista_bolas", "Ícone da Ultra Bola na lista.", ("capturar",), False),
    E("fruta_frambo", TEMPLATE, "lista_frutas", "Fruta Frambo.", ("capturar", "companheiro"), False),
    E("fruta_nanab", TEMPLATE, "lista_frutas", "Fruta Nanab.", ("capturar", "companheiro"), False),
    E("fruta_pinap", TEMPLATE, "lista_frutas", "Fruta Pinap.", ("capturar", "companheiro"), False),
    E("fruta_frambo_dourada", TEMPLATE, "lista_frutas", "Fruta Frambo Dourada.", ("capturar", "companheiro"),
      False),
    E("fruta_pinap_prateada", TEMPLATE, "lista_frutas", "Fruta Pinap Prateada.", ("capturar", "companheiro"),
      False),
    # ---------------------------------------------------------- pokéstop
    E("pokestop_centro", PONTO, "pokestop", "Centro do disco do pokéstop (o giro passa por aqui). "
      "Desnecessário com o Giro Rápido do PGSharp.", ("pokestops",), False),
    E("pgsharp_giro_rapido", TEMPLATE, "pokestop", "Botão redondo do 'Giro Rápido' do PGSharp (aparece à "
      "esquerda com o pokéstop aberto). Um toque gira e fecha.", ("pokestops",), False),
    # ---------------------------------------------------------- menu principal
    E("menu_botao_pokemon", PONTO, "menu_principal", "Botão 'Pokémon' do menu.", ("limpeza_caixa", "incubadora")),
    E("menu_botao_itens", PONTO, "menu_principal", "Botão 'Itens' do menu.", ("limpar_bolsa",)),
    # ---------------------------------------------------------- perfil
    E("perfil_aba_amigos", PONTO, "perfil", "Aba 'Amigos' do perfil.", ("presentes",)),
    E("perfil_botao_companheiro", PONTO, "perfil", "Ícone do companheiro no perfil.", ("companheiro",)),
    # ---------------------------------------------------------- bolsa
    E("bolsa_lista", REGIAO, "bolsa", "Área da lista de itens (nomes e quantidades), lida por OCR.",
      ("limpar_bolsa",)),
    E("bolsa_lixeira", TEMPLATE, "bolsa", "Ícone da lixeira de um item (marca cada linha da lista).",
      ("limpar_bolsa",), False),
    E("bolsa_coluna_lixeira", PONTO, "bolsa", "Lixeira de qualquer item (só o X importa: a coluna).",
      ("limpar_bolsa",)),
    E("bolsa_descartar_mais", PONTO, "bolsa_descartar", "Botão '+' do diálogo de descarte.", ("limpar_bolsa",)),
    E("bolsa_descartar_qtd", REGIAO, "bolsa_descartar", "Número da quantidade no diálogo de descarte.",
      ("limpar_bolsa",)),
    E("bolsa_descartar_menos", PONTO, "bolsa_descartar", "Botão '-' do diálogo de descarte.",
      ("limpar_bolsa",), False),
    E("bolsa_descartar_ok", PONTO, "bolsa_descartar", "Botão OK/Descartar do diálogo.", ("limpar_bolsa",)),
    # ---------------------------------------------------------- caixa
    E("mapa_centro_pokebola", REGIAO, "mapa", "Centro da Pokébola do mapa (fica laranja com a caixa cheia).",
      ("limpeza_caixa",), False),
    E("cor_caixa_cheia", COR, "mapa", "Laranja do centro da Pokébola com a caixa cheia.", ("limpeza_caixa",), False),
    E("caixa_selecionar_tudo", PONTO, "caixa_pokemon", "Botão SELECIONAR TUDO (aparece no modo seleção).",
      ("limpeza_caixa",)),
    E("caixa_botao_transferir", PONTO, "caixa_pokemon", "Botão TRANSFERIR (N) embaixo, no modo seleção.",
      ("limpeza_caixa",)),
    E("caixa_botao_transferir_texto", REGIAO, "caixa_pokemon", "Texto 'TRANSFERIR (N)' (o bot confere o N).",
      ("limpeza_caixa",)),
    E("especiais_nao_incluir", PONTO, "transferir_especiais", "Botão NÃO INCLUIR (mantém os especiais).",
      ("limpeza_caixa",)),
    E("transferir_texto", REGIAO, "transferir_confirmar", "Pergunta 'Quer transferir N Pokémon ao Professor?'.",
      ("limpeza_caixa",)),
    E("transferir_aviso", REGIAO, "transferir_confirmar", "Texto laranja 'Você não selecionou nenhum Pokémon "
      "Lendário, Mítico ou de evento' (sem ele, o bot cancela).", ("limpeza_caixa",)),
    E("transferir_botao_sim", PONTO, "transferir_confirmar", "Botão TRANSFERIR da confirmação final.",
      ("limpeza_caixa",)),
    E("caixa_contador", REGIAO, "caixa_pokemon", "Contador 'Pokémon 312/350' no topo da caixa.",
      ("limpeza_caixa",)),
    E("caixa_busca", PONTO, "caixa_pokemon", "Campo/lupa de busca da caixa.", ("limpeza_caixa",), False),
    E("caixa_slot_1", PONTO, "caixa_pokemon", "Centro do 1º Pokémon da grade (canto superior esquerdo).",
      ("limpeza_caixa",)),
    E("caixa_slot_2", PONTO, "caixa_pokemon", "Centro do 2º Pokémon (à direita do 1º).", ("limpeza_caixa",)),
    E("caixa_slot_4", PONTO, "caixa_pokemon", "Centro do 4º Pokémon (abaixo do 1º).", ("limpeza_caixa",)),
    E("caixa_aba_ovos", PONTO, "caixa_pokemon", "Aba 'Ovos' no topo da caixa.", ("incubadora",)),
    E("detalhe_menu", PONTO, "pokemon_detalhe", "Botão de 3 linhas (menu) na página do Pokémon.",
      ("limpeza_caixa",)),
    E("detalhe_nome", REGIAO, "pokemon_detalhe", "Nome do Pokémon na página dele.", ("limpeza_caixa",)),
    E("detalhe_pc", REGIAO, "pokemon_detalhe", "PC (CP) do Pokémon na página dele.", ("limpeza_caixa",)),
    E("detalhe_iv", REGIAO, "pokemon_detalhe", "Texto de IV do PGSharp na página (se aparecer).",
      ("limpeza_caixa",), False),
    E("detalhe_shiny", TEMPLATE, "pokemon_detalhe", "Ícone de shiny na página do Pokémon.", ("limpeza_caixa",)),
    E("detalhe_favorito", TEMPLATE, "pokemon_detalhe", "Estrela de favorito MARCADA.", ("limpeza_caixa",)),
    E("detalhe_companheiro", TEMPLATE, "pokemon_detalhe", "Indicador de companheiro atual.",
      ("limpeza_caixa",), False),
    E("detalhe_lendario", TEMPLATE, "pokemon_detalhe", "Indicador de lendário/mítico (se houver).",
      ("limpeza_caixa",), False),
    E("menu_avaliar", TEMPLATE, "pokemon_menu", "Opção 'Avaliar' do menu do Pokémon.", ("limpeza_caixa",)),
    E("menu_transferir", TEMPLATE, "pokemon_menu", "Opção 'Transferir' do menu do Pokémon.", ("limpeza_caixa",)),
    E("transferir_sim", TEMPLATE, "transferir_confirmar", "Botão 'Sim' da confirmação de transferência.",
      ("limpeza_caixa",)),
    E("avaliacao_barra_ataque", REGIAO, "avaliacao_barras", "Barra de Ataque inteira (do início ao fim).",
      ("limpeza_caixa",)),
    E("avaliacao_barra_defesa", REGIAO, "avaliacao_barras", "Barra de Defesa inteira.", ("limpeza_caixa",)),
    E("avaliacao_barra_ps", REGIAO, "avaliacao_barras", "Barra de PS inteira.", ("limpeza_caixa",)),
    # ---------------------------------------------------------- ovos
    E("ovo_sem_incubadora", TEMPLATE, "ovos", "Ovo que NÃO está numa incubadora.", ("incubadora",)),
    E("ovo_iniciar", TEMPLATE, "ovo_detalhe", "Botão 'Iniciar incubação'.", ("incubadora",)),
    E("incubadora_infinita", TEMPLATE, "escolher_incubadora", "Incubadora infinita (laranja).", ("incubadora",)),
    E("incubadora_comum", TEMPLATE, "escolher_incubadora", "Outra incubadora (azul/super).", ("incubadora",),
      False),
    # ---------------------------------------------------------- companheiro
    E("companheiro_com_fome", TEMPLATE, "companheiro", "Indicador de que o companheiro está com fome.",
      ("companheiro",)),
    E("companheiro_botao_fruta", PONTO, "companheiro", "Botão que abre as frutas do companheiro.",
      ("companheiro",)),
    E("companheiro_alvo", PONTO, "companheiro", "Centro do companheiro (para onde a fruta é arrastada).",
      ("companheiro",)),
    E("companheiro_fruta", PONTO, "companheiro", "Posição da fruta selecionada (início do arrasto).",
      ("companheiro",)),
    # ---------------------------------------------------------- amigos / presentes
    E("amigos_linha_1", PONTO, "amigos", "Centro da 1ª linha da lista de amigos.", ("presentes",)),
    E("amigos_linha_2", PONTO, "amigos", "Centro da 2ª linha da lista de amigos.", ("presentes",)),
    E("amigos_area_lista", REGIAO, "amigos", "Área da lista de amigos (para detectar fim da rolagem).",
      ("presentes",)),
    E("amigo_abrir_presente", TEMPLATE, "amigo_detalhe", "Botão/presente para ABRIR na página do amigo.",
      ("presentes",)),
    E("amigo_enviar_presente", TEMPLATE, "amigo_detalhe", "Botão 'Enviar presente'.", ("presentes",)),
    E("presente_abrir_toque", PONTO, "presente_abrir", "Onde tocar para abrir o presente.", ("presentes",)),
    E("escolher_presente_primeiro", PONTO, "escolher_presente", "Primeiro presente da lista.", ("presentes",)),
    E("escolher_presente_enviar", TEMPLATE, "escolher_presente", "Botão 'Enviar' do presente.", ("presentes",)),
]

TELAS_POR_ID = {t.id: t for t in TELAS}
ELEMENTOS_POR_ID = {e.id: e for e in ELEMENTOS}


def telas_da_categoria(cat: str) -> list[str]:
    return [t.id for t in TELAS if t.categoria == cat]


def requisitos(modulo: str) -> tuple[list[str], list[str]]:
    """(telas, elementos obrigatórios) de que um módulo depende."""
    telas = [t.id for t in TELAS if modulo in t.modulos and t.categoria == NORMAL]
    elems = [e.id for e in ELEMENTOS if modulo in e.modulos and e.obrigatorio]
    return telas, elems
