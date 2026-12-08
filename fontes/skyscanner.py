"""Skyscanner — busca de ida e volta. Ver _sem_leitor.py."""
from ._sem_leitor import pesquisar_simples

NOME, ROTULO = "skyscanner", "Skyscanner"
CIDADES = {"RIO": "rioa", "SAO": "sao"}


def url_busca(origem, cfg):
    o = CIDADES.get(origem, origem.lower())
    d = CIDADES.get(cfg["destino"]["codigo_busca"], cfg["destino"]["codigo_busca"].lower())
    ida = cfg["data_ida"].replace("-", "")[2:]
    volta = cfg["data_volta"].replace("-", "")[2:]
    return (f"https://www.skyscanner.com.br/transporte/passagens-aereas/{o}/{d}/{ida}/{volta}/"
            "?adultsv2=1&cabinclass=economy&rtn=1")


def pesquisar(ctx, cfg, origens, log, prazo):
    return pesquisar_simples(NOME, ROTULO, url_busca, ctx, cfg, origens, log, prazo)
