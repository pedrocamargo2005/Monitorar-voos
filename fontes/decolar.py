"""Decolar — busca de ida e volta. Ver _sem_leitor.py."""
from ._sem_leitor import pesquisar_simples

NOME, ROTULO = "decolar", "Decolar"


def url_busca(origem, cfg):
    return (f"https://www.decolar.com/shop/flights/results/roundtrip/{origem}/"
            f"{cfg['destino']['codigo_busca']}/{cfg['data_ida']}/{cfg['data_volta']}/1/0/0/NA/NA/NA/NA")


def pesquisar(ctx, cfg, origens, log, prazo):
    return pesquisar_simples(NOME, ROTULO, url_busca, ctx, cfg, origens, log, prazo)
