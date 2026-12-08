"""123milhas — busca de ida e volta. Ver _sem_leitor.py."""
from ._sem_leitor import pesquisar_simples

NOME, ROTULO = "123milhas", "123milhas"


def _br(d):
    return f"{d[8:10]}-{d[5:7]}-{d[0:4]}"


def url_busca(origem, cfg):
    return (f"https://123milhas.com/v2/busca?de={origem}&para={cfg['destino']['codigo_busca']}"
            f"&adultos=1&criancas=0&bebes=0&ida={_br(cfg['data_ida'])}&volta={_br(cfg['data_volta'])}&classe=3")


def pesquisar(ctx, cfg, origens, log, prazo):
    return pesquisar_simples(NOME, ROTULO, url_busca, ctx, cfg, origens, log, prazo)
