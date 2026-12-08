"""Kayak — busca de ida e volta. Ver _sem_leitor.py."""
from ._sem_leitor import pesquisar_simples

NOME, ROTULO = "kayak", "Kayak"


def url_busca(origem, cfg):
    return (f"https://www.kayak.com.br/flights/{origem}-{cfg['destino']['codigo_busca']}/"
            f"{cfg['data_ida']}/{cfg['data_volta']}?sort=price_a")


def pesquisar(ctx, cfg, origens, log, prazo):
    return pesquisar_simples(NOME, ROTULO, url_busca, ctx, cfg, origens, log, prazo)
